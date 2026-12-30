"""Evo video job: watch YouTube fast, produce videos locally.

Watch = transcript/captions skim first (InnerTube player data, cached),
browser visual only when a human actually needs to see it. No login,
no upload. Produce = script -> local voice -> Evo slides -> MP4
(PyAV/libx264+aac, no ffmpeg binary needed) + .srt captions + thumb.
"""
import html
import json
import re
import time
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parent
CACHE = BASE / 'data' / 'video-cache'
_ID = re.compile(r'(?:youtube\.com/(?:watch\?[^#]*v=|shorts/|live/|embed/)'
                 r'|youtu\.be/)([A-Za-z0-9_-]{11})')


def parse_youtube_id(url):
    m = _ID.search(str(url or ''))
    if m:
        return m.group(1)
    s = str(url or '').strip()
    return s if re.fullmatch(r'[A-Za-z0-9_-]{11}', s) else None


def _stamp(sec):
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def _slug(text, fallback='video'):
    s = re.sub(r'[^a-z0-9]+', '-', str(text or '').lower()).strip('-')
    return (s[:60] or fallback)


def _player(video_id):
    """InnerTube player data: metadata + caption tracks + streams.

    The watch-page HTML scrape took 24s and its timedtext came back
    empty (2026-12-30); this returns in ~4s with working captions.
    """
    import requests
    body = {'context': {'client': {
        'clientName': 'ANDROID', 'clientVersion': '20.10.38',
        'androidSdkVersion': 35, 'hl': 'en', 'gl': 'NZ'}},
        'videoId': video_id}
    r = requests.post(
        'https://www.youtube.com/youtubei/v1/player?prettyPrint=false',
        json=body, timeout=20,
        headers={'User-Agent': 'com.google.android.youtube/20.10.38 '
                               '(Linux; U; Android 14)',
                 'Content-Type': 'application/json'})
    r.raise_for_status()
    return r.json()


def _captions(player):
    import requests
    tracks = (player.get('captions', {})
              .get('playerCaptionsTracklistRenderer', {})
              .get('captionTracks', []))
    if not tracks:
        return [], ''
    def rank(t):
        lang = str(t.get('languageCode') or '')
        return (0 if lang.startswith('en') and not t.get('kind')
                else 1 if lang.startswith('en') else 2)
    track = sorted(tracks, key=rank)[0]
    r = requests.get(track['baseUrl'], timeout=20)
    r.raise_for_status()
    segs = []
    for p in ET.fromstring(r.text).iter('p'):
        text = ' '.join(''.join(p.itertext()).split())
        if text:
            segs.append({'start': int(p.get('t') or 0) / 1000.0,
                         'text': html.unescape(text)})
    return segs, str(track.get('languageCode') or '')


def _whisper_fallback(player, duration):
    """No captions: download smallest audio stream, transcribe local.

    Capped at 20 minutes; honest error beyond that or without stream.
    """
    if duration and duration > 1200:
        raise RuntimeError('no captions and video over 20 min; '
                           'audio transcribe path capped, not faked')
    fmts = [f for f in player.get('streamingData', {})
            .get('adaptiveFormats', [])
            if str(f.get('mimeType') or '').startswith('audio/')
            and f.get('url')]
    if not fmts:
        raise RuntimeError('no captions and no audio stream available')
    fmt = min(fmts, key=lambda f: int(f.get('bitrate') or 10 ** 9))
    import requests
    import tempfile
    ext = '.m4a' if 'mp4' in fmt['mimeType'] else '.webm'
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as fh:
        path = fh.name
        with requests.get(fmt['url'], stream=True, timeout=60) as r:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 16):
                fh.write(chunk)
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel('base', device='cpu', compute_type='int8')
        segments, _info = model.transcribe(path, language='en',
                                           vad_filter=True)
        return [{'start': float(s.start), 'text': s.text.strip()}
                for s in segments if s.text.strip()], 'whisper'
    finally:
        Path(path).unlink(missing_ok=True)


def fetch_video(url, refresh=False):
    """Metadata + timestamped transcript, disk-cached by video id."""
    vid = parse_youtube_id(url)
    if not vid:
        raise ValueError('not a YouTube URL/id I can parse: ' + str(url))
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE / f'{vid}.json'
    if cache_file.is_file() and not refresh:
        data = json.loads(cache_file.read_text(encoding='utf-8'))
        data['cached'] = True
        data['fetch_seconds'] = 0.0
        return data
    t0 = time.time()
    player = _player(vid)
    status = player.get('playabilityStatus', {}).get('status')
    det = player.get('videoDetails', {})
    if status not in (None, 'OK') or not det.get('title'):
        raise RuntimeError(f'video not playable here: {status or "no data"}')
    duration = int(det.get('lengthSeconds') or 0)
    segs, lang = _captions(player)
    source = 'captions'
    if not segs:
        segs, lang = _whisper_fallback(player, duration)
        source = 'whisper-audio'
    data = {'id': vid, 'url': f'https://www.youtube.com/watch?v={vid}',
            'title': det.get('title', ''), 'author': det.get('author', ''),
            'duration': duration, 'segments': segs, 'language': lang,
            'source': source, 'cached': False}
    tmp = cache_file.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    tmp.replace(cache_file)
    data['fetch_seconds'] = round(time.time() - t0, 1)
    return data


def _skim(data, question='', cap=6000):
    segs = data['segments']
    lines = [f"[{_stamp(s['start'])}] {s['text']}" for s in segs]
    full = '\n'.join(lines)
    if len(full) <= cap:
        return full
    words = {w for w in re.findall(r'[a-z]{4,}', question.lower())}
    if words:
        hits = [i for i, s in enumerate(segs)
                if words & set(re.findall(r'[a-z]{4,}',
                                           s['text'].lower()))]
        if hits:
            keep = sorted({j for i in hits
                           for j in range(max(0, i - 1),
                                          min(len(segs), i + 2))})
            out = '\n'.join(lines[i] for i in keep)
            if len(out) > cap:
                out = out[:cap] + '\n…(trimmed, full notes saved)'
            return out
    step = max(1, len(lines) // 60)
    return '\n'.join(lines[::step])[:cap] + '\n…(sampled, full notes saved)'


def watch(url, workspace, question='', refresh=False):
    """Watch = read the words fast. Saves timestamped notes, returns skim."""
    data = fetch_video(url, refresh=refresh)
    out_dir = Path(workspace).expanduser() / 'videos'
    out_dir.mkdir(parents=True, exist_ok=True)
    notes = out_dir / f"{data['id']}-{_slug(data['title'])}-notes.md"
    body = [f"# {data['title']}", '',
            f"- URL: {data['url']}", f"- Channel: {data['author']}",
            f"- Duration: {_stamp(data['duration'])}",
            f"- Transcript: {data['source']} ({data['language']})", '',
            '## Transcript', '']
    body += [f"[{_stamp(s['start'])}] {s['text']}"
             for s in data['segments']]
    notes.write_text('\n'.join(body) + '\n', encoding='utf-8')
    head = (f"Watched: {data['title']} — {data['author']}, "
            f"{_stamp(data['duration'])}, {data['source']} transcript "
            f"({len(data['segments'])} lines, "
            f"{'cache hit' if data['cached'] else str(data['fetch_seconds']) + 's fetch'}).\n"
            f"Notes: {notes}\n")
    return head + _skim(data, question)


# ---------- produce ----------

def _sentences(script):
    parts = re.split(r'(?<=[.!?])\s+', ' '.join(str(script).split()))
    return [p.strip() for p in parts if p.strip()][:24]


def _slide(title, caption, idx, total, size=(1280, 720)):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new('RGB', size, (4, 21, 12))
    d = ImageDraw.Draw(img)
    # deterministic star field (Matrix feel, cheap to render once)
    seed = 12345
    for _ in range(220):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x, y = seed % size[0], (seed // 7) % size[1]
        c = (30, 90, 55) if seed % 3 else (90, 70, 25)
        d.point((x, y), fill=c)
    d.rectangle([18, 18, size[0] - 19, size[1] - 19],
                outline=(176, 141, 46), width=2)
    logo = BASE / 'website' / 'evo-icon-192.png'
    if logo.is_file():
        try:
            icon = Image.open(logo).convert('RGBA').resize((84, 84))
            img.paste(icon, (44, 40), icon)
        except Exception:
            pass
    def font(n, bold=False):
        for p in (f"/usr/share/fonts/truetype/dejavu/"
                  f"DejaVuSans{'-Bold' if bold else ''}.ttf",):
            try:
                return ImageFont.truetype(p, n)
            except Exception:
                pass
        return ImageFont.load_default()
    d.text((150, 58), 'EVO NATION', font=font(34, True),
           fill=(212, 175, 55))
    d.text((150, 100), title[:64], font=font(30), fill=(220, 230, 220))
    # wrapped caption, centred
    words, lines, line = caption.split(), [], ''
    for w in words:
        if len(line) + len(w) > 42:
            lines.append(line)
            line = w
        else:
            line = f'{line} {w}'.strip()
    if line:
        lines.append(line)
    y = size[1] // 2 - len(lines) * 34
    for ln in lines[:6]:
        tw = d.textlength(ln, font=font(52, True))
        d.text(((size[0] - tw) / 2, y), ln, font=font(52, True),
               fill=(245, 248, 245))
        y += 68
    d.text((44, size[1] - 64), f'{idx + 1} / {total}',
           font=font(26), fill=(150, 170, 150))
    return img


def _srt_time(sec):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def produce(title, script, workspace, voice_name='george'):
    """Script -> voice -> Evo slides -> MP4 + SRT + thumbnail.

    Fast voice by default (Kokoro); the Qwen clone is CPU-slow and
    would make every render crawl. No upload: file + preview only.
    """
    import tempfile
    t0 = time.time()
    sents = _sentences(script)
    if not sents:
        raise ValueError('empty script')
    if sum(len(s) for s in sents) > 2400:
        raise ValueError('script too long for one video (2400 chars max)')
    out_dir = Path(workspace).expanduser() / 'videos'
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _slug(title)
    mp4 = out_dir / f'{slug}.mp4'
    import voice as _voice
    clips = []  # (sentence, wav_path, seconds, rate, pcm_bytes)
    with tempfile.TemporaryDirectory() as td:
        for i, sent in enumerate(sents):
            wav = str(Path(td) / f'{i}.wav')
            try:
                used = _voice._voice_synth(sent, wav, voice_name)
            except Exception:
                used = _voice._voice_synth(sent, wav, 'alan')
            with wave.open(wav, 'rb') as w:
                rate, frames = w.getframerate(), w.getnframes()
                pcm = w.readframes(frames)
                chans, width = w.getnchannels(), w.getsampwidth()
            if width != 2:
                raise RuntimeError('voice wav not 16-bit')
            if chans > 1:  # downmix to mono int16
                import numpy as np
                a = np.frombuffer(pcm, dtype=np.int16)
                a = a.reshape(-1, chans).mean(axis=1).astype(np.int16)
                pcm = a.tobytes()
                frames = len(a)
            clips.append((sent, frames / rate, rate, pcm))
        rate = clips[0][2]
        # resample any clip that differs (same voice => same rate)
        import numpy as np
        norm = []
        for sent, secs, r, pcm in clips:
            a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
            if r != rate:
                idx = np.linspace(0, len(a) - 1, int(len(a) * rate / r))
                a = np.interp(idx, np.arange(len(a)), a)
            norm.append((sent, len(a) / rate, a.astype(np.int16)))
        total = sum(c[1] for c in norm)
        slides = [_slide(title, s, i, len(norm))
                  for i, (s, _, _) in enumerate(norm)]
        thumb = out_dir / f'{slug}-thumb.jpg'
        slides[0].resize((640, 360)).save(thumb, quality=88)
        _encode(mp4, slides, norm, rate)
    srt = out_dir / f'{slug}.srt'
    at, blocks = 0.0, []
    for i, (sent, secs, _) in enumerate(norm):
        blocks.append(f'{i + 1}\n{_srt_time(at)} --> '
                      f'{_srt_time(at + secs)}\n{sent}\n')
        at += secs
    srt.write_text('\n'.join(blocks), encoding='utf-8')
    info = probe(mp4)
    return (f"Video produced: {mp4} ({mp4.stat().st_size} bytes, "
            f"{info['duration']:.1f}s, {info['video']}+{info['audio']}, "
            f"voice {used}, rendered in {time.time() - t0:.1f}s). "
            f"Captions: {srt}. Thumbnail: {thumb}. "
            f"Not uploaded — preview/approve first.")


def _encode(mp4, slides, clips, rate, fps=12):
    import av
    import numpy as np
    from fractions import Fraction
    out = av.open(str(mp4), 'w')
    vs = out.add_stream('libx264', rate=fps)
    vs.width, vs.height = slides[0].size
    vs.pix_fmt = 'yuv420p'
    vs.options = {'preset': 'veryfast', 'crf': '23'}
    vs.time_base = Fraction(1, fps)
    aus = out.add_stream('aac', rate=rate)
    aus.layout = 'mono'
    aus.time_base = Fraction(1, rate)
    audio = np.concatenate([c[2] for c in clips])
    # slide timeline in frames
    bounds, at = [], 0.0
    for _s, secs, _a in clips:
        bounds.append((at, at + secs))
        at += secs
    total_frames = max(1, int(round(at * fps)))
    # interleave in half-second chunks so muxer timestamps stay sane
    chunk = fps // 2
    audio_at = 0
    for f0 in range(0, total_frames, chunk):
        for f in range(f0, min(f0 + chunk, total_frames)):
            t = f / fps
            idx = next((i for i, (a, b) in enumerate(bounds)
                        if a <= t < b), len(slides) - 1)
            frame = av.VideoFrame.from_ndarray(
                np.asarray(slides[idx]), format='rgb24')
            frame.pts = f
            frame.time_base = Fraction(1, fps)
            for pkt in vs.encode(frame):
                out.mux(pkt)
        want = int((f0 + chunk) / fps * rate)
        while audio_at < min(want, len(audio)):
            piece = audio[audio_at:audio_at + 1024]
            af = av.AudioFrame.from_ndarray(
                piece.reshape(1, -1), format='s16', layout='mono')
            af.sample_rate = rate
            af.pts = audio_at
            af.time_base = Fraction(1, rate)
            for pkt in aus.encode(af):
                out.mux(pkt)
            audio_at += len(piece)
    while audio_at < len(audio):
        piece = audio[audio_at:audio_at + 1024]
        af = av.AudioFrame.from_ndarray(
            piece.reshape(1, -1), format='s16', layout='mono')
        af.sample_rate = rate
        af.pts = audio_at
        af.time_base = Fraction(1, rate)
        for pkt in aus.encode(af):
            out.mux(pkt)
        audio_at += len(piece)
    for pkt in vs.encode(None):
        out.mux(pkt)
    for pkt in aus.encode(None):
        out.mux(pkt)
    out.close()


def probe(path):
    import av
    with av.open(str(path)) as c:
        v = next((s for s in c.streams if s.type == 'video'), None)
        a = next((s for s in c.streams if s.type == 'audio'), None)
        dur = float(c.duration / av.time_base) if c.duration else 0.0
        return {'duration': dur,
                'video': v.codec_context.name if v else 'none',
                'audio': a.codec_context.name if a else 'none',
                'width': v.codec_context.width if v else 0,
                'height': v.codec_context.height if v else 0}
