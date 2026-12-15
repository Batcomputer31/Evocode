"""EVO web chat + API. Login (Bat's own password) or token, never open.

GET  /                -> website/index.html (page itself holds no secrets)
GET  /health          -> {"ok": true, "name": "EVO"} (no auth, no data)
POST /login           -> {"password": "..."} sets HttpOnly session cookie
POST /logout          -> clears session
GET  /me              -> {"logged_in": bool, "password_set": bool}
POST /chat            -> {"job": id}   (session cookie or Bearer token)
GET  /chat/<id>       -> {"status": "working"|"approval"|"done"|"error", ...}
POST /approve         -> {"job": id, "approval": id, "allow": true|false|"always"}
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
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
_jobs = {}
_lock = threading.Lock()
_sessions = {}          # session id -> expiry epoch
_login_fails = {}       # client ip -> [fail epochs]
AUTH_FILE = BASE / 'data' / 'web-auth.json'
SESSION_TTL = 7 * 24 * 3600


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


def _start_job(agent_factory, prompt):
    job_id = secrets.token_hex(8)
    job = {'status': 'working', 'reply': '', 'error': '', 'approval': None,
           'always': set(), 'ts': time.time()}
    with _lock:
        _jobs[job_id] = job
        for old in [k for k, v in _jobs.items() if time.time() - v['ts'] > 3600]:
            _jobs.pop(old, None)

    def approve(name, values):
        from security import READ_ONLY_TOOLS, _hard_stopped
        if _hard_stopped(name, values):
            return False
        if name in READ_ONLY_TOOLS or name in job['always']:
            return True
        event = threading.Event()
        pending = {'id': secrets.token_hex(6), 'name': name,
                   'summary': _summary(name, values), 'event': event, 'allow': False}
        job['approval'] = pending
        job['status'] = 'approval'
        event.wait(timeout=300)  # no answer in 5 min = denied
        job['approval'] = None
        job['status'] = 'working'
        return bool(pending['allow'])

    def work():
        try:
            try:
                agent = agent_factory(approve, lambda kind, value: None)
            except TypeError:
                agent = agent_factory()
                agent.approve = approve
            agent.run(prompt)
            final = [m.get('content', '') for m in agent.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            job['reply'] = final[-1] if final else ''
            job['status'] = 'done'
        except Exception as e:
            job['error'] = f'{type(e).__name__}: {e}'[:300]
            job['status'] = 'error'

    threading.Thread(target=work, daemon=True, name='evo-api-' + job_id).start()
    return job_id


def serve(agent_factory, port=8765):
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
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            if cookie:
                self.send_header('Set-Cookie', cookie)
            self.end_headers()
            self.wfile.write(body)

        def _session(self):
            for part in self.headers.get('Cookie', '').split(';'):
                if part.strip().startswith('evo_session='):
                    sid = part.strip().split('=', 1)[1]
                    if _sessions.get(sid, 0) > time.time():
                        return sid
            return ''

        def _authed(self):
            if self._session():
                return True
            given = self.headers.get('Authorization', '').removeprefix('Bearer ').strip()
            return bool(token) and bool(given) and hmac.compare_digest(given, token)

        def _body(self):
            length = min(int(self.headers.get('Content-Length') or 0), 65536)
            return json.loads(self.rfile.read(length) or b'{}')

        def do_OPTIONS(self):
            self._send(204, {})

        def do_GET(self):
            if self.path in ('/', '/index.html'):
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
            if self.path == '/health':
                return self._send(200, {'ok': True, 'name': 'EVO'})
            if self.path == '/me':
                return self._send(200, {'logged_in': self._authed(),
                                        'password_set': has_password()})
            if not self._authed():
                return self._send(401, {'error': 'unauthorized'})
            if self.path.startswith('/chat/'):
                job = _jobs.get(self.path.split('/', 2)[2])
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
                data = self._body()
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
                sid = secrets.token_urlsafe(32)
                _sessions[sid] = now + SESSION_TTL
                secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
                return self._send(200, {'ok': True, 'logged_in': True},
                    cookie=f'evo_session={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}{secure}')
            if self.path == '/logout':
                _sessions.pop(self._session(), None)
                return self._send(200, {'ok': True},
                    cookie='evo_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
            if not self._authed():
                return self._send(401, {'error': 'unauthorized — log in first'})
            if self.path == '/chat':
                prompt = str(data.get('prompt') or '').strip()
                if not prompt:
                    return self._send(400, {'error': 'prompt required'})
                return self._send(202, {'job': _start_job(agent_factory, prompt[:8000])})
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
            return self._send(404, {'error': 'not found'})

    host = _bind_host()
    server = ThreadingHTTPServer((host, int(port)), Handler)
    print(f'EVO web chat + API on http://{host}:{port} (login/token auth, Ctrl+C stops)', flush=True)
    print('Open that address (or evonation.net via nginx) and log in.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 'API stopped.'
