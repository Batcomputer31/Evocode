"""EVO free VPN routes: own Tailscale exit nodes, Tor, user-supplied proxies.
No paid services, no scraped free proxies. Fast default: direct/VPN proxy;
Tor on demand (slower). Browser reads the chosen proxy from data/vpn.json."""
import json
import os
import subprocess
import time
import urllib.parse
from pathlib import Path

BASE = Path(__file__).resolve().parent

def _state_file():
    return BASE / 'data' / 'vpn.json'

def _state():
    try:
        return json.loads(_state_file().read_text())
    except Exception:
        return {}

def _save(state):
    f = _state_file(); f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(state, indent=2))
    try: f.chmod(0o600)
    except OSError: pass

def chosen_proxy():
    """Proxy URL for the browser: env wins, else vpn.py choice, else ''."""
    return os.environ.get('EVO_BROWSER_PROXY', '').strip() or _state().get('proxy', '')

def _run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)

def exit_nodes():
    code, out = _run(['tailscale', 'status'])
    nodes = []
    if code == 0:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and 'offers exit node' in line:
                nodes.append(parts[1])
    return nodes

def _current_exit():
    code, out = _run(['tailscale', 'status', '--json'])
    if code != 0:
        return ''
    try:
        data = json.loads(out)
        for peer in (data.get('Peer') or {}).values():
            if peer.get('ExitNode'):
                return peer.get('HostName') or peer.get('DNSName', '')
    except Exception:
        pass
    return ''

def proxy_health(proxy, timeout=15):
    """(ok, latency_s, exit_ip) via curl through the proxy. User proxies only."""
    if not proxy:
        return False, 0.0, ''
    scheme = urllib.parse.urlparse(proxy).scheme.lower()
    flag = '--socks5-hostname' if scheme.startswith('socks') else '-x'
    t0 = time.time()
    code, out = _run(['curl', '-sS', '--max-time', str(timeout), flag, proxy,
                      'https://ipwho.is/'], timeout=timeout + 5)
    dt = time.time() - t0
    if code != 0:
        return False, dt, ''
    try:
        return True, dt, json.loads(out).get('ip', '')
    except Exception:
        return False, dt, ''

def _proxies():
    raw = os.environ.get('EVO_VPN_PROXIES', '') or os.environ.get('EVO_BROWSER_PROXY', '')
    return [p.strip() for p in raw.split(',') if p.strip()]

def failover():
    """Pick first healthy user proxy; save as browser proxy. Returns report."""
    proxies = _proxies()
    if not proxies:
        return 'No user proxies set. EVO_VPN_PROXIES=socks5://host:port,http://host:port'
    lines = []
    for p in proxies:
        ok, dt, ip = proxy_health(p)
        lines.append(f'{"✓" if ok else "✗"} {p} {dt:.1f}s' + (f' exit {ip}' if ip else ''))
        if ok:
            state = _state(); state['proxy'] = p; _save(state)
            return 'Proxy chosen (fast route): ' + p + '\n' + '\n'.join(lines)
    return 'No healthy proxy. Browser stays direct/Tor.\n' + '\n'.join(lines)

def status():
    from connectors import _TOR, _tor_up
    nodes = exit_nodes()
    cur = _current_exit()
    proxy = chosen_proxy()
    route = ('Tor (slow, private)' if _TOR[0]
             else f'Tailscale exit node {cur}' if cur
             else f'VPN proxy {proxy} (fast)' if proxy
             else 'direct (fast)')
    return ('Route: %s\nTailscale exit nodes: %s%s\nTor service: %s\n'
            'Free only: own tailnet + Tor + your proxies. /vpn tor|exit <name>|proxy|off'
            % (route, ', '.join(nodes) or 'none offered',
               f' (using {cur})' if cur else '', 'running' if _tor_up() else 'not running'))

def use_exit(name):
    """Route this machine through a tailnet exit node (or off)."""
    name = str(name or '').strip().lower()
    if name in ('off', 'none', ''):
        code, out = _run(['tailscale', 'set', '--exit-node='])
        return 'Exit node off — direct route.' if code == 0 else f'ERROR: {out[:200]} (may need: sudo tailscale set --exit-node=)'
    nodes = exit_nodes()
    match = [n for n in nodes if n.lower() == name or name in n.lower()]
    if not match:
        return f'ERROR: no exit node {name!r}. Offered: {", ".join(nodes) or "none"}'
    code, out = _run(['tailscale', 'set', '--exit-node=' + match[0]])
    if code != 0:
        return f'ERROR: {out[:200]} (may need: sudo tailscale set --exit-node={match[0]})'
    return f'Exit node: {match[0]} — traffic now leaves via that machine. /vpn whereami to verify.'

def command(arg):
    """ /vpn status|tor on|tor off|exit <name>|exit off|proxy|off|whereami """
    arg = str(arg or 'status').strip().lower()
    if arg in ('', 'status'):
        return status()
    if arg.startswith('tor'):
        import browser as _b
        return _b.browser_privacy('tor on' if arg.endswith('on') else 'tor off')
    if arg.startswith('exit'):
        return use_exit(arg[4:].strip())
    if arg == 'proxy':
        report = failover()
        if report.startswith('Proxy chosen'):
            import browser as _b
            _b.browser_close()
            report += '\nBrowser restarted on proxy.'
        return report
    if arg == 'off':
        state = _state(); state.pop('proxy', None); _save(state)
        import browser as _b
        _b.browser_privacy('tor off')
        return use_exit('off') + ' Proxy cleared. Direct route.'
    if arg == 'whereami':
        import browser as _b
        return _b.browser_run('browser_whereami', {}, str(BASE / 'workspace'))
    return 'Usage: /vpn status|tor on|tor off|exit <name>|exit off|proxy|off|whereami'
