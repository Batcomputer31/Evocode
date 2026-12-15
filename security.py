"""EVO security: approval gate, hard stops, secret/SSRF guards, redaction."""
import ipaddress
import os
import re
import socket
import sys
import urllib.parse
import urllib.request

READ_ONLY_TOOLS = {
    'web_search', 'read_webpage', 'system_info', 'read_memory', 'list_files',
    'read_file', 'find_files', 'search_in_files', 'browser_open', 'browser_text',
    'browser_back', 'browser_close', 'browser_tabs', 'browser_search',
    'browser_tab_open', 'browser_tab_switch', 'browser_block_ads', 'browser_reader',
    'browser_summarize', 'browser_watch_check', 'browser_screenshot_diff',
    'browser_whereami', 'vpn_status',
    'process_output', 'list_tasks',
    'connector_status', 'connector_system', 'search_memory', 'connector_catalog',
    'email_inbox', 'email_read', 'browser_screenshot', 'list_schedules',
    'goal_list', 'skill_list', 'skill_run', 'doctor', 'notify',
    'market_check', 'market_patterns',
    'background_list', 'background_status',
    'learn_lessons', 'eval_history', 'vision_describe', 'plugin_list',
    'cache_stats', 'bluetooth_status', 'wifi_status',
}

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

def make_approve(auto_yes: bool = False):
    always = set()
    def approve(name: str, values: dict) -> bool:
        if _hard_stopped(name, values):
            print('[HARD STOP] ' + name + ': ' + _approval_summary(name, values))
            return False
        if name in READ_ONLY_TOOLS or name in always:
            return True
        if auto_yes or os.environ.get('EVO_AUTO_APPROVE') == '1':
            return True
        if not sys.stdin.isatty():
            print(f'[denied: {name} needs approval but stdin is not a terminal; rerun with --yes to auto-approve]')
            return False
        print(f"\nApprove {name}: {_approval_summary(name, values)}")
        while True:
            key = _read_key('Allow? [y]es  [n]o  [a]lways this session: ')
            if key == 'y':
                return True
            if key == 'a':
                always.add(name)
                return True
            if key in ('n', ''):
                return False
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

def _redact(text):
    out = str(text)
    for k, v in os.environ.items():
        if v and len(v) >= 8 and any(s in k.upper() for s in ('KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            out = out.replace(v, '[redacted]')
    return re.sub(r'(?i)(authorization|api[-_]?key|token)(["\' ]*[:=]["\' ]*)[^"\' ,}]+', r'\1\2[redacted]', out)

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
