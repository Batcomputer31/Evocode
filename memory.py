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



_MANAGED_SECTIONS = ('Recent notes', 'Task Agent results')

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
    for name, body in sorted(sections, key=lambda x: x[0].casefold()):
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
                if name == section:
                    key = ' '.join(note.casefold().split())
                    if key not in {' '.join(_entry_key(e).split()) for e in entries}:
                        stamp = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
                        added_entry = stamp + ': ' + note
                        entries = sorted(entries + [added_entry],
                                         key=lambda e: (_entry_date(e), _entry_key(e)))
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

class MemoryMixin:
    """MEMORY.md core read/rotate, mixed into brain.Agent."""

    def read_memory(self):
        if not self.memory_path.exists():
            return '(No persistent notes yet.)'
        with self.memory_path.open(encoding='utf-8') as f:
            data = f.read(12001)
        if len(data) > 12000:
            with self.memory_path.open('rb') as f:
                f.seek(0, 2); size = f.tell()
                f.seek(max(0, size - 6000))
                tail = f.read().decode('utf-8', 'replace')[-6000:]
            # Recent notes sits mid-file (sections are alphabetical), so
            # head+tail alone omits the newest lessons at startup once
            # core passes the cap (round 20: round 20 lesson at 7296 of
            # 12377 chars was invisible). Always carry its tail.
            m = re.search(r'(?ms)^## Recent notes\n(.*?)(?=^## |\Z)',
                          self.memory_path.read_text(encoding='utf-8'))
            recent = ('\n## Recent notes (newest lessons)\n'
                      + m.group(1).strip()[-3000:] + '\n') if m else ''
            return (data[:4500] + '\n[Middle omitted: compact MEMORY.md]\n'
                    + recent + tail[-4500:])
        return data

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
