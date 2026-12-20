"""EVO vision: describe a screenshot/photo.

Tries the configured model endpoint with the image (works if the
plugged-in model is multimodal), then OCR if tesseract exists, then
honest image facts via Pillow. Never invents what it cannot see.
"""
import base64
import json
import mimetypes
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path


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
    # 1) multimodal model endpoint, if it accepts images
    base = (os.environ.get('EVO_VISION_BASE_URL') or os.environ.get('EVO_BASE_URL')
            or os.environ.get('EVOCODE_BASE_URL') or '')
    model = os.environ.get('EVO_VISION_MODEL') or os.environ.get('EVO_MODEL') or 'evo'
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
    # 2) OCR
    if shutil.which('tesseract'):
        try:
            r = subprocess.run(['tesseract', str(path), 'stdout'],
                               capture_output=True, text=True, timeout=60)
            if r.stdout.strip():
                return facts + '\nText in image (OCR):\n' + r.stdout.strip()[:2000]
        except Exception:
            pass
    return (facts + '\nNo vision model available (plugged-in model did not '
            'accept the image, no tesseract OCR). Set EVO_VISION_MODEL to a '
            'multimodal model to describe images.')
