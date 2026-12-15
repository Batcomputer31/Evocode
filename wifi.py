"""EVO wifi: scan/status/connect via nmcli, graceful when absent.

Passwords are passed to NetworkManager for the connection only;
EVO never stores them. (NetworkManager may keep its own profile.)
"""
import shutil
import subprocess


def _run(args, timeout=30):
    if not shutil.which('nmcli'):
        return 'Wifi unavailable (nmcli not installed).'
    try:
        r = subprocess.run(['nmcli'] + args, capture_output=True,
                           text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip() or '(no output)'
    except subprocess.TimeoutExpired:
        return 'Wifi command timed out.'
    except OSError as e:
        return f'Wifi unavailable: {e}'


def status():
    out = _run(['-t', '-f', 'TYPE,STATE,CONNECTION', 'device'])
    if out.startswith('Wifi unavailable'):
        return out
    lines = ['Wifi status:']
    for line in out.splitlines():
        if line.startswith('wifi:'):
            _t, state, conn = (line.split(':', 2) + ['', ''])[:3]
            lines.append(f'  {state}' + (f' — {conn}' if conn else ''))
    signal = _run(['-t', '-f', 'ACTIVE,SSID,SIGNAL', 'dev', 'wifi', 'list'])
    for line in signal.splitlines():
        if line.startswith('yes:'):
            _a, ssid, sig = (line.split(':', 2) + ['', ''])[:3]
            lines.append(f'  connected: {ssid} signal {sig}%')
    return '\n'.join(lines) if len(lines) > 1 else 'Wifi: no wifi device found.'


def scan():
    out = _run(['-t', '-f', 'SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list',
                '--rescan', 'yes'], timeout=60)
    if out.startswith('Wifi unavailable') or out == '(no output)':
        return out
    seen = {}
    for line in out.splitlines():
        parts = line.rsplit(':', 2)
        if len(parts) != 3 or not parts[0]:
            continue
        ssid, sig, sec = parts
        try:
            sig_i = int(sig)
        except ValueError:
            sig_i = 0
        if ssid not in seen or sig_i > seen[ssid][0]:
            seen[ssid] = (sig_i, sec or 'open')
    if not seen:
        return 'Wifi scan: no networks found.'
    lines = [f'Wifi scan: {len(seen)} network(s)']
    for ssid, (sig, sec) in sorted(seen.items(), key=lambda kv: -kv[1][0])[:20]:
        lines.append(f'  {sig:3d}%  {ssid}  ({sec})')
    return '\n'.join(lines)


def connect(ssid, password=''):
    ssid = str(ssid).strip()
    if not ssid:
        return 'Give the network name (SSID) from wifi_scan.'
    args = ['dev', 'wifi', 'connect', ssid]
    if password:
        args += ['password', str(password)]
    return _run(args, timeout=60)[:500]
