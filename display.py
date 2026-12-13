"""Terminal presentation with honest live connection status."""
import json
import os
import shutil
import sys
import threading
import urllib.error
import urllib.request

from core import MODEL, BASE_URL, API_KEY

COLOR = sys.stdout.isatty() and 'NO_COLOR' not in os.environ
GLYPHS = {
    'E': ['█████', '█    ', '████ ', '█    ', '█████'],
    'V': ['█   █', '█   █', '█   █', ' █ █ ', '  █  '],
    'O': [' ███ ', '█   █', '█   █', '█   █', ' ███ '],
    'C': [' ████', '█    ', '█    ', '█    ', ' ████'],
    'D': ['████ ', '█   █', '█   █', '█   █', '████ '],
}


def tint(text, code='36'):
    return f'\033[{code}m{text}\033[0m' if COLOR else text


def banner():
    print()
    if shutil.get_terminal_size((80, 24)).columns >= 47:
        for row in range(5):
            print(tint('  ' + ' '.join(GLYPHS[c][row] for c in 'EVOCODE'), '1;36'))
        print(tint('  ' + '─' * 41, '90'))
    else:
        print(tint('  EVOCODE', '1;36'))
    print(tint('  EVO AI · Local intelligence. One agent.\n', '37'))


class Busy:
    """Spinner shown while the agent is working."""

    def __init__(self, label):
        self.label = label
        self.stop = threading.Event()
        self.worker = None

    def __enter__(self):
        if COLOR:
            def spin():
                frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
                i = 0
                while not self.stop.wait(.09):
                    print('\r  ' + tint(frames[i % len(frames)]) + ' ' + self.label,
                          end='', flush=True)
                    i += 1

            self.worker = threading.Thread(target=spin, daemon=True)
            self.worker.start()
        else:
            print('  … ' + self.label, flush=True)
        return self

    def __exit__(self, *args):
        self.stop.set()
        if self.worker is not None:
            self.worker.join()
            print('\r\033[2K', end='', flush=True)


def connection(model=None):
    """Check the model server and report its real state."""
    target = model or MODEL
    headers = {'Authorization': 'Bearer ' + API_KEY} if API_KEY else {}
    request = urllib.request.Request(BASE_URL + '/models', headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            models = json.load(response).get('data', [])
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, f'AUTH FAILED · server rejected the API key ({exc.code})'
        return False, f'ERROR · llama.cpp at {BASE_URL} returned {exc.code}'
    except urllib.error.URLError as exc:
        return False, f'OFFLINE · cannot reach llama.cpp at {BASE_URL} ({exc})'
    except json.JSONDecodeError as exc:
        return False, f'ERROR · llama.cpp at {BASE_URL} returned non-JSON response ({exc})'
    except Exception as exc:
        return False, f'ERROR · unexpected error contacting llama.cpp at {BASE_URL} ({exc})'

    available = ', '.join(item.get('id', '?') for item in models[:8])
    if available:
        return True, f'CONNECTED · llama.cpp model {target} available'
    return False, 'MODEL MISSING · server reported no models'
