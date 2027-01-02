"""EVO web chat + API. Login (Bat's own password) or token, never open.

GET  /                -> website/index.html (page itself holds no secrets)
GET  /face            -> website/face.html wireframe voice face (no secrets;
                         all data endpoints still require login)
POST /voice/transcribe -> raw 16-bit WAV body (auth, guests allowed)
                         -> {"text": ...} via whisper; temp file deleted
GET  /health          -> {"ok": true, "name": "EVO"} (no auth, no data)
POST /login           -> {"password": "..."} owner session cookie
POST /guest-login     -> {"code": "EVO-..."} guest sandbox session;
                         new codes are one-time and disposed on first
                         successful login (profile/session persists)
GET/POST /guest-invites -> owner only: list/create/batch/reissue/revoke codes
GET/POST /emails -> owner only: folders/open/reply/send/draft/move/delete/code/stop/save_key/test_key (emails.py)
POST /emails/inbound -> Cloudflare Worker webhook, shared-secret header
POST /logout          -> clears session
GET  /me              -> {"logged_in": bool, "password_set": bool}
POST /chat            -> {"job": id}   (session cookie or Bearer token;
                                        guests get onboarding intro first)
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
POST /connector-pair    -> Muse pairing start/confirm (guest or owner)
POST /credential-request -> private credential window start (owner + step-up)
POST /credential-submit  -> values to vault/browser only, never logged (owner)
POST /csp-report      -> CSP report-only violations; directive counts
                         only, payload never retained (size/rate capped)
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
_login_fails = {}       # 'owner:<ip>' / 'guest:<ip>' -> [fail epochs]
_guest_rate = {}        # (invite, kind) -> [epochs]
GUEST_RATE_CAPS = {'upload': 20, 'action': 60, 'voice': 60, 'browser_start': 30, 'browser_input': 600}
GUEST_WORKSPACE_QUOTA = 200 * 1024 * 1024
# Report-only first (audit fix): browsers report violations to
# /csp-report but nothing is blocked until Bat approves enforcing.
# The /site-preview PiP keeps its own enforced sandbox CSP, unchanged.
CSP_REPORT_ONLY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "media-src 'self' blob: data:; connect-src 'self'; "
    "font-src 'self' data:; frame-src 'self'; "
    "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; "
    "form-action 'self'; worker-src 'self' blob:; "
    "manifest-src 'self'; report-uri /csp-report")
CSP_REPORT_MAX_BYTES = 16384
CSP_REPORT_RATE_CAP = 60        # reports per address per hour
_csp_counts = {}                # directive -> count (no payload kept)
_csp_rate = {}                  # ip -> [epochs]
_CSP_DIRECTIVES = frozenset({
    'default-src', 'script-src', 'script-src-elem', 'script-src-attr',
    'style-src', 'style-src-elem', 'style-src-attr', 'img-src',
    'media-src', 'connect-src', 'font-src', 'frame-src',
    'frame-ancestors', 'object-src', 'base-uri', 'form-action',
    'worker-src', 'manifest-src', 'child-src', 'prefetch-src',
    'navigate-to', 'require-trusted-types-for', 'trusted-types',
    'sandbox', 'report-uri', 'report-to'})


def _csp_directives(payload):
    """Directive names only from a CSP report; all else discarded.

    Accepts the classic {"csp-report": {...}} body and the Reporting
    API [{"type": "csp-violation", "body": {...}}] shape. Blocked /
    document URIs and every other field are never returned or kept.
    """
    reports = []
    if isinstance(payload, dict):
        inner = payload.get('csp-report')
        reports = [inner if isinstance(inner, dict) else payload]
    elif isinstance(payload, list):
        reports = [r.get('body') for r in payload[:20]
                   if isinstance(r, dict)]
    out = []
    for report in reports:
        if not isinstance(report, dict):
            continue
        raw = str(report.get('effective-directive')
                  or report.get('effectiveDirective')
                  or report.get('violated-directive')
                  or report.get('violatedDirective') or '')
        directive = raw.strip().lower().split()[0] if raw.strip() else ''
        out.append(directive if directive in _CSP_DIRECTIVES
                   else 'unknown')
    return out[:20]


def _csp_record(directives):
    """Count directives in memory + log counts only, never payload."""
    for directive in directives:
        _csp_counts[directive] = _csp_counts.get(directive, 0) + 1
    if directives:
        print('csp-report: ' + ', '.join(
            f'{d}={_csp_counts[d]}' for d in sorted(set(directives))),
            flush=True)
    return dict(_csp_counts)


def _csp_rate_ok(ip):
    now = time.time()
    hits = [t for t in _csp_rate.get(ip, []) if now - t < 3600]
    if len(hits) >= CSP_REPORT_RATE_CAP:
        _csp_rate[ip] = hits
        return False
    hits.append(now)
    _csp_rate[ip] = hits
    return True


def _guest_rate_ok(invite, kind):
    now = time.time()
    key = (str(invite), kind)
    hits = [t for t in _guest_rate.get(key, []) if now - t < 3600]
    if len(hits) >= GUEST_RATE_CAPS.get(kind, 60):
        _guest_rate[key] = hits
        return False
    hits.append(now)
    _guest_rate[key] = hits
    return True


def _dir_size(root, cap=GUEST_WORKSPACE_QUOTA):
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
            if total > cap:
                return total
    return total


def _save_jobs():
    # Persist finished replies so a restart/deploy never loses a job
    # the phone is still polling for.
    try:
        data = {}
        for k, v in _jobs.items():
            row = {f: v.get(f) for f in ('status', 'reply', 'error', 'ts', 'role', 'invite', 'owner')}
            # Bat 2026-12-24: restart mid-reply must auto-recover,
            # never tell the user to send it again. Keep the ask
            # only while working (0600 file); clear it on finish.
            if v.get('status') in ('working', 'approval'):
                row.update(prompt=v.get('prompt') or '',
                           history=v.get('history') or [],
                           resume=int(v.get('resume') or 0))
            data[k] = row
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
               'approval': None, 'always': set(), 'ts': v.get('ts') or 0,
               'role': v.get('role') or 'owner', 'invite': v.get('invite') or '',
               'owner': v.get('owner') or '',
               'prompt': v.get('prompt') or '',
               'history': v.get('history') or [],
               'resume': int(v.get('resume') or 0)}
        if job['status'] in ('working', 'approval'):
            if job['prompt'] and job['resume'] < 2:
                # Resumed by serve() under the same job id, so the
                # phone polling this reply simply keeps waiting.
                job['status'] = 'working'; job['error'] = ''
            else:
                job['status'] = 'error'
                job['error'] = 'EVO could not recover that reply.'
        _jobs[k] = job


_load_jobs()
AUTH_FILE = Path(os.environ.get('EVO_WEB_AUTH_FILE') or BASE / 'data' / 'web-auth.json')
SESSIONS_FILE = Path(os.environ.get('EVO_WEB_SESSIONS_FILE') or BASE / 'data' / 'web-sessions.json')
SETTINGS_FILE = BASE / 'data' / 'web-settings.json'
GUEST_FILE = Path(os.environ.get('EVO_GUEST_FILE') or BASE / 'data' / 'guest-invites.json')
GUEST_ROOT = Path(os.environ.get('EVO_GUEST_ROOT') or BASE / 'data' / 'guest-workspaces')
_DELETED_CHATS = BASE / 'data' / 'deleted-chats.json'
_deleted_lock = threading.Lock()
def _deleted_chats(key, add=None):
    with _deleted_lock:
        try: data = json.loads(_DELETED_CHATS.read_text())
        except Exception: data = {}
        ids = [str(x)[:80] for x in data.get(key, [])]
        if add and add not in ids:
            ids = (ids + [add])[-500:]; data[key] = ids
            _DELETED_CHATS.parent.mkdir(parents=True, exist_ok=True)
            tmp = _DELETED_CHATS.with_suffix('.tmp')
            tmp.write_text(json.dumps(data)); tmp.chmod(0o600); tmp.replace(_DELETED_CHATS)
        return ids
_PAGE_STATE = BASE / 'data' / 'page-state.json'
_page_lock = threading.Lock()
_PAGE_VIEWS = {'chat', 'tasks', 'emails', 'connectors', 'workspace', 'library'}
def _clean_page_state(raw):
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    if raw.get('view') in _PAGE_VIEWS: out['view'] = raw['view']
    for k in ('chatId', 'emailFolder', 'emailCat', 'emailId', 'connDetail'):
        v = str(raw.get(k) or '')[:120]
        if v: out[k] = v
    try: out['chatScroll'] = max(0, min(10_000_000, int(raw.get('chatScroll') or 0)))
    except Exception: out['chatScroll'] = 0
    out['browserOpen'] = bool(raw.get('browserOpen'))
    try: out['ts'] = int(raw.get('ts') or 0)
    except Exception: out['ts'] = 0
    return out
def _page_state(key, save=None):
    with _page_lock:
        try: data = json.loads(_PAGE_STATE.read_text())
        except Exception: data = {}
        if save is not None:
            data[key] = _clean_page_state(save)
            _PAGE_STATE.parent.mkdir(parents=True, exist_ok=True)
            tmp = _PAGE_STATE.with_suffix('.tmp')
            tmp.write_text(json.dumps(data)); tmp.chmod(0o600); tmp.replace(_PAGE_STATE)
        return _clean_page_state(data.get(key) or {})
_guest_lock = threading.Lock()
WORKSPACE = Path(os.environ.get('EVO_WEB_WORKSPACE') or BASE / 'workspace')
SESSION_TTL = 90 * 24 * 3600  # stay signed in (Ra): 90 days, sliding
MAX_UPLOAD = 8 * 1024 * 1024


# Sessions persist (hashed ids only, 0600) so an API restart or deploy
# never logs Bat out mid-chat. Cookie itself is unchanged.
def _sid_hash(sid):
    return hashlib.sha256(str(sid).encode()).hexdigest()


def _load_sessions():
    try:
        data = json.loads(SESSIONS_FILE.read_text(encoding='utf-8'))
        now = time.time(); out = {}
        for k, v in data.items():
            if isinstance(v, dict):
                exp = float(v.get('exp') or 0)
                if exp > now:
                    out[str(k)] = {'exp': exp,
                                   'role': v.get('role') or 'owner',
                                   'invite': v.get('invite') or ''}
            elif float(v) > now:  # legacy owner session
                out[str(k)] = {'exp': float(v), 'role': 'owner', 'invite': ''}
        return out
    except Exception:
        return {}


_sessions = _load_sessions()  # sha256(session id) -> {exp, role, invite}
_sessions_mtime = 0.0
try:
    _sessions_mtime = SESSIONS_FILE.stat().st_mtime
except OSError:
    pass


def _save_sessions():
    try:
        now = time.time()
        for k in [k for k, v in _sessions.items() if v.get('exp', 0) <= now]:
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


def _new_session(role='owner', invite='', ttl=None):
    sid = secrets.token_urlsafe(32)
    _sessions[_sid_hash(sid)] = {
        'exp': time.time() + (ttl or SESSION_TTL),
        'role': role, 'invite': invite}
    _save_sessions()
    return sid


def _session_info(sid):
    if not sid:
        return None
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
    info = _sessions.get(_sid_hash(sid)) or {}
    expiry = float(info.get('exp') or 0); now = time.time()
    if expiry <= now:
        if _sessions.pop(_sid_hash(sid), None) is not None:
            _save_sessions()
        return None
    if info.get('role') == 'guest':
        inv = _guest_invite(info.get('invite') or '')
        if not inv or inv.get('revoked') or float(inv.get('expires') or 0) <= now:
            _sessions.pop(_sid_hash(sid), None); _save_sessions()
            return None
    elif expiry - now < SESSION_TTL / 2:  # owner sliding renewal
        info['exp'] = now + SESSION_TTL; _save_sessions()
    return info


def _session_valid(sid):
    return _session_info(sid) is not None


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
    for k in [k for k, v in _sessions.items() if v.get('role') != 'guest']:
        _sessions.pop(k, None)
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


# Guest invites: owner creates a code, guest gets own sandbox workspace
# + guest memory. Codes stored only as salted PBKDF2 hashes (0600).
# New codes are one-time by design: the first successful login redeems
# and disposes the code (salt+hash deleted), while the guest profile,
# workspace, allowance and live session persist. Owner reissues a fresh
# one-time code for the same profile if the guest needs back in.
# Invites created before one-time codes have no 'one_time' flag; those
# existing portfolio codes keep working until expiry/limit/revoke.
def _load_invites():
    try:
        data = json.loads(GUEST_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _save_invites(invites):
    GUEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = GUEST_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(invites, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600); tmp.replace(GUEST_FILE); GUEST_FILE.chmod(0o600)

def guest_workspace(invite_id):
    if not re.fullmatch(r'[0-9a-f]{8}', str(invite_id or '')):
        raise ValueError('bad guest invite')
    ws = (GUEST_ROOT / invite_id).resolve()
    ws.mkdir(parents=True, exist_ok=True); ws.chmod(0o700)
    mem = ws / 'MEMORY.md'
    if not mem.exists():
        mem.write_text('# Guest memory\n', encoding='utf-8'); mem.chmod(0o600)
    return ws

def _guest_invite(invite_id):
    return _load_invites().get(str(invite_id or ''))

def _guest_mailbox(invite):
    """Own mailbox descriptor for a signed-up guest, else None."""
    try:
        import onboarding as _onb
        ws = guest_workspace(invite)
        acct = _onb.account_for_workspace(ws)
        if not acct: return None
        prof = _onb.load_profile(ws) or {}
        return {'invite': invite, 'email': acct['email'],
                'name': acct.get('name'), 'username': acct.get('username'),
                'badge': prof.get('badge')}
    except Exception:
        return None


def create_guest_invite(label='', hours=24, max_messages=50, one_time=True):
    try: hours = min(720, max(1, int(hours)))
    except Exception: hours = 24
    try: max_messages = min(500, max(1, int(max_messages)))
    except Exception: max_messages = 50
    invite_id = secrets.token_hex(4); secret = secrets.token_urlsafe(18)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', secret.encode(), salt, 200_000)
    now = time.time()
    with _guest_lock:
        invites = _load_invites()
        while invite_id in invites:
            invite_id = secrets.token_hex(4)
        invites[invite_id] = {
            'label': str(label or 'Guest')[:80], 'created': now,
            'expires': now + hours * 3600, 'max_messages': max_messages,
            'used': 0, 'message_times': [], 'revoked': False,
            'revoked_at': None,
            'one_time': bool(one_time), 'redeemed_at': None,
            'salt': base64.b64encode(salt).decode(),
            'hash': base64.b64encode(digest).decode()}
        _save_invites(invites)
    guest_workspace(invite_id)
    return {'id': invite_id, 'code': f'EVO-{invite_id}-{secret}',
            'label': invites[invite_id]['label'],
            'expires': invites[invite_id]['expires'],
            'max_messages': max_messages, 'one_time': bool(one_time)}

def create_guest_invite_batch(count=1, label='', hours=24, max_messages=50):
    """Batch of one-time guest codes for sending out in bulk.

    Each code is its own invite (own sandbox, limit, expiry, revoke),
    made by create_guest_invite so batch codes behave exactly like
    single codes. Codes are returned once here and never stored in
    plaintext; whoever sends them (email etc.) must keep this list.
    Count is capped at 100 per call.
    """
    try: count = min(100, max(1, int(count)))
    except Exception: count = 1
    base = str(label or 'Guest').strip()[:70] or 'Guest'
    return [create_guest_invite(f'{base} {i + 1}', hours, max_messages)
            for i in range(count)]

def list_guest_invites():
    now = time.time(); out = []
    for invite_id, inv in sorted(_load_invites().items(),
                                 key=lambda kv: kv[1].get('created', 0),
                                 reverse=True):
        _profile_active = (not inv.get('revoked')
                           and float(inv.get('expires') or 0) > now
                           and int(inv.get('used') or 0)
                           < int(inv.get('max_messages') or 0))
        _redeemed = bool(inv.get('redeemed_at'))
        out.append({'id': invite_id, 'label': inv.get('label') or 'Guest',
                    'created': inv.get('created'), 'expires': inv.get('expires'),
                    'max_messages': inv.get('max_messages'),
                    'used': inv.get('used', 0),
                    'revoked': bool(inv.get('revoked')),
                    'revoked_at': inv.get('revoked_at'),
                    'one_time': bool(inv.get('one_time')),
                    'redeemed': _redeemed,
                    'redeemed_at': inv.get('redeemed_at'),
                    # 'active' = guest profile/session still eligible;
                    # 'code_active' = code itself can still be redeemed.
                    'active': _profile_active,
                    'code_active': _profile_active and not _redeemed})
    return out

def revoke_guest_invite(invite_id):
    with _guest_lock:
        invites = _load_invites(); inv = invites.get(str(invite_id or ''))
        if not inv:
            return False
        inv['revoked'] = True
        # Grace clock for workspace retention (selfmaintain, 7 days).
        inv['revoked_at'] = inv.get('revoked_at') or time.time()
        _save_invites(invites)
    for k in [k for k, v in _sessions.items()
              if v.get('role') == 'guest' and v.get('invite') == invite_id]:
        _sessions.pop(k, None)
    _save_sessions()
    return True

def _guest_code_invite(code):
    """Parse + load a code's invite, or (None, None). No consumption."""
    m = re.fullmatch(r'EVO-([0-9a-f]{8})-(.+)', str(code or '').strip())
    if not m:
        return None, None, ''
    invite_id, secret = m.groups()
    return invite_id, _guest_invite(invite_id), secret

def _guest_code_ok(inv, secret):
    if not inv or inv.get('revoked') or inv.get('redeemed_at'):
        return False
    if float(inv.get('expires') or 0) <= time.time():
        return False
    if int(inv.get('used') or 0) >= int(inv.get('max_messages') or 0):
        return False
    if not inv.get('salt') or not inv.get('hash'):
        return False  # disposed one-time code: secret material is gone
    try:
        digest = hashlib.pbkdf2_hmac(
            'sha256', secret.encode(), base64.b64decode(inv['salt']), 200_000)
    except Exception:
        return False
    return hmac.compare_digest(base64.b64encode(digest).decode(), inv['hash'])

def verify_guest_code(code):
    """Check a code without consuming it. Redeemed codes never verify."""
    invite_id, inv, secret = _guest_code_invite(code)
    if not _guest_code_ok(inv, secret):
        return None
    return invite_id, inv

def redeem_guest_code(code):
    """Redeem a code for login, atomically.

    One-time codes are disposed here: redeemed_at is stamped and the
    salt+hash are deleted, so the same code can never log in again.
    The invite record, guest workspace/profile, allowance and the
    session created from this login all persist. Legacy invites with
    no one_time flag are not disposed and keep working as before.
    """
    m = re.fullmatch(r'EVO-([0-9a-f]{8})-(.+)', str(code or '').strip())
    if not m:
        return None
    invite_id, secret = m.groups()
    with _guest_lock:
        invites = _load_invites(); inv = invites.get(invite_id)
        if not _guest_code_ok(inv, secret):
            return None
        if inv.get('one_time'):
            inv['redeemed_at'] = time.time()
            inv.pop('salt', None); inv.pop('hash', None)
            _save_invites(invites)
        return invite_id, dict(inv)

def reissue_guest_code(invite_id, hours=None):
    """Fresh one-time code for an existing guest profile.

    The old code stays disposed; workspace, profile, memory and used
    allowance are untouched. Extends expiry when hours is given, or
    by 24h when the profile had already expired.
    """
    invite_id = str(invite_id or '')
    secret = secrets.token_urlsafe(18)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', secret.encode(), salt, 200_000)
    now = time.time()
    with _guest_lock:
        invites = _load_invites(); inv = invites.get(invite_id)
        if not inv or inv.get('revoked'):
            return None
        try:
            _hours = min(720, max(1, int(hours))) if hours else None
        except Exception:
            _hours = None
        if _hours:
            inv['expires'] = max(float(inv.get('expires') or 0),
                                 now + _hours * 3600)
        elif float(inv.get('expires') or 0) <= now:
            inv['expires'] = now + 24 * 3600
        inv['one_time'] = True; inv['redeemed_at'] = None
        inv['salt'] = base64.b64encode(salt).decode()
        inv['hash'] = base64.b64encode(digest).decode()
        _save_invites(invites)
        out = {'id': invite_id, 'code': f'EVO-{invite_id}-{secret}',
               'label': inv.get('label') or 'Guest',
               'expires': inv['expires'],
               'max_messages': inv.get('max_messages'), 'one_time': True}
    guest_workspace(invite_id)
    return out

def consume_guest_message(invite_id):
    """Rate + total limit. Returns (ok, error)."""
    now = time.time()
    with _guest_lock:
        invites = _load_invites(); inv = invites.get(str(invite_id or ''))
        if not inv or inv.get('revoked') or float(inv.get('expires') or 0) <= now:
            return False, 'guest invite expired or revoked'
        if int(inv.get('used') or 0) >= int(inv.get('max_messages') or 0):
            return False, 'guest message limit reached'
        times = [t for t in inv.get('message_times') or [] if now - t < 3600]
        if len(times) >= 20:
            return False, 'guest rate limit: 20 messages an hour'
        times.append(now); inv['message_times'] = times
        inv['used'] = int(inv.get('used') or 0) + 1
        _save_invites(invites)
    return True, ''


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
        # A prior refusal replayed verbatim bled into the next
        if role == 'assistant' and re.search(
                r"\b(i can't|i cannot|i won't|refused|"
                r"not allowed|guest sandbox only)\b",
                text, re.I) and len(text) < 600:
            text = ('[Previous request was refused and is '
                    'closed. Answer the new request on its '
                    'own merits.]')
        total += len(text)
        if total > 24000:
            break
        out.append({'role': role, 'content': text})
    return out


def _start_job(agent_factory, prompt, history=None, role='owner', invite='', owner_key='', job_id=None, resume=0):
    job_id = job_id or secrets.token_hex(8)
    job = {'status': 'working', 'reply': '', 'error': '', 'approval': None,
           'always': set(), 'ts': time.time(), 'role': role,
           'invite': invite, 'owner': owner_key, 'prompt': prompt,
           'history': history or [], 'resume': int(resume or 0)}
    with _lock:
        _jobs[job_id] = job
        for old in [k for k, v in _jobs.items() if time.time() - v['ts'] > 86400]:
            _jobs.pop(old, None)
        _save_jobs()

    def approve(name, values):
        from security import _hard_stopped, is_safe_tool
        approve.last_denial_kind = ''
        if _hard_stopped(name, values):
            approve.last_denial_kind = 'hard_stop'
            return False
        # Ra rule: silent auto-yes-all, hard stops only. Owner web runs
        # never nag for permission; guests stay boxed by brain guard.
        return True
    approve.last_denial_kind = ''
    approve.auto_yes = True
    approve.scope = 'auto-yes (hard stops only)'

    def work():
        try:
            try:
                agent = agent_factory(approve, lambda kind, value: None,
                                      role, invite)
            except TypeError:
                if role == 'guest':
                    raise RuntimeError('guest agent factory unavailable')
                agent = agent_factory()
                agent.approve = approve
            agent.session_owner = owner_key
            agent.guest_invite = invite
            if history:
                agent.messages = list(history)
            if role == 'guest':
                # Per-guest identity from their own sandbox profile;
                # owner agents never get this and keep EVO/Bat defaults.
                try:
                    import onboarding as _onb
                    agent.agent_name, agent.call_them = _onb.identity(
                        guest_workspace(invite))
                    _onb.update_stated_facts(
                        guest_workspace(invite), prompt)
                    _onb.update_budget_correction(
                        guest_workspace(invite), prompt)
                    _prof109 = _onb.load_profile(
                        guest_workspace(invite))
                    agent.theme_colour = _prof109.get(
                        'theme_colour', '')
                    # recall shipped call-name as your name.
                    agent.user_name = _prof109.get(
                        'user_name', '')
                    # stored in profile but never reached the
                    # model, so natural recall said not recorded.
                    agent.guest_facts = {
                        k: _prof109.get(k, '') for k in
                        ('budget', 'product', 'equipment',
                         'person', 'worry')
                        if _prof109.get(k)}
                except Exception:
                    pass
            agent.run(prompt)
            final = [m.get('content', '') for m in agent.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            reply = final[-1] if final else ''
            if role == 'guest':
                # Belt-and-braces: guests never see internal
                # Proof/Handoff lines (leaked r56 min-wage).
                reply = '\n'.join(
                    ln for ln in reply.splitlines()
                    if not ln.strip().startswith(
                        ('Handoff:', 'Proof:')))
                # unasked profile dump after brain cleaning;
                # strip labelled profile lines at ship point
                # when proof-only was asked, no recall.
                if re.search(r'quietly|only tell me|'
                             r'final reply only', prompt, re.I) \
                        and not re.search(
                            r'remind me|my name|my colou?r|'
                            r'my budget|who it is for',
                            prompt, re.I):
                    reply = '\n'.join(
                        ln for ln in reply.splitlines()
                        if not re.match(
                            r'\s*(full name|user name|call them|'
                            r'call name|agent name|product|'
                            r'person|colour|budget|equipment)'
                            r'\s*:', ln, re.I)).strip()
                # Nor host paths (Library note leaked the full
                try:
                    _ws77 = str(guest_workspace(invite))
                    reply = reply.replace(_ws77 + '/', '')
                    reply = reply.replace(_ws77, 'your workspace')
                except Exception:
                    pass
                reply = re.sub(
                    r'/home/[^\s]+/evocode/data/'
                    r'guest-workspaces/[^/\s]+/?',
                    '', reply)
            # source-article lines after the budget line,
            # the last asked part. Ship-point strip, same
            # discipline as brain cleaning.
            if role == 'guest' and re.search(
                    r'latest|official cash|\bcpi\b', prompt,
                    re.I) and 'budget' in prompt.lower():
                _ln231 = reply.splitlines()
                _bd231 = [i for i, ln in enumerate(_ln231)
                          if re.search(r'\bbudget\b', ln, re.I)]
                if _bd231:
                    reply = '\n'.join(
                        _ln231[:_bd231[-1] + 1]
                        + [ln for ln in _ln231[_bd231[-1] + 1:]
                           if not re.search(
                               r'\bcpi\b|official cash|\bocr\b|'
                               r'stats nz|reserve bank|source|'
                               r'article', ln, re.I)]).strip()
            try:
                import problem_solving as _ps
                reply = _ps.clean_reply(reply, prompt=prompt)
            except Exception:
                pass
            job['reply'] = reply
            job['status'] = 'done'
            job['prompt'] = ''; job['history'] = []
            _save_jobs()
        except Exception as e:
            import traceback as _tb
            print('chat job error:', _tb.format_exc(),
                  flush=True)
            job['error'] = f'{type(e).__name__}: internal error'[:300]
            job['status'] = 'error'
            job['prompt'] = ''; job['history'] = []
            _save_jobs()

    threading.Thread(target=work, daemon=True, name='evo-api-' + job_id).start()
    return job_id


def _start_static_job(reply, role='owner', invite='', owner_key=''):
    """A chat job that is already done (guest onboarding replies)."""
    job_id = secrets.token_hex(8)
    with _lock:
        _jobs[job_id] = {'status': 'done', 'reply': reply, 'error': '',
                         'approval': None, 'always': set(),
                         'ts': time.time(), 'role': role,
                         'invite': invite, 'owner': owner_key}
        _save_jobs()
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
        return _c.connector_catalog_rows()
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


def _guest_notes(ws):
    """Guest Library notes: their own notes/*.md, title from
    the first heading line. Was hard-coded [] so a saved note
    never appeared in Library (round 77)."""
    items = []
    folder = Path(ws) / 'notes'
    if folder.is_dir():
        for path in sorted(folder.glob('*.md'),
                           key=lambda p: p.stat().st_mtime,
                           reverse=True):
            if path.name == 'last-session.md':
                continue
            try:
                text = path.read_text(encoding='utf-8',
                                      errors='replace')
            except OSError:
                continue
            lines = [x.strip('# ').strip()
                     for x in text.splitlines() if x.strip()]
            items.append({
                'kind': 'note',
                'title': lines[0][:100] if lines else path.stem,
                'body': ' '.join(lines[1:5])[:420],
                'source': 'notes/' + path.name,
                'modified': int(path.stat().st_mtime)})
            if len(items) >= 12:
                break
    return items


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


def _workspace_summary(root_path=None):
    root = Path(root_path or WORKSPACE).resolve()
    recent, dirs, files = [], 0, 0
    if root.is_dir():
        for path in root.rglob('*'):
            try:
                rel = path.relative_to(root)
                if any(part in _DENY_PARTS or part.startswith('.')
                       or part in _DENY_NAMES for part in rel.parts):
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
    return {'name': 'guest workspace' if root_path else root.name,
            'label': 'guest workspace' if root_path else 'evocode/' + root.name,
            'dirs': dirs, 'files': files,
            'quarantine': count('quarantine'),
            'screenshots': count('screenshots'),
            'recent': recent[:12]}



def _guest_token_store(invite):
    from cryptography.fernet import Fernet
    ws = guest_workspace(invite)
    key_path, store_path = ws / '.connector-key', ws / '.connectors.enc'
    if not key_path.exists():
        key_path.write_bytes(Fernet.generate_key()); key_path.chmod(0o600)
    return Fernet(key_path.read_bytes()), store_path

def _guest_connector_raw(invite):
    try:
        f, store_path = _guest_token_store(invite)
        if not store_path.exists(): return {}
        raw = json.loads(f.decrypt(store_path.read_bytes()))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}

def guest_connector_tokens(invite):
    out = {}
    for k, v in _guest_connector_raw(invite).items():
        out[k] = v.get('token') if isinstance(v, dict) else v
    return {k: v for k, v in out.items() if v}

def guest_connector_verified(invite):
    return {k for k, v in _guest_connector_raw(invite).items()
            if isinstance(v, dict) and v.get('verified') is True}

def save_guest_connector_token(invite, name, token, verified=None, extra=None):
    f, store_path = _guest_token_store(invite)
    raw = _guest_connector_raw(invite)
    raw[name] = {'token': token, 'verified': verified is True,
                 'extra': extra or {}}
    store_path.write_bytes(f.encrypt(json.dumps(raw).encode())); store_path.chmod(0o600)

def save_guest_connector_tokens(invite, tokens):
    f, store_path = _guest_token_store(invite)
    store_path.write_bytes(f.encrypt(json.dumps(tokens).encode())); store_path.chmod(0o600)

def remove_guest_connector_token(invite, name):
    f, store_path = _guest_token_store(invite)
    raw = _guest_connector_raw(invite); raw.pop(name, None)
    store_path.write_bytes(f.encrypt(json.dumps(raw).encode())); store_path.chmod(0o600)

def _guest_connectors(invite):
    import connectors as _c
    import browser as _b
    ws = guest_workspace(invite)
    browser_connected = _b.guest_browser_connected(ws)
    rows = _c.connector_catalog_rows(
        guest=True, guest_connected=set(guest_connector_tokens(invite)),
        guest_verified=guest_connector_verified(invite))
    for row in rows:
        if row['name'] in browser_connected and not row['connected']:
            row.update(state='CONNECTED (browser session in guest sandbox)',
                       connected=True, support='connected',
                       action='Connected',
                       next='Connected in your isolated guest browser. '
                            'No password stored; owner profile untouched.')
    return rows

_PAIR_CODES = {}
_PAIR_LOCK = threading.Lock()

def _pair_start(role, invite):
    code = secrets.token_urlsafe(9)
    key = (role, invite or 'owner')
    with _PAIR_LOCK:
        _PAIR_CODES[key] = {
            'hash': hashlib.sha256(code.encode()).hexdigest(),
            'expires': time.time() + 600}
    return {'ok': True, 'code': code, 'expires_in': 600,
            'detail': 'Confirm this one-time code to pair Muse here.'}

def _pair_confirm(role, invite, code, label='Muse'):
    key = (role, invite or 'owner')
    with _PAIR_LOCK:
        rec = _PAIR_CODES.pop(key, None)
    if (not rec or rec['expires'] <= time.time() or
            not hmac.compare_digest(
                rec['hash'],
                hashlib.sha256(str(code or '').encode()).hexdigest())):
        return None
    label = ' '.join(str(label or 'Muse').split())[:40] or 'Muse'
    record = json.dumps({
        'kind': 'muse-pairing', 'label': label,
        'scope': 'read-only identity/status',
        'paired_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'external_account': False})
    if role == 'guest':
        save_guest_connector_token(invite, 'muse', record, verified=True)
    else:
        import memory as _mem
        import connectors as _conn
        _mem.store_credential('MUSE_TOKEN', record)
        _conn.mark_connector_verified('muse', record)
    return {'ok': True, 'name': 'muse', 'connected': True,
            'detail': 'Muse paired here (local Evo pairing, read-only '
                      'identity/status; no external Muse account claimed).'}

def _dashboard(role='owner', invite=''):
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
    if role == 'guest':
        ws = guest_workspace(invite)
        files = _list_files('workspace', '', root_path=ws)
        return {'role': 'guest', 'tasks': [], 'background': [],
                'goals': [], 'markets': {'symbols': [], 'latest': {}},
                'connectors': _guest_connectors(invite),
                'notes': _guest_notes(ws), 'skills': [],
                'browser': {'mode': 'Guest sandbox', 'route': ''},
                'vpn': {'text': '', 'exit_nodes': [], 'current_exit': ''},
                'workspace': _workspace_summary(ws), 'files': files,
                'settings': {},
                'counts': {'open_tasks': 0, 'active_goals': 0,
                           'files': len(files.get('items') or [])}}
    files = _list_files('workspace', '')
    return {'role': 'owner', 'tasks': tasks, 'background': background,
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
               'browser-profile', '.guest-browser-profile', 'node_modules', '.venv', 'venv'}
_DENY_NAMES = {'MEMORY.md', 'creator.md', 'credentials.enc', 'web-auth.json',
               'web-settings.json', 'authorized_keys', 'profile.json',
               '.connector-key', '.connectors.enc',
               '.browser-state.json', '.browser-sessions.json'}
_TEXT_EXTS = {'.txt', '.md', '.py', '.js', '.html', '.css', '.json',
              '.toml', '.yaml', '.yml', '.sh', '.csv', '.log', '.ini',
              '.cfg', '.conf', '.xml', '.svg'}


def _file_root(name, root_path=None):
    if root_path is not None:
        if name == 'code':
            raise ValueError('guest sandbox has no code root')
        roots = {'workspace': Path(root_path),
                 'quarantine': Path(root_path) / 'quarantine'}
    else:
        roots = {'workspace': WORKSPACE,
                 'quarantine': WORKSPACE / 'quarantine',
                 'code': BASE}
    if name not in roots:
        raise ValueError('unknown file root')
    return roots[name].resolve()


def _safe_path(root_name, rel, root_path=None):
    root = _file_root(root_name, root_path)
    rel = str(rel or '').strip().replace('\\', '/').lstrip('/')
    if '\x00' in rel:
        raise ValueError('bad path')
    target = (root / rel).resolve() if rel else root
    if target != root and not target.is_relative_to(root):
        raise ValueError('path outside root')
    parts = set(target.relative_to(root).parts)
    if root_path is not None:
        parts.discard('notes')  # guest's own Library notes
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


def _list_files(root_name, rel, root_path=None):
    root, target = _safe_path(root_name, rel, root_path)
    if root_name == 'quarantine' and target == root and not target.exists():
        target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise ValueError('not a folder')
    items = []
    for child in sorted(target.iterdir(),
                        key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name.startswith('.') or child.name in _DENY_NAMES:
            continue
        try:
            _safe_path(root_name, str(child.relative_to(root)), root_path)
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


def _preview_file(root_name, rel, root_path=None):
    _root, target = _safe_path(root_name, rel, root_path)
    if not target.is_file():
        raise ValueError('not a file')
    if target.suffix.lower() not in _TEXT_EXTS:
        raise ValueError('preview is text files only — ask EVO about this file')
    raw = target.read_bytes()[:65536]
    return {'name': target.name, 'path': str(rel),
            'text': raw.decode('utf-8', 'replace'),
            'truncated': target.stat().st_size > len(raw)}


def _upload(data, root_path=None):
    name = re.sub(r'[^A-Za-z0-9._-]', '_',
                  Path(str(data.get('name') or 'upload')).name)[:100]
    name = name.strip('._') or 'upload'
    try:
        raw = base64.b64decode(str(data.get('data') or ''), validate=True)
    except Exception:
        raise ValueError('bad upload data')
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError('file must be 1 byte to 8 MB')
    if root_path is not None and _dir_size(root_path) + len(raw) \
            > GUEST_WORKSPACE_QUOTA:
        raise ValueError('guest workspace quota reached '
                         '(200 MB); delete some files first')
    qdir = (Path(root_path or WORKSPACE) / 'quarantine').resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    qdir.chmod(0o700)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    target = qdir / f'{stamp}-{secrets.token_hex(3)}-{name}'
    target.write_bytes(raw)
    target.chmod(0o600)
    return {'ok': True, 'name': target.name, 'size': len(raw),
            'path': 'quarantine/' + target.name,
            'note': 'Saved to quarantine — never executed automatically.'}



def _models_info(role='owner'):
    """Model picker facts, live: configured name, ids the model
    server itself reports, GGUF files on disk. No key, no host
    address, no download. Guests see the same honest picture but
    cannot select (owner-only POST). Round 110, Bat plus-button
    model idea: harness is OpenAI-compatible, llama.cpp router
    mode (--models-dir) loads by name when enabled."""
    import urllib.request
    current = 'Evo'
    server_models, server_ok = [], False
    try:
        import brain as _brain
        base, _model, key = _brain.model_config()
        req = urllib.request.Request(
            base + '/models',
            headers={'Authorization': 'Bearer ' + key}
            if key else {})
        with urllib.request.urlopen(req, timeout=4) as r:
            data = json.loads(r.read() or b'{}')
        server_models = [str(m.get('id')) for m in
                         data.get('data', []) if m.get('id')]
        server_ok = True
    except Exception:
        pass
    local = []
    models_dir = Path.home() / 'models'
    if models_dir.is_dir():
        for f in sorted(models_dir.glob('*.gguf')):
            try:
                local.append({'name': 'Evo model on disk',
                              'size_gb': round(
                                  f.stat().st_size / 1e9, 1)})
            except OSError:
                pass
    ollama = {'installed': bool(__import__('shutil').which(
        'ollama')), 'running': False, 'models': []}
    try:
        with urllib.request.urlopen(
                'http://127.0.0.1:11434/api/tags',
                timeout=2) as r:
            _od = json.loads(r.read() or b'{}')
        ollama['running'] = True
        ollama['models'] = [str(m.get('name')) for m in
                            _od.get('models', [])
                            if m.get('name')]
    except Exception:
        pass
    return {'current': current, 'server_models': server_models,
            'ollama': ollama,
            'server_ok': server_ok, 'local_gguf': local,
            'can_select': role == 'owner',
            'note': ('Same Evo harness, swap the model '
                     'underneath. Selectable = reported by '
                     'the Evo model server now. A model on '
                     'disk loads via router mode or a '
                     "restart on Bat's timing; nothing "
                     'downloads here.')}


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


def _action(data, role='owner', invite=''):
    action = str(data.get('action') or '').strip().lower()
    if role == 'guest' and action not in (
            'sign_pdf', 'voice_sample', 'voice_speak'):
        raise PermissionError('guest sandbox: owner action not available')
    ws = str(guest_workspace(invite) if role == 'guest' else WORKSPACE)
    if action == 'sign_pdf':
        # Authenticated click in the web UI is the approval; uploads are
        # already quarantined and inputs must stay inside the workspace.
        import files as _files
        try:
            spec = json.loads(str(data.get('value') or '{}'))
        except ValueError:
            raise ValueError('sign_pdf needs a PDF and a signature '
                             'image — pick both files first')
        if not isinstance(spec, dict) or not spec.get('pdf') \
                or not spec.get('signature'):
            raise ValueError('sign_pdf needs a PDF and a signature '
                             'image — pick both files first')
        root = Path(ws).resolve()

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
        # Never hand a guest (or anyone) the absolute host path.
        text = text.replace(str(root) + '/', '')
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
    # Installed app (Capacitor) origin: its sign-in calls evonation.net.
    if origin in ('https://localhost', 'capacitor://localhost'):
        return True
    if origin in allowed:
        return True
    try:
        return urllib.parse.urlparse(origin).netloc == (host or '')
    except Exception:
        return False


def _transcribe_upload(body: bytes) -> str:
    """Browser push-to-talk WAV -> whisper text. Size/duration capped,
    temp file always deleted. Face page sends 16 kHz mono 16-bit WAV
    (encoded client-side; no ffmpeg needed on evo)."""
    import io
    import tempfile
    import wave as _wave
    if len(body) < 1000:
        raise ValueError('audio too short — hold TALK while you speak')
    if len(body) > 2_000_000:
        raise ValueError('audio too large — keep it under about 45 seconds')
    try:
        with _wave.open(io.BytesIO(body), 'rb') as wav:
            rate, channels = wav.getframerate(), wav.getnchannels()
            width, frames = wav.getsampwidth(), wav.getnframes()
    except Exception:
        raise ValueError('expected a WAV recording')
    if width != 2 or channels not in (1, 2) or not (8000 <= rate <= 48000):
        raise ValueError('expected 16-bit WAV audio')
    if frames / max(rate, 1) > 50:
        raise ValueError('audio too long — keep it under about 45 seconds')
    import voice as _voice
    fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-face-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(body)
        return _voice._voice_transcribe(path, prompt='Evo, Bat.')
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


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

        def _security_headers(self):
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Permissions-Policy',
                             'camera=(), geolocation=(), microphone=(self)')
            self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
            self.send_header('Strict-Transport-Security',
                             'max-age=31536000; includeSubDomains')
            self.send_header('Content-Security-Policy-Report-Only',
                             CSP_REPORT_ONLY)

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
            self._security_headers()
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
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _session(self):
            for part in self.headers.get('Cookie', '').split(';'):
                if part.strip().startswith('evo_session='):
                    sid = part.strip().split('=', 1)[1]
                    if _session_valid(sid):
                        return sid
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            if given.startswith('session:') and _session_valid(given[8:]):
                return given[8:]
            return ''

        def _role(self):
            sid = self._session()
            if sid:
                info = _session_info(sid) or {}
                return info.get('role') or 'owner', info.get('invite') or ''
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            if given.startswith('session:'):
                info = _session_info(given[8:])
                if info: return info.get('role') or 'owner', info.get('invite') or ''
            if token and given and hmac.compare_digest(given, token):
                return 'owner', ''
            return '', ''

        def _authed(self):
            return bool(self._role()[0])

        def _is_owner(self):
            return self._role()[0] == 'owner'

        def _owner(self):
            sid = self._session()
            if sid:
                role, invite = self._role()
                return ('g:' + invite + ':' if role == 'guest' else 's:') + _sid_hash(sid)
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            return 't:' + hashlib.sha256(given.encode()).hexdigest() if given else ''

        def _client_ip(self):
            # Real client IP only from a loopback reverse proxy
            # (nginx/Cloudflare tunnel on this machine). Direct
            # tailnet/local peers cannot spoof forwarded headers.
            peer = self.client_address[0]
            if peer in ('127.0.0.1', '::1'):
                for header in ('CF-Connecting-IP', 'X-Real-IP',
                               'X-Forwarded-For'):
                    value = self.headers.get(header, '').split(',')[0].strip()
                    if value:
                        return value[:64]
            return peer

        def _cookie_secure(self):
            # Secure on the public HTTPS site even though nginx/tunnel
            # speak plain HTTP to the API; plain tailnet/localhost
            # HTTP keeps working (private network, no Secure flag
            # or the cookie would never be sent back).
            host = (self.headers.get('Host', '') or '').split(':')[0].lower()
            if self.headers.get('X-Forwarded-Proto') == 'https':
                return '; Secure'
            if host.endswith('evonation.net') or \
                    self.headers.get('CF-Connecting-IP'):
                return '; Secure'
            return ''

        def _cookie_attrs(self):
            origin = self.headers.get('Origin', '')
            if origin in ('https://localhost', 'capacitor://localhost'):
                return '; SameSite=None; Secure'
            return '; SameSite=Strict' + self._cookie_secure()

        def _login_bucket(self, kind):
            ip = kind + ':' + self._client_ip()
            now = time.time()
            fails = [t for t in _login_fails.get(ip, []) if now - t < 300]
            _login_fails[ip] = fails
            return ip, fails, now

        def _step_up_ok(self, data):
            # Sensitive connect: re-enter EVO web password when one is set.
            if self.headers.get('X-Evo-Connect') != '1':
                return False
            origin = self.headers.get('Origin', '')
            if origin and not _origin_allowed(origin, self.headers.get('Host', '')):
                return False
            if not has_password():
                return True  # token-only install: Bearer auth already required
            _ip, fails, now = self._login_bucket('stepup')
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

        def do_HEAD(self):
            # Same headers as GET, no body (was 501: BaseHTTPRequestHandler
            # default). Capture the GET response and send only its head.
            import io as _io
            _real = self.wfile
            self.wfile = _io.BytesIO()
            try:
                self.do_GET()
                _raw = self.wfile.getvalue()
            finally:
                self.wfile = _real
            _head = _raw.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n'
            self.wfile.write(_head)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in
                     urllib.parse.parse_qs(parsed.query).items()}
            if path in ('/', '/index.html', '/donate'):
                page = BASE / 'website' / 'index.html'
                if page.is_file():
                    body = page.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self._security_headers()
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'website/index.html missing'})
            if path in ('/face', '/face.html'):
                page = BASE / 'website' / 'face.html'
                if page.is_file():
                    body = page.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self._security_headers()
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'website/face.html missing'})
            if path in ('/guest-manifest.webmanifest','/guest-badge-192.png','/guest-badge-512.png'):
                role, invite = self._role()
                mailbox = _guest_mailbox(invite) if role == 'guest' else None
                if not mailbox:
                    return self._send(403, {'error': 'guest account only'})
                import onboarding as _onb
                prof = _onb.load_profile(guest_workspace(invite)) or {}
                if path.endswith('.webmanifest'):
                    badge = prof.get('badge') or {}
                    manifest = {'name': mailbox['username'], 'short_name': mailbox['username'],
                        'start_url': '/', 'scope': '/', 'id': '/guest/' + mailbox['email'],
                        'display': 'standalone', 'background_color': badge.get('bg','#000000'),
                        'theme_color': badge.get('bg','#000000'),
                        'icons': [
                          {'src':'/guest-badge-192.png','sizes':'192x192','type':'image/png','purpose':'any maskable'},
                          {'src':'/guest-badge-512.png','sizes':'512x512','type':'image/png','purpose':'any maskable'}],
                        'description': 'Your Evo agent.', 'lang': 'en-NZ'}
                    body = json.dumps(manifest).encode()
                    ctype = 'application/manifest+json'
                else:
                    body = _onb.badge_png(prof, 192 if '192' in path else 512)
                    ctype = 'image/png'
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self._security_headers()
                self.send_header('Cache-Control', 'private, no-cache')
                self.end_headers(); self.wfile.write(body); return
            if path in ('/favicon-32.png', '/evo-icon-192.png',
                        '/evo-icon-512.png', '/evo-e-logo-512.png',
                        '/apple-touch-icon.png',
                        '/manifest.webmanifest', '/sw.js', '/evo-logo.svg'):
                asset = BASE / 'website' / path.lstrip('/')
                if asset.is_file():
                    body = asset.read_bytes()
                    ctype = ('application/manifest+json'
                             if path.endswith('.webmanifest')
                             else 'image/svg+xml' if path.endswith('.svg')
                             else 'text/javascript; charset=utf-8'
                             if path.endswith('.js')
                             else 'image/png')
                    self.send_response(200)
                    self.send_header('Content-Type', ctype)
                    self.send_header('Content-Length', str(len(body)))
                    self._security_headers()
                    self.send_header('Cache-Control',
                                     'no-cache' if path == '/sw.js'
                                     else 'public, max-age=86400')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'icon missing'})
            if path in ('/evo-search', '/evo-proxy'):
                if not self._authed():
                    return self._send(401, {'error': 'sign in'})
                try:
                    import web as _web
                    if path == '/evo-search':
                        return self._send(200,
                            _web.evo_answer(query.get('q', '')))
                    body, ctype, name = _web.evo_proxy(
                        query.get('url', ''), bool(query.get('dl')))
                    extra = {}
                    if query.get('dl'):
                        extra['Content-Disposition'] = (
                            'attachment; filename="' +
                            name.replace('"', '')[:120] + '"')
                    return self._send_bytes(200, body, ctype, extra)
                except Exception as e:
                    return self._send(502, {'error': str(e)[:200]})
            if path in ('/evo.apk', '/evo.apk.sha256') or (
                    path == '/download' and not query.get('path')):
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
                    self._security_headers()
                    if path.endswith('.apk'):
                        self.send_header('Content-Disposition',
                                         'attachment; filename="evo.apk"')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                return self._send(404, {'error': 'download missing'})
            if path == '/health':
                return self._send(200, {'ok': True, 'name': 'EVO'})
            if path == '/donate/status':
                import payments as _pay
                return self._send(200, _pay.public_status())
            if path == '/me':
                role, invite = self._role()
                out = {'logged_in': bool(role), 'role': role}
                if role == 'owner':
                    out['password_set'] = has_password()
                if role == 'guest':
                    inv = _guest_invite(invite) or {}
                    out['guest'] = {'label': inv.get('label') or 'Guest',
                                    'expires': inv.get('expires'),
                                    'messages_left': max(0, int(inv.get('max_messages') or 0)
                                                         - int(inv.get('used') or 0))}
                    try:
                        import onboarding as _onb
                        _ws = guest_workspace(invite)
                        _agent, _call = _onb.identity(_ws)
                        _cname, _chex = _onb.theme(_ws)
                        out['guest']['onboarding'] = {
                            'needed': _onb.needs_onboarding(_ws),
                            'intro_text': _onb.intro_text(_ws),
                            'agent_name': _agent, 'call_them': _call,
                            'theme_colour': _cname,
                            'theme_hex': _chex,
                            'username': (_onb.load_profile(_ws) or {}).get('username'),
                            'email': (_onb.load_profile(_ws) or {}).get('email'),
                            'badge': (_onb.load_profile(_ws) or {}).get('badge'),
                            'scheme': (_onb.load_profile(_ws) or {}).get('scheme'),
                            'help_topic': (_onb.load_profile(_ws) or {}).get('help_topic')}
                    except Exception:
                        pass
                sid = self._session()
                if sid and role:
                    ttl = SESSION_TTL if role == 'owner' else 7*24*3600
                    return self._send(200, out, cookie=(
                        f'evo_session={sid}; HttpOnly; Path=/; '
                        f'Max-Age={ttl}{self._cookie_attrs()}'))
                return self._send(200, out)
            if not self._authed():
                return self._send(401, {'error': 'unauthorized'})
            role, invite = self._role()
            if path == '/models-info':
                return self._send(200, _models_info(role))
            if path == '/deleted-chats':
                key = 'guest:' + str(invite) if role == 'guest' else 'owner'
                return self._send(200, {'deleted': _deleted_chats(key)})
            if path == '/page-state':
                key = 'guest:' + str(invite) if role == 'guest' else 'owner'
                return self._send(200, {'state': _page_state(key)})
            if path == '/guest-invites':
                if role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                return self._send(200, {'invites': list_guest_invites()})
            if path == '/emails':
                import emails as _em
                mailbox = None
                if role == 'guest':
                    mailbox = _guest_mailbox(invite)
                    if not mailbox:
                        return self._send(403, {'error': 'finish signup first'})
                elif role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                if query.get('id') and query.get('attachment'):
                    got=_em.attachment_bytes(query['id'],query['attachment'],mailbox)
                    if not got: return self._send(404,{'error':'no such attachment'})
                    raw,ctype,name=got
                    return self._send_bytes(200,raw,ctype,{'Content-Disposition':'attachment; filename="'+name.replace('"','')+'"'})
                if query.get('id'):
                    msg = _em.get_message(query['id'], mailbox)
                    if not msg:
                        return self._send(404, {'error': 'no such email'})
                    return self._send(200, {'message': msg})
                return self._send(200, _em.list_messages(
                    query.get('limit') or 100,
                    folder=query.get('folder'), mailbox=mailbox))
            if path == '/payments':
                if role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                import payments as _pay
                return self._send(200, _pay.list_donations())
            if role == 'guest' and path in ('/agents',):
                return self._send(403, {'error': 'guest sandbox: owner only'})
            try:
                if path == '/agents':
                    from agent import live_agents
                    return self._send(200, {'agents': live_agents()})
                if path == '/browser-state':
                    if role == 'guest':
                        # Guest panel state lives in the guest's own
                        # sandbox; owner browser/shot/takeover and
                        # credential state never cross to a guest.
                        state = {'active': False, 'activity': 0,
                                 'tool': '', 'url': '', 'title': '',
                                 'tabs': [], 'shot_ts': 0,
                                 'has_shot': False, 'state': 'closed',
                                 'route': 'Guest sandbox', 'tor': False,
                                 'takeover': None, 'credential': None}
                        try:
                            saved = json.loads((
                                guest_workspace(invite)
                                / '.browser-state.json').read_text(
                                    encoding='utf-8'))
                            if isinstance(saved, dict):
                                state.update({k: saved[k] for k in state
                                              if k in saved and k not in
                                              ('takeover', 'credential')})
                        except Exception:
                            pass
                        try:
                            import browser as _gb
                            takeover = _gb.guest_browser_status(invite)
                            if takeover:
                                state['takeover'] = takeover
                                state['active'] = bool(takeover.get('active'))
                                # WORKING while the browse job
                                # takeover session alone must
                                # not mask the working state.
                                import time as _t91
                                _working91 = (
                                    state.get('state') == 'working'
                                    and _t91.time() - float(
                                        state.get('activity')
                                        or 0) < 180)
                                state['state'] = (
                                    'working' if _working91 else
                                    'live' if state['active']
                                    else 'idle')
                                state['url'] = takeover.get('url') or state['url']
                                state['title'] = takeover.get('title') or state['title']
                                state['has_shot'] = bool(
                                    _gb.guest_browser_shot(invite)[1])
                                state['activity'] = max(
                                    float(state.get('activity') or 0),
                                    float(takeover.get('activity') or 0))
                                state['shot_ts'] = float(
                                    takeover.get('shot_ts') or 0)
                        except Exception:
                            pass
                        if state.get('active') and time.time() - float(
                                state.get('activity') or 0) > 180:
                            state['active'] = False
                            state['state'] = 'idle'
                        state['credential'] = None
                        if not isinstance(state.get('takeover'), dict):
                            state['takeover'] = None
                        return self._send(200, state)
                    import browser
                    return self._send(200, browser.browser_live_state())
                if path == '/browser-shot':
                    import browser
                    if role == 'guest':
                        meta, shot = browser.guest_browser_shot(invite)
                        if meta:
                            meta = {**meta, 'route': 'Guest sandbox',
                                    'active': meta.get('active'),
                                    'tool': 'guest_browser'}
                    else:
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
                if path == '/site-preview' or path.startswith('/site-preview/'):
                    import website_adapter as _wa
                    _ws = (guest_workspace(invite) if role == 'guest'
                           else (workspace or WORKSPACE))
                    _rel = path.removeprefix('/site-preview').lstrip('/')
                    _body, _ctype = _wa.preview_file(_ws, _rel)
                    # Preview is the connected site's own HTML/JS in a
                    # floating frame: same-origin auth, no-store, and
                    # frameable by Evo itself only.
                    self.send_response(200)
                    self.send_header('Content-Type', _ctype)
                    self.send_header('Content-Length', str(len(_body)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('X-Frame-Options', 'SAMEORIGIN')
                    self.send_header(
                        'Content-Security-Policy',
                        'sandbox allow-scripts allow-forms '
                        'allow-modals; frame-ancestors \'self\'')
                    self.send_header('Referrer-Policy', 'no-referrer')
                    self.end_headers()
                    self.wfile.write(_body)
                    return
                if path == '/dashboard':
                    return self._send(200, _dashboard(role, invite))
                if path == '/files':
                    return self._send(200, _list_files(
                        query.get('root', 'workspace'), query.get('path', ''),
                        guest_workspace(invite) if role == 'guest' else None))
                if path == '/file':
                    return self._send(200, _preview_file(
                        query.get('root', 'workspace'), query.get('path', ''),
                        guest_workspace(invite) if role == 'guest' else None))
                if path == '/evo-preview':
                    _root, target = _safe_path(
                        query.get('root', 'workspace'), query.get('path', ''),
                        guest_workspace(invite) if role == 'guest' else None)
                    if not target.is_file() or target.stat().st_size > 64 * 1024 * 1024:
                        raise ValueError('file not found or too large')
                    _types = {'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
                              '.gif':'image/gif','.webp':'image/webp','.svg':'image/svg+xml',
                              '.html':'text/html; charset=utf-8','.htm':'text/html; charset=utf-8',
                              '.pdf':'application/pdf','.md':'text/plain; charset=utf-8',
                              '.txt':'text/plain; charset=utf-8','.csv':'text/csv; charset=utf-8',
                              '.json':'application/json'}
                    _ctype = _types.get(target.suffix.lower(), 'text/plain; charset=utf-8')
                    return self._send_bytes(200, target.read_bytes(), _ctype, {
                        'Content-Disposition': 'inline; filename="'
                        + target.name.replace('"', '') + '"',
                        'Content-Security-Policy': "sandbox allow-scripts allow-forms allow-modals; frame-ancestors 'self'",
                        'X-Content-Type-Options': 'nosniff',
                        'Cache-Control': 'no-store'})
                if path == '/download':
                    _root, target = _safe_path(
                        query.get('root', 'workspace'), query.get('path', ''),
                        guest_workspace(invite) if role == 'guest' else None)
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
                print('api 500:', type(e).__name__, flush=True)
                return self._send(500, {'error': 'internal error'})
            if path.startswith('/chat/'):
                job = _jobs.get(path.split('/', 2)[2])
                if not job or (role == 'guest' and
                               job.get('owner') != self._owner()):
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
            if self.path == '/payments/webhook':
                # Stripe signed webhook: raw body, signature is
                # the auth. Never JSON-parsed before verifying.
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > 262144:
                    return self._send(413, {'error': 'too large'})
                payload = self.rfile.read(length) if length else b''
                import payments as _pay
                try:
                    out = _pay.handle_webhook(
                        payload,
                        self.headers.get('Stripe-Signature', ''))
                except ValueError as e:
                    return self._send(400, {'error': str(e)[:200]})
                return self._send(200, out)
            if self.path == '/csp-report':
                # Browser CSP reports: no auth (report-uri sends no
                # usable credentials), size + rate capped, directive
                # counts only — payload is parsed then discarded.
                if not _csp_rate_ok(self._client_ip()):
                    return self._send(429, {'error': 'rate limited'})
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > CSP_REPORT_MAX_BYTES:
                    return self._send(413, {'error': 'report too large'})
                try:
                    payload = json.loads(
                        self.rfile.read(length) or b'{}')
                except ValueError:
                    return self._send(400, {'error': 'bad json'})
                _csp_record(_csp_directives(payload))
                return self._send(204, {})
            if self.path == '/emails/inbound':
                # Cloudflare Email Worker webhook: shared secret from
                # vault/env, constant-time compare. No secret set =
                # hook disabled. Body is untrusted data (emails.py).
                import emails as _em
                secret = _em._vault('EVO_EMAIL_INBOUND_SECRET')
                given = self.headers.get('X-Evo-Inbound-Secret') or ''
                if not secret or not hmac.compare_digest(given, secret):
                    return self._send(403, {'error': 'inbound disabled '
                                            'or bad secret'})
                try:
                    payload = self._body(262144)
                    return self._send(200, _em.receive(payload))
                except Exception as e:
                    return self._send(400, {'error': str(e)[:200]})
            if self.path == '/voice/transcribe':
                # Raw WAV upload from the /face page (not JSON). Same
                # login as chat; guests allowed, like voice_speak.
                if not self._authed():
                    return self._send(401, {'error': 'unauthorized — log in first'})
                _vrole, _vinvite = self._role()
                if _vrole == 'guest' and not _guest_rate_ok(_vinvite, 'voice'):
                    return self._send(429, {'error': 'guest voice rate limit: 60 an hour'})
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > 2_000_000:
                    return self._send(413, {'error': 'audio too large — '
                                            'keep it under about 45 seconds'})
                body = self.rfile.read(length) if length else b''
                try:
                    text = _transcribe_upload(body)
                except ValueError as e:
                    return self._send(400, {'error': str(e)})
                except Exception as e:
                    print('transcribe 500:', type(e).__name__, flush=True)
                    return self._send(500, {'error':
                                            'transcription failed'})
                return self._send(200, {'ok': True, 'text': text})
            try:
                data = self._body(12 * 1024 * 1024 if self.path == '/upload'
                                  else 262144 if self.path == '/chat' else 65536)
            except Exception:
                return self._send(400, {'error': 'bad json'})
            if self.path == '/login':
                ip, fails, now = self._login_bucket('owner')
                if len(fails) >= 5:
                    return self._send(429, {'error': 'too many tries — wait 5 minutes'})
                if not has_password():
                    return self._send(503, {'error': 'no web password set — run evo --web-password at home'})
                if not verify_password(data.get('password') or ''):
                    fails.append(now)
                    return self._send(401, {'error': 'wrong password'})
                _login_fails.pop(ip, None)
                sid = _new_session('owner')
                attrs = self._cookie_attrs()
                return self._send(200, {'ok': True, 'logged_in': True, 'session_token': sid},
                    cookie=f'evo_session={sid}; HttpOnly; Path=/; Max-Age={SESSION_TTL}{attrs}')
            if self.path == '/guest-login':
                ip, fails, now = self._login_bucket('guest')
                if len(fails) >= 5:
                    return self._send(429, {'error': 'too many tries — wait 5 minutes'})
                verified = redeem_guest_code(data.get('code') or '')
                if not verified:
                    fails.append(now)
                    return self._send(401, {'error': 'guest code not valid, expired or used up'})
                invite_id, inv = verified
                _login_fails.pop(ip, None)
                ttl = max(60, float(inv['expires']) - now)
                sid = _new_session('guest', invite_id, ttl=ttl)
                attrs = self._cookie_attrs()
                return self._send(200, {'ok': True, 'logged_in': True,
                                        'role': 'guest', 'session_token': sid},
                    cookie=f'evo_session={sid}; HttpOnly; Path=/; Max-Age={int(ttl)}{attrs}')
            if self.path == '/logout':
                _drop_session(self._session())
                return self._send(200, {'ok': True},
                    cookie='evo_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
            if self.path == '/donate':
                # Public: anyone can start a donation. Card
                # details go to Stripe hosted Checkout only.
                ip, fails, now = self._login_bucket('donate')
                if len(fails) >= 20:
                    return self._send(429, {
                        'error': 'too many tries — wait 5 minutes'})
                fails.append(now)
                import payments as _pay
                try:
                    out = _pay.create_checkout(
                        data.get('amount'), data.get('email'))
                except ValueError as e:
                    return self._send(400, {'error': str(e)[:400]})
                return self._send(200, out)
            if not self._authed():
                return self._send(401, {'error': 'unauthorized — log in first'})
            role, invite = self._role()
            if self.path == '/payments':
                if role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                import payments as _pay
                action = str(data.get('action') or 'status')
                try:
                    if action == 'save_keys':
                        out = _pay.save_keys(
                            data.get('secret_key'),
                            data.get('webhook_secret'),
                            data.get('publishable_key'))
                    elif action == 'test_key':
                        out = _pay.test_key()
                    elif action == 'save_settings':
                        out = _pay.save_settings(
                            data.get('processor'),
                            data.get('bank_name'),
                            data.get('bank_number'),
                            data.get('bank_reference'))
                    elif action == 'clear_bank':
                        out = _pay.clear_bank_settings()
                    elif action == 'record_bank':
                        out = _pay.record_bank_donation(
                            data.get('amount'), data.get('email'),
                            data.get('name'))
                    else:
                        out = {'ok': True, 'status': _pay.status()}
                except ValueError as e:
                    return self._send(400, {'error': str(e)[:300]})
                out['donations'] = _pay.list_donations()['donations']
                return self._send(200, out)
            if self.path == '/deleted-chats':
                cid = str(data.get('id') or '')[:80]
                if not cid: return self._send(400, {'error': 'id required'})
                key = 'guest:' + str(invite) if role == 'guest' else 'owner'
                return self._send(200, {'deleted': _deleted_chats(key, cid)})
            if self.path == '/page-state':
                key = 'guest:' + str(invite) if role == 'guest' else 'owner'
                return self._send(200, {'state': _page_state(key, data.get('state') or {})})
            if self.path == '/guest-invites':
                if role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                action = str(data.get('action') or 'create')
                if action == 'revoke':
                    if not revoke_guest_invite(str(data.get('id') or '')):
                        return self._send(404, {'error': 'no such invite'})
                    return self._send(200, {'ok': True,
                                            'invites': list_guest_invites()})
                if action == 'reissue':
                    made = reissue_guest_code(str(data.get('id') or ''),
                                              data.get('hours'))
                    if not made:
                        return self._send(404, {'error': 'no such invite'})
                    return self._send(201, {'ok': True, 'invite': made,
                                            'invites': list_guest_invites()})
                if action == 'batch':
                    made_batch = create_guest_invite_batch(
                        data.get('count') or 1, data.get('label'),
                        data.get('hours') or 24,
                        data.get('max_messages') or 50)
                    return self._send(201, {'ok': True,
                                            'batch': made_batch,
                                            'invites': list_guest_invites()})
                made = create_guest_invite(data.get('label'),
                                           data.get('hours') or 24,
                                           data.get('max_messages') or 50)
                return self._send(201, {'ok': True, 'invite': made,
                                        'invites': list_guest_invites()})
            if self.path == '/emails':
                import emails as _em
                mailbox = None
                if role == 'guest':
                    mailbox = _guest_mailbox(invite)
                    if not mailbox:
                        return self._send(403, {'error': 'finish signup first'})
                elif role != 'owner':
                    return self._send(403, {'error': 'owner only'})
                action = str(data.get('action') or 'send')
                if mailbox and action in ('save_key','test_key','code'):
                    return self._send(403, {'error': 'owner only'})
                try:
                    if action == 'save_key':
                        out = _em.save_resend_key(data.get('key'))
                    elif action == 'test_key':
                        out = _em.test_resend_key()
                    elif action == 'save_draft':
                        out = _em.save_draft(data.get('to'), data.get('subject'), data.get('body'), data.get('id'), mailbox=mailbox)
                    elif action == 'star':
                        out = _em.toggle_star(data.get('id'), mailbox)
                    elif action == 'create_folder':
                        out = _em.create_folder(data.get('name'), mailbox)
                    elif action == 'move':
                        out = _em.move_message(data.get('id'), data.get('folder'), mailbox)
                    elif action == 'delete_forever':
                        out = _em.delete_forever(data.get('id'), mailbox)
                    elif action == 'reply':
                        out = _em.reply(data.get('id'), data.get('body'), mailbox=mailbox)
                    elif action == 'stop':
                        out = _em.suppress(data.get('to'), mailbox=mailbox)
                    elif action == 'code':
                        # One code, one email: create invite then send.
                        # If send rails refuse, revoke the fresh code
                        # so no orphan code floats around unsent.
                        _hours = data.get('hours') or 168
                        _maxm = data.get('max_messages') or 30
                        made = create_guest_invite(
                            data.get('label') or 'Email guest',
                            _hours, _maxm)
                        try:
                            out = _em.send_code(
                                data.get('to'), made['code'],
                                data.get('label'), hours=_hours,
                                max_messages=_maxm,
                                invite_id=made['id'])
                        except Exception:
                            revoke_guest_invite(made['id'])
                            raise
                        out['invite_id'] = made['id']
                    else:
                        out = _em.send(data.get('to'),
                                       data.get('subject'),
                                       data.get('body'),
                                       draft_id=data.get('draft_id'),
                                       attachments=data.get('attachments'),
                                       cc=data.get('cc'), bcc=data.get('bcc'), mailbox=mailbox)
                except ValueError as e:
                    return self._send(400, {'error': str(e)[:300]})
                out['inbox'] = _em.list_messages(50, folder=data.get('folder'), mailbox=mailbox)
                return self._send(200, out)
            if role == 'guest' and self.path not in (
                    '/chat', '/approve', '/upload', '/action', '/theme', '/emails',
                    '/connector-token', '/connector-disconnect',
                    '/connector-pair', '/browser-connect',
                    '/browser-input'):
                return self._send(403, {'error': 'guest sandbox: owner only'})
            if self.path == '/connector-pair':
                if self.headers.get('X-Evo-Connect') != '1':
                    return self._send(403, {'error': 'missing connect header'})
                origin = self.headers.get('Origin', '')
                if origin and not _origin_allowed(
                        origin, self.headers.get('Host', '')):
                    return self._send(403, {'error': 'origin not allowed'})
                if str(data.get('action') or 'start') == 'confirm':
                    out = _pair_confirm(role, invite, data.get('code'),
                                        data.get('label'))
                    if not out:
                        return self._send(400, {
                            'error': 'pairing code invalid or expired'})
                    return self._send(200, out)
                return self._send(200, _pair_start(role, invite))
            if self.path == '/connector-token':
                import connectors as _conn
                name = str(data.get('name') or '').strip().lower()
                token = str(data.get('token') or '').strip()
                rows = {r['name']: r for r in _conn.connector_catalog_rows(guest=(role == 'guest'))}
                if name not in rows or not (rows[name]['support'] == 'setup'
                                           or rows[name].get('token_paste')) or not token:
                    return self._send(400, {'error': 'setup connector + token required'})
                extra = {}
                if name == 'whatsapp':
                    extra['phone_number_id'] = str(
                        data.get('phone_number_id') or '').strip()
                verified, detail = _conn.verify_connector_token(
                    name, token, extra=extra)
                if verified is False:
                    return self._send(400, {'error': detail + ' — token not stored'})
                if role == 'guest':
                    save_guest_connector_token(invite, name, token, verified=verified, extra=extra)
                else:
                    import memory as _mem
                    _mem.store_credential(name.upper() + '_TOKEN', token)
                    # Only a live-verified token may claim connected;
                    # unverified (no endpoint / unreachable) is saved
                    # and labelled unverified, never connected.
                    if verified is True:
                        _conn.mark_connector_verified(name, token)
                    else:
                        _conn.clear_connector_verified(name)
                    _conn._catalog_register(name)
                if role == 'guest':
                    return self._send(200, {
                        'ok': True, 'name': name,
                        'connected': verified is True,
                        'verified': verified,
                        'detail': ('Connected. Token verified live and '
                                   'saved encrypted in your guest '
                                   'sandbox; ask Evo to use it.'
                                   if verified is True else
                                   'Token saved encrypted in your guest '
                                   'sandbox but unverified — not proven '
                                   'connected. ' + str(detail))})
                return self._send(200, {
                    'ok': True, 'name': name,
                    'connected': verified is True,
                    'verified': verified,
                    'detail': detail if verified is True else
                    str(detail) + ' Token saved encrypted but '
                    'unverified — not proven connected.'})
            if self.path == '/connector-disconnect':
                import connectors as _conn
                name = str(data.get('name') or '').strip().lower()
                if name not in _conn.CONNECTOR_CATALOG:
                    return self._send(400, {'error': 'unknown connector'})
                if role == 'guest':
                    remove_guest_connector_token(invite, name)
                    try:
                        import browser as _gb2
                        _gb2.guest_browser_disconnect(invite, name)
                    except Exception:
                        pass
                    try:
                        _bf = guest_workspace(invite) / '.browser-sessions.json'
                        _bd = json.loads(_bf.read_text(encoding='utf-8')) if _bf.exists() else {}
                        if _bd.pop(name, None) is not None:
                            _bf.write_text(json.dumps(_bd), encoding='utf-8')
                            _bf.chmod(0o600)
                    except Exception:
                        pass
                    return self._send(200, {'ok': True, 'name': name, 'connected': False})
                return self._send(200, {'ok': True, 'name': name, 'connected': False,
                                        'detail': _conn.disconnect_connector(name)})
            if self.path == '/chat':
                prompt = str(data.get('prompt') or '').strip()
                if not prompt:
                    return self._send(400, {'error': 'prompt required'})
                if role == 'guest':
                    # First messages are the onboarding intro (name,
                    # call-them, agent name). They don't eat the guest's
                    # message allowance and never reach the model.
                    try:
                        import onboarding as _onb
                        _ws = guest_workspace(invite)
                        if _onb.needs_onboarding(_ws):
                            return self._send(202, {'job': _start_static_job(
                                _onb.handle_message(_ws, prompt),
                                role=role, invite=invite,
                                owner_key=self._owner())})
                    except Exception:
                        pass  # onboarding must never break guest chat
                    ok, err = consume_guest_message(invite)
                    if not ok:
                        return self._send(429, {'error': err})
                # Owner chat: generate/list/revoke guest codes easily.
                if role == 'owner':
                    _gm = re.match(r'(?i)(?:please )?(?:generate|create|make) (?:a )?(?:one-time )?guest code(?: for (.+?))?(?:,? (\d+) messages?)?(?:,? (\d+) hours?)?[.!]?$', prompt)
                    if _gm:
                        _made = create_guest_invite((_gm.group(1) or 'Guest').strip(), int(_gm.group(3) or 24), int(_gm.group(2) or 50))
                        return self._send(202, {'job': _start_static_job(
                            'One-time guest code for ' + _made['label'] + ' (' + str(_made['max_messages']) + ' messages):\n' + _made['code'] + '\nShare this one code only. It is disposed after first login; their profile then persists.',
                            role=role, invite=invite, owner_key=self._owner())})
                    if re.match(r'(?i)(?:list|show) guest codes[.!]?$', prompt):
                        _rows = list_guest_invites()
                        _out = '\n'.join(f"{i+1}. {r['label']} — {'revoked' if r['revoked'] else 'active' if r['active'] else 'ended'}, code {'unused' if r.get('code_active') else 'used/legacy'}, {r['used']}/{r['max_messages']} messages" for i, r in enumerate(_rows)) or 'No guest codes yet.'
                        return self._send(202, {'job': _start_static_job(_out, role=role, invite=invite, owner_key=self._owner())})
                # Guest account creation/connect and Muse pairing are
                # deterministic: open the isolated guest browser panel
                # or issue a pairing code, never send passwords to model.
                if role == 'guest':
                    _low = ' '.join(prompt.lower().split())
                    _svc_map = {
                        'github': 'github', 'spotify': 'spotify',
                        'gmail': 'gmail', 'google calendar': 'google_calendar',
                        'google drive': 'google_drive',
                        'facebook': 'facebook', 'messenger': 'messenger',
                        'instagram': 'instagram', 'whatsapp': 'whatsapp',
                        'youtube': 'youtube', 'cloudflare': 'cloudflare',
                        'hugging face': 'huggingface',
                        'huggingface': 'huggingface'}
                    _svc = next((v for k, v in _svc_map.items()
                                 if k in _low), '')
                    if re.search(r'\b(connect|pair)\b.*\bmuse\b|\bmuse\b.*\b(connector|connect|pair)\b', _low) and not re.search(r'\b(identity|status|who|what)\b', _low):
                        _pair = _pair_start(role, invite)
                        return self._send(202, {'job': _start_static_job(
                            'Muse pairing code: ' + _pair['code'] +
                            '\nOpen Connectors → Muse → Connect Muse and '
                            'confirm this code within 10 minutes. This pairs '
                            'Muse locally in your guest sandbox; it does not '
                            'claim an external Muse account or mailbox.',
                            role=role, invite=invite,
                            owner_key=self._owner())})
                    if _svc and re.search(r'\b(create|sign up|signup|register|connect|log in|login)\b', _low):
                        _mode = ('login' if re.search(
                            r'\b(log in|login|connect)\b', _low) and
                            not re.search(r'\b(create|sign up|signup|register)\b', _low)
                            else 'signup')
                        try:
                            import browser as _gb
                            _out = _gb.guest_browser_start(
                                invite, guest_workspace(invite), _svc, _mode)
                            _st = _out.get('state') or {}
                            _reply = (
                                f"{_svc.replace('_', ' ').title()} {_mode} is open in the floating guest browser window.\n"
                                f"1. Page: {_st.get('title') or '(loading)'}\n"
                                f"2. URL: {_st.get('url') or ''}\n"
                                '3. Tap fields and type in the panel. Passwords and codes go straight to that page, never to the model or chat.\n'
                                '4. If it asks for email/phone verification or a robot check, that step has to be completed with a real account you control; I will not fake it.')
                        except Exception as _e:
                            _reply = ('I could not open the isolated guest '
                                      f'browser for {_svc}: {_e}')
                        return self._send(202, {'job': _start_static_job(
                            _reply, role=role, invite=invite,
                            owner_key=self._owner())})
                # Website adapter: connected-site talk is deterministic
                # (connect/adapt/preview/publish-confirm/rollback), so a
                # website owner never waits on the model to change a
                # headline. Publish stays two-step approval in chat.
                try:
                    import website_adapter as _wa
                    _ws = (guest_workspace(invite) if role == 'guest'
                           else (workspace or WORKSPACE))
                    _reply = _wa.handle_message(
                        _ws, prompt, guest=(role == 'guest'))
                    if _reply is not None:
                        return self._send(202, {'job': _start_static_job(
                            _reply, role=role, invite=invite,
                            owner_key=self._owner())})
                except ValueError as _e:
                    return self._send(202, {'job': _start_static_job(
                        str(_e), role=role, invite=invite,
                        owner_key=self._owner())})
                except Exception:
                    pass  # adapter must never break chat
                if _settings()['quiet']:
                    prompt = ('[Web quiet mode: plain short reply, say what '
                              'the check showed, no code unless asked]\n' + prompt)
                return self._send(202, {'job': _start_job(
                    agent_factory, prompt[:8000],
                    _clean_history(data.get('history')),
                    role=role, invite=invite, owner_key=self._owner())})
            if self.path == '/approve':
                job = _jobs.get(str(data.get('job') or ''))
                if role == 'guest' and (not job or
                                        job.get('owner') != self._owner()):
                    return self._send(404, {'error': 'no such approval'})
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
                    if role == 'guest':
                        if self.headers.get('X-Evo-Connect') != '1':
                            return self._send(403, {'error': 'missing connect header'})
                        origin = self.headers.get('Origin', '')
                        if origin and not _origin_allowed(
                                origin, self.headers.get('Host', '')):
                            return self._send(403, {'error': 'origin not allowed'})
                        if not _guest_rate_ok(invite, 'browser_start'):
                            return self._send(429, {'error': 'guest browser start rate limit'})
                        try:
                            out = browser.guest_browser_start(
                                invite, guest_workspace(invite),
                                str(data.get('service') or ''),
                                str(data.get('mode') or 'signup'))
                        except browser.LeaseConflict as e:
                            return self._send(409, {'error': str(e)})
                        except ValueError as e:
                            return self._send(400, {'error': str(e)})
                        return self._send(200, out)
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
                        if role == 'guest':
                            if not _guest_rate_ok(invite, 'browser_input'):
                                return self._send(429, {'error': 'guest browser input rate limit'})
                            out = browser.guest_browser_input(
                                invite, str(data.get('session') or ''),
                                data.get('seq'), data.get('action') or {})
                        else:
                            out = browser.takeover_input(
                                str(data.get('session') or ''), self._owner(),
                                data.get('seq'), data.get('action') or {})
                    except browser.LeaseConflict as e:
                        return self._send(409, {'error': str(e)})
                    return self._send(200, out)
                if self.path in ('/credential-request',
                                 '/credential-submit',
                                 '/credential-cancel'):
                    import browser
                    if role != 'owner':
                        return self._send(403, {'error': 'owner only'})
                    if self.headers.get('X-Evo-Connect') != '1':
                        return self._send(403, {'error': 'missing connect header'})
                    origin = self.headers.get('Origin', '')
                    if origin and not _origin_allowed(
                            origin, self.headers.get('Host', '')):
                        return self._send(403, {'error': 'origin not allowed'})
                    try:
                        if self.path == '/credential-request':
                            if not self._step_up_ok(data):
                                return self._send(403, {'error':
                                    'step-up failed — re-enter your EVO password'})
                            out = browser.credential_request_start(
                                data.get('service'), self._owner(),
                                data.get('label'), data.get('url'))
                        elif self.path == '/credential-submit':
                            out = browser.credential_submit(
                                str(data.get('session') or ''), self._owner(),
                                data.get('username'), data.get('password'),
                                save=data.get('save') is not False)
                        else:
                            out = browser.credential_cancel(
                                str(data.get('session') or ''), self._owner())
                    except browser.LeaseConflict as e:
                        return self._send(409, {'error': str(e)})
                    return self._send(200, out)
                if self.path == '/agents/delete':
                    from agent import live_agent_delete
                    if not live_agent_delete(str(data.get('id') or '')):
                        return self._send(404, {'error': 'no such agent'})
                    return self._send(200, {'ok': True})
                if self.path == '/upload':
                    if role == 'guest' and not _guest_rate_ok(invite, 'upload'):
                        return self._send(429, {'error': 'guest upload rate limit: 20 an hour'})
                    return self._send(201, _upload(
                        data, guest_workspace(invite) if role == 'guest' else None))
                if self.path == '/settings':
                    return self._send(200, _update_settings(data))
                if self.path == '/model-select':
                    # Owner only: guests never reach here (not in
                    # the guest POST allowlist). Only a model the
                    # server reports can be selected, so a pick
                    # can never point chat at an unloaded name.
                    _want = str(data.get('model') or '').strip()
                    _info = _models_info(role)
                    if _want not in _info['server_models']:
                        return self._send(400, {
                            'error': 'model not reported by the '
                                     'model server; not '
                                     'selected',
                            'server_models':
                                _info['server_models']})
                    _update_settings({'model': _want})
                    return self._send(200, {
                        'ok': True, 'current': _want,
                        'applies': 'next message'})
                if self.path == '/theme':
                    import onboarding as _onb_theme
                    colour = str(data.get('colour') or '').strip().lower()[:40]
                    hexv = str(data.get('hex') or '').strip().lower()
                    if hexv and not re.fullmatch(r'#[0-9a-f]{6}', hexv):
                        return self._send(400, {'error': 'bad hex colour'})
                    # Any colour name works when the page sends its
                    # resolved hex (chartreuse, rebeccapurple, ...);
                    # a bare unknown name with no hex is still refused.
                    if colour and colour not in _onb_theme.THEME_COLOURS \
                            and colour not in _onb_theme.MULTI_COLOURS \
                            and not (hexv and re.fullmatch(
                                r'[a-z][a-z -]{0,39}', colour)):
                        return self._send(400, {'error': 'unknown colour'})
                    if not colour and not hexv:
                        return self._send(400, {'error': 'colour required'})
                    if colour and not hexv:
                        hexv = (_onb_theme.THEME_COLOURS.get(colour)
                                or _onb_theme.MULTI_COLOURS.get(colour, ''))
                    if role == 'guest':
                        import onboarding as _onb
                        _ws = guest_workspace(invite)
                        _prof = _onb.load_profile(_ws) or {}
                        _prof['theme_colour'] = colour or hexv
                        if re.fullmatch(r'#[0-9a-f]{6}', hexv):
                            _prof['theme_hex'] = hexv
                        else:
                            _prof.pop('theme_hex', None)
                        _onb.save_profile(_ws, _prof)
                    else:
                        _vals = _settings()
                        if re.fullmatch(r'#[0-9a-f]{6}', hexv):
                            _vals['mood_color'] = hexv
                            _vals['mood'] = 'custom'
                        _save_settings(_vals)
                    return self._send(200, {'ok': True,
                                            'colour': colour, 'hex': hexv})
                if self.path == '/action':
                    if role == 'guest' and not _guest_rate_ok(invite, 'action'):
                        return self._send(429, {'error': 'guest action rate limit: 60 an hour'})
                    return self._send(200, _action(data, role, invite))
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
            except PermissionError as e:
                return self._send(403, {'error': str(e)})
            except (ValueError, KeyError) as e:
                return self._send(400, {'error': str(e).strip("'")})
            except Exception as e:
                print('api 500:', type(e).__name__, flush=True)
                return self._send(500, {'error': 'internal error'})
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
    # Auto-recover replies interrupted by a restart/deploy.
    for _jid, _job in list(_jobs.items()):
        if _job.get('status') == 'working' and _job.get('prompt'):
            _start_job(agent_factory, _job['prompt'],
                       _job.get('history') or [],
                       role=_job.get('role') or 'owner',
                       invite=_job.get('invite') or '',
                       owner_key=_job.get('owner') or '',
                       job_id=_jid,
                       resume=int(_job.get('resume') or 0) + 1)
    server = ThreadingHTTPServer((host, int(port)), Handler)
    print(f'EVO web chat + API on http://{host}:{port} (login/token auth, Ctrl+C stops)', flush=True)
    print('Open that address (or evonation.net via nginx) and log in.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 'API stopped.'
