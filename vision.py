"""EVO vision: describe a screenshot/photo.

Local SmolVLM first. The main text model endpoint is NEVER sent an
image; a multimodal endpoint is used only when EVO_VISION_BASE_URL
is explicitly configured. Then OCR, then honest Pillow facts.
Never invents what it cannot see.
"""
import base64
import json
import warnings
warnings.filterwarnings('ignore')
import mimetypes
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path
import threading

_LOCK = threading.Lock()


def _facts(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            small = im.convert('RGB').resize((32, 32))
            colours = small.getcolors(1024) or []
            top = sorted(colours, reverse=True)[:3]
            palette = ', '.join(f'rgb{c}' for _, c in top)
            return (f'{path.name}: {im.format} {im.size[0]}x{im.size[1]}, '
                    f'mode {im.mode}, {path.stat().st_size} bytes. '
                    f'Dominant colours: {palette}.')
    except Exception as e:
        return f'{path.name}: {path.stat().st_size} bytes (no Pillow facts: {e}).'


def describe(path_value, question='Describe this image briefly.'):
    path = Path(str(path_value)).expanduser()
    if not path.is_file():
        return f'No such image: {path_value}'
    facts = _facts(path)
    # 1) Local SmolVLM on CPU, load-on-demand, never fights the
    # brain for VRAM (500M Q8 + mmproj in ~/models/vision).
    _vm = Path.home() / 'models' / 'vision' / 'SmolVLM-500M-Q8_0.gguf'
    _mm = Path.home() / 'models' / 'vision' / 'mmproj-SmolVLM-500M.gguf'
    _cli = Path.home() / 'llama.cpp' / 'build' / 'bin' / 'llama-mtmd-cli'
    if _vm.is_file() and _mm.is_file() and _cli.is_file():
        if not _LOCK.acquire(timeout=120):
            return facts + '\nVision busy: another image is being described; try again shortly.'
        try:
            r = subprocess.run(
                [str(_cli), '-m', str(_vm), '--mmproj', str(_mm),
                 '--image', str(path), '-p', str(question)[:300],
                 '-n', '200', '-t', '6', '--temp', '0.1', '-ngl', '0'],
                capture_output=True, text=True, timeout=300)
            out = r.stdout.strip()
            # Strip llama.cpp banner/timing lines, keep the answer.
            keep = [ln for ln in out.splitlines()
                    if ln.strip() and not ln.startswith(('llama_', 'main:', 'clip_', 'load_', 'ggml_', 'system_info', 'sampler', 'generate:'))]
            text = '\n'.join(keep).strip()
            if text:
                return facts + '\nVision (SmolVLM-500M local CPU): ' + text[:2000]
        except Exception:
            pass
        finally:
            _LOCK.release()
    # 2) Explicitly configured multimodal endpoint only
    base = os.environ.get('EVO_VISION_BASE_URL') or ''
    model = os.environ.get('EVO_VISION_MODEL') or 'evo'
    key = os.environ.get('EVO_API_KEY') or os.environ.get('EVOCODE_API_KEY') or ''
    if base and path.stat().st_size <= 8_000_000:
        mime = mimetypes.guess_type(path.name)[0] or 'image/png'
        b64 = base64.b64encode(path.read_bytes()).decode()
        payload = {'model': model, 'messages': [{'role': 'user', 'content': [
            {'type': 'text', 'text': str(question)[:500]},
            {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{b64}'}}]}],
            'max_tokens': 400}
        req = urllib.request.Request(
            base.rstrip('/') + '/chat/completions',
            data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json',
                     **({'Authorization': 'Bearer ' + key} if key else {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read())
            text = data['choices'][0]['message']['content'].strip()
            if text:
                return facts + '\n' + text[:2000]
        except Exception:
            pass  # not multimodal / unreachable: fall through honestly
    # 3) OCR
    if shutil.which('tesseract'):
        try:
            r = subprocess.run(['tesseract', str(path), 'stdout'],
                               capture_output=True, text=True, timeout=60)
            if r.stdout.strip():
                return facts + '\nText in image (OCR):\n' + r.stdout.strip()[:2000]
        except Exception:
            pass
    return (facts + '\nNo vision model available (local SmolVLM not installed or failed, no explicit vision endpoint, no OCR).')
