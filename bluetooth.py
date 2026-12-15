"""EVO bluetooth: scan/connect via bluetoothctl, graceful when absent."""
import re
import shutil
import subprocess


def _run(args, timeout=15):
    if not shutil.which('bluetoothctl'):
        return 'Bluetooth unavailable (bluetoothctl not installed).'
    try:
        r = subprocess.run(['bluetoothctl'] + args, capture_output=True,
                           text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip() or '(no output)'
    except subprocess.TimeoutExpired:
        return 'Bluetooth command timed out.'
    except OSError as e:
        return f'Bluetooth unavailable: {e}'


def status():
    out = _run(['show'])
    if 'unavailable' in out:
        return out
    powered = 'Powered: yes' in out
    name = re.search(r'Name: (.+)', out)
    return (f"Bluetooth {'on' if powered else 'off'}"
            + (f" ({name.group(1).strip()})" if name else '')
            + '\n' + _run(['devices', 'Connected']))


def scan(seconds=8):
    try:
        secs = max(2, min(30, int(seconds)))
    except (TypeError, ValueError):
        secs = 8
    out = _run(['--timeout', str(secs), 'scan', 'on'], timeout=secs + 10)
    devices = _run(['devices'])
    return f'Scan {secs}s done.\n{devices}'


def connect(mac):
    mac = str(mac).strip().upper()
    if not re.fullmatch(r'([0-9A-F]{2}:){5}[0-9A-F]{2}', mac):
        return 'Give a MAC like AA:BB:CC:DD:EE:FF (from bluetooth_scan).'
    return _run(['connect', mac], timeout=30)[:500]
