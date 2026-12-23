"""Website adapter: connect a real website and adapt it by conversation.

A site is any real directory of HTML/CSS/JS: a local folder, an uploaded
folder or zip/tar, or a git repo (existing directory or clone URL).
Evo edits the working copy, verifies every change, serves an authenticated
preview, and only publishes to the deploy target (directory copy or git
commit/push) after explicit approval. Every edit and publish snapshots
first, so rollback is always one step back.

State lives in the workspace (.website-adapter.json); snapshots live in
.website-adapter-backups/. Guest workspaces are boxed: site root and
deploy target must stay inside the guest sandbox.
"""
import hashlib
import html as _html
import json
import mimetypes
import re
import shutil
import subprocess
import tarfile
import time
import zipfile
from html.parser import HTMLParser
from pathlib import Path

STATE = '.website-adapter.json'
BACKUPS = '.website-adapter-backups'
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', 'venv',
             BACKUPS, '.cache', 'notes', 'quarantine',
             '.guest-browser-profile', 'browser-profile'}
SECRET_NAMES = {'.env', 'credentials.json', '.connector-key',
                'MEMORY.md',
                '.connectors.enc', 'profile.json', STATE,
                '.snapshot.json', 'credentials.enc', 'id_rsa',
                'id_ed25519', 'authorized_keys', 'web-auth.json',
                'guest-invites.json', '.browser-state.json',
                '.browser-sessions.json', '.browser-search.json'}
MAX_FILE = 8 * 1024 * 1024
MAX_SITE_FILES = 4000
MAX_ARCHIVE_FILES = 2000
MAX_ARCHIVE_TOTAL = 64 * 1024 * 1024
PENDING_PUBLISH_TTL = 600


def _is_secret_rel(rel):
    parts = [str(x) for x in Path(str(rel)).parts]
    if any(part in SKIP_DIRS for part in parts):
        return True
    name = parts[-1].lower() if parts else ''
    return (name in {x.lower() for x in SECRET_NAMES}
            or name.startswith('.env')
            or name.endswith(('.key', '.pem', '.p12', '.pfx'))
            or 'credential' in name or 'secret' in name
            or name.startswith('id_rsa') or name.startswith('id_ed25519'))

try:
    from onboarding import THEME_COLOURS as _TC, MULTI_COLOURS as _MC
    COLOURS = {**_TC, **_MC}
except Exception:
    COLOURS = {'green': '#2a7a4a', 'crimson': '#dc143c',
               'burgundy': '#800020'}


# ---------------------------------------------------------------- state
def _state_path(workspace):
    return Path(workspace) / STATE


def load_state(workspace):
    try:
        data = json.loads(_state_path(workspace).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(workspace, state):
    path = _state_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)
    path.chmod(0o600)


def _slug(text, fallback='website'):
    slug = re.sub(r'[^a-z0-9]+', '-', str(text or '').lower()).strip('-')
    return slug[:48] or fallback


def _inside(child, parent):
    child, parent = Path(child).resolve(), Path(parent).resolve()
    return child == parent or child.is_relative_to(parent)


def _resolve(workspace, value, guest, what='path'):
    raw = str(value or '').strip().strip('\'"')
    if not raw:
        raise ValueError(f'{what} required')
    if guest and (raw.startswith('~') or Path(raw).is_absolute()):
        raise ValueError('Guest sandbox only: use a path inside your '
                         'workspace, e.g. website or uploads/mysite.zip')
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(workspace) / path
    path = path.resolve()
    if guest and not _inside(path, workspace):
        raise ValueError('Guest sandbox only: that path is outside your '
                         'workspace.')
    return path


def _site_files(root):
    out = []
    for path in sorted(Path(root).rglob('*')):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if _is_secret_rel(path.relative_to(root)):
            continue
        out.append(path)
        if len(out) > MAX_SITE_FILES:
            break
    return out


def _manifest(root):
    root = Path(root)
    return {str(p.relative_to(root)): hashlib.sha256(
        p.read_bytes()).hexdigest()[:16]
        for p in _site_files(root) if p.stat().st_size <= MAX_FILE}


def _index(root):
    root = Path(root)
    for name in ('index.html', 'index.htm', 'home.html'):
        if (root / name).is_file():
            return root / name
    pages = [p for p in _site_files(root)
             if p.suffix.lower() in ('.html', '.htm')]
    return pages[0] if pages else None


def _git(root, *args, timeout=30):
    try:
        proc = subprocess.run(['git', '-C', str(root), *args],
                              capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def active_site(workspace):
    state = load_state(workspace)
    name = state.get('active') or ''
    site = (state.get('sites') or {}).get(name)
    return (name, site) if site else ('', None)


def _require_site(workspace):
    name, site = active_site(workspace)
    if not site:
        raise ValueError('No website connected yet. Say: connect my '
                         'website <folder, zip, or git URL>')
    root = Path(site['root'])
    if not root.is_dir():
        raise ValueError(f'Connected website folder is gone: {root}')
    return name, site, root


# -------------------------------------------------------------- connect
def _extract_archive(workspace, archive, dest):
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    total = [0]
    def _cap(size):
        total[0] += size
        if total[0] > MAX_ARCHIVE_TOTAL:
            raise ValueError('Archive too large uncompressed '
                             f'({MAX_ARCHIVE_TOTAL // 1048576} MB cap).')
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            if len(zf.infolist()) > MAX_ARCHIVE_FILES:
                raise ValueError(f'Archive has too many files '
                                 f'({MAX_ARCHIVE_FILES} cap).')
            for info in zf.infolist():
                _cap(info.file_size)
                target = (dest / info.filename).resolve()
                if not _inside(target, dest):
                    raise ValueError('Archive contains unsafe paths; refused.')
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                elif info.file_size <= MAX_FILE:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info))
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tf:
            members = tf.getmembers()
            if len(members) > MAX_ARCHIVE_FILES:
                raise ValueError(f'Archive has too many files '
                                 f'({MAX_ARCHIVE_FILES} cap).')
            for member in members:
                _cap(member.size if member.isfile() else 0)
                target = (dest / member.name).resolve()
                if not _inside(target, dest):
                    raise ValueError('Archive contains unsafe paths; refused.')
                if member.isfile() and member.size <= MAX_FILE:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src:
                        target.write_bytes(src.read())
    else:
        raise ValueError('That file is not a zip/tar website upload.')
    # Single wrapping folder (mysite/index.html) unwraps to the site root.
    if not _index(dest):
        children = [p for p in dest.iterdir() if p.is_dir()]
        if len(children) == 1 and _index(children[0]):
            return children[0]
    return dest


def connect(workspace, source, name='', deploy='', guest=False):
    """Connect a real site: local dir, uploaded dir/zip/tar, git repo/URL."""
    workspace = Path(workspace).resolve()
    source = str(source or '').strip().strip('\'"')
    if not source:
        raise ValueError('Tell me the website folder, uploaded zip, or '
                         'git URL to connect.')
    kind = 'local'
    if re.match(r'^(https?://|git@|ssh://|git://).+', source) and (
            source.endswith('.git') or 'github.com' in source
            or 'gitlab.com' in source or source.startswith('git@')):
        if guest and not source.startswith('https://'):
            raise ValueError('Guests connect git sites by https URL only.')
        site_name = _slug(name or source.rstrip('/').rsplit('/', 1)[-1]
                          .removesuffix('.git'))
        root = workspace / 'websites' / site_name
        if root.exists() and any(root.iterdir()):
            raise ValueError(f'websites/{site_name} already exists; '
                             'connect that folder or pick another name.')
        root.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(['git', 'clone', '--depth', '50', source,
                               str(root)], capture_output=True, text=True,
                              timeout=120)
        if proc.returncode != 0:
            raise ValueError('Git clone failed: '
                             + (proc.stderr or proc.stdout).strip()[-300:])
        kind = 'git'
    else:
        # Build-then-connect loop (round 77): a site built in
        # the workspace root, or its index.html named directly,
        # must connect. '.'/'workspace' means the root itself.
        if source.strip().lower() in ('.', './', 'workspace',
                                      'my workspace', 'root',
                                      'index.html', './index.html'):
            source = ('index.html' if 'index' in source.lower()
                      else '.')
        path = _resolve(workspace, source, guest, 'website source')
        if path.is_file() and path.suffix.lower() in (
                '.html', '.htm'):
            root = path.parent
            site_name = _slug(name or (
                'website' if root == workspace else root.name))
            kind = 'local'
        elif path.is_file():
            site_name = _slug(name or path.stem)
            root = _extract_archive(
                workspace, path, workspace / 'websites' / site_name)
            kind = 'upload'
        elif path.is_dir():
            root = path
            site_name = _slug(name or (
                'website' if root == workspace else path.name))
            kind = 'git' if (path / '.git').exists() else 'local'
        else:
            raise ValueError(f'No website found at {source}. Upload the '
                             'site folder/zip first, or give a git URL.')
    index = _index(root)
    if not index:
        raise ValueError('That folder has no HTML page, so it is not a '
                         'website I can adapt.')
    deploy_dir = ''
    if deploy:
        target = _resolve(workspace, deploy, guest, 'deploy target')
        if _inside(target, root) or _inside(root, target):
            raise ValueError('Deploy target must be separate from the '
                             'working copy, or publish would eat itself.')
        deploy_dir = str(target)
    state = load_state(workspace)
    sites = state.setdefault('sites', {})
    sites[site_name] = {
        'root': str(root), 'kind': kind, 'source': source[:300],
        'deploy_dir': deploy_dir,
        'git': (root / '.git').exists(),
        'connected_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'published': sites.get(site_name, {}).get('published'),
    }
    state['active'] = site_name
    save_state(workspace, state)
    return status(workspace)


def status(workspace):
    name, site = active_site(workspace)
    if not site:
        return ('No website connected yet.\n'
                'Say: connect my website <folder, uploaded zip, or git URL>')
    root = Path(site['root'])
    files = _site_files(root) if root.is_dir() else []
    kinds = {}
    for p in files:
        kinds[p.suffix.lower() or '(none)'] = \
            kinds.get(p.suffix.lower() or '(none)', 0) + 1
    index = _index(root) if root.is_dir() else None
    title = headline = ''
    if index:
        text = index.read_text(encoding='utf-8', errors='replace')
        m = re.search(r'<title[^>]*>(.*?)</title>', text, re.I | re.S)
        title = _clean_text(m.group(1)) if m else ''
        m = re.search(r'<h1[^>]*>(.*?)</h1>', text, re.I | re.S)
        headline = _clean_text(m.group(1)) if m else ''
    shown_root = (str(root.relative_to(Path(workspace).resolve()))
                  if _inside(root, workspace) else str(root))
    if shown_root == '.':
        shown_root = 'workspace root'
    deploy_shown = site.get('deploy_dir') or ''
    if deploy_shown and _inside(deploy_shown, workspace):
        deploy_shown = str(Path(deploy_shown).relative_to(
            Path(workspace).resolve()))
    items = [f'Working copy: {shown_root}',
             f'Files: {len(files)} '
             f'({kinds.get(".html", 0)} html, {kinds.get(".css", 0)} css, '
             f'{kinds.get(".js", 0)} js)']
    if title:
        items.append(f'Title: {title}')
    if headline:
        items.append(f'Headline: {headline}')
    deploy = deploy_shown or (
        'git commit/push' if site.get('git') else 'not set')
    items.append(f'Publish target: {deploy}')
    published = site.get('published') or {}
    if published:
        current = _manifest(root)
        old = published.get('manifest') or {}
        changed = sorted(k for k in set(current) | set(old)
                         if current.get(k) != old.get(k))
        items.append(f'Last published: {published.get("at", "?")}; '
                     f'{len(changed)} unpublished change(s)'
                     + (': ' + ', '.join(changed[:8]) if changed else ''))
    else:
        items.append('Not published through Evo yet.')
    if site.get('git'):
        code, out = _git(root, 'status', '--porcelain')
        dirty = len([ln for ln in out.splitlines() if ln.strip()]) \
            if code == 0 else 0
        items.append(f'Git: {dirty} uncommitted change(s) in working copy.')
    lines = [f'Website connected: {name} ({site.get("kind", "local")})']
    lines += [f'{i}. {item}' for i, item in enumerate(items, 1)]
    lines.append('Preview: /site-preview/')
    lines.append('Talk to adapt it: "make my website crimson", '
                 '"change the headline to ...", "add ... to the menu", '
                 '"publish my website", "roll back my website".')
    return '\n'.join(lines)


def _clean_text(fragment):
    return ' '.join(_html.unescape(
        re.sub(r'<[^>]+>', ' ', fragment or '')).split())[:200]


# ------------------------------------------------------------- snapshot
def _snapshot(workspace, name, root, label):
    stamp = time.strftime('%Y%m%d-%H%M%S') + f'-{int(time.time() % 1 * 1000):03d}'
    dest = Path(workspace) / BACKUPS / name / f'{stamp}-{_slug(label)}'
    dest.mkdir(parents=True, exist_ok=True)
    copied = 0
    for path in _site_files(root):
        if path.stat().st_size > MAX_FILE:
            continue
        target = dest / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied += 1
    (dest / '.snapshot.json').write_text(json.dumps(
        {'label': label, 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
         'files': copied, 'manifest': _manifest(dest)}, indent=2),
        encoding='utf-8')
    snaps = sorted((Path(workspace) / BACKUPS / name).iterdir())
    for old in snaps[:-20]:
        shutil.rmtree(old, ignore_errors=True)
    return dest


def _latest_snapshot(workspace, name):
    folder = Path(workspace) / BACKUPS / name
    snaps = sorted(p for p in folder.iterdir() if p.is_dir()) \
        if folder.is_dir() else []
    return snaps[-1] if snaps else None


def _restore_snapshot(root, snap):
    snap_files = {str(p.relative_to(snap)) for p in _site_files(snap)
                  if p.name != '.snapshot.json'}
    removed = 0
    for path in _site_files(root):
        if str(path.relative_to(root)) not in snap_files:
            path.unlink()
            removed += 1
    restored = 0
    for rel in sorted(snap_files):
        target = Path(root) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(snap) / rel, target)
        restored += 1
    return restored, removed


def rollback(workspace):
    name, site, root = _require_site(workspace)
    snap = _latest_snapshot(workspace, name)
    if not snap:
        return 'Nothing to roll back to yet — no snapshot exists.'
    before = _snapshot(workspace, name, root, 'before-rollback')
    restored, removed = _restore_snapshot(root, snap)
    ok, report = verify(root)
    return (f'Rolled {name} back to snapshot {snap.name}: '
            f'{restored} file(s) restored, {removed} added file(s) '
            f'removed.\n{report}\n'
            f'Pre-rollback state kept at {before.name}, so this is '
            'reversible too.\nPreview: /site-preview/')


# --------------------------------------------------------------- verify
class _TagCheck(HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
            'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.refs = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)
        for key, value in attrs:
            if key in ('href', 'src') and value:
                self.refs.append(value)

    def handle_startendtag(self, tag, attrs):
        for key, value in attrs:
            if key in ('href', 'src') and value:
                self.refs.append(value)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass
        else:
            self.errors.append(f'stray </{tag}>')


def verify(root, changed=None):
    """Structural proof: HTML parses, local refs exist, CSS/JS sane."""
    root = Path(root)
    problems, notes = [], []
    pages = [p for p in _site_files(root)
             if p.suffix.lower() in ('.html', '.htm')]
    if not pages:
        problems.append('no HTML page in site')
    for page in pages:
        text = page.read_text(encoding='utf-8', errors='replace')
        check = _TagCheck()
        try:
            check.feed(text)
            check.close()
        except Exception as e:
            problems.append(f'{page.name}: HTML parse failed ({e})')
            continue
        for err in check.errors:
            problems.append(f'{page.name}: {err}')
        unclosed = [t for t in check.stack
                    if t not in ('html', 'body', 'p', 'li', 'td', 'tr',
                                 'option', 'dt', 'dd')]
        if unclosed:
            problems.append(f'{page.name}: unclosed <{unclosed[-1]}>')
        for ref in check.refs:
            if re.match(r'^(https?:|mailto:|tel:|#|data:|javascript:)', ref):
                continue
            target = (page.parent / ref.split('#')[0].split('?')[0])
            if ref.startswith('/'):
                target = root / ref.lstrip('/')
            if ref.split('#')[0] and not target.exists():
                problems.append(
                    f'{page.name}: broken local link {ref}')
    for css in [p for p in _site_files(root) if p.suffix.lower() == '.css']:
        text = css.read_text(encoding='utf-8', errors='replace')
        if text.count('{') != text.count('}'):
            problems.append(f'{css.name}: CSS braces unbalanced '
                            f"({text.count('{')} open, {text.count('}')} close)")
    node = shutil.which('node')
    for js in [p for p in _site_files(root) if p.suffix.lower() == '.js']:
        if node:
            try:
                proc = subprocess.run([node, '--check', str(js)],
                                      capture_output=True, text=True,
                                      timeout=15)
                if proc.returncode != 0:
                    problems.append(f'{js.name}: JS syntax error '
                                    + (proc.stderr or '')[:160])
            except (OSError, subprocess.TimeoutExpired):
                notes.append(f'{js.name}: JS check timed out')
    label = 'Verified' if not problems else 'Verification FAILED'
    lines = [f'{label}: {len(pages)} page(s) parsed, local links checked, '
             'CSS/JS checked.']
    lines += [f'- problem: {p}' for p in problems[:6]]
    lines += [f'- note: {n}' for n in notes[:6]]
    return not problems, '\n'.join(lines)


# ----------------------------------------------------------------- edit
def _write(path, text):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.evo-tmp')
    tmp.write_text(text, encoding='utf-8')
    tmp.replace(path)


def edit_file(workspace, rel, old, new):
    name, site, root = _require_site(workspace)
    target = (root / str(rel or '')).resolve()
    if not _inside(target, root) or not target.is_file():
        raise ValueError(f'No such site file: {rel}')
    if _is_secret_rel(target.relative_to(root)):
        raise ValueError('Refused: protected file.')
    text = target.read_text(encoding='utf-8')
    if not old or text.count(old) != 1:
        raise ValueError(f'Exact text must appear once in {rel} '
                         f'(found {text.count(old or "")}).')
    snap = _snapshot(workspace, name, root, 'before-edit')
    _write(target, text.replace(old, new, 1))
    ok, report = verify(root)
    if not ok:
        _write(target, text)
        return (f'Edit refused and undone — it broke the site.\n{report}')
    return (f'Edited {rel} in {name} (snapshot {snap.name}).\n{report}\n'
            'Preview: /site-preview/')


def _set_colour(root, hexv):
    changed = []
    var_re = re.compile(
        r'(--(?:accent|brand|primary|theme|gold|green|main|highlight|'
        r'colour|color)[\w-]*\s*:\s*)#[0-9a-fA-F]{3,8}', re.I)
    for path in _site_files(root):
        if path.suffix.lower() not in ('.css', '.html', '.htm'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        new, count = var_re.subn(r'\g<1>' + hexv, text)
        if count:
            _write(path, new)
            changed.append(str(path.relative_to(root)))
    if not changed:
        index = _index(root)
        text = index.read_text(encoding='utf-8', errors='replace')
        block = (f'\n<style>/* website adapter theme */'
                 f':root{{--accent:{hexv}}}'
                 f'a,button,h1,h2{{color:var(--accent)}}'
                 f'button{{border-color:var(--accent)}}'
                 f'</style>\n')
        if 'website adapter theme' in text:
            new = re.sub(r'/\* website adapter theme \*/:root\{--accent:'
                         r'#[0-9a-fA-F]{3,8}\}',
                         f'/* website adapter theme */:root{{--accent:{hexv}}}',
                         text)
        elif '</head>' in text.lower():
            pos = text.lower().index('</head>')
            new = text[:pos] + block + text[pos:]
        else:
            new = block + text
        _write(index, new)
        changed.append(str(index.relative_to(root)))
    return changed


def _set_tag_text(root, tag, value):
    index = _index(root)
    text = index.read_text(encoding='utf-8', errors='replace')
    pattern = re.compile(rf'(<{tag}\b[^>]*>).*?(</{tag}>)', re.I | re.S)
    if not pattern.search(text):
        if tag != 'h1':
            raise ValueError(f'No <{tag}> on the home page to change.')
        # Real sites often lead with a logo, no h1: add the headline
        # at the top of the body instead of failing the owner.
        block = f'<h1>{_html.escape(value)}</h1>\n'
        body = re.search(r'<body\b[^>]*>', text, re.I)
        new = (text[:body.end()] + '\n' + block + text[body.end():]
               if body else block + text)
        _write(index, new)
        return [str(index.relative_to(root))]
    new = pattern.sub(lambda m: m.group(1) + _html.escape(value)
                      + m.group(2), text, count=1)
    _write(index, new)
    return [str(index.relative_to(root))]


def _add_list_item(root, item):
    index = _index(root)
    text = index.read_text(encoding='utf-8', errors='replace')
    li = f'<li>{_html.escape(item)}</li>'
    all_lists = list(re.finditer(r'<ul\b[^>]*>.*?</ul>', text, re.I | re.S))

    def score(match):
        block = match.group(0).lower()
        points = 0
        if re.search(r'class="[^"]*(?:menu|items|food|dishes)', block):
            points += 4
        if '$' in block:
            points += 3
        if re.search(r'class="[^"]*(?:nav|list)', block):
            points += 1
        if re.search(r'class="[^"]*(?:chat|sidebar|drawer|settings)', block):
            points -= 4
        return points

    lists = sorted(all_lists, key=score, reverse=True)
    if lists and score(lists[0]) < 0:
        lists = []
    if lists:
        block = lists[0]
        new_block = block.group(0)[:-5] + li + '</ul>'
        new = text[:block.start()] + new_block + text[block.end():]
    else:
        section = f'<section><h2>Menu</h2><ul>{li}</ul></section>'
        new = (text.replace('</body>', section + '</body>', 1)
               if '</body>' in text.lower() else text + section)
    _write(index, new)
    return [str(index.relative_to(root))]


def _set_hours(root, value):
    index = _index(root)
    text = index.read_text(encoding='utf-8', errors='replace')
    patterns = [
        re.compile(r'((?:open(?:ing)?\s*hours?|hours)\s*[:\-]?\s*)'
                   r'[^<\n]{3,80}', re.I),
        re.compile(r'((?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s*[-–]\s*'
                   r'(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s*[:\-]?\s*)'
                   r'[^<\n]{3,60}', re.I),
    ]
    for pattern in patterns:
        if pattern.search(text):
            _write(index, pattern.sub(
                lambda m: m.group(1) + _html.escape(value), text, count=1))
            return [str(index.relative_to(root))]
    section = (f'<section><h2>Opening hours</h2>'
               f'<p>{_html.escape(value)}</p></section>')
    new = (text.replace('</body>', section + '</body>', 1)
           if '</body>' in text.lower() else text + section)
    _write(index, new)
    return [str(index.relative_to(root))]


def _replace_text(root, old, new_value):
    changed = []
    for path in _site_files(root):
        if path.suffix.lower() not in ('.html', '.htm', '.css', '.js'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        if old in text:
            _write(path, text.replace(old, new_value))
            changed.append(str(path.relative_to(root)))
    if not changed:
        raise ValueError(f'Could not find "{old}" anywhere on the site.')
    return changed


def adapt(workspace, instruction):
    """One conversational change, verified, snapshot first."""
    name, site, root = _require_site(workspace)
    text = ' '.join(str(instruction or '').split())
    low = text.lower()
    snap = _snapshot(workspace, name, root, 'before-adapt')
    changed, summaries = [], []
    try:
        colour = next((c for c in COLOURS
                       if re.search(rf'\b{c}\b', low)), None)
        hexm = re.search(r'#[0-9a-f]{6}\b', low)
        headline = re.search(
            r'headline(?:\s+(?:of|on|for)\s+(?:my\s+|the\s+)?'
            r'(?:website|site|page))?\s+(?:to|says?|reading)\s+'
            r'["\']?(.+?)["\']?$', text, re.I)
        title = re.search(
            r'(?:page\s+)?title(?:\s+(?:of|on|for)\s+(?:my\s+|the\s+)?'
            r'(?:website|site|page))?\s+(?:to|says?)\s+'
            r'["\']?(.+?)["\']?$', text, re.I)
        menu = re.search(
            r'add\s+["\']?(.+?)["\']?\s+to\s+(?:the\s+)?(?:menu|list|nav)',
            text, re.I)
        hours = re.search(
            r'(?:change|set|update)\s+(?:the\s+)?(?:opening\s+)?hours?\s+'
            r'to\s+(.+)$', text, re.I)
        replace = re.search(
            r'replace\s+["\'](.+?)["\']\s+with\s+["\'](.+?)["\']', text, re.I)
        phone = re.search(r'phone(?:\s+number)?\s+to\s+([+\d][\d\s\-()]{5,})',
                          text, re.I)
        email = re.search(r'email\s+to\s+([\w.+-]+@[\w-]+\.[\w.]+)',
                          text, re.I)
        # Colour words inside headline/title/menu/replace payloads are
        # text, not a theme request: scan only outside those payloads.
        _scan = low
        _payloads = []
        if headline:
            _payloads.append(re.split(
                r'\s+and\s+(?:make|change|set|add)\b',
                headline.group(1))[0])
        for _m in (title, menu, hours, phone, email):
            if _m:
                _payloads.append(_m.group(1))
        if replace:
            _payloads += [replace.group(1), replace.group(2)]
        for _p in _payloads:
            _scan = _scan.replace(_p.strip().lower(), ' ')
        colour = next((c for c in COLOURS
                       if re.search(rf'\b{c}\b', _scan)), None)
        hexm = re.search(r'#[0-9a-f]{6}\b', _scan)
        # Compound instructions apply every part, never drop one
        # silently (colour + headline in one sentence both land).
        if replace:
            changed += _replace_text(root, replace.group(1), replace.group(2))
            summaries.append(f'Replaced "{replace.group(1)}" with "{replace.group(2)}"')
        if headline:
            _h = re.split(r'\s+and\s+(?:make|change|set|add)\b',
                          headline.group(1))[0].strip(' .')
            changed += _set_tag_text(root, 'h1', _h)
            summaries.append(f'Headline is now "{_h}"')
        if title:
            changed += _set_tag_text(root, 'title', title.group(1).strip(' .'))
            summaries.append(f'Page title is now "{title.group(1).strip(" .")}"')
        if menu:
            changed += _add_list_item(root, menu.group(1).strip(' .'))
            summaries.append(f'Added "{menu.group(1).strip(" .")}" to the list')
        if hours:
            changed += _set_hours(root, hours.group(1).strip(' .'))
            summaries.append(f'Opening hours are now {hours.group(1).strip(" .")}')
        if phone:
            changed += _replace_text(
                root, _find_phone(root), phone.group(1).strip())
            summaries.append(f'Phone number is now {phone.group(1).strip()}')
        if email:
            changed += _replace_text(
                root, _find_email(root), email.group(1).strip())
            summaries.append(f'Email is now {email.group(1).strip()}')
        if colour or hexm:
            hexv = hexm.group(0) if hexm else COLOURS[colour]
            changed += _set_colour(root, hexv)
            summaries.append(f'Theme colour is now {colour or hexv} ({hexv})')
        changed = sorted(set(changed))
        summary = '. '.join(summaries)
        if not summaries:
            raise ValueError(
                'I can adapt colour, headline, title, menu items, hours, '
                'phone, email, or exact text ("replace \\"old\\" with '
                '\\"new\\""). For anything bigger, tell me the file and '
                'exact change and I will edit it directly.')
    except Exception:
        raise
    ok, report = verify(root)
    if not ok:
        rollback_to(workspace, name, root, snap)
        return (f'Change refused and rolled back — it broke the site.\n'
                f'{report}')
    return (f'{summary} on {name}. Changed: {", ".join(changed)} '
            f'(snapshot {snap.name}).\n{report}\n'
            'Preview: /site-preview/\n'
            'Say "publish my website" when you are happy with it.')


def _find_phone(root):
    for path in _site_files(root):
        if path.suffix.lower() in ('.html', '.htm'):
            m = re.search(r'(?:\+?\d[\d\s\-()]{7,}\d)',
                          path.read_text(encoding='utf-8', errors='replace'))
            if m:
                return m.group(0)
    raise ValueError('No phone number found on the site to replace.')


def _find_email(root):
    for path in _site_files(root):
        if path.suffix.lower() in ('.html', '.htm'):
            m = re.search(r'[\w.+-]+@[\w-]+\.[\w.]+',
                          path.read_text(encoding='utf-8', errors='replace'))
            if m:
                return m.group(0)
    raise ValueError('No email address found on the site to replace.')


def rollback_to(workspace, name, root, snap):
    _restore_snapshot(root, snap)


# -------------------------------------------------------------- publish
def publish(workspace, message='Website update via Evo'):
    """Publish working copy to deploy target. Caller owns approval."""
    name, site, root = _require_site(workspace)
    ok, report = verify(root)
    if not ok:
        return f'Publish refused — fix verification first.\n{report}'
    state = load_state(workspace)
    site = state['sites'][name]
    deploy_dir = site.get('deploy_dir') or ''
    if deploy_dir:
        target = Path(deploy_dir)
        if target.is_dir() and any(target.iterdir()):
            _snapshot(workspace, name + '-deploy', target, 'before-publish')
        target.mkdir(parents=True, exist_ok=True)
        source_manifest = _manifest(root)
        copied = removed = 0
        for path in _site_files(target):
            if str(path.relative_to(target)) not in source_manifest:
                path.unlink()
                removed += 1
        for path in _site_files(root):
            dest = target / path.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
            copied += 1
        if _manifest(target) != source_manifest:
            return ('Publish FAILED verification: deploy copy does not '
                    'match the working copy. Rollback snapshot kept.')
        shown = (str(target.relative_to(Path(workspace).resolve()))
                 if _inside(target, workspace) else str(target))
        outcome = (f'Published {name}: {copied} file(s) copied to '
                   f'{shown}, {removed} stale file(s) removed, '
                   'manifest exact, hashes verified.')
    elif site.get('git'):
        code, status_out = _git(root, 'status', '--porcelain')
        paths, excluded = [], []
        for line in status_out.splitlines():
            rel = line[3:].strip().strip('"')
            if ' -> ' in rel:
                rel = rel.split(' -> ', 1)[1]
            if not rel:
                continue
            (excluded if _is_secret_rel(rel) else paths).append(rel)
        if paths:
            code, out = _git(root, 'add', '--', *paths)
            if code != 0:
                return f'Publish failed at git add: {out[-300:]}'
        else:
            code, out = 0, ''
        code, out = _git(root, 'commit', '-m', message)
        if code != 0 and 'nothing to commit' not in out:
            return f'Publish failed at git commit: {out[-300:]}'
        code, remote = _git(root, 'remote')
        if remote.strip():
            code, out = _git(root, 'push', timeout=120)
            if code != 0:
                return ('Committed locally, but git push failed: '
                        + out[-300:])
            outcome = (f'Published {name}: committed and pushed to '
                       'git remote.'
                       + (f' Excluded secret file(s), not committed: '
                          + ', '.join(excluded) if excluded else ''))
        else:
            outcome = (f'Published {name}: committed to git. No remote '
                       'configured, so nothing left this machine.'
                       + (f' Excluded secret file(s), not committed: '
                          + ', '.join(excluded) if excluded else ''))
    else:
        return ('Nowhere to publish to yet. Connect with a deploy target: '
                '"connect my website <folder> deploy to <folder>", or '
                'connect a git repo and I will commit/push.')
    site['published'] = {'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                         'manifest': _manifest(root)}
    save_state(workspace, state)
    return outcome + f'\n{report}\nPreview: /site-preview/'


def preview_file(workspace, rel=''):
    """(bytes, content_type) for the authenticated preview route."""
    name, site, root = _require_site(workspace)
    rel = str(rel or '').strip().lstrip('/')
    target = (root / rel).resolve() if rel else _index(root)
    if target and target.is_dir():
        target = target / 'index.html'
    if not target or not _inside(target, root) or not target.is_file():
        raise ValueError('preview file not found')
    if _is_secret_rel(target.relative_to(root)):
        raise ValueError('preview file not found')
    if target.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('preview file too large')
    ctype = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
    if target.suffix.lower() in ('.html', '.htm'):
        ctype = 'text/html; charset=utf-8'
    elif target.suffix.lower() == '.css':
        ctype = 'text/css; charset=utf-8'
    elif target.suffix.lower() == '.js':
        ctype = 'text/javascript; charset=utf-8'
    return target.read_bytes(), ctype


# ---------------------------------------------------------- conversation
_CONNECT = re.compile(
    r'^(?:please\s+)?connect\s+(?:my\s+|the\s+)?website\s+(.+)$', re.I)
_SITE_WORDS = re.compile(
    r'\b(?:my\s+website|the\s+website|website|web\s*site|site)\b', re.I)


def handle_message(workspace, text, guest=False):
    """Deterministic website conversation. Reply string or None.

    Publish is two-step: "publish my website" summarises and asks;
    "publish confirm" does it. That is the approval step, in chat.
    """
    prompt = ' '.join(str(text or '').split())
    low = prompt.lower().strip(' .!')
    state = load_state(workspace)
    pending = state.get('pending_publish')
    if pending and low in ('publish confirm', 'confirm publish', 'yes publish'):
        state.pop('pending_publish', None)
        save_state(workspace, state)
        _name, _site, _root = _require_site(workspace)
        if pending.get('site') != _name:
            return ('Publish refused: the site changed since you '
                    'asked. Say "publish my website" again.')
        if time.time() - float(pending.get('at_epoch') or 0) \
                > PENDING_PUBLISH_TTL:
            return ('Publish confirmation expired (10 minutes). '
                    'Say "publish my website" again.')
        if pending.get('manifest') != _manifest(_root):
            return ('Publish refused: the site changed since you '
                    'asked, so that confirmation no longer matches. '
                    'Say "publish my website" to review again.')
        return publish(workspace)
    if pending and low in ('cancel', 'no', 'stop'):
        state.pop('pending_publish', None)
        save_state(workspace, state)
        return 'Publish cancelled. Working copy untouched.'
    # Building a new site is model work (write index.html, then
    # connect root/index.html): 'build ... then connect/preview
    # it' was hijacked into 'No website connected yet' and the
    # guest looped (round 77).
    if re.search(r'\b(build|create|design|make me|make a|make an)\b[^.]{0,60}'
                 r'\b(website|web site|site|page)\b', low) \
            and not _CONNECT.match(prompt):
        return None
    # Questions about Evo's own menu/settings/nav are not site
    # adapt talk (round 77: invented UI positions followed).
    if re.search(r'\b(settings|menu|nav|navigation)\b', low) \
            and re.search(r'\b(where|how|open|find|show)\b', low) \
            and not re.search(r'add\s+.+\s+to\s+(the\s+)?'
                              r'(menu|nav|list)', low):
        return None
    if re.fullmatch(r'(?:please\s+)?connect\s+(?:it|my website|'
                    r'the website|the site|my site)[.!]?', low):
        if (Path(workspace) / 'index.html').is_file():
            return connect(workspace, 'index.html', guest=guest)
        return ('No index.html in your workspace yet. Build or '
                'upload the site first, then say connect it.')
    m = _CONNECT.match(prompt)
    if m:
        rest = m.group(1).strip(' .')
        deploy = ''
        dm = re.search(r'\s+deploy\s+to\s+(.+)$', rest, re.I)
        if dm:
            deploy, rest = dm.group(1).strip(' .'), rest[:dm.start()].strip()
        return connect(workspace, rest, deploy=deploy, guest=guest)
    if not _SITE_WORDS.search(prompt):
        # Adapt verbs only count once a site is connected, so ordinary
        # chat ("change the headline of this doc") is never hijacked
        # before connection. After connection they are site talk.
        if not active_site(workspace)[1]:
            return None
        # Only unambiguous site talk: publish/rollback/preview, or an
        # adapt pattern adapt() actually understands. "add a reminder"
        # must still reach the model untouched.
        if not (re.match(r'^(?:publish|roll\s*back|undo|preview)\b', low)
                or re.search(r'\b(?:headline|menu|opening hours|hours to|'
                             r'phone number|page title)\b', low)
                or re.match(r'^replace\s+["\']', low)
                or (re.match(r'^(?:make|change|set|update)\b', low)
                    and any(re.search(rf'\b{c}\b', low) for c in COLOURS))):
            return None
    # Round 106: 'Spotify connected, then open the Orana
    # website' shipped website-adapter status: any
    # 'connected' + 'website' hijacked. Status only when
    # the connected/status word is about the site itself.
    if re.search(r'website (?:status|connected)|'
                 r'(?:status|connected) of (?:my |the )?'
                 r'(?:website|site)|is (?:my |the )?'
                 r'(?:website|site) connected|what website|'
                 r'connected website', low):
        return status(workspace)
    if re.search(r'\b(?:preview|show me|look at)\b', low) and \
            not re.search(r'\b(?:make|change|add|set|update)\b', low):
        if not active_site(workspace)[1]:
            # Built in the workspace but not connected yet:
            # connect root/index.html instead of dead-ending.
            if (Path(workspace) / 'index.html').is_file():
                return connect(workspace, 'index.html',
                               guest=guest)
            return None
        return status(workspace)
    if re.search(r'\b(?:roll\s*back|undo)\b', low):
        return rollback(workspace)
    if re.search(r'\bpublish\b', low) or re.search(r'\bdeploy\b', low):
        name, site, root = _require_site(workspace)
        state['pending_publish'] = {
            'site': name, 'manifest': _manifest(root),
            'at_epoch': time.time(),
            'at': time.strftime('%Y-%m-%dT%H:%M:%S%z')}
        save_state(workspace, state)
        target = site.get('deploy_dir') or (
            'git commit/push' if site.get('git') else 'NOT SET')
        if target not in ('git commit/push', 'NOT SET') and \
                _inside(target, workspace):
            target = str(Path(target).relative_to(
                Path(workspace).resolve()))
        return (f'Ready to publish {name} to {target}. '
                'The current published version is snapshotted first, so '
                'rollback stays available.\n'
                'Say "publish confirm" to go live, or "cancel".')
    if re.search(r'\b(?:make|change|set|update|add|replace)\b', low):
        return adapt(workspace, prompt)
    return None


def run(agent, args):
    """Tool dispatch. Approval is handled by the caller (brain)."""
    workspace = agent.workspace
    guest = bool(getattr(agent, 'guest', False))
    action = str(args.get('action') or 'status').strip().lower()
    if action == 'connect':
        return connect(workspace, args.get('source') or '',
                       name=args.get('name') or '',
                       deploy=args.get('deploy') or '', guest=guest)
    if action in ('status', 'inspect', 'preview'):
        return status(workspace)
    if action == 'adapt':
        return adapt(workspace, args.get('instruction') or '')
    if action == 'edit':
        return edit_file(workspace, args.get('path') or '',
                         args.get('old') or '', args.get('new') or '')
    if action == 'publish':
        return publish(workspace, args.get('message')
                       or 'Website update via Evo')
    if action == 'rollback':
        return rollback(workspace)
    if action == 'verify':
        name, site, root = _require_site(workspace)
        return verify(root)[1]
    return ('website action must be connect, status, adapt, edit, '
            'verify, publish or rollback')
