"""EVO memory: encrypted credential vault, JSON store helpers, MEMORY.md core."""
import datetime
import json
import os
import re
import tempfile
import threading
from pathlib import Path


# ===== VAULT (folded in): encrypted credential store, Fernet, secrets never printed =====
import stat as _stat

_CONFIG_DIR = Path(os.path.expanduser("~/.config/evocode"))
_KEY_PATH = _CONFIG_DIR / "key"
_STORE_PATH = _CONFIG_DIR / "credentials.enc"


def _ensure_dir() -> None:
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _CONFIG_DIR.chmod(0o700)
    except OSError:
        pass


def _write_secure(path: Path, data: bytes) -> None:
    """Atomic write with mode 0600 (tightens existing files too)."""
    _ensure_dir()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".evo-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        path.chmod(0o600)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _fernet(create: bool = False):
    """Key from env, else key file. Creates key file only when asked."""
    from cryptography.fernet import Fernet
    env_key = os.environ.get("EVO_ENCRYPTION_KEY", "").strip()
    if env_key:
        try:
            return Fernet(env_key.encode())
        except Exception as e:
            raise ValueError("EVO_ENCRYPTION_KEY is not a valid Fernet key") from e
    if _KEY_PATH.exists():
        try:
            _KEY_PATH.chmod(0o600)
        except OSError:
            pass
        try:
            return Fernet(_KEY_PATH.read_bytes().strip())
        except Exception as e:
            raise ValueError("credential key file is corrupt; refusing to continue") from e
    if not create:
        return None
    _ensure_dir()
    key = Fernet.generate_key()
    _write_secure(_KEY_PATH, key)
    return Fernet(key)


def _load_store(f) -> dict:
    if not _STORE_PATH.exists():
        return {}
    raw = _STORE_PATH.read_bytes()
    if not raw.strip():
        return {}
    from cryptography.fernet import InvalidToken
    try:
        data = json.loads(f.decrypt(raw).decode())
    except InvalidToken as e:
        raise ValueError(
            "credential store cannot be decrypted (wrong key or tampered); "
            "nothing was changed") from e
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("credential store is corrupt; nothing was changed") from e
    if not isinstance(data, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise ValueError("credential store has unexpected structure; nothing was changed")
    return data


def init_store() -> None:
    """Create key + empty encrypted store if needed. Idempotent."""
    f = _fernet(create=True)
    if not _STORE_PATH.exists():
        _write_secure(_STORE_PATH, f.encrypt(b"{}"))


def store_credential(name: str, value: str) -> None:
    name = str(name).strip()
    if not name or any(ch.isspace() for ch in name):
        raise ValueError("credential name must be one word, e.g. github_token")
    if not isinstance(value, str) or not value:
        raise ValueError("credential value must be a non-empty string")
    f = _fernet(create=True)
    store = _load_store(f)
    store[name] = value
    _write_secure(_STORE_PATH, f.encrypt(json.dumps(store).encode()))


def get_credential(name: str) -> str | None:
    f = _fernet()
    if f is None:
        return None
    return _load_store(f).get(str(name).strip())


def delete_credential(name: str) -> bool:
    f = _fernet()
    if f is None:
        return False
    store = _load_store(f)
    if str(name).strip() not in store:
        return False
    del store[str(name).strip()]
    _write_secure(_STORE_PATH, f.encrypt(json.dumps(store).encode()))
    return True


def list_credentials() -> list[str]:
    """Names only — values are never listed or printed."""
    f = _fernet()
    if f is None:
        return []
    return sorted(_load_store(f).keys())


def _vault_selftest() -> None:
    """Roundtrip on a temp store; never touches the real one."""
    import shutil
    global _CONFIG_DIR, _KEY_PATH, _STORE_PATH
    tmp = Path(tempfile.mkdtemp(prefix="evo_enc_test_"))
    saved = (_CONFIG_DIR, _KEY_PATH, _STORE_PATH)
    _CONFIG_DIR, _KEY_PATH, _STORE_PATH = tmp, tmp / "key", tmp / "credentials.enc"
    try:
        init_store(); init_store()  # idempotent
        store_credential("my_secret", "supersecret-value")
        assert get_credential("my_secret") == "supersecret-value"
        assert get_credential("missing") is None
        assert list_credentials() == ["my_secret"]
        assert b"supersecret" not in _STORE_PATH.read_bytes()
        for p in (_KEY_PATH, _STORE_PATH):
            assert _stat.S_IMODE(p.stat().st_mode) == 0o600, p
        assert _stat.S_IMODE(tmp.stat().st_mode) == 0o700
        raw = _STORE_PATH.read_bytes()
        _STORE_PATH.write_bytes(raw + b"garbage")
        try:
            get_credential("my_secret")
            raise AssertionError("tampered store not rejected")
        except ValueError:
            pass
        _STORE_PATH.write_bytes(raw)
        assert delete_credential("my_secret") and list_credentials() == []
        print("vault selftest PASS")
    finally:
        _CONFIG_DIR, _KEY_PATH, _STORE_PATH = saved
        shutil.rmtree(tmp, ignore_errors=True)


# ===== JSON store helpers (schedules/goals/background share these) =====
_EVO_BASE = Path(__file__).resolve().parent
_store_lock = threading.Lock()

def _store(env, default):
    return Path(os.environ.get(env) or default).expanduser()

def _json_load(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []

def _json_save(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def _sched_file(): return _store('EVO_SCHEDULE_FILE', _EVO_BASE / 'data' / 'schedule.json')
def _goals_file(): return _store('EVO_GOALS_FILE', _EVO_BASE / 'data' / 'goals.json')
def _skills_dir(): return _store('EVO_SKILLS_DIR', _EVO_BASE / 'notes' / 'skills')
def _now(): return datetime.datetime.now().astimezone()


# Spawned agents share main EVO's MEMORY.md in parallel: one lock for
# append+rotate so concurrent remembers never lose a note.
memory_lock = threading.RLock()



_MANAGED_SECTIONS = ('Recent activity', 'Recent notes', 'Task Agent results')
HOT_CAP = 12000
RECENT_ACTIVITY_KEEP = 20

def _split_sections(text):
    """(title_block, [(section, body), ...]) split on ## headings."""
    parts = re.split(r'(?m)^(## .+)$', text)
    title, sections = parts[0].rstrip(), []
    for i in range(1, len(parts), 2):
        sections.append((parts[i][3:].strip(), parts[i + 1].strip('\n')))
    return title, sections

def _entry_key(entry):
    # Alphabetical by note text, ignoring the leading date stamp.
    text = re.sub(r"^\d{4}-\d{2}-\d{2}T\S+:\s*", "", entry.strip())
    return text.casefold()

def _join_sections(title, sections):
    out = [title] if title else ['# EVO AI memory']
    for name, body in sorted(sections, key=lambda x: (x[0] != 'Recent activity', x[0].casefold())):
        out.append('## ' + name + ('\n' + body.rstrip() if body.strip() else ''))
    return '\n\n'.join(out) + '\n'

def _entry_date(entry):
    # True age for overflow: ISO stamp first, else a date in the text plus
    # Training round number as tiebreak; undated entries are oldest.
    # Lexical sort put ISO-stamped newest first, so overflow archived the
    # newest lessons while older unstamped ones stayed in core (round 15).
    # Training round number wins over stamps: round 13 carries a UTC stamp
    # that sorts before unstamped NZ-dated rounds 11/12 (round 15 retest).
    r = re.search(r"Training round (\d+)", entry)
    if r:
        return (1, int(r.group(1)), '')
    m = re.match(r"(\d{4}-\d{2}-\d{2}T\S+):", entry.strip())
    if m:
        return (0, 0, m.group(1))
    d = re.search(r"\((\d{4}-\d{2}-\d{2})\)", entry)
    return (0, 0, d.group(1) if d else '')

def _sorted_entries(body):
    entries = [e.strip() for e in re.split(r'(?m)^- ', body) if e.strip()]
    seen, unique = set(), []
    for e in entries:
        key = ' '.join(_entry_key(e).split())
        if key not in seen:
            seen.add(key); unique.append(e)
    return sorted(unique, key=lambda e: (_entry_date(e), _entry_key(e)))

def append_memory(memory_path, note, section='Recent notes'):
    """Accumulative shared MEMORY.md: dated entry under its section,
    sections + managed entries alphabetical, exact duplicates dropped,
    overflow archived (never deleted). Returns True if added."""
    note = ' '.join(str(note).split())[:2000]
    if not note:
        return False
    path = Path(memory_path)
    with memory_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding='utf-8') if path.exists() else '# EVO AI memory\n'
        title, sections = _split_sections(text)
        names = [n for n, _ in sections]
        if section not in names:
            sections.append((section, '')); names.append(section)
        added = False
        added_entry = None
        new_sections = []
        for name, body in sections:
            if name in _MANAGED_SECTIONS:
                entries = _sorted_entries(body)
                if name == 'Recent activity':
                    entries = sorted(entries, key=lambda e: _entry_date(e), reverse=True)[:RECENT_ACTIVITY_KEEP]
                if name == section:
                    key = ' '.join(note.casefold().split())
                    if key not in {' '.join(_entry_key(e).split()) for e in entries}:
                        stamp = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
                        added_entry = stamp + ': ' + note
                        entries = sorted(entries + [added_entry],
                                         key=lambda e: (_entry_date(e), _entry_key(e)),
                                         reverse=(name == 'Recent activity'))
                        if name == 'Recent activity':
                            entries = entries[:RECENT_ACTIVITY_KEEP]
                        added = True
                body = '\n'.join('- ' + e for e in entries)
            elif name == section:
                # Unmanaged sections (Open items etc.) must append
                # too — silently no-oping hid failure escalations.
                entries = [e.strip() for e in re.split(r'(?m)^- ', body)
                           if e.strip()]
                key = ' '.join(note.casefold().split())
                if key not in {' '.join(e.casefold().split())
                               for e in entries}:
                    entries.append(note)
                    added = True
                body = '\n'.join('- ' + e for e in entries)
            new_sections.append((name, body))
        text = _join_sections(title, new_sections)
        # Overflow: archive oldest managed entries verbatim, only as many
        # as needed. Limit sits under read_memory's 12000 cap; the old
        # 6000 trigger was below the unmanaged core alone, so every append
        # archived managed entries and core never shrank (round 15).
        if len(text) > 11000:
            title, sections = _split_sections(text)
            archived = []
            sections = [(n, b) for n, b in sections]
            while len(_join_sections(title, sections)) > 11000:
                cands = []
                for idx, (name, body) in enumerate(sections):
                    if name in _MANAGED_SECTIONS:
                        for e in [x.strip() for x in re.split(r'(?m)^- ', body) if x.strip()]:
                            if e != added_entry:
                                cands.append((_entry_date(e), idx, e))
                if not cands:
                    break
                cands.sort(key=lambda c: (c[0], _entry_key(c[2])))
                _, idx, oldest = cands[0]
                name, body = sections[idx]
                keep = [x.strip() for x in re.split(r'(?m)^- ', body)
                        if x.strip() and x.strip() != oldest]
                sections[idx] = (name, '\n'.join('- ' + e for e in keep))
                archived.append(oldest)
            if archived:
                archive = path.parent / 'notes' / 'memory-archive.md'
                archive.parent.mkdir(parents=True, exist_ok=True)
                with archive.open('a', encoding='utf-8') as f:
                    f.write('\n## Archived ' + datetime.datetime.now().astimezone().isoformat(timespec='seconds') + '\n')
                    for e in archived:
                        f.write('- ' + e + '\n')
                text = _join_sections(title, sections)
        path.write_text(text, encoding='utf-8')
        path.chmod(0o600)
        return added


def _archive_dir(memory_path):
    env = os.environ.get('EVO_MEMORY_ARCHIVE_DIR')
    if env:
        return Path(env)
    big = Path('/mnt/big/EVOCODE_MEMORY/archive')
    if Path('/mnt/big').is_dir():
        return big
    return Path(memory_path).parent / 'notes'

_DONE_WORDS = re.compile(
    r'\b(done|completed|complete|built|fixed|committed|pushed|live|'
    r'pass|passed|proven|finished|implemented|deployed|resolved)\b', re.I)
_OPEN_STOP = {'the', 'and', 'for', 'with', 'after', 'before', 'from',
              'into', 'that', 'this', 'items', 'item', 'open', 'bat',
              'review', 'changes', 'change', 'evocode', 'evo'}

def close_open_items(memory_path, prompt, outcome):
    """Completion closes matching Open items (pressure-test fix:
    code map/commit stayed 'pending' after they were done).
    Only on completion language + real token overlap; asking about
    open items never closes them."""
    blob = f'{prompt} {outcome}'
    if not _DONE_WORDS.search(str(outcome)) or re.search(
            r'open items|what is (still )?open|still pending',
            str(prompt), re.I):
        return []
    path = Path(memory_path)
    if not path.exists():
        return []
    want = {t for t in _tokens(blob) if t not in _OPEN_STOP}
    with memory_lock:
        text = path.read_text(encoding='utf-8')
        title, sections = _split_sections(text)
        closed, changed = [], False
        new_sections = []
        for name, body in sections:
            if name.casefold().startswith('open items'):
                entries = [e.strip() for e in re.split(r'(?m)^- ', body)
                           if e.strip()]
                keep = []
                for e in entries:
                    toks = {t for t in _tokens(e)
                            if t not in _OPEN_STOP}
                    hit = toks & want
                    if toks and (len(hit) >= 2
                                 or hit == toks):
                        closed.append(e)
                    else:
                        keep.append(e)
                if closed:
                    changed = True
                    body = '\n'.join('- ' + e for e in keep)
            new_sections.append((name, body))
        if changed:
            path.write_text(_join_sections(title, new_sections),
                            encoding='utf-8')
            path.chmod(0o600)
    return closed

def write_recent_activity(memory_path, prompt, outcome, tools=None, errors=None):
    """Write-back on completion: newest-first entry in existing MEMORY.md.
    No new MD files. Short, timestamped, capped."""
    prompt = ' '.join(str(prompt).split())[:180]
    outcome = ' '.join(str(outcome).split())[:220]
    if not prompt or not outcome:
        return False
    try:  # finishing work closes its open item, same write-back
        close_open_items(memory_path, prompt, outcome)
    except Exception:
        pass
    bits = [f"Did: {prompt}", f"Result: {outcome}"]
    if tools:
        bits.append('Tools: ' + ', '.join(sorted(set(tools))[:8]))
    if errors:
        bits.append(f"Open: {len(errors)} tool error(s) to check")
    return append_memory(memory_path, ' | '.join(bits)[:600], section='Recent activity')

def demote_memory(memory_path, cap=HOT_CAP, archive_dir=None):
    """Cap + demotion: oldest training rounds/activity archive to the
    terabyte drive (verified readback) with a one-line stub remaining.
    Proof is truth: nothing leaves live memory until archive copy proves."""
    path = Path(memory_path)
    if not path.exists():
        return {'demoted': 0, 'size': 0}
    with memory_lock:
        text = path.read_text(encoding='utf-8')
        if len(text) <= cap:
            return {'demoted': 0, 'size': len(text)}
        adir = Path(archive_dir) if archive_dir else _archive_dir(path)
        adir.mkdir(parents=True, exist_ok=True)
        archive = adir / 'training-rounds-archive.md'
        # Bat block rotation: full ~12k block rolls to TB, fresh block starts.
        # Only for the real hot cap; small test caps use entry demotion.
        if cap >= HOT_CAP:
            rot = rotate_memory_block(path, cap=cap, archive_dir=adir)
            if rot.get('rotated'):
                return {'demoted': 1, 'rotated': True, 'block': rot['block'],
                        'size': rot['size'], 'archive': str(archive)}
        demoted = 0
        while len(text) > cap:
            title, sections = _split_sections(text)
            cands = []
            for idx, (name, body) in enumerate(sections):
                for e in [x.strip() for x in re.split(r'(?m)^- ', body) if x.strip()]:
                    if 'archived to EVOCODE_MEMORY' in e:
                        continue
                    if 'Training round' in e or name in _MANAGED_SECTIONS:
                        cands.append((0 if 'Training round' in e else 2 if name == 'Recent activity' else 1, _entry_date(e), idx, name, e))
            if not cands:
                break
            cands.sort(key=lambda c: (c[0], c[1], _entry_key(c[4])))
            _, _, idx, name, oldest = cands[0]
            # Archive full text first, verify readback, only then stub.
            with archive.open('a', encoding='utf-8') as f:
                f.write('\n## Archived ' + datetime.datetime.now().astimezone().isoformat(timespec='seconds') + f' from {name}\n- ' + oldest + '\n')
            if oldest[:120] not in archive.read_text(encoding='utf-8', errors='replace'):
                break  # proof failed: keep live entry
            m = re.search(r'Training round (\d+)', oldest)
            label = f"Training round {m.group(1)}" if m else name
            stub = f"{label}: archived to EVOCODE_MEMORY/archive/training-rounds-archive.md — {' '.join(oldest.split())[:80]}"
            if len(stub) >= len(oldest):
                stub = f"{label}: archived to EVOCODE_MEMORY/archive/training-rounds-archive.md"
            sec_name, body = sections[idx]
            entries = [x.strip() for x in re.split(r'(?m)^- ', body) if x.strip()]
            entries = [stub if e == oldest else e for e in entries]
            sections[idx] = (sec_name, '\n'.join('- ' + e for e in entries))
            text = _join_sections(title, sections)
            demoted += 1
        path.write_text(text, encoding='utf-8')
        path.chmod(0o600)
        return {'demoted': demoted, 'size': len(text), 'archive': str(archive)}

class MemoryMixin:
    """MEMORY.md core read/rotate, mixed into brain.Agent."""

    def read_memory(self, budget=HOT_CAP):
        """Recent-first loading: newest activity/lessons first, then core.
        Newest material is never silently middle-omitted."""
        if not self.memory_path.exists():
            return '(No persistent notes yet.)'
        text = self.memory_path.read_text(encoding='utf-8')
        if len(text) <= budget:
            return text
        title, sections = _split_sections(text)
        order = {'Recent activity': 0, 'Recent notes': 1}
        sections.sort(key=lambda x: (order.get(x[0], 2), x[0].casefold()))
        out, omitted = [title], []
        used = len(title)
        for name, body in sections:
            if name in ('Recent activity', 'Recent notes'):
                entries = [e.strip() for e in re.split(r'(?m)^- ', body) if e.strip()]
                entries.sort(key=lambda e: _entry_date(e), reverse=True)
                body = '\n'.join('- ' + e for e in entries)
            chunk = '## ' + name + ('\n' + body.rstrip() if body.strip() else '')
            if used + len(chunk) + 2 <= budget:
                out.append(chunk); used += len(chunk) + 2
            elif name in ('Recent activity', 'Recent notes') and used < budget - 200:
                keep = chunk[:budget - used - 60].rsplit('\n- ', 1)[0]
                out.append(keep + '\n[older entries in this section omitted: archived/over cap]')
                used = budget
            else:
                omitted.append(name)
        if omitted:
            out.append('[Omitted over memory cap: ' + ', '.join(omitted) +
                       ' — full text in MEMORY.md/archive, search before claiming]')
        return '\n\n'.join(out) + '\n'

    def _rotate_memory(self, limit: int = 6000) -> None:
        # Overflow archiving lives in append_memory (ordered sections).
        return None

def memory_dream(agent, base=None):
    """Dedupe memory, summarize archive into notes/dream.md. Nothing lost."""
    if base is None:
        base = Path(agent.memory_path).parent if getattr(agent, 'memory_path', None) else _EVO_BASE
    base = Path(base)
    removed = 0
    for f in [base / 'MEMORY.md', base / 'notes' / 'memory-archive.md']:
        if not f.is_file():
            continue
        seen, out = set(), []
        for line in f.read_text(encoding='utf-8', errors='replace').splitlines():
            key = line.strip().lower()
            if key.startswith('- ') and key in seen:
                removed += 1; continue
            seen.add(key); out.append(line)
        f.write_text('\n'.join(out) + '\n', encoding='utf-8')
    archive = base / 'notes' / 'memory-archive.md'
    bullets = []
    if archive.is_file():
        for line in archive.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.strip().startswith('- '):
                bullets.append(line.strip()[:200])
    dream = base / 'notes' / 'dream.md'
    dream.parent.mkdir(exist_ok=True)
    dream.write_text('# Dream consolidation ' + _now().isoformat(timespec='seconds') +
                     f'\n\n{len(bullets)} archived notes, deduped {removed} duplicate lines. '
                     'Archive kept verbatim in memory-archive.md.\n\n' +
                     '\n'.join(bullets[-100:]) +
                     '\n\n## Patterns\n' +
                     ('\n'.join('- ' + x for x in patterns(base)) or '- none spotted yet') +
                     '\n', encoding='utf-8')
    return f'Dream done: deduped {removed} lines, {len(bullets)} archived notes summarized in notes/dream.md (nothing lost).'


# ===== pattern reading: repeated themes in memory/tasks/notes =====
def patterns(base=None) -> list:
    """Spot repeated words/phrases and task patterns. Plain counts, no guessing."""
    import collections, re as _re
    base = Path(base) if base else _EVO_BASE
    texts = []
    for f in [base / 'MEMORY.md'] + sorted((base / 'notes').glob('*.md')) if (base / 'notes').is_dir() else [base / 'MEMORY.md']:
        try:
            texts.append(f.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            pass
    blob = '\n'.join(texts).lower()
    stop = set('the and for with that this from have will your you are not but all can has her was one our out day get use man new now way may say she too any'.split())
    words = [w for w in _re.findall(r'[a-z][a-z-]{2,}', blob) if w not in stop]
    out = []
    for word, n in collections.Counter(words).most_common(12):
        if n >= 4:
            out.append(f'repeated theme: {word} ({n}x)')
    phrases = collections.Counter(
        ' '.join(words[i:i + 2]) for i in range(len(words) - 1))
    for phrase, n in phrases.most_common(8):
        if n >= 3:
            out.append(f'repeated phrase: {phrase} ({n}x)')
    try:
        tasks = json.loads((base / 'data' / 'tasks.json').read_text(encoding='utf-8'))
        if isinstance(tasks, list) and tasks:
            by_status = collections.Counter(str(t.get('status', '?')) for t in tasks if isinstance(t, dict))
            out.append('tasks by status: ' + ', '.join(f'{k}={v}' for k, v in sorted(by_status.items())))
            tags = collections.Counter(tag for t in tasks if isinstance(t, dict)
                                       for tag in (t.get('tags') or []))
            for tag, n in tags.most_common(5):
                if n >= 2:
                    out.append(f'repeated task tag: {tag} ({n}x)')
    except (OSError, ValueError):
        pass
    return out

# ===== semantic memory: meaning search, own TF-IDF, no outside service =====
_SYN={'car':['vehicle','ute','truck'],'vehicle':['car','ute'],'money':['pay','payment','wages','income','bank'],
'pay':['money','payment','wages'],'job':['work','employment'],'work':['job','employment'],
'doctor':['medical','health','clinic'],'health':['medical','doctor'],'house':['home','rent'],
'home':['house','rent'],'phone':['mobile','call'],'computer':['evo','machine','pc'],
'password':['login','sign-in'],'login':['password','sign-in'],'email':['mail','gmail'],
'fast':['speed','quick'],'slow':['speed'],'voice':['speak','talk','audio'],'talk':['voice','speak']}
def _stem(w):
    for suf in ('ing','edly','ed','es','s'):
        if len(w)>4 and w.endswith(suf): return w[:-len(suf)]
    return w
def _tokens(text):
    import re as _re
    return [_stem(w) for w in _re.findall(r'[a-z0-9][a-z0-9-]{1,}', str(text).lower())]
def semantic_search(query, memory_path, limit=20):
    """Rank memory lines by meaning (TF-IDF + synonyms), not exact words."""
    import collections, math
    memory_path=Path(memory_path)
    roots=[memory_path]
    notes=memory_path.parent/'notes'
    if notes.is_dir(): roots+=sorted(notes.glob('*.md'))
    docs=[]
    for fp in roots:
        try: lines=fp.read_text(encoding='utf-8',errors='replace').splitlines()
        except OSError: continue
        for i,line in enumerate(lines):
            if line.strip(): docs.append((fp.name,i+1,line.strip(),_tokens(line)))
    if not docs: return []
    q=_tokens(query); expanded=list(q)
    for w in q: expanded += [_stem(x) for x in _SYN.get(w,[])]
    if not expanded: return []
    df=collections.Counter()
    for _,_,_,toks in docs: df.update(set(toks))
    n=len(docs); idf={w:math.log(1+n/(1+c)) for w,c in df.items()}
    qv=collections.Counter(expanded)
    scored=[]
    for name,ln,text,toks in docs:
        tf=collections.Counter(toks); score=0.0
        for w,c in qv.items():
            if w in tf: score += (1 if w in q else 0.55)*idf.get(w,1)*(1+math.log(tf[w]))
        if query.strip().lower() in text.lower(): score+=3
        if score>0: scored.append((round(score,3),name,ln,text[:300]))
    scored.sort(reverse=True)
    return scored[:limit]

# ===== indexed retrieval: go straight to the section, not the whole file =====
_TOPIC_ALIASES = {
    'identity': ('identity', 'core values', 'who evo is', 'creator'),
    'current facts': ('system baseline', 'model server', 'current', 'baseline'),
    'recent activity': ('recent activity', 'last session', 'recent notes'),
    'lessons': ('training', 'lessons', 'architecture lessons', 'grounding'),
    'open items': ('open items', 'task agent results', 'projects'),
    'preferences': ('user preferences', 'user info'),
    'how evo works': ('how evo works', 'soul'),
}

def memory_index(memory_path):
    """Section index: [(section, start_line, end_line, chars, topics)] for
    live MEMORY.md plus the terabyte archive when present."""
    out = []
    roots = [Path(memory_path)]
    arch = _archive_dir(memory_path) / 'training-rounds-archive.md'
    if arch.is_file():
        roots.append(arch)
    for fp in roots:
        try:
            lines = fp.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        starts = [(i + 1, ln[3:].strip()) for i, ln in enumerate(lines)
                  if ln.startswith('## ')]
        for j, (ln, name) in enumerate(starts):
            end = (starts[j + 1][0] - 1) if j + 1 < len(starts) else len(lines)
            topics = [t for t, keys in _TOPIC_ALIASES.items()
                      if any(k in name.casefold() for k in keys)]
            out.append({'file': fp.name, 'path': str(fp), 'section': name,
                        'start': ln, 'end': end,
                        'chars': sum(len(x) for x in lines[ln - 1:end]),
                        'topics': topics})
    return out

def search_sections(query, memory_path, limit=3, max_chars=3500):
    """Return only relevant section chunks with citations
    (file ## section lines a-b), scored by topic/heading/token match.
    Never loads/returns the whole file."""
    q = set(_tokens(query))
    if not q:
        return []
    # Stub-follow: 'Training round N' in live memory may be a one-line
    # stub; the full lesson lives in the TB archive. Follow it.
    _rm = re.search(r'training round (\d+)', str(query), re.I)
    if _rm:
        _adir = _archive_dir(memory_path)
        _cands = [_adir / 'training-rounds-archive.md']
        _blocks = _adir / 'blocks'
        if _blocks.is_dir():
            _cands += sorted(_blocks.glob('*.md'), reverse=True)
        _best = None
        for _fp in _cands:
            if not _fp.is_file():
                continue
            try:
                _txt = _fp.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            for _e in re.split(r'(?m)^- ', _txt):
                _e = _e.strip()
                if (re.search(r'training round ' + _rm.group(1) + r'\b',
                              _e, re.I)
                        and 'archived to EVOCODE_MEMORY' not in _e
                        and (_best is None or len(_e) > len(_best[1]))):
                    _best = (_fp, _e)
        if _best:
            return [f'[{_best[0].name} ## Training round '
                    f'{_rm.group(1)} full archived lesson]\n'
                    + _best[1][:max_chars]]
    scored = []
    for sec in memory_index(memory_path):
        head = set(_tokens(sec['section'] + ' ' + ' '.join(sec['topics'])))
        try:
            lines = Path(sec['path']).read_text(
                encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        body = '\n'.join(lines[sec['start'] - 1:sec['end']])
        score = 3 * len(q & head) + len(q & set(_tokens(body)))
        if score:
            scored.append((score, sec, body))
    scored.sort(key=lambda x: x[0], reverse=True)
    out, used = [], 0
    for score, sec, body in scored[:limit]:
        chunk = body[:max(0, max_chars - used)]
        if not chunk:
            break
        out.append(f"[{sec['file']} ## {sec['section']} lines "
                   f"{sec['start']}-{sec['end']} score {score}]\n{chunk}")
        used += len(chunk)
    return out

# ===== block rotation (Bat): ~12k blocks roll to EVOCODE_MEMORY =====
def rotate_memory_block(memory_path, cap=HOT_CAP, archive_dir=None):
    """Once live memory passes ~12k, the whole block shifts to
    EVOCODE_MEMORY on the terabyte drive (dated block + index entry,
    verified by readback hash) and a fresh block starts carrying
    identity/current facts/open items + newest activity, so continuity
    isn't lost. Keeps rolling block after block."""
    import hashlib
    path = Path(memory_path)
    if not path.exists():
        return {'rotated': False, 'size': 0}
    with memory_lock:
        text = path.read_text(encoding='utf-8')
        if len(text) <= cap:
            return {'rotated': False, 'size': len(text)}
        adir = Path(archive_dir) if archive_dir else _archive_dir(path)
        blocks = adir / 'blocks'
        blocks.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().astimezone().strftime('%Y-%m-%d-%H%M%S')
        block = blocks / f'memory-block-{stamp}.md'
        block.write_text(text, encoding='utf-8')
        digest = hashlib.sha256(text.encode()).hexdigest()
        if hashlib.sha256(block.read_bytes()).hexdigest() != digest:
            return {'rotated': False, 'size': len(text), 'error': 'archive verify failed'}
        with (adir / 'blocks-index.txt').open('a', encoding='utf-8') as f:
            f.write(f'{stamp} {block.name} {len(text)} chars sha256:{digest[:16]}\n')
        title, sections = _split_sections(text)
        keep_names = ('Recent activity', 'EVO identity and core values',
                      'Grounding', 'How EVO works', 'Open items',
                      'User preferences', 'Projects')
        carried = []
        for name, body in sections:
            if any(name.startswith(k) for k in keep_names):
                if name == 'Recent activity':
                    entries = [e.strip() for e in re.split(r'(?m)^- ', body) if e.strip()]
                    entries.sort(key=lambda e: _entry_date(e), reverse=True)
                    body = '\n'.join('- ' + e for e in entries[:5])
                carried.append((name, body))
        # Round 111: old rotation comments lived in the title
        # and accumulated every rotation (18 by 2026-12-23),
        # eating the cap and squeezing carried sections out.
        title = re.sub(r'<!-- Block rotated.*?-->\s*', '',
                       title, flags=re.S).strip()
        header = (title + f'\n\n<!-- Block rotated {stamp}: previous {len(text)}-char '
                  f'block archived to EVOCODE_MEMORY/archive/blocks/{block.name} '
                  f'(sha256:{digest[:16]}). Continuity carried below. -->')
        new_text = _join_sections(header, carried)
        if len(new_text) > cap:  # trim carried sections oldest-first by size
            while len(new_text) > cap and len(carried) > 1:
                # Never trim identity/principles or recent
                # activity; drop the largest other section.
                _drop = [i for i, (n, b) in enumerate(carried)
                         if 'identity' not in n.lower()
                         and not n.startswith('Recent activity')]
                if not _drop:
                    break
                carried.pop(max(_drop,
                                key=lambda i: len(carried[i][1])))
                new_text = _join_sections(header, carried)
        path.write_text(new_text, encoding='utf-8')
        path.chmod(0o600)
        return {'rotated': True, 'block': str(block), 'archived_chars': len(text),
                'size': len(new_text)}

def supersede_memory(memory_path, old_marker, new_note, section='Recent notes'):
    """Stale/superseded deletion: when a newer proven fact replaces an
    old one, the old entry is deleted from live memory (nightly TB
    snapshot is the safety net), not kept as current truth."""
    path = Path(memory_path)
    if not path.exists() or not old_marker:
        return False
    with memory_lock:
        text = path.read_text(encoding='utf-8')
        title, sections = _split_sections(text)
        removed = 0
        new_sections = []
        for name, body in sections:
            entries = [e.strip() for e in re.split(r'(?m)^- ', body) if e.strip()]
            if entries and body.lstrip().startswith('- '):
                keep = [e for e in entries if old_marker.casefold() not in e.casefold()]
                removed += len(entries) - len(keep)
                body = '\n'.join('- ' + e for e in keep)
            new_sections.append((name, body))
        if not removed:
            return False
        path.write_text(_join_sections(title, new_sections), encoding='utf-8')
        path.chmod(0o600)
    if new_note:
        append_memory(memory_path, new_note, section=section)
    return True
