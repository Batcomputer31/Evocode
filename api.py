"""EVO web chat + API. Login (Bat's own password) or token, never open.

GET  /                -> website/index.html (page itself holds no secrets)
GET  /health          -> {"ok": true, "name": "EVO"} (no auth, no data)
POST /login           -> {"password": "..."} sets HttpOnly session cookie
POST /logout          -> clears session
GET  /me              -> {"logged_in": bool, "password_set": bool}
POST /chat            -> {"job": id}   (session cookie or Bearer token)
GET  /chat/<id>       -> {"status": "working"|"approval"|"done"|"error", ...}
POST /approve         -> {"job": id, "approval": id, "allow": true|false|"always"}
GET  /dashboard       -> tasks/goals/files/settings/status (auth)
GET  /files,/file     -> safe file browser + text preview (auth)
POST /upload          -> base64 file into workspace/quarantine (auth)
POST /tasks,/goals    -> add/update tasks and goals (auth)
POST /settings        -> voice/model/quiet/theme/mood colors (auth)
POST /action          -> doctor/browser/vpn/markets/voice sample (auth)
GET  /browser-state   -> live browser panel state (auth)
GET  /agents          -> spawned-agent threads for sidebar Agents (auth)
POST /agents/delete   -> remove a finished agent thread (auth)
GET  /browser-shot    -> live browser frame jpeg + meta headers (auth)
POST /browser-connect -> phone takeover login start (auth + step-up)
POST /browser-input   -> forwarded tap/type, never logged (auth + lease)
Password: evo --web-password stores only a salted PBKDF2 hash in
data/web-auth.json (0600, git-ignored), never plaintext. Login is
rate-limited per address. Token alternative: EVO_API_TOKEN env/vault.
No password and no token = API refuses to start. Binds Tailscale IP
when present, else 127.0.0.1; nginx proxies evonation.net to it.
Write actions pause for approval; hard stops always block (brain).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
_jobs = {}
_lock = threading.Lock()
JOBS_FILE = BASE / 'data' / 'web-jobs.json'
_login_fails = {}       # client ip -> [fail epochs]


def _save_jobs():
    # Persist finished replies so a restart/deploy never loses a job
    # the phone is still polling for.
    try:
        data = {k: {f: v.get(f) for f in ('status', 'reply', 'error', 'ts')}
                for k, v in _jobs.items()}
        JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = JOBS_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(data), encoding='utf-8')
        tmp.chmod(0o600)
        tmp.replace(JOBS_FILE)
    except OSError:
        pass


def _load_jobs():
    try:
        data = json.loads(JOBS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    for k, v in (data.items() if isinstance(data, dict) else []):
        if not isinstance(v, dict):
            continue
        job = {'status': v.get('status') or 'error',
               'reply': v.get('reply') or '', 'error': v.get('error') or '',
               'approval': None, 'always': set(), 'ts': v.get('ts') or 0}
        if job['status'] in ('working', 'approval'):
            job['status'] = 'error'
            job['error'] = 'EVO restarted mid-reply — send it again.'
        _jobs[k] = job


_load_jobs()
AUTH_FILE = Path(os.environ.get('EVO_WEB_AUTH_FILE') or BASE / 'data' / 'web-auth.json')
SESSIONS_FILE = Path(os.environ.get('EVO_WEB_SESSIONS_FILE') or BASE / 'data' / 'web-sessions.json')
SETTINGS_FILE = BASE / 'data' / 'web-settings.json'
WORKSPACE = Path(os.environ.get('EVO_WEB_WORKSPACE') or BASE / 'workspace')
SESSION_TTL = 7 * 24 * 3600
MAX_UPLOAD = 8 * 1024 * 1024


# Sessions persist (hashed ids only, 0600) so an API restart or deploy
# never logs Bat out mid-chat. Cookie itself is unchanged.
def _sid_hash(sid):
    return hashlib.sha256(str(sid).encode()).hexdigest()


def _load_sessions():
    try:
        data = json.loads(SESSIONS_FILE.read_text(encoding='utf-8'))
        now = time.time()
        return {str(k): float(v) for k, v in data.items() if float(v) > now}
    except Exception:
        return {}


_sessions = _load_sessions()  # sha256(session id) -> expiry epoch
_sessions_mtime = 0.0
try:
    _sessions_mtime = SESSIONS_FILE.stat().st_mtime
except OSError:
    pass


def _save_sessions():
    try:
        now = time.time()
        for k in [k for k, v in _sessions.items() if v <= now]:
            _sessions.pop(k, None)
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSIONS_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(_sessions), encoding='utf-8')
        tmp.chmod(0o600)
        tmp.replace(SESSIONS_FILE)
        SESSIONS_FILE.chmod(0o600)
        global _sessions_mtime
        _sessions_mtime = SESSIONS_FILE.stat().st_mtime
    except OSError:
        pass


def _new_session():
    sid = secrets.token_urlsafe(32)
    _sessions[_sid_hash(sid)] = time.time() + SESSION_TTL
    _save_sessions()
    return sid


def _session_valid(sid):
    if not sid:
        return False
    # Pick up logins/logouts/password changes from other EVO processes.
    global _sessions_mtime
    try:
        mtime = SESSIONS_FILE.stat().st_mtime
    except OSError:
        mtime = 0.0
    if mtime != _sessions_mtime:
        _sessions_mtime = mtime
        _sessions.clear()
        _sessions.update(_load_sessions())
    expiry = _sessions.get(_sid_hash(sid), 0)
    now = time.time()
    if expiry <= now:
        if _sessions.pop(_sid_hash(sid), None) is not None:
            _save_sessions()
        return False
    if expiry - now < SESSION_TTL / 2:  # sliding renewal, at most ~daily
        _sessions[_sid_hash(sid)] = now + SESSION_TTL
        _save_sessions()
    return True


def _drop_session(sid):
    if sid and _sessions.pop(_sid_hash(sid), None) is not None:
        _save_sessions()


def has_password():
    return AUTH_FILE.is_file()


def set_password(password):
    if len(password) < 8:
        return 'Password must be at least 8 characters.'
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000)
    AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = AUTH_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps({
        'algo': 'pbkdf2-sha256', 'iterations': 600_000,
        'salt': base64.b64encode(salt).decode(),
        'hash': base64.b64encode(digest).decode()}), encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(AUTH_FILE)
    AUTH_FILE.chmod(0o600)
    _sessions.clear()
    _save_sessions()
    return 'Web password set (salted hash only, data/web-auth.json).'


def verify_password(password):
    try:
        data = json.loads(AUTH_FILE.read_text(encoding='utf-8'))
        digest = hashlib.pbkdf2_hmac(
            'sha256', str(password).encode(),
            base64.b64decode(data['salt']), int(data['iterations']))
        return hmac.compare_digest(base64.b64encode(digest).decode(), data['hash'])
    except Exception:
        return False


def _token():
    tok = os.environ.get('EVO_API_TOKEN', '')
    if not tok:
        try:
            import memory as _memory
            tok = _memory.get_credential('EVO_API_TOKEN') or ''
        except Exception:
            tok = ''
    return tok


def _bind_host():
    bind = os.environ.get('EVO_API_BIND', '').strip()
    if bind:
        return bind
    try:
        out = subprocess.run(['tailscale', 'ip', '-4'], capture_output=True,
                             text=True, timeout=5).stdout.strip().splitlines()
        if out and out[0].startswith('100.'):
            return out[0]
    except Exception:
        pass
    return '127.0.0.1'


def _summary(name, values):
    try:
        from security import _approval_summary
        return _approval_summary(name, values)
    except Exception:
        return str(values)[:200]


def _clean_history(raw):
    """Prior web-chat turns from the page, bounded. Roles me/evo or
    user/assistant; error placeholders never become model context."""
    out, total = [], 0
    if not isinstance(raw, list):
        return out
    for item in raw[-16:]:
        if not isinstance(item, dict):
            continue
        role = {'me': 'user', 'user': 'user',
                'evo': 'assistant', 'assistant': 'assistant'}.get(
                    str(item.get('role') or ''))
        text = str(item.get('text') or item.get('content') or '').strip()[:3000]
        if not role or not text or text.startswith(
                ('Could not reach EVO:', 'Error:')):
            continue
        total += len(text)
        if total > 24000:
            break
        out.append({'role': role, 'content': text})
    return out


def _start_job(agent_factory, prompt, history=None):
    job_id = secrets.token_hex(8)
    job = {'status': 'working', 'reply': '', 'error': '', 'approval': None,
           'always': set(), 'ts': time.time()}
    with _lock:
        _jobs[job_id] = job
        for old in [k for k, v in _jobs.items() if time.time() - v['ts'] > 86400]:
            _jobs.pop(old, None)
        _save_jobs()

    def approve(name, values):
        from security import READ_ONLY_TOOLS, _hard_stopped
        approve.last_denial_kind = ''
        if _hard_stopped(name, values):
            approve.last_denial_kind = 'hard_stop'
            return False
        if name in READ_ONLY_TOOLS or name in job['always']:
            return True
        event = threading.Event()
        pending = {'id': secrets.token_hex(6), 'name': name,
                   'summary': _summary(name, values), 'event': event, 'allow': False}
        job['approval'] = pending
        job['status'] = 'approval'
        answered = event.wait(timeout=300)  # no answer in 5 min = unavailable
        job['approval'] = None
        job['status'] = 'working'
        if not pending['allow']:
            approve.last_denial_kind = 'declined' if answered else 'unavailable'
        return bool(pending['allow'])
    approve.last_denial_kind = ''

    def work():
        try:
            try:
                agent = agent_factory(approve, lambda kind, value: None)
            except TypeError:
                agent = agent_factory()
                agent.approve = approve
            if history:
                agent.messages = list(history)
            agent.run(prompt)
            final = [m.get('content', '') for m in agent.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            job['reply'] = final[-1] if final else ''
            job['status'] = 'done'
            _save_jobs()
        except Exception as e:
            job['error'] = f'{type(e).__name__}: {e}'[:300]
            job['status'] = 'error'
            _save_jobs()

    threading.Thread(target=work, daemon=True, name='evo-api-' + job_id).start()
    return job_id


def _settings():
    out = {'quiet': True, 'theme': 'evo', 'mood': 'auto',
           'mood_color': '#2a7a4a',
           'model': os.environ.get('EVO_MODEL') or 'evo'}
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))
        if isinstance(saved, dict):
            out.update({k: saved[k] for k in out if k in saved})
    except (OSError, ValueError):
        pass
    if out['theme'] not in ('evo', 'midnight', 'paper'):
        out['theme'] = 'evo'
    if out['mood'] not in ('auto', 'evo', 'calm', 'focus', 'happy',
                           'alert', 'custom'):
        out['mood'] = 'auto'
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', str(out['mood_color'])):
        out['mood_color'] = '#2a7a4a'
    out['quiet'] = bool(out['quiet'])
    return out


def _save_settings(values):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(values, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(SETTINGS_FILE)
    SETTINGS_FILE.chmod(0o600)


def _voice_settings():
    try:
        import voice as _voice
        cfg = _voice._voice_config()
        return {'voice': cfg['voice'], 'pitch': cfg['pitch'],
                'speed': cfg['speed'],
                'voices': [{'name': k, 'label': v[1]}
                           for k, v in _voice.VOICE_CATALOG.items()]}
    except Exception:
        return {'voice': 'alan', 'pitch': 1.0, 'speed': 1.0, 'voices': []}


def _clean_items(items, fields):
    return [{k: item.get(k, '') for k in fields}
            for item in items if isinstance(item, dict)][:100]


def _collection(name):
    path = BASE / 'data' / f'{name}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return [x for x in data if isinstance(x, dict)][:100] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_collection(name, items):
    path = BASE / 'data' / f'{name}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(items, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)
    path.chmod(0o600)


def _connectors():
    try:
        import connectors as _c
        out = []
        for name, spec in sorted(_c.CONNECTOR_CATALOG.items()):
            state = _c._catalog_state(name)
            out.append({'name': name, 'state': state,
                        'connected': state != 'not connected',
                        'auth': spec.get('auth', ''),
                        'scopes': spec.get('scopes') or []})
        return out
    except Exception as e:
        return [{'name': 'connectors', 'state': f'error: {e}'[:160],
                 'connected': False, 'auth': '', 'scopes': []}]


def _feed():
    items = []
    notes = BASE / 'notes'
    skip = {'creator.md', 'creator.example.md', 'personal_info.txt'}
    if notes.is_dir():
        for path in sorted(notes.glob('*.md'),
                           key=lambda p: p.stat().st_mtime, reverse=True):
            if path.name in skip:
                continue
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            lines = [x.strip('# ').strip() for x in text.splitlines() if x.strip()]
            items.append({'kind': 'note', 'title': lines[0][:100] if lines else path.stem,
                          'body': ' '.join(lines[1:5])[:420],
                          'source': path.name,
                          'modified': int(path.stat().st_mtime)})
            if len(items) >= 12:
                break
    try:
        import task_manager
        sessions = task_manager._tracker_load(task_manager._SESSIONS, [])
        for item in reversed(sessions[-6:]):
            items.append({'kind': 'session', 'title': 'Session',
                          'body': str(item.get('summary') or '')[:420],
                          'source': str(item.get('date') or ''), 'modified': 0})
    except Exception:
        pass
    return items[:18]


def _skills():
    out = []
    folder = BASE / 'notes' / 'skills'
    if folder.is_dir():
        for path in sorted(folder.glob('*.md'))[:60]:
            try:
                lines = [x.strip('# ').strip() for x in
                         path.read_text(encoding='utf-8', errors='replace').splitlines()
                         if x.strip()]
            except OSError:
                continue
            out.append({'name': path.stem,
                        'title': lines[0][:100] if lines else path.stem,
                        'body': ' '.join(lines[1:4])[:320]})
    return out


def _browser_status():
    try:
        import browser
        return {'mode': browser.browser_mode('status'),
                'route': browser.browser_privacy('status')}
    except Exception as e:
        return {'mode': f'Browser error: {e}'[:200], 'route': ''}


def _vpn_status():
    try:
        import vpn
        return {'text': vpn.status(), 'exit_nodes': vpn.exit_nodes(),
                'current_exit': vpn._current_exit()}
    except Exception as e:
        return {'text': f'VPN error: {e}'[:200], 'exit_nodes': [],
                'current_exit': ''}


def _workspace_summary():
    root = WORKSPACE.resolve()
    recent, dirs, files = [], 0, 0
    if root.is_dir():
        for path in root.rglob('*'):
            try:
                rel = path.relative_to(root)
                if any(part in _DENY_PARTS for part in rel.parts):
                    continue
                if path.is_dir():
                    dirs += 1
                elif path.is_file():
                    files += 1
                    recent.append({'name': path.name, 'path': str(rel),
                                   'size': path.stat().st_size,
                                   'modified': int(path.stat().st_mtime)})
            except OSError:
                continue
    recent.sort(key=lambda x: x['modified'], reverse=True)
    def count(folder):
        folder = root / folder
        return sum(1 for x in folder.rglob('*') if x.is_file()) if folder.is_dir() else 0
    return {'name': root.name, 'label': 'evocode/' + root.name,
            'dirs': dirs, 'files': files,
            'quarantine': count('quarantine'),
            'screenshots': count('screenshots'),
            'recent': recent[:12]}


def _dashboard():
    tasks, goals = [], []
    try:
        import task_manager
        tasks = _clean_items(task_manager.list_tasks(),
                             ('id', 'title', 'status', 'created', 'updated',
                              'assigned', 'result', 'now', 'next',
                              'timeline', 'attempts', 'tags'))
    except Exception:
        pass
    try:
        import plans
        goals = _clean_items(plans._json_load(plans._goals_file()),
                             ('id', 'title', 'detail', 'status',
                              'created', 'updated'))
    except Exception:
        pass
    markets = {'symbols': [], 'latest': {}}
    try:
        import markets as _markets
        data = _markets._load()
        markets['symbols'] = list(data.get('symbols') or [])[:30]
        for sym in markets['symbols']:
            hist = (data.get('history') or {}).get(sym) or []
            if hist:
                markets['latest'][sym] = hist[-1][1]
    except Exception:
        pass
    background = []
    try:
        import plans as _plans
        background = _clean_items(
            _plans._json_load(_plans._bg_file()),
            ('id', 'name', 'prompt', 'status', 'created', 'started',
             'finished', 'result', 'attempts', 'task_id', 'agent_id',
             'now', 'next', 'timeline'))[-30:]
    except Exception:
        pass
    files = _list_files('workspace', '')
    return {'tasks': tasks, 'background': background,
            'goals': goals, 'markets': markets,
            'connectors': _connectors(), 'notes': _feed(), 'skills': _skills(),
            'browser': _browser_status(), 'vpn': _vpn_status(),
            'workspace': _workspace_summary(),
            'files': files, 'settings': {**_settings(), **_voice_settings()},
            'counts': {
                'open_tasks': sum(t.get('status') != 'done' for t in tasks),
                'active_goals': sum(g.get('status') == 'active' for g in goals),
                'files': len(files.get('items') or [])}}


_FILE_ROOTS = ('workspace', 'quarantine', 'code')
_DENY_PARTS = {'.git', '__pycache__', 'data', 'notes', 'model',
               'browser-profile', 'node_modules', '.venv', 'venv'}
_DENY_NAMES = {'MEMORY.md', 'creator.md', 'credentials.enc', 'web-auth.json',
               'web-settings.json', 'authorized_keys'}
_TEXT_EXTS = {'.txt', '.md', '.py', '.js', '.html', '.css', '.json',
              '.toml', '.yaml', '.yml', '.sh', '.csv', '.log', '.ini',
              '.cfg', '.conf', '.xml', '.svg'}


def _file_root(name):
    roots = {'workspace': WORKSPACE,
             'quarantine': WORKSPACE / 'quarantine',
             'code': BASE}
    if name not in roots:
        raise ValueError('unknown file root')
    return roots[name].resolve()


def _safe_path(root_name, rel):
    root = _file_root(root_name)
    rel = str(rel or '').strip().replace('\\', '/').lstrip('/')
    if '\x00' in rel:
        raise ValueError('bad path')
    target = (root / rel).resolve() if rel else root
    if target != root and not target.is_relative_to(root):
        raise ValueError('path outside root')
    parts = set(target.relative_to(root).parts)
    if root_name == 'code':
        parts.discard('workspace')
        if 'workspace' in target.relative_to(root).parts:
            raise ValueError('use the workspace root')
    if parts & _DENY_PARTS or target.name in _DENY_NAMES:
        raise ValueError('private path')
    low = target.name.lower()
    if (low.startswith('.env') or low.endswith(('.key', '.pem'))
            or 'credential' in low or 'secret' in low):
        raise ValueError('private path')
    return root, target


def _list_files(root_name, rel):
    root, target = _safe_path(root_name, rel)
    if not target.is_dir():
        raise ValueError('not a folder')
    items = []
    for child in sorted(target.iterdir(),
                        key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            _safe_path(root_name, str(child.relative_to(root)))
            stat = child.stat()
        except (OSError, ValueError):
            continue
        items.append({'name': child.name,
                      'path': str(child.relative_to(root)),
                      'dir': child.is_dir(),
                      'size': 0 if child.is_dir() else stat.st_size,
                      'modified': int(stat.st_mtime)})
        if len(items) >= 300:
            break
    parent = str(target.parent.relative_to(root)) if target != root else ''
    return {'root': root_name, 'path': str(target.relative_to(root))
            if target != root else '', 'parent': parent, 'items': items}


def _preview_file(root_name, rel):
    _root, target = _safe_path(root_name, rel)
    if not target.is_file():
        raise ValueError('not a file')
    if target.suffix.lower() not in _TEXT_EXTS:
        raise ValueError('preview is text files only — ask EVO about this file')
    raw = target.read_bytes()[:65536]
    return {'name': target.name, 'path': str(rel),
            'text': raw.decode('utf-8', 'replace'),
            'truncated': target.stat().st_size > len(raw)}


def _upload(data):
    name = re.sub(r'[^A-Za-z0-9._-]', '_',
                  Path(str(data.get('name') or 'upload')).name)[:100]
    name = name.strip('._') or 'upload'
    try:
        raw = base64.b64decode(str(data.get('data') or ''), validate=True)
    except Exception:
        raise ValueError('bad upload data')
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError('file must be 1 byte to 8 MB')
    qdir = (WORKSPACE / 'quarantine').resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    qdir.chmod(0o700)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    target = qdir / f'{stamp}-{secrets.token_hex(3)}-{name}'
    target.write_bytes(raw)
    target.chmod(0o600)
    return {'ok': True, 'name': target.name, 'size': len(raw),
            'path': 'quarantine/' + target.name,
            'note': 'Saved to quarantine — never executed automatically.'}


def _update_settings(data):
    values = _settings()
    if 'quiet' in data:
        values['quiet'] = bool(data['quiet'])
    if data.get('theme') in ('evo', 'midnight', 'paper'):
        values['theme'] = data['theme']
    if data.get('mood') in ('auto', 'evo', 'calm', 'focus', 'happy',
                            'alert', 'custom'):
        values['mood'] = data['mood']
    if re.fullmatch(r'#[0-9a-fA-F]{6}', str(data.get('mood_color') or '')):
        values['mood_color'] = str(data['mood_color']).lower()
    model = str(data.get('model') or '').strip()
    if model:
        if not re.fullmatch(r'[A-Za-z0-9._:/-]{1,80}', model):
            raise ValueError('model name has unsupported characters')
        values['model'] = model
        os.environ['EVO_MODEL'] = model
    if any(k in data for k in ('voice', 'pitch', 'speed')):
        import voice as _voice
        cfg = _voice._voice_config()
        if data.get('voice'):
            name, path = _voice._voice_resolve(str(data['voice']))
            if not _voice._voice_ready(name):
                raise ValueError(f'voice file missing: {name}')
            cfg['voice'] = name
        for key in ('pitch', 'speed'):
            if key in data:
                cfg[key] = min(2.0, max(0.5, float(data[key])))
        _voice._voice_save(cfg)
    _save_settings(values)
    return {'ok': True, 'settings': {**values, **_voice_settings()}}


def _action(data):
    action = str(data.get('action') or '').strip().lower()
    ws = str(WORKSPACE)
    if action == 'sign_pdf':
        # Authenticated click in the web UI is the approval; uploads are
        # already quarantined and inputs must stay inside the workspace.
        import files as _files
        spec = json.loads(str(data.get('value') or '{}'))
        root = WORKSPACE.resolve()

        class _Stub:
            workspace = root

            def path(self, value):
                target = Path(str(value)).expanduser()
                if not target.is_absolute():
                    target = root / target
                target = target.resolve()
                if not target.is_relative_to(root):
                    raise ValueError('sign_pdf files must be in the workspace')
                return target

        text = _files.sign_pdf(_Stub(), spec)
        rel = text.split('Signed PDF saved: ', 1)[1].split(' (page', 1)[0]
        return {'title': 'Signed PDF', 'text': text,
                'download': '/download?root=workspace&path='
                            + urllib.parse.quote(str(Path(rel).relative_to(root)))}
    if action == 'doctor':
        import system
        return {'title': 'Doctor', 'text': system.doctor()}
    if action == 'browser_tabs':
        import browser
        return {'title': 'Browser tabs',
                'text': browser.browser_run('browser_tabs', {}, ws)}
    if action == 'browser_whereami':
        import browser
        return {'title': 'Where am I?',
                'text': browser.browser_run('browser_whereami', {}, ws)}
    if action in ('tor_on', 'tor_off'):
        import browser
        return {'title': 'Browser route',
                'text': browser.browser_privacy(action.replace('_', ' '))}
    if action == 'vpn_status':
        import vpn
        return {'title': 'VPN', 'text': vpn.status()}
    if action == 'markets':
        import markets
        return {'title': 'Markets', 'text': markets.market_check({})}
    if action == 'market_patterns':
        import markets
        return {'title': 'Market patterns',
                'text': markets.market_patterns({})}
    if action == 'voice_sample':
        import tempfile
        import voice as _voice
        fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-voice-')
        os.close(fd)
        try:
            name = _voice._voice_synth(_voice.VOICE_SAMPLE, path)
            audio = base64.b64encode(Path(path).read_bytes()).decode()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return {'title': 'Voice sample', 'text': f'EVO voice: {name}',
                'audio_b64': audio}
    if action == 'voice_speak':
        import tempfile
        import voice as _voice
        text = ' '.join(str(data.get('value') or '').split())[:600]
        if not text:
            raise ValueError('nothing to speak')
        fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-voice-')
        os.close(fd)
        try:
            name = _voice._voice_synth(text, path)
            audio = base64.b64encode(Path(path).read_bytes()).decode()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return {'title': 'EVO voice', 'text': f'EVO voice: {name}',
                'audio_b64': audio}
    if action in ('browser_open', 'browser_search'):
        import browser
        value = str(data.get('value') or '').strip()
        if not value:
            raise ValueError('give a URL or search')
        tool = 'browser_open' if action == 'browser_open' else 'browser_search'
        arg = {'url': value} if tool == 'browser_open' else {'query': value}
        return {'title': 'Browser', 'text': browser.browser_run(tool, arg, ws)}
    if action in ('browser_headed', 'browser_headless'):
        import browser
        return {'title': 'Browser',
                'text': browser.browser_mode(action.removeprefix('browser_'))}
    if action == 'browser_screenshot':
        import browser
        text = browser.browser_run('browser_screenshot', {}, ws)
        out = {'title': 'Browser screenshot', 'text': text}
        shots = sorted((WORKSPACE / 'screenshots').glob('*.png'),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        if shots and shots[0].stat().st_size <= 4 * 1024 * 1024:
            out['image_b64'] = base64.b64encode(shots[0].read_bytes()).decode()
        return out
    if action == 'vpn_exit':
        import vpn
        return {'title': 'VPN exit',
                'text': vpn.use_exit(str(data.get('value') or 'off'))}
    if action == 'vpn_off':
        import vpn
        return {'title': 'VPN', 'text': vpn.command('off')}
    if action == 'vpn_proxy':
        import vpn
        return {'title': 'VPN proxy', 'text': vpn.command('proxy')}
    if action in ('group_add', 'space_add', 'group_delete', 'space_delete'):
        kind = 'groups' if action.startswith('group') else 'spaces'
        items = _collection(kind)
        if action.endswith('_add'):
            name = str(data.get('value') or '').strip()[:80]
            if not name:
                raise ValueError('name required')
            item = {'id': secrets.token_hex(4), 'name': name,
                    'detail': str(data.get('detail') or '').strip()[:300],
                    'created': int(time.time())}
            items.insert(0, item)
            _save_collection(kind, items)
            return {'title': kind.title(), 'text': f"Created {name}.", 'item': item}
        item_id = str(data.get('value') or '')
        items = [x for x in items if x.get('id') != item_id]
        _save_collection(kind, items)
        return {'title': kind.title(), 'text': 'Deleted.'}
    raise ValueError('unknown action')



def _origin_allowed(origin, host, allowed=None):
    """CORS: same host, or explicit EVO_ALLOWED_ORIGINS list. Never
    reflect an arbitrary Origin with credentials."""
    if not origin:
        return False
    if allowed is None:
        allowed = [x.strip() for x in
                   os.environ.get('EVO_ALLOWED_ORIGINS', '').split(',')
                   if x.strip()]
    if origin in allowed:
        return True
    try:
        return urllib.parse.urlparse(origin).netloc == (host or '')
    except Exception:
        return False

def serve(agent_factory, port=8765, workspace=None):
    saved_model = _settings().get('model')
    if saved_model:
        os.environ.setdefault('EVO_MODEL', saved_model)
    token = _token()
    if not token and not has_password():
        return ('API not started: set your web password first — '
                'evo --web-password (or a token: evo --store-credential EVO_API_TOKEN).')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj, cookie=None):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            origin = self.headers.get('Origin', '')
            if _origin_allowed(origin, self.headers.get('Host', '')):
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Access-Control-Allow-Credentials', 'true')
                self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers',
                             'Authorization, Content-Type, X-Evo-Connect')
            if cookie:
                self.send_header('Set-Cookie', cookie)
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, code, body, ctype, extra=None):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            origin = self.headers.get('Origin', '')
            if _origin_allowed(origin, self.headers.get('Host', '')):
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Access-Control-Allow-Credentials', 'true')
                self.send_header('Access-Control-Expose-Headers',
                                 'X-Evo-Url, X-Evo-Title, X-Evo-Route, '
                                 'X-Evo-Active, X-Evo-Tool, X-Evo-Activity, '
                                 'X-Evo-Shot-Ts')
                self.send_header('Vary', 'Origin')
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _session(self):
            for part in self.headers.get('Cookie', '').split(';'):
                if part.strip().startswith('evo_session='):
                    sid = part.strip().split('=', 1)[1]
                    if _session_valid(sid):
                        return sid
            return ''

        def _authed(self):
            if self._session():
                return True
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            return bool(token) and bool(given) and hmac.compare_digest(given, token)

        def _owner(self):
            sid = self._session()
            if sid:
                return 's:' + _sid_hash(sid)
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            return 't:' + hashlib.sha256(given.encode()).hexdigest() if given else ''

        def _step_up_ok(self, data):
            # Sensitive connect: re-enter EVO web password when one is set.
            if self.headers.get('X-Evo-Connect') != '1':
                return False
            origin = self.headers.get('Origin', '')
            if origin and not _origin_allowed(origin, self.headers.get('Host', '')):
                return False
            if not has_password():
                return True  # token-only install: Bearer auth already required
            ip = self.client_address[0]
            now = time.time()
            fails = [t for t in _login_fails.get(ip, []) if now - t < 300]
            _login_fails[ip] = fails
            if len(fails) >= 5:
                return False
            if not verify_password(data.get('password') or ''):
                fails.append(now)
                return False
            return True

        def _body(self, limit=65536):
            length = int(self.headers.get('Content-Length') or 0)
            if length < 0 or length > limit:
                raise ValueError('request too large')
            return json.loads(self.rfile.read(length) or b'{}')

        def do_OPTIONS(self):
            self._send(204, {})

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in
                     urllib.parse.parse_qs(parsed.query).items()}
            if path in ('/', '/index.html'):
                page = BASE / 'website' / 'index.html'
                if page.is_file():
                    body = page.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'website/index.html missing'})
            if path in ('/favicon-32.png', '/evo-icon-192.png',
                        '/evo-icon-512.png', '/apple-touch-icon.png',
                        '/manifest.webmanifest'):
                asset = BASE / 'website' / path.lstrip('/')
                if asset.is_file():
                    body = asset.read_bytes()
                    ctype = ('application/manifest+json'
                             if path.endswith('.webmanifest')
                             else 'image/png')
                    self.send_response(200)
                    self.send_header('Content-Type', ctype)
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Cache-Control', 'public, max-age=86400')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'icon missing'})
            if path in ('/download', '/evo.apk', '/evo.apk.sha256'):
                names = {'/download': 'download.html', '/evo.apk': 'evo.apk',
                         '/evo.apk.sha256': 'evo.apk.sha256'}
                asset = BASE / 'website' / names[path]
                if asset.is_file():
                    body = asset.read_bytes()
                    ctype = ('text/html; charset=utf-8' if path == '/download'
                             else 'application/vnd.android.package-archive'
                             if path.endswith('.apk') else 'text/plain')
                    self.send_response(200)
                    self.send_header('Content-Type', ctype)
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    if path.endswith('.apk'):
                        self.send_header('Content-Disposition',
                                         'attachment; filename="evo.apk"')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'download missing'})
            if path == '/health':
                return self._send(200, {'ok': True, 'name': 'EVO'})
            if path == '/me':
                return self._send(200, {'logged_in': self._authed(),
                                        'password_set': has_password()})
            if not self._authed():
                return self._send(401, {'error': 'unauthorized'})
            try:
                if path == '/agents':
                    from agent import live_agents
                    return self._send(200, {'agents': live_agents()})
                if path == '/browser-state':
                    import browser
                    return self._send(200, browser.browser_live_state())
                if path == '/browser-shot':
                    import browser
                    meta, shot = browser.browser_live_shot()
                    if not shot:
                        return self._send(404, {'error': 'no browser frame yet',
                                                'state': meta})
                    q = urllib.parse.quote
                    return self._send_bytes(200, shot, 'image/jpeg', {
                        'X-Evo-Url': q(str(meta.get('url') or ''), safe=''),
                        'X-Evo-Title': q(str(meta.get('title') or ''), safe=''),
                        'X-Evo-Route': str(meta.get('route') or 'Direct'),
                        'X-Evo-Active': '1' if meta.get('active') else '0',
                        'X-Evo-Tool': str(meta.get('tool') or ''),
                        'X-Evo-Activity': str(meta.get('activity') or 0),
                        'X-Evo-Shot-Ts': str(meta.get('shot_ts') or 0)})
                if path == '/dashboard':
                    return self._send(200, _dashboard())
                if path == '/files':
                    return self._send(200, _list_files(
                        query.get('root', 'workspace'), query.get('path', '')))
                if path == '/file':
                    return self._send(200, _preview_file(
                        query.get('root', 'workspace'), query.get('path', '')))
                if path == '/download':
                    _root, target = _safe_path(
                        query.get('root', 'workspace'), query.get('path', ''))
                    if not target.is_file() or target.stat().st_size > 64 * 1024 * 1024:
                        raise ValueError('file not found or too large')
                    ctype = ('application/pdf' if target.suffix.lower() == '.pdf'
                             else 'application/octet-stream')
                    return self._send_bytes(200, target.read_bytes(), ctype, {
                        'Content-Disposition': 'attachment; filename="'
                        + target.name.replace('"', '') + '"'})
            except ValueError as e:
                return self._send(400, {'error': str(e)})
            except Exception as e:
                return self._send(500, {'error': f'{type(e).__name__}: {e}'[:200]})
            if path.startswith('/chat/'):
                job = _jobs.get(path.split('/', 2)[2])
                if not job:
                    return self._send(404, {'error': 'no such job'})
                out = {'status': job['status']}
                if job['status'] == 'done':
                    out['reply'] = job['reply']
                elif job['status'] == 'error':
                    out['error'] = job['error']
                elif job['status'] == 'approval' and job['approval']:
                    out['approval'] = {'id': job['approval']['id'],
                                       'name': job['approval']['name'],
                                       'summary': job['approval']['summary']}
                return self._send(200, out)
            return self._send(404, {'error': 'not found'})

        def do_POST(self):
            try:
                data = self._body(12 * 1024 * 1024 if self.path == '/upload'
                                  else 262144 if self.path == '/chat' else 65536)
            except Exception:
                return self._send(400, {'error': 'bad json'})
            if self.path == '/login':
                ip = self.client_address[0]
                now = time.time()
                fails = [t for t in _login_fails.get(ip, []) if now - t < 300]
                _login_fails[ip] = fails
                if len(fails) >= 5:
                    return self._send(429, {'error': 'too many tries — wait 5 minutes'})
                if not has_password():
                    return self._send(503, {'error': 'no web password set — run evo --web-password at home'})
                if not verify_password(data.get('password') or ''):
                    fails.append(now)
                    return self._send(401, {'error': 'wrong password'})
                _login_fails.pop(ip, None)
                sid = _new_session()
                secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
                return self._send(200, {'ok': True, 'logged_in': True},
                    cookie=f'evo_session={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}{secure}')
            if self.path == '/logout':
                _drop_session(self._session())
                return self._send(200, {'ok': True},
                    cookie='evo_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
            if not self._authed():
                return self._send(401, {'error': 'unauthorized — log in first'})
            if self.path == '/chat':
                prompt = str(data.get('prompt') or '').strip()
                if not prompt:
                    return self._send(400, {'error': 'prompt required'})
                if _settings()['quiet']:
                    prompt = ('[Web quiet mode: outcome + proof only, '
                              'no code unless asked]\n' + prompt)
                return self._send(202, {'job': _start_job(
                    agent_factory, prompt[:8000],
                    _clean_history(data.get('history')))})
            if self.path == '/approve':
                job = _jobs.get(str(data.get('job') or ''))
                pending = job['approval'] if job else None
                if not pending or pending['id'] != str(data.get('approval') or ''):
                    return self._send(404, {'error': 'no such approval'})
                allow = data.get('allow')
                if allow == 'always':
                    job['always'].add(pending['name'])
                    allow = True
                pending['allow'] = allow is True
                pending['event'].set()
                return self._send(200, {'ok': True, 'allowed': pending['allow']})
            try:
                if self.path == '/browser-connect':
                    import browser
                    if not self._step_up_ok(data):
                        return self._send(403, {'error': 'step-up failed — '
                                                're-enter your EVO password'})
                    try:
                        out = browser.takeover_start(
                            str(data.get('service') or ''), self._owner())
                    except browser.LeaseConflict as e:
                        return self._send(409, {'error': str(e)})
                    return self._send(200, out)
                if self.path == '/browser-input':
                    import browser
                    if self.headers.get('X-Evo-Connect') != '1':
                        return self._send(403, {'error': 'missing connect header'})
                    origin = self.headers.get('Origin', '')
                    if origin and not _origin_allowed(
                            origin, self.headers.get('Host', '')):
                        return self._send(403, {'error': 'origin not allowed'})
                    try:
                        out = browser.takeover_input(
                            str(data.get('session') or ''), self._owner(),
                            data.get('seq'), data.get('action') or {})
                    except browser.LeaseConflict as e:
                        return self._send(409, {'error': str(e)})
                    return self._send(200, out)
                if self.path == '/agents/delete':
                    from agent import live_agent_delete
                    if not live_agent_delete(str(data.get('id') or '')):
                        return self._send(404, {'error': 'no such agent'})
                    return self._send(200, {'ok': True})
                if self.path == '/upload':
                    return self._send(201, _upload(data))
                if self.path == '/settings':
                    return self._send(200, _update_settings(data))
                if self.path == '/action':
                    return self._send(200, _action(data))
                if self.path == '/tasks':
                    import plans, task_manager
                    title = str(data.get('title') or '').strip()
                    if not title:
                        raise ValueError('task title required')
                    task = task_manager.add_task(title[:300])
                    # Bat adding a task in Agent Tasks is the go-ahead:
                    # background agent runs it until proof-checked done.
                    queued = plans.bg_enqueue(
                        {'prompt': title[:300], 'yes': '1',
                         'task_id': task['id'], 'name': title[:40]},
                        str(workspace or WORKSPACE))
                    return self._send(201, {'task': task, 'queued': queued})
                if self.path == '/tasks/start':
                    import plans, task_manager
                    task_id = str(data.get('id') or '').strip()
                    task = next((t for t in task_manager.list_tasks()
                                 if t.get('id') == task_id), None)
                    if not task:
                        raise ValueError('no such task')
                    if task.get('status') == 'done':
                        raise ValueError('task already done')
                    queued = plans.bg_enqueue(
                        {'prompt': task['title'], 'yes': '1',
                         'task_id': task_id, 'name': task['title'][:40]},
                        str(workspace or WORKSPACE))
                    return self._send(202, {'ok': True, 'queued': queued})
                if self.path == '/tasks/update':
                    import task_manager
                    task = task_manager.update_task(
                        str(data.get('id') or ''), status=data.get('status'))
                    return self._send(200, {'task': task})
                if self.path == '/goals':
                    import plans
                    title = str(data.get('title') or '').strip()
                    if not title:
                        raise ValueError('goal title required')
                    text = plans.goal_add({'title': title[:300],
                                           'detail': str(data.get('detail') or '')[:1000]})
                    return self._send(201, {'ok': True, 'text': text})
                if self.path == '/goals/update':
                    import plans
                    text = plans.goal_update(
                        {'id': str(data.get('id') or ''),
                         'status': str(data.get('status') or ''),
                         'detail': str(data.get('detail') or '')[:1000]})
                    return self._send(200, {'ok': True, 'text': text})
            except (ValueError, KeyError) as e:
                return self._send(400, {'error': str(e).strip("'")})
            except Exception as e:
                return self._send(500, {'error': f'{type(e).__name__}: {e}'[:200]})
            return self._send(404, {'error': 'not found'})

    host = _bind_host()
    def _warm():  # prime model prompt cache; first reply warm, not 25s cold
        try:
            from commands import load_env; load_env()
            import brain as _brain
            _brain.warm_cache(workspace or BASE)
        except Exception:
            pass
    threading.Thread(target=_warm, daemon=True, name='evo-warm').start()
    server = ThreadingHTTPServer((host, int(port)), Handler)
    print(f'EVO web chat + API on http://{host}:{port} (login/token auth, Ctrl+C stops)', flush=True)
    print('Open that address (or evonation.net via nginx) and log in.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 'API stopped.'
