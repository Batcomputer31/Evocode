"""EVO security: approval gate, hard stops, secret/SSRF guards, redaction."""
import ipaddress
import os
import re
import socket
import sys
import urllib.parse
import urllib.request

# Tools that never write/send/run/change state, whatever the args.
# Honest classification (audit): browser navigation mutates the live
# browser (tabs/history/cookies), notify pops UI on Bat's desktop,
# agent_board claim/post/release writes coordination state,
# market_check stores history + can alert, browser_screenshot and
# vision/audio read owner files -- none of those are read-only here;
# they are action-safe or approval-gated in ACTION_SAFE below.
READ_ONLY_TOOLS = {
    'web_search', 'read_webpage', 'system_info', 'read_memory', 'list_files',
    'read_file', 'find_files', 'search_in_files', 'browser_text',
    'browser_tabs', 'browser_search', 'browser_reader',
    'browser_summarize', 'browser_watch_check', 'browser_whereami',
    'vpn_status', 'process_output', 'list_tasks',
    'connector_status', 'connector_system', 'search_memory', 'search_code',
    'connector_catalog', 'connector_api', 'email_inbox', 'email_read', 'list_schedules',
    'goal_list', 'skill_list', 'skill_run', 'doctor',
    'market_patterns', 'background_list', 'background_status',
    'learn_lessons', 'eval_history', 'eval_gate', 'trace_search',
    'plugin_list', 'cache_stats', 'bluetooth_status', 'wifi_status',
    'caretaker_status',
}

# Action-safe: may run without an approval prompt, but NOT read-only.
# Central gate (brain.execute) requires approval for everything else,
# so a new tool is gated by default until classified here or above.
# Values: None = any args; set = allowed action/mode values;
# 'get' = http GET/HEAD to a public URL only (checked in brain).
ACTION_SAFE = {
    'browser_open': None, 'browser_back': None, 'browser_close': None,
    'browser_tab_open': None, 'browser_tab_switch': None,
    'browser_block_ads': {'status'}, 'browser_screenshot': None,
    'browser_screenshot_diff': None, 'notify': None,
    'agent_board': {'read'}, 'market_check': None,
    'vision_describe': None, 'audio_transcribe': None,
    'spawn_agent': None, 'http_request': 'get',
    'problem_solve': {'plan', 'check_reply', 'system_scan'},
    'routine': {'find', 'list'}, 'task_agent': {'status'},
    'website': {'status', 'inspect', 'preview', 'verify'},
    'browser_watch': {'list'}, 'tor_mode': {'status'},
    'browser_privacy': {'status'}, 'market_watch': {'list'},
}

def needs_approval(name: str, values: dict | None = None) -> bool:
    """True unless the tool/action is classified read-only/action-safe.
    Default-deny: unclassified (new) tools require approval."""
    values = values or {}
    if name in READ_ONLY_TOOLS:
        return False
    if name not in ACTION_SAFE:
        return True
    allowed = ACTION_SAFE[name]
    if allowed is None:
        return False
    if allowed == 'get':
        return str(values.get('method') or 'GET').upper() not in ('GET', 'HEAD')
    action = str(values.get('action') or values.get('mode') or '').strip().lower()
    if name == 'task_agent' and not action:
        action = 'status'
    if name == 'problem_solve' and not action:
        action = 'plan'
    if name == 'website' and not action:
        action = 'status'
    return action not in allowed

_SECRET_PATH = (r"\.config/evocode/env|\.ssh/(id_|authorized_keys)|authorized_keys|"
                r"credentials\.enc|/etc/shadow|\.aws/credentials|\.gnupg/|"
                r"(?<![\w.-])\.env(?!\.(?:example|sample|template)(?![\w-]))(?![\w-])")
_HARD_STOP = re.compile(
    r"(^|[;&|]\s*|\bthen\s+|\bdo\s+)(sudo|rm|rmdir|shred|dd|mkfs\w*|shutdown|reboot|halt|poweroff)\b"
    r"|\bfind\b[^;&|]*\s-(delete|exec\s+rm)\b"
    r"|\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(sh|bash|zsh|python3?)\b"
    r"|\bchmod\s+(-R\s+)?(777|a\+rwx)\b"
    r"|>\s*/dev/(sd|nvme|hd)\w*|\bdd\b[^;&|]*\bof=/dev/"
    r"|\bmv\b[^;&|]*\s/dev/null\s*($|[;&|])"
    r"|\bgit\s+(push\b[^;&|]*--force|reset\s+--hard|clean\s+-[a-z]*f)"
    r"|:\(\)\s*\{[^}]*\|[^}]*&[^}]*\}\s*;"
    r"|>\s*/etc/|\btee\s+(-a\s+)?/etc/"
    r"|ps\s+aux|/proc/[^\s]*/cmdline"
    r"|" + _SECRET_PATH, re.I)
_PY_DELETE = re.compile(
    r"\b(os\.(remove|unlink|rmdir|removedirs)|shutil\.rmtree|\.unlink\s*\(|\.rmdir\s*\()")

def _hard_stopped(name: str, values: dict) -> bool:
    blob = str(values.get('command') or values.get('code') or '')
    if not blob:
        return False
    if _HARD_STOP.search(blob):
        return True
    if (name == 'run_python' or re.search(r"\bpython3?\s+(-c|-)\b", blob)) and _PY_DELETE.search(blob):
        return True
    return False

def _approval_summary(name: str, values: dict) -> str:
    if name == 'write_file':
        return f"{values.get('path', '?')} ({len(str(values.get('content', '')))} chars)"
    if name == 'browser_type':
        return f"{values.get('target', '?')} ({len(str(values.get('text', '')))} chars typed)"
    parts = []
    for k, v in values.items():
        s = ' '.join(str(v).split())
        parts.append(f"{k}={s[:140]}{'...' if len(s) > 140 else ''}")
    return ' '.join(parts)[:200]

def _read_key(prompt: str = '') -> str:
    """One keypress, no Enter needed. Returns '' on EOF/Ctrl-C.
    Cbreak is set before the prompt prints, so a fast keypress can't
    be swallowed by the terminal mode switch."""
    try:
        import termios, tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            print(prompt, end='', flush=True)
            ch = os.read(fd, 1).decode('utf-8', 'replace')
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    except Exception:
        print(prompt, end='', flush=True)
        try:
            ch = sys.stdin.readline()[:1]
        except Exception:
            ch = ''
    if ch in ('\x03', '\x04'):
        ch = ''
    print(ch if ch else 'n', flush=True)
    return ch.lower()

def is_safe_tool(name: str, values: dict | None = None) -> bool:
    """Read-only / safe-coordination tools a Task Agent may use without
    re-asking. Anything that writes, sends, runs or changes state is
    NOT safe here and still goes through the parent approval scope."""
    # Child safe list == central classification, one source of truth.
    # problem_solve self_fix runs code (sandboxed) and record writes
    # memory: both approval-gated, including for Task Agents.
    return not needs_approval(name, values)

def child_approve(parent):
    """Approval scope inherited by a spawned Task Agent.

    Safe/read-only work runs without re-prompting (this is what broke
    non-terminal runs: stdin is not a tty, so every child prompt was
    auto-denied). Writes/commands/sends still go to the parent scope:
    --yes auto-approves, a terminal prompts Bat, the web UI asks Bat,
    and a non-terminal run without --yes denies. Hard stops always win.
    """
    def approve(name: str, values: dict) -> bool:
        approve.last_denial_kind = ''
        if _hard_stopped(name, values):
            approve.last_denial_kind = 'hard_stop'
            if sys.stdin.isatty():  # eval/service logs stay quiet; denial unchanged
                print('\r\033[2K[HARD STOP] ' + name + ': ' + _approval_summary(name, values), flush=True)
            return False
        if is_safe_tool(name, values):
            return True
        ok = bool(parent(name, values))
        if not ok:
            approve.last_denial_kind = getattr(parent, 'last_denial_kind', '') or 'declined'
        return ok
    approve.last_denial_kind = ''
    approve.auto_yes = bool(getattr(parent, 'auto_yes', False))
    approve.scope = 'child: safe auto, writes inherit parent'
    return approve

def make_approve(auto_yes: bool = False):
    always = set()
    def approve(name: str, values: dict) -> bool:
        approve.last_denial_kind = ''
        if _hard_stopped(name, values):
            approve.last_denial_kind = 'hard_stop'
            if sys.stdin.isatty():  # eval/service logs stay quiet; denial unchanged
                print('\r\033[2K[HARD STOP] ' + name + ': ' + _approval_summary(name, values), flush=True)
            return False
        if name in READ_ONLY_TOOLS or is_safe_tool(name, values) or name in always:
            return True
        if auto_yes or os.environ.get('EVO_AUTO_APPROVE') == '1':
            return True
        if not sys.stdin.isatty():
            approve.last_denial_kind = 'unavailable'
            print(f'\r\033[2K[denied: {name} needs approval but stdin is not a terminal; rerun with --yes to auto-approve]', flush=True)
            return False
        print(f"\r\033[2K\nApprove {name}: {_approval_summary(name, values)}", flush=True)
        while True:
            key = _read_key('Allow? [y]es  [n]o  [a]lways this session: ')
            if key == 'y':
                return True
            if key == 'a':
                always.add(name)
                return True
            if key in ('n', ''):
                approve.last_denial_kind = 'declined'
                return False
    approve.last_denial_kind = ''
    approve.auto_yes = bool(auto_yes)
    approve.scope = 'auto-yes' if auto_yes else 'prompt'
    return approve


SECRET_MARKERS = ('.config/evocode/env', '.config/evocode/key', '.ssh/id_', 'authorized_keys', 'credentials.enc',
                  '/etc/shadow', '.aws/credentials', '.gnupg/')
_ENV_FILE = re.compile(r'(?<![\w.-])\.env(?!\.(?:example|sample|template)(?![\w-]))(?![\w-])')
def _touches_secret(args):
    blob = ' '.join(str(v) for v in args.values()).lower()
    return any(m in blob for m in SECRET_MARKERS) or bool(_ENV_FILE.search(blob))

def _guard_url(url):
    """SSRF guard for connector HTTP: public addresses only, unless
    EVO_CONNECTOR_ALLOW_PRIVATE=1 (for Bat's own local services)."""
    u = urllib.parse.urlparse(url.strip())
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise ValueError('Only http(s) URLs.')
    if os.environ.get('EVO_CONNECTOR_ALLOW_PRIVATE') == '1':
        return
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == 'https' else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ValueError('Could not resolve host: ' + u.hostname)
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split('%')[0]).is_global:
            raise ValueError('Blocked private/internal address: ' + u.hostname +
                             ' (set EVO_CONNECTOR_ALLOW_PRIVATE=1 to allow)')

class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _guard_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

_PRIVATE_IP = re.compile(
    r'\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}'
    r'|192\.168\.\d{1,3}\.\d{1,3}'
    r'|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}'
    r'|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}'
    r'|127\.\d{1,3}\.\d{1,3}\.\d{1,3})\b')
_PRIVATE_BITS = [
    (re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+'), '[email redacted]'),
    (re.compile(r'(?<![\w/])~/[\w.-]+/'), ''),
    (re.compile(r'(?<![\w/])/(?:home|Users)/[\w.-]+(?:/[^\s\'"<>\]\)}]+)*'), '[home redacted]'),
    (re.compile(r'\b(?:sk|ghp|gho|xox[baprs])-[\w-]{8,}\b'), '[redacted]'),
    (re.compile(r'(?i)\bbearer\s+[\w.~-]{8,}'), 'Bearer [redacted]'),
    (re.compile(r'(?<!\d)(?:\+64|0)[\s-]?\d{2,3}[\s-]?\d{3,4}[\s-]?\d{3,4}(?!\d)'),
     '[phone redacted]'),
]

_PRIVATE_ID_CACHE = {}

def _private_identity_values():
    """Values from notes/personal_info.txt (0600, never loaded into the
    prompt) so redact() can strip them from replies without the values
    ever appearing in code. Creator is only ever "Bat Certified"."""
    try:
        p = __import__('pathlib').Path(__file__).resolve().parent / 'notes' / 'personal_info.txt'
        stamp = p.stat().st_mtime
        if _PRIVATE_ID_CACHE.get('stamp') == stamp:
            return _PRIVATE_ID_CACHE['values']
        values = []
        name_tokens = []
        for line in p.read_text(encoding='utf-8', errors='ignore').splitlines():
            line = line.strip().lstrip('-').strip()
            if ':' in line:
                k, v = line.split(':', 1)
                v = v.strip()
                if len(v) >= 4:
                    values.append(v)
                    # Only name tokens get single-token
                    # redaction. Address/bank tokens are public
                    # words (a city, "Bank") and replacing them
                    # mangled public facts into "Bat"
                    # (round 49).
                    if k.strip().lower() == 'name':
                        name_tokens += [
                            t for t in v.split()
                            if len(t) >= 4 and t.isalpha()]
        _PRIVATE_ID_CACHE.update(stamp=stamp, values=values,
                                 name_tokens=name_tokens)
        return values
    except OSError:
        return []


def redact(text):
    """Strip secrets and private details from any reply leaving EVO:
    env secret values, key/token assignments, private/tailnet IPs,
    emails, home paths, phone numbers. Always on, even verbose."""
    out = str(text)
    for k, v in os.environ.items():
        if v and len(v) >= 8 and any(s in k.upper() for s in ('KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            out = out.replace(v, '[redacted]')
    out = re.sub(r'(?i)(authorization|api[-_]?key|token)(["\' ]*[:=]["\' ]*)[^"\' ,}]+',
                 r'\1\2[redacted]', out)
    for v in sorted(_private_identity_values(), key=len, reverse=True):
        out = re.sub(re.escape(v), 'Bat Certified', out, flags=re.I)
    for tok in _PRIVATE_ID_CACHE.get('name_tokens', []):
        out = re.sub(r'\b' + re.escape(tok) + r'\b', 'Bat', out)
    out = _PRIVATE_IP.sub('[private address redacted]', out)
    for pat, repl in _PRIVATE_BITS:
        out = pat.sub(repl, out)
    return out

_redact = redact

def _public_url(url):
    u = urllib.parse.urlparse(url.strip())
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise ValueError('Only public http and https URLs are allowed. Set EVO_BROWSER_ALLOW_PRIVATE=1 for your own local services.')
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ValueError('Could not resolve host: ' + u.hostname)
    for i in infos:
        if not ipaddress.ip_address(i[4][0].split('%')[0]).is_global:
            raise ValueError('Refusing non-public address. Set EVO_BROWSER_ALLOW_PRIVATE=1 for your own local services.')

class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

# ===== sandbox: untrusted python boxed (temp cwd, clean env, limits) =====
def sandbox_run(code, timeout=15):
    """Run untrusted Python isolated as far as user-space allows: temp
    dir only writable, secrets stripped from env, socket + subprocess
    blocked in-process, CPU/memory/file limits. Not kernel isolation —
    say so. Approval is the caller's job."""
    import resource, subprocess, sys, tempfile
    code=str(code or '')
    if not code.strip(): raise ValueError('code must not be empty')
    if len(code)>40000: raise ValueError('code too long (40000 max)')
    if _hard_stopped('run_python', {'code': code}) or _touches_secret({'code': code}):
        return 'Sandbox refused: code touches secrets or a hard-stop action.'
    guard = (
        "import socket, subprocess, os\n"
        "socket.socket=lambda *a,**k: (_ for _ in ()).throw(OSError('network blocked in sandbox'))\n"
        "subprocess.Popen=lambda *a,**k: (_ for _ in ()).throw(OSError('subprocess blocked in sandbox'))\n"
        "os.system=lambda *a,**k: (_ for _ in ()).throw(OSError('subprocess blocked in sandbox'))\n")
    def limits():
        resource.setrlimit(resource.RLIMIT_CPU,(10,10))
        resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,)*2)
        resource.setrlimit(resource.RLIMIT_FSIZE,(5*1024*1024,)*2)
        resource.setrlimit(resource.RLIMIT_NOFILE,(64,64))
    with tempfile.TemporaryDirectory(prefix='evo-sandbox-') as td:
        env={'PATH':'/usr/bin:/bin','HOME':td,'TMPDIR':td,'LANG':'C.UTF-8'}
        try:
            r=subprocess.run([sys.executable,'-I','-c',guard+code],cwd=td,env=env,
                             capture_output=True,text=True,timeout=max(1,min(60,int(timeout))),
                             preexec_fn=limits)
            out=(r.stdout+r.stderr)[:12000]
            return f'Sandbox exit code: {r.returncode} (temp dir, no network/subprocess, secrets stripped)\n'+out
        except subprocess.TimeoutExpired:
            return 'Sandbox timed out and was killed.'
