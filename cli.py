#!/usr/bin/env python3
"""EVOCODE terminal entry point, no third-party dependencies."""
import argparse
import difflib
import json
import os
from pathlib import Path
import re
import signal
import sys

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

load_env()

from core import Agent, Cancelled, MODEL
from display import banner, Busy, connection, tint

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
    # Untrusted model/tool/file text must not inject terminal escape sequences.
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', '', str(text))



# ---------- quiet output: outcomes on screen, full detail to the model ----------
def _asked_for_code(prompt: str) -> bool:
    return bool(re.search(r'\b(show|print|give|paste|see|display|write out)\b[^.]{0,40}\b(code|script|function|file|diff)\b|\bcode for\b', prompt, re.I))

def _collapse_code(text: str, show: bool = False, limit: int = 8) -> str:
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
    def __init__(self, show: bool = False, limit: int = 8):
        self.show, self.limit = show, limit
        self.pending, self.buf, self.inside = '', [], False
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

READ_ONLY_TOOLS = {
    'web_search', 'read_webpage', 'system_info', 'read_memory', 'list_files',
    'read_file', 'find_files', 'search_in_files', 'browser_open', 'browser_text',
    'browser_back', 'browser_close', 'process_output', 'list_tasks',
    'connector_status', 'connector_system', 'search_memory', 'connector_catalog',
    'email_inbox', 'email_read', 'browser_screenshot', 'list_schedules',
    'goal_list', 'skill_list', 'skill_run', 'doctor', 'notify',
    'background_list', 'background_status',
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


# ---------- voice: push-to-talk in, optional spoken replies ----------
_voice_state = {'speak': False, 'whisper': None, 'piper': None}

def _voice_transcribe(path: str, prompt: str | None = None) -> str:
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError('faster-whisper not installed: pip install faster-whisper') from e
    if _voice_state['whisper'] is None:
        model = os.environ.get('EVO_WHISPER_MODEL', 'base')
        print(f'Loading whisper {model} (first run downloads it)…', flush=True)
        _voice_state['whisper'] = WhisperModel(model, device='cpu', compute_type='int8')
    kw = {'initial_prompt': prompt} if prompt else {}
    segments, _info = _voice_state['whisper'].transcribe(
        _read_wav_16k(path), language='en', vad_filter=True, **kw)
    return ' '.join(s.text.strip() for s in segments).strip()

def _read_wav_16k(path: str):
    """WAV -> float32 mono 16 kHz array (avoids faster-whisper's av decoder)."""
    import wave
    import numpy as np
    with wave.open(path, 'rb') as wav:
        rate, channels, width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        frames = wav.readframes(wav.getnframes())
    if width != 2:
        raise RuntimeError(f'unsupported WAV sample width {width}; need 16-bit')
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        idx = np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / rate))
        audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    return audio

def _voice_record() -> str:
    """Record until Enter, transcribe, return text. Clear errors, no crash."""
    import shutil, subprocess, tempfile
    if not shutil.which('arecord'):
        raise RuntimeError('arecord not found (install alsa-utils)')
    fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-voice-')
    os.close(fd)
    proc = subprocess.Popen(['arecord', '-q', '-f', 'S16_LE', '-r', '16000', '-c', '1', path],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        input('🎙 Recording… speak, then press Enter to stop ')
    except (EOFError, KeyboardInterrupt):
        pass
    proc.terminate()
    try:
        _out, err = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill(); _out, err = proc.communicate()
    if not os.path.exists(path) or os.path.getsize(path) < 1000:
        raise RuntimeError('no audio captured — check the microphone. ' + (err or '').strip()[:200])
    try:
        return _voice_transcribe(path)
    finally:
        try: os.unlink(path)
        except OSError: pass

def _wake_detected(heard: str) -> bool:
    """Wake word as a whole word (not 'evolution'); tolerate whisper
    mishearing a lone 'evo' as 'evil'/'ivo'."""
    words = re.findall(r'[a-z]+', heard.lower())
    return 'evo' in words or words in (['evil'], ['ivo'], ['hey', 'evil'])

def _voice_wake() -> str:
    """Listen in 2s chunks for wake word 'evo', then push-to-talk record.
    VAD-ish: skip near-silent chunks before transcribing. Ctrl+C exits."""
    import shutil, subprocess, tempfile
    if not shutil.which('arecord'):
        raise RuntimeError('arecord not found (install alsa-utils)')
    print("👂 Listening for 'evo'… (Ctrl+C to stop)", flush=True)
    while True:
        fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-wake-')
        os.close(fd)
        try:
            subprocess.run(['arecord', '-q', '-f', 'S16_LE', '-r', '16000', '-c', '1',
                            '-d', '2', path], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            audio = _read_wav_16k(path)
            if len(audio) == 0 or float(abs(audio).max(initial=0)) < 0.02:
                continue  # silence: don't waste whisper on it
            heard = _voice_transcribe(path, prompt='Evo')
            if _wake_detected(heard):
                print('Wake word heard — speak your task.', flush=True)
                return _voice_record()
        finally:
            try: os.unlink(path)
            except OSError: pass


VOICE_DIR = Path.home() / '.config' / 'evocode' / 'voices'
VOICE_CONFIG = BASE / 'data' / 'voice.json'
VOICE_CATALOG = {
    'alan': ('en_GB-alan-medium', 'British male, clear and professional'),
    'jenny': ('en_GB-jenny_dioco-medium', 'British female, clear and professional'),
    'northern': ('en_GB-northern_english_male-medium', 'Northern English male'),
    'lessac': ('en_US-lessac-medium', 'American female, clear'),
    'amy': ('en_US-amy-medium', 'American female'),
    'ryan': ('en_US-ryan-medium', 'American male'),
}
VOICE_SAMPLE = "Hello Bat. I'm EVO. I'll keep it clear, plain, and to the point."

def _voice_config() -> dict:
    cfg = {'profile': 'evo', 'voice': 'alan', 'pitch': 1.0, 'speed': 1.0}
    try:
        saved = json.loads(VOICE_CONFIG.read_text(encoding='utf-8'))
        if isinstance(saved, dict):
            cfg.update({k: saved[k] for k in cfg if k in saved})
    except (OSError, ValueError):
        pass
    for key, env in (('pitch', 'EVO_VOICE_PITCH'), ('speed', 'EVO_VOICE_SPEED')):
        try:
            if os.environ.get(env):
                cfg[key] = float(os.environ[env])
        except ValueError:
            pass
    cfg['pitch'] = min(2.0, max(0.5, float(cfg['pitch'])))
    cfg['speed'] = min(2.0, max(0.5, float(cfg['speed'])))
    return cfg

def _voice_save(cfg: dict) -> None:
    VOICE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = VOICE_CONFIG.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, indent=2) + '\n', encoding='utf-8')
    tmp.replace(VOICE_CONFIG)

def _voice_resolve(name: str | None = None) -> tuple[str, Path]:
    cfg = _voice_config()
    wanted = (name or cfg['voice']).strip().lower()
    if wanted in VOICE_CATALOG:
        return wanted, VOICE_DIR / (VOICE_CATALOG[wanted][0] + '.onnx')
    for key, (stem, _desc) in VOICE_CATALOG.items():
        if wanted in (stem.lower(), stem.split('-')[1].lower()):
            return key, VOICE_DIR / (stem + '.onnx')
    path = Path(os.environ.get('EVO_PIPER_VOICE', '')) if name is None else Path(wanted)
    if path.is_file():
        return path.stem, path
    raise RuntimeError('unknown voice: ' + wanted + ' — try /voice list')

def _voice_list() -> str:
    cfg = _voice_config()
    lines = [f"EVO voice profile: {cfg['voice']}  pitch {cfg['pitch']:.2f}  speed {cfg['speed']:.2f}"]
    for key, (stem, desc) in VOICE_CATALOG.items():
        mark = '*' if key == cfg['voice'] else ' '
        have = 'ready' if (VOICE_DIR / (stem + '.onnx')).is_file() else 'missing'
        lines.append(f'{mark} {key:9} {desc} ({have})')
    lines.append('/voice pick <name> · /voice sample [name] · /voice pitch <0.5-2> · /voice speed <0.5-2>')
    return '\n'.join(lines)

def _pitch_shift(path: str, pitch: float) -> None:
    """Pitch-shift a 16-bit mono WAV in place (resample + overlap-add stretch)."""
    import wave
    import numpy as np
    with wave.open(path, 'rb') as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float64)
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    # Resample: higher pitch = shorter.
    idx = np.arange(0, len(audio), pitch)
    shifted = np.interp(idx, np.arange(len(audio)), audio)
    # Overlap-add time-stretch back to the original length.
    win, hop = 2048, 512
    window = np.hanning(win)
    out = np.zeros(len(audio) + win)
    norm = np.zeros_like(out)
    pos_out = 0.0
    while pos_out < len(audio):
        pos_in = pos_out / pitch
        start = int(pos_in)
        frame = shifted[start:start + win]
        if len(frame) < win:
            frame = np.pad(frame, (0, win - len(frame)))
        o = int(pos_out)
        out[o:o + win] += frame * window
        norm[o:o + win] += window
        pos_out += hop
    out = out[:len(audio)] / np.maximum(norm[:len(audio)], 1e-6)
    peak = max(1.0, float(abs(out).max(initial=0)))
    if peak > 32767:
        out *= 32767 / peak
    with wave.open(path, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate)
        wav.writeframes(out.astype(np.int16).tobytes())

def _voice_synth(text: str, path: str, name: str | None = None) -> str:
    """Synthesize text to a WAV file with the chosen/profile voice. Returns voice name."""
    import wave
    text = ' '.join(re.sub(r'[*_`#>\[\]]', '', str(text)).split())[:600]
    cfg = _voice_config()
    voice_name, voice = _voice_resolve(name)
    if not voice.is_file():
        raise RuntimeError(f'piper voice missing: {voice}')
    try:
        from piper_tts import PiperVoice
        from piper_tts.config import SynthesisConfig
    except ImportError as e:
        raise RuntimeError('piper-tts not installed: pip install piper-tts') from e
    if _voice_state.get('piper_path') != str(voice):
        _voice_state['piper'] = PiperVoice.load(str(voice))
        _voice_state['piper_path'] = str(voice)
    with wave.open(path, 'wb') as wav:
        _voice_state['piper'].synthesize_wav(
            text, wav, syn_config=SynthesisConfig(length_scale=1.0 / cfg['speed']))
    if abs(cfg['pitch'] - 1.0) > 0.01:
        _pitch_shift(path, cfg['pitch'])
    return voice_name

def _voice_speak(text: str, name: str | None = None) -> None:
    import shutil, subprocess, tempfile
    if not str(text).strip():
        return
    if not shutil.which('aplay'):
        raise RuntimeError('aplay not found (install alsa-utils)')
    fd, path = tempfile.mkstemp(suffix='.wav', prefix='evo-speak-')
    os.close(fd)
    try:
        _voice_synth(text, path, name)
        subprocess.run(['aplay', '-q', path], timeout=120)
    finally:
        try: os.unlink(path)
        except OSError: pass

def _voice_command(arg: str) -> str | None:
    """Handle /voice list|pick|sample|pitch|speed. Returns text to print, or None."""
    parts = arg.split()
    if not parts:
        return None
    cmd, rest = parts[0].lower(), parts[1:]
    cfg = _voice_config()
    if cmd == 'list':
        return _voice_list()
    if cmd == 'pick' and rest:
        name, path = _voice_resolve(rest[0])
        if not path.is_file():
            raise RuntimeError(f'voice file missing: {path}')
        cfg['voice'] = name; _voice_save(cfg)
        return f"EVO voice set to {name} (pitch {cfg['pitch']:.2f}, speed {cfg['speed']:.2f}). /voice sample to hear it."
    if cmd == 'sample':
        name = rest[0] if rest else None
        _voice_speak(VOICE_SAMPLE, name)
        return 'Sample spoken' + (f' in {name}.' if name else '.')
    if cmd in ('pitch', 'speed') and rest:
        try:
            value = float(rest[0])
        except ValueError:
            raise RuntimeError(f'usage: /voice {cmd} <0.5-2.0>')
        cfg[cmd] = min(2.0, max(0.5, value)); _voice_save(cfg)
        return f"EVO voice {cmd} set to {cfg[cmd]:.2f} ({cfg['voice']}). /voice sample to hear it."
    return None

def main():
    parser = argparse.ArgumentParser(description='EVOCODE — your local shell agent')
    parser.add_argument('prompt', nargs='*', help='Optional single task; omit for interactive chat')
    parser.add_argument('-C', '--workspace', default=os.getcwd())
    parser.add_argument('--memory', default=str(BASE / 'MEMORY.md'))
    parser.add_argument('--model', default=None, help='Model name at the endpoint (default: $EVO_MODEL or evo)')
    parser.add_argument('--base-url', default=None, help='OpenAI-compatible base URL (default: $EVO_BASE_URL)')
    parser.add_argument('--api-key-env', default=None, help='Env var holding the API key (default: EVO_API_KEY)')
    parser.add_argument('--system', action='store_true', help='Print a live system overview without using the model')
    parser.add_argument('--connect', metavar='SERVICE', help='Guided connect in EVO headed browser: --connect facebook|messenger. You log in yourself; password/2FA never seen or stored.')
    parser.add_argument('--signup', metavar='SERVICE', help='Guided account creation in EVO headed browser (e.g. --signup gmail [--username name]). Pauses for you to enter password/phone.')
    parser.add_argument('--username', default='', help='Username for --signup')
    parser.add_argument('--verbose', action='store_true', help='Show full tool output and code (default: quiet summaries; EVO_VERBOSE=1 also works)')
    parser.add_argument('--yes', action='store_true', help='Auto-approve tool actions (hard stops still block). Needed for non-interactive runs that write.')
    parser.add_argument('--store-credential', metavar='NAME', help='Store a connector credential encrypted (value read hidden, never printed)')
    parser.add_argument('--list-credentials', action='store_true', help='List stored credential names (never values)')
    parser.add_argument('--delete-credential', metavar='NAME', help='Delete a stored credential')
    parser.add_argument('--run-due', action='store_true', help='Run due scheduled tasks once and exit (for cron/systemd)')
    parser.add_argument('--daemon', action='store_true', help='Run background daemon: queued background tasks + due schedules, forever (single instance)')
    parser.add_argument('--daemon-once', action='store_true', help='Run queued background tasks + due schedules once and exit')
    parser.add_argument('--install-daemon', action='store_true', help='Install/enable systemd user service for evo --daemon')
    parser.add_argument('--caretaker', action='store_true', help='Run caretaker audit once (dry-run unless --yes fixes safe issues)')
    parser.add_argument('--voice', nargs='*', metavar='CMD', help='Voice picker: --voice list | pick <name> | sample [name] | pitch <x> | speed <x>')
    parser.add_argument('--doctor', action='store_true', help='Print EVO self-check (model/memory/tools/connectors/disk/GPU/voice/browser) and exit')
    args = parser.parse_args()
    if args.voice is not None:
        try:
            out = _voice_command(' '.join(args.voice) or 'list')
            print(out or 'Usage: evo --voice list|pick <name>|sample [name]|pitch <x>|speed <x>')
            return 0 if out else 1
        except Exception as e:
            print('Voice error: ' + str(e)[:300], file=sys.stderr); return 1
    if args.connect:
        service = args.connect.strip().lower()
        if service not in ('facebook', 'messenger'):
            print('Guided connect: evo --connect facebook  or  evo --connect messenger'); return 1
        os.environ['EVO_BROWSER_HEADED'] = '1'
        import tools as _tools
        try:
            result = _tools.browser_connect(service, announce=print)
            print(result)
            return 0 if result.startswith('✓') else 1
        except KeyboardInterrupt:
            print('Connect cancelled.'); return 130
        except Exception as e:
            print('Connect error: ' + ' '.join(str(e).split())[:300], file=sys.stderr); return 1
        finally:
            _tools.browser_close()
    if args.signup:
        if args.signup.lower() != 'gmail':
            print('Only gmail signup is guided right now.'); return 1
        os.environ['EVO_BROWSER_HEADED'] = '1'
        import tools as _tools
        try:
            print(_tools.browser_signup_gmail(username=args.username))
            input('Press Enter here when signup is finished (browser stays open until then)… ')
            import getpass
            import core as encryption
            addr = input('EVO email address created (blank to skip wiring): ').strip()
            if addr:
                encryption.store_credential('EVO_EMAIL', addr)
                pw = getpass.getpass('App password for EVO email (hidden, stored encrypted; blank to skip): ')
                if pw:
                    encryption.store_credential('EVO_EMAIL_PASSWORD', pw)
                print('Email wired: ' + addr + '. Try email_inbox in EVO.')
            _tools.browser_close()
        except Exception as e:
            print('Signup error: ' + ' '.join(str(e).split())[:300], file=sys.stderr); return 1
        return 0
    if args.store_credential or args.list_credentials or args.delete_credential:
        import core as encryption
        try:
            if args.list_credentials:
                names = encryption.list_credentials()
                print('Stored credentials: ' + (', '.join(names) or 'none'))
            elif args.delete_credential:
                print('Deleted.' if encryption.delete_credential(args.delete_credential) else 'No such credential.')
            else:
                import getpass
                value = getpass.getpass(f'Value for {args.store_credential} (hidden): ')
                encryption.store_credential(args.store_credential, value)
                print(f'Stored {args.store_credential} encrypted.')
        except (ValueError, OSError) as e:
            print('Error: ' + str(e), file=sys.stderr); return 1
        return 0
    if not Path(args.workspace).is_dir():
        parser.error(f'workspace is not a directory: {args.workspace}')
    MAX_DISPLAY = 60

    def _truncate(text):
        lines = text.splitlines()
        if len(lines) > MAX_DISPLAY:
            return '\n'.join(lines[:MAX_DISPLAY]) + f'\n... ({len(lines)} lines total, showing first {MAX_DISPLAY})'
        return text

    verbose = [bool(args.verbose or os.environ.get('EVO_VERBOSE') == '1')]
    show_code = [False]
    reply_started = [False]
    reply_text: list[str] = []
    last_tool: list = [('', {})]
    collapser = [_CodeCollapser()]
    _spin = {'stop': None, 'thread': None}
    def _spin_stop():
        if _spin['stop'] is not None:
            _spin['stop'].set()
            _spin['thread'].join(timeout=1)
            _spin['stop'] = _spin['thread'] = None
            print('\r\033[2K', end='', flush=True)
    def _spin_start(label='thinking'):
        if _spin['stop'] is not None or not sys.stdout.isatty():
            return
        import threading
        stop = threading.Event()
        def spin():
            frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
            i = 0
            while not stop.wait(.09):
                print('\r  ' + tint(frames[i % len(frames)], '38;2;201;162;39') + ' ' + label + '…',
                      end='', flush=True)
                i += 1
        _spin['stop'] = stop
        _spin['thread'] = threading.Thread(target=spin, daemon=True)
        _spin['thread'].start()
    def _flush_reply():
        tail = collapser[0].flush()
        if tail:
            if not reply_started[0]:
                print(chr(10) + 'EVO › ', end='', flush=True)
                reply_started[0] = True
            print(safe(tail), end='', flush=True)
    def emit(kind, value):
        if kind != 'status':
            _spin_stop()
        if kind == 'token':
            reply_text.append(str(value))
            text = safe(value) if verbose[0] else safe(collapser[0].feed(str(value)))
            if text:
                if not reply_started[0]:
                    print(chr(10) + 'EVO › ', end='', flush=True)
                    reply_started[0] = True
                print(text, end='', flush=True)
        elif kind == 'tool':
            _flush_reply()
            reply_started[0] = False
            last_tool[0] = (value['name'], value.get('arguments') or {})
            print('\n→ ' + safe(value['name']) + safe(_tool_summary(*last_tool[0])), flush=True)
        elif kind == 'result':
            if verbose[0]:
                print(_truncate(safe(value)), flush=True)
            else:
                print(_summarize_result(last_tool[0][0], last_tool[0][1], str(value)), flush=True)
        elif kind == 'notice':
            _flush_reply()
            text = _truncate(safe(value)) if verbose[0] else _collapse_code(safe(value), show_code[0])
            print('\n' + text, flush=True)
        elif kind == 'status':
            _spin_start('thinking')

    approve = make_approve(args.yes)

    if args.base_url:
        os.environ['EVO_BASE_URL'] = args.base_url
    if args.model:
        os.environ['EVO_MODEL'] = args.model
    if args.api_key_env:
        os.environ['EVO_API_KEY_ENV'] = args.api_key_env
    agent = Agent(args.workspace, approve, emit, model=args.model, memory_path=args.memory,
                  base_url=args.base_url)
    if args.doctor:
        import tools as _tools
        print(safe(_tools.doctor(agent)))
        return 0
    if args.caretaker:
        from orchestrator import Caretaker
        print(safe(Caretaker(agent).run(dry_run=not args.yes)))
        return 0
    def _run_scheduled(prompt):
        # Scheduled work: own agent, writes denied unless --yes/EVO_AUTO_APPROVE.
        child = Agent(args.workspace, make_approve(args.yes), lambda kind, value: None,
                      model=args.model, memory_path=args.memory, base_url=args.base_url)
        child.run(prompt)
        final = [m.get('content', '') for m in child.messages
                 if m.get('role') == 'assistant' and m.get('content')]
        return final[-1] if final else '(no result)'
    if args.run_due:
        import tools as _tools
        lines = _tools.run_due_schedules(_run_scheduled)
        print('\n'.join(lines) if lines else 'No schedules due.')
        return 0
    if args.install_daemon:
        import shutil as _sh, subprocess as _sp
        unit_dir = Path.home() / '.config' / 'systemd' / 'user'
        unit_dir.mkdir(parents=True, exist_ok=True)
        evo_bin = _sh.which('evo') or str(Path.home() / '.local' / 'bin' / 'evo')
        unit = unit_dir / 'evo.service'
        unit.write_text(
            '[Unit]\nDescription=EVO background daemon\nAfter=network.target\n\n'
            '[Service]\nType=simple\n'
            f'ExecStart={evo_bin} --daemon\nWorkingDirectory={BASE}\n'
            'Restart=on-failure\nRestartSec=5\n\n'
            '[Install]\nWantedBy=default.target\n', encoding='utf-8')
        print(f'Wrote {unit}')
        if _sh.which('systemctl'):
            for cmd in (['systemctl', '--user', 'daemon-reload'],
                        ['systemctl', '--user', 'enable', '--now', 'evo.service']):
                r = _sp.run(cmd, capture_output=True, text=True, timeout=30)
                print(' '.join(cmd), '->', r.returncode,
                      (r.stdout + r.stderr).strip()[:200])
            r = _sp.run(['systemctl', '--user', 'is-active', 'evo.service'],
                        capture_output=True, text=True, timeout=30)
            print('evo.service:', r.stdout.strip() or r.stderr.strip())
        else:
            print('systemctl not available; unit written, enable it manually.')
        return 0
    if args.daemon or args.daemon_once:
        import fcntl, time as _time, tools as _tools
        lock_path = BASE / 'data' / 'daemon.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_f = lock_path.open('a+')
        try:
            fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('EVO daemon already running (lock held).'); return 1
        lock_f.write(str(os.getpid())); lock_f.flush()
        _tools.bg_reset_running()
        def _run_bg(item):
            child = Agent(item.get('workspace') or args.workspace,
                          make_approve(bool(item.get('yes')) or args.yes),
                          lambda kind, value: None, model=args.model,
                          memory_path=args.memory, base_url=args.base_url)
            child.run(item['prompt'])
            final = [m.get('content', '') for m in child.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            return final[-1] if final else '(no result)'
        print(f"EVO daemon {'once' if args.daemon_once else 'running'} (pid {os.getpid()}); "
              'queued tasks + due schedules; writes denied unless task pre-approved.', flush=True)
        try:
            while True:
                for line in _tools.run_background_queue(_run_bg):
                    print(safe(line), flush=True)
                for line in _tools.run_due_schedules(_run_scheduled):
                    print(safe(line), flush=True)
                # caretaker pass on interval (default 24h, EVO_CARETAKER_HOURS)
                try:
                    import json as _json, time as _t
                    _state_f = BASE / 'data' / 'caretaker.json'
                    _state = _json.loads(_state_f.read_text()) if _state_f.is_file() else {}
                    _every = float(os.environ.get('EVO_CARETAKER_HOURS', '24')) * 3600
                    if _t.time() - float(_state.get('last', 0)) >= _every:
                        from orchestrator import Caretaker as _Caretaker
                        print(safe(_Caretaker(agent).run(dry_run=False)), flush=True)  # daemon caretaker fixes safe issues
                        _state_f.write_text(_json.dumps({'last': _t.time()}))
                except Exception:
                    pass  # caretaker must never kill the daemon
                if args.daemon_once:
                    return 0
                _time.sleep(2)
        except KeyboardInterrupt:
            print('EVO daemon stopped.'); return 0
    _busy = [False]
    if not args.prompt:
        import threading as _threading
        def _scheduler_loop():
            import tools as _tools
            while True:
                _threading.Event().wait(15)
                if _busy[0]:
                    continue
                try:
                    _tools.run_due_schedules(
                        _run_scheduled,
                        emit=lambda line: print('\n' + safe(line) + '\nBat › ', end='', flush=True))
                except Exception:
                    pass  # scheduler must never crash the shell
        _threading.Thread(target=_scheduler_loop, daemon=True, name='evo-scheduler').start()
    if args.system:
        print(safe(agent.system_info()))
        return 0
    banner()
    connected, status = connection(args.model)
    if not connected:
        print(tint('\n  NOT READY — Check the model endpoint before sending a task.\n', '1;33'))
    agent.messages = []
    try:  # caretaker left a note since last startup?
        _note = BASE / 'notes' / 'caretaker.md'
        _seen = BASE / 'data' / 'caretaker.seen'
        if _note.is_file() and (not _seen.is_file() or _note.stat().st_mtime > _seen.stat().st_mtime):
            _last = [l for l in _note.read_text(encoding='utf-8', errors='replace').splitlines() if l.startswith('## Caretaker')]
            print('  🧹 caretaker ran — note left in notes/caretaker.md' + (f' ({_last[-1][3:]})' if _last else ''))
            _seen.parent.mkdir(parents=True, exist_ok=True); _seen.write_text('seen')
    except OSError:
        pass
    initial = list(agent.messages)
    def interrupt(signum, frame):
        agent.cancel.set()
    while True:
        try:
            prompt = ' '.join(args.prompt) if args.prompt else input('\nBat › ').strip()
        except (EOFError, KeyboardInterrupt):
            print(); return 0
        if not prompt:
            continue
        if prompt in ('/exit', '/quit'):
            return 0
        if prompt == '/doctor':
            import tools as _tools
            print(safe(_tools.doctor(agent))); continue
        if prompt.startswith('/verify'):
            arg = prompt[len('/verify'):].strip()
            if arg == 'off':
                agent.verify_enabled = False; print('Auto-verify OFF.')
            elif arg == 'on':
                agent.verify_enabled = True; print('Auto-verify ON (syntax' + (f" + `{agent.verify_cmd}`" if agent.verify_cmd else '') + ').')
            elif arg:
                agent.verify_cmd = arg; agent.verify_enabled = True
                print(f'Verify command set: `{arg}` (approval-gated after code edits).')
            else:
                print('Auto-verify ' + ('ON' if agent.verify_enabled else 'OFF') +
                      (f", command `{agent.verify_cmd}`" if agent.verify_cmd else ', syntax only') +
                      '. /verify <cmd> | on | off')
            continue
        if prompt in ('/goals', '/schedules', '/skills'):
            import tools as _tools
            print(safe({'/goals': _tools.goal_list, '/schedules': _tools.schedule_list,
                        '/skills': _tools.skill_list}[prompt]())); continue
        if prompt == '/system':
            print(safe(agent.system_info())); continue
        if prompt == '/memory':
            print(safe(agent.read_memory())); continue
        if prompt == '/clear':
            agent.messages = list(initial); print('Conversation cleared; persistent memory retained.'); continue
        if prompt.startswith('/caretaker'):
            target = prompt[len('/caretaker'):].strip()
            if not target:
                # Rotation mode: pick next file, review, log
                file_path, status = _next_caretaker_file()
                if file_path is None:
                    print('Caretaker: ' + status); continue
                print(f'Caretaker rotation: {status}')
                prompt = (
                    f'Caretaker pass on {file_path}. Read the file first (in slices if big). '
                    'List every real issue you find with line numbers: bugs, dead code, '
                    'structure, spelling, punctuation, simplification with same output. '
                    'Rank worst first. Do NOT edit anything yet. End by proposing the '
                    'single safest fix and asking me to approve it. If the file is clean, '
                    'say so plainly. Never invent issues. '
                    'After completing the review, update the caretaker log entry for this file '
                    'with the actual findings count.')
            else:
                prompt = (
                    f'Caretaker pass on {target}. Read the file first (in slices if big). '
                    'List every real issue you find with line numbers: bugs, dead code, '
                    'structure, spelling, punctuation, simplification with same output. '
                    'Rank worst first. Do NOT edit anything yet. End by proposing the '
                    'single safest fix and asking me to approve it. If the file is clean, '
                    'say so plainly. Never invent issues.')
        if prompt.startswith('/connect'):
            print('Run from shell: evo --connect facebook  (or messenger) — opens EVO headed browser, you log in yourself')
            continue
        if prompt.startswith('/signup'):
            print('Run from shell: evo --signup gmail --username <name>  (opens EVO headed browser, pauses for your password/phone)')
            continue
        if prompt in ('/verbose', '/verbose on', '/verbose off', '/verbose status', '/quiet'):
            if prompt.endswith('status'):
                print('Verbose ' + ('ON — full tool output and code.' if verbose[0] else 'OFF — quiet summaries. /verbose for full output.'))
            else:
                verbose[0] = prompt in ('/verbose', '/verbose on')
                print('Verbose ON — full tool output and code. /quiet to go back.' if verbose[0] else 'Quiet — summaries only. /verbose for full output.')
            continue
        if prompt.startswith('/voice ') and prompt.split()[1] in ('list', 'pick', 'sample', 'pitch', 'speed'):
            try:
                print(_voice_command(prompt[len('/voice '):]))
            except Exception as e:
                print('Voice error: ' + str(e)[:300])
            continue
        if prompt in ('/voice on', '/voice off', '/voice status'):
            if prompt.endswith('status'):
                print('Voice replies ' + ('ON' if _voice_state['speak'] else 'OFF') +
                      '. /voice records; /voice list|pick|sample sets EVO voice.')
            else:
                _voice_state['speak'] = prompt.endswith('on')
                print('Voice replies ' + ('ON — EVO will speak its answers.' if _voice_state['speak'] else 'OFF.'))
            continue
        if prompt == '/voice wake':
            try:
                heard = _voice_wake()
            except KeyboardInterrupt:
                print('Wake mode off.'); continue
            except Exception as e:
                print('Voice error: ' + str(e)[:300]); continue
            if not heard:
                print('Heard nothing — try again.'); continue
            print('Heard: ' + heard); prompt = heard
        if prompt == '/voice':
            try:
                heard = _voice_record()
            except Exception as e:
                print('Voice error: ' + str(e)[:300]); continue
            if not heard:
                print('Heard nothing — try again closer to the mic.'); continue
            print('Heard: ' + heard)
            prompt = heard
        if prompt == '/remember':
            print('Usage: /remember NOTE'); continue
        if not connected and not prompt.startswith('/remember '):
            if args.prompt:
                return 1  # NOT READY already shown above
            print('NOT READY — model is not connected; task not sent.')
            continue
        agent.cancel.clear()
        previous = signal.signal(signal.SIGINT, interrupt)
        failed = False
        try:
            if prompt.startswith('/remember '):
                print(_summarize_result('remember', {}, str(agent.execute('remember', {'note': prompt[len('/remember '):]}))) if not verbose[0] else safe(agent.execute('remember', {'note': prompt[len('/remember '):]})))
            else:
                reply_started[0] = False
                reply_text.clear()
                show_code[0] = _asked_for_code(prompt)
                collapser[0] = _CodeCollapser(show=show_code[0])
                _busy[0] = True
                try:
                    agent.run(prompt)
                finally:
                    _busy[0] = False
                _spin_stop()
                _flush_reply()
                if _voice_state['speak'] and reply_text:
                    try:
                        _voice_speak(''.join(reply_text))
                    except Exception as e:
                        print('\nVoice error: ' + str(e)[:300])
            print()
        except Cancelled:
            print('\nStopped. Completed actions remain in place.')
            failed = True
        except KeyboardInterrupt:
            print('\nStopped. Completed actions remain in place.')
            failed = True
        except OSError as e:
            print('\nError: model or network unreachable (' + safe(str(e)[:200]) + '). Check the endpoint, then retry.', file=sys.stderr)
            failed = True
        except Exception as e:
            if verbose[0]:
                import traceback; traceback.print_exc()
            print('\nError: ' + safe(' '.join(str(e).split())[:200]), file=sys.stderr)
            failed = True
        finally:
            _spin_stop()
            signal.signal(signal.SIGINT, previous)
        if args.prompt:
            return 1 if failed else 0

if __name__ == '__main__':
    sys.exit(main())
