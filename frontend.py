"""Terminal presentation with honest live connection status."""
import json
import re
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request

from brain import model_config

COLOR = sys.stdout.isatty() and 'NO_COLOR' not in os.environ


def tint(text, code='36'):
    return f'\033[{code}m{text}\033[0m' if COLOR else text

def render_markdown(text):
    """Terminal-clean markdown: bold styled, no raw ** or # showing."""
    out, in_code = [], False
    for line in str(text).splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            out.append(line); continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*[-*+]\s+", "  \u2022 ", line)
        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
        line = re.sub(r"\*\*([^*]+)\*\*", lambda m: tint(m.group(1), "1"), line)
        line = re.sub(r"__([^_]+)__", lambda m: tint(m.group(1), "1"), line)
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", line)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        out.append(line)
    return "\n".join(out)


def banner():
    print()
    if shutil.get_terminal_size((80, 24)).columns >= 52:
        import random, time
        FONT = {
            'E': ['█████','██   ','████ ','██   ','█████'],
            'V': ['██ ██','██ ██','██ ██',' ███ ','  █  '],
            'O': ['█████','██ ██','██ ██','██ ██','█████'],
            'C': ['█████','██   ','██   ','██   ','█████'],
            'D': ['████ ','██ ██','██  █','██ ██','████ '],
            '-': ['   ','   ','███','   ','   '],
        }
        WORD = 'EVO-CODE'
        gloss = ['38;2;45;165;90','38;2;34;140;75','38;2;26;117;62','38;2;18;92;48','38;2;10;64;32']
        bmp, mask = [], []
        for r in range(5):
            line = kind = ''
            for i, ch in enumerate(WORD):
                if i:
                    gap = '  '
                    line += gap; kind += ' ' * len(gap)
                line += FONT[ch][r]
                kind += ''.join(('H' if ch == '-' else 'L') if px == '█' else ' ' for px in FONT[ch][r])
            bmp.append(line); mask.append(kind)
        H, W = len(bmp), len(bmp[0])
        cols = shutil.get_terminal_size((80, 24)).columns - 1
        def on(x, y):
            return 0 <= y < H and 0 <= x < W and mask[y][x] == 'L'
        ext, stack = {(-1, -1)}, [(-1, -1)]
        while stack:
            x, y = stack.pop()
            for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
                nx, ny = x + dx, y + dy
                if -1 <= nx <= W and -1 <= ny <= H and (nx, ny) not in ext and not on(nx, ny):
                    ext.add((nx, ny)); stack.append((nx, ny))
        def ring(x, y):
            return (x, y) in ext and any(on(x+i, y+j) for i in (-1, 0, 1) for j in (-1, 0, 1))
        def hl(x, y):
            return ring(x, y) and ring(x+1, y) and (on(x, y-1) or on(x+1, y-1) or on(x, y+1) or on(x+1, y+1))
        def vl(x, y):
            return ring(x, y) and ring(x, y+1) and (on(x-1, y) or on(x-1, y+1) or on(x+1, y) or on(x+1, y+1))
        CH = {(0,0,1,1):'─',(1,1,0,0):'│',(0,1,0,1):'┌',(0,1,1,0):'┐',(1,0,0,1):'└',(1,0,1,0):'┘',
              (1,1,0,1):'├',(1,1,1,0):'┤',(0,1,1,1):'┬',(1,0,1,1):'┴',(1,1,1,1):'┼',
              (0,0,0,1):'─',(0,0,1,0):'─',(1,0,0,0):'│',(0,1,0,0):'│'}
        total = W + 2
        pad = ' ' * max(0, (cols - total) // 2)
        if cols < total:
            print(pad + tint(WORD, '1;38;2;45;165;90'))
        else:
            out = []
            for y in range(-1, H + 1):
                line = pad
                for x in range(-1, W + 1):
                    if 0 <= y < H and 0 <= x < W and mask[y][x] == 'H':
                        line += tint('█', '38;2;217;164;65'); continue
                    if on(x, y):
                        line += tint('█', gloss[y]); continue
                    if not ring(x, y):
                        line += ' '; continue
                    m = (int(vl(x, y-1)), int(vl(x, y)), int(hl(x-1, y)), int(hl(x, y)))
                    line += tint(CH.get(m, ' '), '38;2;232;255;242')
                out.append(line + ' ' * max(0, cols - len(pad) - total))
            gold_len = min(cols, total + 4)
            gold_pad = ' ' * max(0, (cols - gold_len) // 2)
            gold_line = gold_pad + tint('━' * gold_len, '38;2;201;162;39') + ' ' * max(0, cols - len(gold_pad) - gold_len)
            out.append(gold_line)
            for shrink, shade in ((12, '38;2;168;132;31'), (24, '38;2;125;98;24')):
                n = max(4, gold_len - shrink)
                pad_n = ' ' * max(0, (cols - n) // 2)
                out.append(pad_n + tint('━' * n, shade) + ' ' * max(0, cols - len(pad_n) - n))
            star_cols = ['38;2;120;140;180','38;2;180;200;230','38;2;240;240;210','38;2;201;162;39']
            def starry(line, frame, density):
                rng = random.Random(frame * 7919 + len(line))
                return ''.join(
                    tint(rng.choice('·✦*+'), rng.choice(star_cols)) if ch == ' ' and rng.random() < density else ch
                    for ch in line)
            def show(lines):
                for line in lines:
                    print(line, flush=True)
            def rewind():
                if sys.stdout.isatty():
                    print(f"\033[{len(out)}A", end='', flush=True)
            cx, cy = cols // 2, len(out) // 2
            boom_cols = ['1;38;2;255;255;240','1;38;2;255;220;100','38;2;201;162;39','38;2;120;255;170']
            for frame in range(11 if sys.stdout.isatty() else 0):
                if frame:
                    rewind()
                rng = random.Random(frame * 104729)
                radius = 2 + frame * 4
                canvas = []
                for y in range(len(out)):
                    row = ''
                    for x in range(cols):
                        d = ((x - cx) ** 2 + ((y - cy) * 3) ** 2) ** 0.5
                        if abs(d - radius) < 3 and rng.random() < 0.45:
                            row += tint(rng.choice('✦*+·'), rng.choice(boom_cols))
                        elif d < radius and rng.random() < 0.05:
                            row += tint(rng.choice('·*'), rng.choice(star_cols))
                        else:
                            row += ' '
                    canvas.append(row)
                show(canvas)
                time.sleep(0.05)
            def render_font(font, rows):
                lines = []
                for r in range(rows):
                    line, width = '', 0
                    for i, ch in enumerate(WORD):
                        if i:
                            line += '  '; width += 2
                        for px in font[ch][r]:
                            if px == '█':
                                line += tint('█', '38;2;217;164;65' if ch == '-' else gloss[min(r * len(gloss) // rows, len(gloss) - 1)])
                            else:
                                line += ' '
                            width += 1
                    lines.append((line, width))
                return lines
            SMALL = {'E': ['████','███ ','████'], 'V': ['██ ██',' ███ ','  █  '],
                     'O': ['█████','██ ██','█████'], 'C': ['█████','██   ','█████'],
                     'D': ['████ ','██ ██','████ '], '-': ['   ','███','   ']}
            MEDIUM = {'E': ['█████','██   ','████ ','█████'], 'V': ['██ ██','██ ██',' ███ ','  █  '],
                      'O': ['█████','██ ██','██ ██','█████'], 'C': ['█████','██   ','██   ','█████'],
                      'D': ['████ ','██ ██','██ ██','████ '], '-': ['   ','   ','███','   ']}
            stages = [[(tint('EVO', '1;38;2;45;165;90') + tint('-', '1;38;2;217;164;65') + tint('CODE', '1;38;2;45;165;90'), 8)],
                      render_font(SMALL, 3), render_font(MEDIUM, 4)]
            for si, stage in enumerate(stages if sys.stdout.isatty() else []):
                rewind()
                top = (len(out) - len(stage)) // 2
                canvas = []
                for y in range(len(out)):
                    if top <= y < top + len(stage):
                        line, width = stage[y - top]
                        left = max(0, (cols - width) // 2)
                        canvas.append(starry(' ' * left + line + ' ' * max(0, cols - left - width), 100 + si * 10 + y, 0.06 - si * 0.015))
                    else:
                        canvas.append(starry(' ' * cols, 100 + si * 10 + y, 0.06 - si * 0.015))
                show(canvas)
                time.sleep(0.22)
            for frame in range(8 if sys.stdout.isatty() else 0):
                rewind()
                show([starry(line, frame, 0.07 - frame * 0.004) for line in out])
                time.sleep(0.07)
            import math
            for frame in range(48 if sys.stdout.isatty() else 0):
                rewind()
                spark = int((frame % 24) / 23 * (gold_len - 1))
                bolt = gold_pad
                for x in range(gold_len):
                    bright = max(0.0, math.sin(x * 0.45 - frame * 0.9)) ** 2
                    r = int(150 + 105 * bright)
                    g = int(110 + 120 * bright)
                    bl = int(25 + 150 * bright * bright)
                    bolt += tint('✦', '1;38;2;255;251;232') if x == spark else tint('━', f'38;2;{r};{g};{bl}')
                bolt += ' ' * max(0, cols - len(gold_pad) - gold_len)
                show([starry(line, 500 + frame, 0.03) for line in out[:-3]] + [bolt] + out[-2:])
                time.sleep(0.05)
            rewind()
            show([starry(line, 999, 0.025) for line in out])
            import os, platform, subprocess, json, urllib.request
            results = {}
            def check(label, fn):
                try:
                    ok, value = fn()
                except Exception as e:
                    ok, value = False, str(e)[:48]
                results[label] = {'ok': ok, 'value': str(value)}
            def chk_model():
                ok, msg = connection()
                return ok, msg
            def chk_memory():
                path = os.path.expanduser('~/evocode/MEMORY.md')
                return True, f"{len(open(path, encoding='utf-8', errors='ignore').read()):,} characters"
            def chk_workspace():
                path = os.path.expanduser('~/evocode')
                return True, f"{len([f for f in os.listdir(path) if os.path.isfile(os.path.join(path, f))])} files"
            def chk_gpu():
                r = subprocess.run(['nvidia-smi', '--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total',
                                    '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=3)
                name, temp, util, used, total_mb = [v.strip() for v in r.stdout.strip().split(',')]
                return int(temp) < 85, f'{name} {temp}C {util}% {used}/{total_mb}MB'
            def chk_disk():
                free = shutil.disk_usage(os.path.expanduser('~')).free / 1e9
                return free > 5, f'{free:.0f} GB free'
            def chk_python():
                return True, platform.python_version()
            import threading
            stop_spin = threading.Event()
            def spin():
                frames = ['✦', '✧', '·', '✧']
                i = 0
                while not stop_spin.is_set():
                    if sys.stdout.isatty():
                        print('\r  ' + tint(frames[i % 4], '38;2;201;162;39') + ' ' + tint('checking…', '38;2;120;140;130'), end='', flush=True)
                    i += 1
                    time.sleep(0.18)
            spinner = threading.Thread(target=spin, daemon=True)
            spinner.start()
            check('MODEL', chk_model)
            check('MEMORY', chk_memory)
            check('WORKSPACE', chk_workspace)
            check('GPU', chk_gpu)
            check('DISK', chk_disk)
            check('SYSTEM', chk_python)
            # No model call here: it evicted the prompt cache, making the
            # first real reply re-process ~9k tool tokens (~25s). Real checks above decide ONLINE/PROBLEM.
            stop_spin.set(); spinner.join(timeout=1)
            if sys.stdout.isatty():
                print('\r\033[2K', end='', flush=True)
            bad = [k for k, v in results.items() if not v['ok']]
            if bad:
                label = 'ꜱʏꜱᴛᴇᴍ ᴘʀᴏʙʟᴇᴍ — ' + ', '.join(bad)
                print(' ' * max(0, (cols - len(label) - 2) // 2) + tint('●', '1;38;2;230;90;90') + ' ' + tint(label, '38;2;220;170;170'), flush=True)
            else:
                label = 'ꜱʏꜱᴛᴇᴍ ᴏɴʟɪɴᴇ'
                print(' ' * max(0, (cols - len(label) - 2) // 2) + tint('●', '1;38;2;80;220;130') + ' ' + tint(label, '38;2;170;200;180'), flush=True)
    else:
        print(tint('  EVOCODE', '38;2;20;110;50'))
        print(tint('  ' + '▄' * 20, '38;2;212;175;55'))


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
    base, configured_model, api_key = model_config()
    target = model or configured_model
    headers = {'Authorization': 'Bearer ' + api_key} if api_key else {}
    request = urllib.request.Request(base + '/models', headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            models = json.load(response).get('data', [])
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, f'AUTH FAILED · server rejected the API key ({exc.code})'
        return False, f'ERROR · model endpoint at {base} returned {exc.code}'
    except urllib.error.URLError as exc:
        return False, f'OFFLINE · cannot reach model endpoint at {base} ({exc})'
    except json.JSONDecodeError as exc:
        return False, f'ERROR · model endpoint at {base} returned non-JSON response ({exc})'
    except Exception as exc:
        return False, f'ERROR · unexpected error contacting model endpoint at {base} ({exc})'

    available = ', '.join(item.get('id', '?') for item in models[:8])
    if available:
        return True, f'CONNECTED · model {target} available'
    return False, 'MODEL MISSING · server reported no models'
