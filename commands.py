"""EVO shell commands support: env loading, caretaker rotation, quiet output."""
import os
import re
from pathlib import Path

def load_env():
    # Load ~/.config/evocode/env so evocode works from any shell.
    env_file = Path.home() / '.config' / 'evocode' / 'env'
    try:
        lines = env_file.read_text(encoding='utf-8').splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip().removeprefix('export ').strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        os.environ.setdefault(name.strip(), value.strip().strip('\'"'))

BASE = Path(__file__).resolve().parent
CARETAKER_LOG = Path(os.environ.get('EVO_CARETAKER_LOG', BASE / 'notes' / 'caretaker-rotation.log'))
CARETAKER_STATE = Path(os.environ.get('EVO_CARETAKER_STATE', BASE / 'data' / 'caretaker-rotation.state'))

def _build_rotation():
    """Build rotation list: evocode .py files, plus any EVO_CARETAKER_DIRS."""
    evocode_files = sorted(
        str(f) for f in BASE.rglob('*.py')
        if '__pycache__' not in str(f) and '/data/' not in str(f) and '.git' not in str(f)
    )
    extra = []
    for d in os.environ.get('EVO_CARETAKER_DIRS', '').split(os.pathsep):
        if d and Path(d).is_dir():
            extra += sorted(str(f) for f in Path(d).rglob('*.py')
                            if '__pycache__' not in str(f))
    return evocode_files + extra

def _next_caretaker_file():
    """Pick the next file from rotation, track state, log the pass."""
    rotation = _build_rotation()
    if not rotation:
        return None, 'no files in rotation'
    last_idx = 0
    if CARETAKER_STATE.is_file():
        try:
            last_idx = int(CARETAKER_STATE.read_text().strip())
        except ValueError:
            last_idx = 0
    idx = last_idx % len(rotation)
    file_path = rotation[idx]
    CARETAKER_STATE.parent.mkdir(parents=True, exist_ok=True)
    CARETAKER_STATE.write_text(str((idx + 1) % len(rotation)))
    # Log with date, file, findings count (0 for now — updated after review)
    CARETAKER_LOG.parent.mkdir(parents=True, exist_ok=True)
    import datetime
    log_line = f"{datetime.datetime.now().isoformat()} | {file_path} (rotation {idx+1}/{len(rotation)}) | findings: 0\n"
    with open(CARETAKER_LOG, 'a') as f:
        f.write(log_line)
    return file_path, f"reviewing {file_path} ({idx+1}/{len(rotation)})"

def safe(text):
    # Untrusted model/tool/file text must not inject terminal escape
    # sequences or leak private details (addresses, home paths, secrets).
    from security import redact
    return redact(re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', '', str(text)))



# ---------- quiet output: outcomes on screen, full detail to the model ----------
def _asked_for_code(prompt: str) -> bool:
    return bool(re.search(r'\b(show|print|give|paste|see|display|write out)\b[^.]{0,40}\b(code|script|function|file|diff)\b|\bcode for\b', prompt, re.I))

def _collapse_code(text: str, show: bool = False, limit: int = 0) -> str:
    if show:
        return text
    out, buf, inside = [], [], False
    for line in str(text).splitlines():
        if line.strip().startswith('```'):
            if inside:
                out.extend(['```', *buf, '```'] if len(buf) <= limit else [f'[code: {len(buf)} lines — /verbose to see]'])
                buf, inside = [], False
            else:
                inside = True
            continue
        (buf if inside else out).append(line)
    if inside:
        out.extend(['```', *buf, '```'] if len(buf) <= limit else [f'[code: {len(buf)} lines — /verbose to see]'])
    return '\n'.join(out)

class _CodeCollapser:
    """Streaming display filter: small code blocks pass, huge ones collapse."""
    def __init__(self, show: bool = False, limit: int = 0, max_lines: int = 15):
        self.show, self.limit, self.max_lines = show, limit, max_lines
        self.pending, self.buf, self.inside = '', [], False
        self._blank = False
        self._emitted = 0
        self._trimmed = 0
    def _line(self, line: str) -> str:
        if self.show:
            return line + '\n'
        if line.strip().startswith('```'):
            if self.inside:
                self.inside = False
                held, self.buf = self.buf, []
                if len(held) <= self.limit:
                    return '```\n' + ''.join(l + '\n' for l in held) + '```\n'
                return f'[code: {len(held)} lines — /verbose to see]\n'
            self.inside, self.buf = True, []
            return ''
        if self.inside:
            self.buf.append(line)
            return ''
        if not line.strip():
            if self._blank or self._emitted == 0:
                return ''
            self._blank = True
        else:
            self._blank = False
        if self._emitted >= self.max_lines:
            self._trimmed += 1
            return ''
        self._emitted += 1
        return line + '\n'
    def feed(self, text: str) -> str:
        self.pending += text
        out = []
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            out.append(self._line(line))
        return ''.join(out)
    def flush(self) -> str:
        out = self._line(self.pending) if self.pending else ''
        self.pending = ''
        if self.inside:
            self.inside = False
            held, self.buf = self.buf, []
            out += ('```\n' + ''.join(l + '\n' for l in held) + '```\n') if len(held) <= self.limit \
                else f'[code: {len(held)} lines — /verbose to see]\n'
        if self._trimmed:
            out += f'[trimmed {self._trimmed} lines — /verbose for full]\n'
            self._trimmed = 0
        return out

def _tool_summary(name: str, args: dict) -> str:
    if not isinstance(args, dict):
        return ''
    for key in ('path', 'url', 'query', 'command', 'name', 'task', 'note'):
        if args.get(key):
            s = ' '.join(str(args[key]).split())
            return ' ' + (s[:67] + '...' if len(s) > 70 else s)
    if args.get('content') is not None:
        return f" ({len(str(args['content']))} chars)"
    return ''

def _summarize_result(name: str, args: dict, text: str) -> str:
    text = safe(text).strip()
    all_lines = text.splitlines()
    lines = [l for l in all_lines if l.strip()]
    if not lines:
        return f'  ✓ {name} — done'
    first = ' '.join(lines[0].split())
    if re.match(r'(error|failed|exception|traceback|denied|\[denied|\[hard stop)', first, re.I):
        return '  ✗ ' + (first[:137] + '...' if len(first) > 140 else first)
    target = _tool_summary(name, args).strip()
    label = f'{name} {target}'.strip()
    if len(lines) <= 3 and len(text) <= 300:
        return '\n'.join('  ' + (' '.join(l.split())[:117] + '...' if len(' '.join(l.split())) > 120 else ' '.join(l.split())) for l in lines)
    _m = re.search(r'\[(?:file [^:]+): (\d+) lines', all_lines[0]) if all_lines else None
    n = int(_m.group(1)) if _m else len(all_lines)
    return f'  ✓ {label} ({n} lines)'


# ---------- pasted multi-line input ----------
_KNOWN_COMMANDS = ('exit', 'quit', 'doctor', 'goals', 'schedules', 'skills',
                   'system', 'memory', 'clear', 'vpn', 'browser', 'connect',
                   'signup', 'verbose', 'quiet', 'voice')
_FREE_TEXT_COMMANDS = ('remember', 'verify', 'caretaker')
_SPLIT_RE = re.compile(r'\s+(?=/(?:' + '|'.join(_KNOWN_COMMANDS) + r')(?:\s|$))')

def split_pasted(text: str) -> list:
    """Pasted input -> prompts, in order, none skipped.

    Chat text pasted over several lines is ONE message (newlines kept),
    so EVO answers the whole thing. Slash-command lines still split
    and queue one by one. Mixed paste: consecutive chat lines group
    into one message, each /command runs separately after it."""
    text = str(text).replace('\x1b[200~', '').replace('\x1b[201~', '')
    lines = [l.rstrip() for l in text.replace('\r\n', '\n').replace('\r', '\n').split('\n')]
    out, chat = [], []
    def flush():
        if chat:
            msg = '\n'.join(chat).strip()
            if msg:
                out.append(msg)
            chat.clear()
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if chat:
                chat.append('')
            continue
        first = stripped.split(None, 1)[0].lstrip('/').lower() if stripped.startswith('/') else ''
        if first in _KNOWN_COMMANDS and first not in _FREE_TEXT_COMMANDS:
            flush()
            out.extend(part.strip() for part in _SPLIT_RE.split(stripped) if part.strip())
        else:
            chat.append(line)
    flush()
    return out
