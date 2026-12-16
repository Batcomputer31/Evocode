"""EVO voice, own Python pipeline: ears (whisper), wake, prosody, speak.
Qwen3-TTS clone is the default voice; Kokoro/Piper are local fallbacks.
Chunking, pauses, tuning, mixing are ours."""
import json
import os
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent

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
            if len(audio) == 0 or float((audio ** 2).mean() ** 0.5) < 0.008:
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
KOKORO_DIR = VOICE_DIR / 'kokoro'
QWEN_DIR = VOICE_DIR / 'qwen'
CLONE_DIR = VOICE_DIR / 'clones' / 'evo'
# Qwen3-TTS 1.7B Base (GGUF via llama.cpp, Apache-2.0) clones the reference
# clip in CLONE_DIR and is the default; Kokoro George is the fallback if
# Qwen, llama-tts, or the reference is unavailable. Piper stays last resort.
VOICE_CATALOG = {
    'qwen': ('qwen:clone', 'Real cloned male voice (Qwen3-TTS, Kokoro fallback)'),
    'emma': ('kokoro:bf_emma', 'British female, natural and professional (Kokoro)'),
    'heart': ('kokoro:af_heart', 'American female, most natural (Kokoro)'),
    'george': ('kokoro:bm_george', 'British male, natural (Kokoro)'),
    'michael': ('kokoro:am_michael', 'American male, natural (Kokoro)'),
    'cori': ('en_GB-cori-high', 'British female, high quality (Piper)'),
    'alan': ('en_GB-alan-medium', 'British male, clear and professional'),
    'jenny': ('en_GB-jenny_dioco-medium', 'British female, clear and professional'),
    'northern': ('en_GB-northern_english_male-medium', 'Northern English male'),
    'lessac': ('en_US-lessac-medium', 'American female, clear'),
    'amy': ('en_US-amy-medium', 'American female'),
    'ryan': ('en_US-ryan-medium', 'American male'),
}
VOICE_SAMPLE = "Hello Bat. I'm EVO. I'll keep it clear, plain, and to the point."
# Tuned male presets: lower pitch + slightly slower = calmer, less robotic.
VOICE_TUNING = {'george': (0.94, 0.96), 'michael': (0.97, 0.98),
                'alan': (0.95, 0.97), 'northern': (0.96, 0.97), 'ryan': (0.97, 0.98)}

def _voice_config() -> dict:
    cfg = {'profile': 'evo', 'voice': 'qwen', 'pitch': 1.0, 'speed': 1.0}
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
        stem = VOICE_CATALOG[wanted][0]
        return wanted, _voice_stem_path(stem)
    for key, (stem, _desc) in VOICE_CATALOG.items():
        names = {stem.lower(), stem.removeprefix('kokoro:').removeprefix('qwen:').lower()}
        if '-' in stem:
            names.add(stem.split('-')[1].lower())
        if wanted in names:
            return key, _voice_stem_path(stem)
    path = Path(os.environ.get('EVO_PIPER_VOICE', '')) if name is None else Path(wanted)
    if path.is_file():
        return path.stem, path
    raise RuntimeError('unknown voice: ' + wanted + ' — try /voice list')

def _voice_stem_path(stem: str) -> Path:
    if stem.startswith('qwen:'):
        return _qwen_paths()['model'] or QWEN_DIR / 'Qwen3-TTS-12Hz-1.7B-Base-Q4_K_M.gguf'
    if stem.startswith('kokoro:'):
        return KOKORO_DIR / 'kokoro-v1.0.onnx'
    return VOICE_DIR / (stem + '.onnx')

def _qwen_paths() -> dict:
    """Locate llama-tts, Qwen3-TTS GGUF + mmproj, and the clone reference.

    Env overrides: EVO_LLAMA_TTS, EVO_QWEN_TTS_MODEL, EVO_QWEN_TTS_MMPROJ,
    EVO_QWEN_REFERENCE, EVO_QWEN_SPEAKER_TEXT. Models may live in
    ~/.config/evocode/voices/qwen/ or the Hugging Face cache. The reference
    is clones/evo/reference.wav (+ reference.txt transcript); replacing those
    two files re-clones EVO in a new voice (consent-only)."""
    import shutil
    def first(env, candidates):
        if os.environ.get(env):
            return Path(os.environ[env])
        for c in candidates:
            if c and Path(c).is_file():
                return Path(c)
        return None
    hf = Path.home() / '.cache/huggingface/hub'
    snap = 'models--ggml-org--Qwen3-TTS-12Hz-1.7B-Base-GGUF/snapshots/*'
    model = first('EVO_QWEN_TTS_MODEL',
                  sorted(QWEN_DIR.glob('Qwen3-TTS*.gguf')) +
                  sorted(hf.glob(snap + '/Qwen3-TTS*.gguf')))
    mmproj = first('EVO_QWEN_TTS_MMPROJ',
                   sorted(QWEN_DIR.glob('mmproj-Qwen3-TTS*.gguf')) +
                   sorted(hf.glob(snap + '/mmproj-Qwen3-TTS*.gguf')))
    reference = first('EVO_QWEN_REFERENCE',
                      [CLONE_DIR / 'reference.wav',
                       BASE / 'workspace/voice-samples/george.wav'])
    transcript = os.environ.get('EVO_QWEN_SPEAKER_TEXT', '')
    if not transcript and (CLONE_DIR / 'reference.txt').is_file():
        transcript = (CLONE_DIR / 'reference.txt').read_text(encoding='utf-8').strip()
    if not transcript and reference and reference.name == 'george.wav':
        transcript = VOICE_SAMPLE
    binary = first('EVO_LLAMA_TTS',
                   [Path.home() / 'llama.cpp/build/bin/llama-tts',
                    shutil.which('llama-tts')])
    return {'bin': binary, 'model': model, 'mmproj': mmproj,
            'reference': reference, 'transcript': transcript}

def _voice_ready(name: str) -> bool:
    stem = VOICE_CATALOG.get(name, ('',))[0]
    if stem.startswith('qwen:'):
        paths = _qwen_paths()
        return all(paths[k] and Path(paths[k]).is_file()
                   for k in ('bin', 'model', 'mmproj', 'reference'))
    return _voice_resolve(name)[1].is_file()

def _voice_list() -> str:
    cfg = _voice_config()
    lines = [f"EVO voice profile: {cfg['voice']}  pitch {cfg['pitch']:.2f}  speed {cfg['speed']:.2f}"]
    for key, (stem, desc) in VOICE_CATALOG.items():
        mark = '*' if key == cfg['voice'] else ' '
        have = 'ready' if _voice_ready(key) else 'missing'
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


def _prosody_chunks(text: str) -> list[tuple[str, float]]:
    """Own prosody: split into speakable chunks with pause after each (sec).
    Sentence 0.28, clause 0.14, paragraph 0.45, question/exclaim lift kept."""
    text = re.sub(r'[*_`#>[\]]', '', str(text))
    text = re.sub(r'https?://\S+', 'link', text)
    chunks = []
    for para in re.split(r'\n\s*\n', text):
        for sent in re.split(r'(?<=[.!?])\s+', ' '.join(para.split())):
            sent = sent.strip()
            if not sent:
                continue
            parts = re.split(r'(?<=[,;:])\s+', sent) if len(sent) > 110 else [sent]
            for i, part in enumerate(parts):
                if part.strip():
                    pause = 0.28 if i == len(parts) - 1 else 0.14
                    chunks.append((part.strip()[:300], pause))
        if chunks:
            chunks[-1] = (chunks[-1][0], 0.45)
    return chunks or [(str(text)[:300], 0.0)]

def _mix_chunks(parts: list[tuple[object, int, float]], path: str) -> None:
    """Join chunk audio with silence pauses, soft fade edges, normalize."""
    import wave
    import numpy as np
    rate = parts[0][1]
    out = []
    for audio, r, pause in parts:
        a = np.asarray(audio, dtype=np.float64)
        if r != rate and len(a):
            idx = np.linspace(0, len(a) - 1, int(len(a) * rate / r))
            a = np.interp(idx, np.arange(len(a)), a)
        fade = min(int(rate * 0.008), len(a) // 2)
        if fade > 0:
            ramp = np.linspace(0.2, 1.0, fade)
            a[:fade] *= ramp; a[-fade:] *= ramp[::-1]
        out.append(a)
        out.append(np.zeros(int(rate * pause)))
    audio = np.concatenate(out) if out else np.zeros(rate // 4)
    peak = float(abs(audio).max(initial=0)) or 1.0
    audio = audio * (0.89 / peak) if peak > 0.89 else audio
    with wave.open(path, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate)
        wav.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())

def _voice_synth(text: str, path: str, name: str | None = None) -> str:
    """Synthesize text to a WAV file with the chosen/profile voice. Returns voice name."""
    import wave
    text = ' '.join(re.sub(r'[*_`#>\[\]]', '', str(text)).split())[:600]
    cfg = _voice_config()
    voice_name, voice = _voice_resolve(name)
    stem = VOICE_CATALOG.get(voice_name, ('',))[0]
    if stem.startswith('qwen:'):
        try:
            return _qwen_synth(text, path, cfg)
        except Exception:
            if not (KOKORO_DIR / 'kokoro-v1.0.onnx').is_file():
                raise
            return _kokoro_synth(text, path, 'george', 'bm_george', cfg)
    if not voice.is_file():
        raise RuntimeError(f'voice model missing: {voice}')
    if stem.startswith('kokoro:'):
        return _kokoro_synth(text, path, voice_name,
                             stem.removeprefix('kokoro:'), cfg)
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

def _qwen_synth(text, path, cfg):
    """Real cloned voice: Qwen3-TTS GGUF via llama-tts, CPU only so it can
    run beside the LLM without GPU OOM. Raises on any failure; the caller
    falls back to Kokoro George."""
    import shutil, subprocess, tempfile
    paths = _qwen_paths()
    missing = [k for k in ('bin', 'model', 'mmproj', 'reference')
               if not paths[k] or not Path(paths[k]).is_file()]
    if missing:
        raise RuntimeError('qwen voice unavailable: ' + ', '.join(missing))
    fd, tmp = tempfile.mkstemp(suffix='.wav', prefix='evo-qwen-')
    os.close(fd)
    try:
        cmd = [str(paths['bin']), '-m', str(paths['model']),
               '-mm', str(paths['mmproj']), '-p', text,
               '--tts-lang', 'en',
               '--tts-speaker-file', str(paths['reference']),
               '-o', tmp, '--gpu-layers', '0', '--no-mmproj-offload']
        if paths['transcript']:
            cmd += ['--tts-speaker-text', paths['transcript']]
        timeout = max(120, min(600, 60 + len(text)))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) < 1000:
            tail = (r.stderr or r.stdout or '').strip()[-300:]
            raise RuntimeError(f'llama-tts failed ({r.returncode}): {tail}')
        shutil.move(tmp, path)  # /tmp may be another filesystem
    finally:
        try: os.unlink(tmp)
        except OSError: pass
    if abs(cfg['pitch'] - 1.0) > 0.01:
        _pitch_shift(path, cfg['pitch'])
    return 'qwen'

def _kokoro_synth(text, path, voice_name, kokoro_voice, cfg):
    """Natural local voice: Kokoro-82M ONNX, no cloud, no paid service."""
    import wave
    try:
        from kokoro_onnx import Kokoro
    except ImportError as e:
        raise RuntimeError('kokoro-onnx not installed: pip install kokoro-onnx') from e
    if _voice_state.get('kokoro') is None:
        _voice_state['kokoro'] = Kokoro(
            str(KOKORO_DIR / 'kokoro-v1.0.onnx'),
            str(KOKORO_DIR / 'voices-v1.0.bin'))
    pitch, speed = VOICE_TUNING.get(voice_name, (cfg['pitch'], cfg['speed']))
    if os.environ.get('EVO_VOICE_PITCH') or os.environ.get('EVO_VOICE_SPEED'):
        pitch, speed = cfg['pitch'], cfg['speed']
    lang = 'en-gb' if kokoro_voice.startswith(('bf_', 'bm_')) else 'en-us'
    parts = []
    for chunk, pause in _prosody_chunks(text):
        samples, rate = _voice_state['kokoro'].create(
            chunk, voice=kokoro_voice, speed=speed, lang=lang)
        parts.append((samples, rate, pause))
    _mix_chunks(parts, path)
    if abs(pitch - 1.0) > 0.01:
        _pitch_shift(path, pitch)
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

def voice_speak_file(text: str, workspace, name: str | None = None,
                     play: bool = False) -> str:
    """Chat-tool voice: synthesize WAV under workspace/voice, optionally
    play it on the host speaker. Returns outcome with path + voice used."""
    import datetime, shutil, subprocess
    clean = ' '.join(str(text).split())
    if not clean:
        raise ValueError('nothing to speak')
    out_dir = Path(workspace).expanduser() / 'voice'
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    path = out_dir / f'voice-{stamp}-{os.getpid()}.wav'
    voice_name = _voice_synth(clean, str(path), name)
    played = ''
    if play:
        if not shutil.which('aplay'):
            raise RuntimeError('aplay not found (install alsa-utils)')
        subprocess.run(['aplay', '-q', str(path)], timeout=120, check=True)
        played = ', played on host speaker'
    return (f'Spoke in {voice_name} voice{played}. '
            f'Audio: {path} ({path.stat().st_size} bytes)')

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
        if not _voice_ready(name):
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
