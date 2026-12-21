"""EVO image generation: local Stable Diffusion Turbo, clean and safe.

The 35B brain owns the GPU (about 11.2 of 12.3 GiB VRAM), so this
tool never fights llama for memory: it generates on CPU by default
and only uses CUDA when enough VRAM is genuinely free. One module,
one job, output into the existing workspace/images folder.
"""
import os
import re
import warnings
warnings.filterwarnings('ignore')
os.environ.setdefault('TRANSFORMERS_VERBOSITY', 'error')
os.environ.setdefault('HF_HUB_DISABLE_PROGRESS_BARS', '1')
os.environ.setdefault('DIFFUSERS_VERBOSITY', 'error')
import threading
import time
from pathlib import Path

MODEL = os.environ.get('EVO_IMAGE_MODEL', 'stabilityai/sd-turbo')
OUT_DIR = Path(__file__).resolve().parent / 'workspace' / 'images'
_pipe = None
_device = None
_LOCK = threading.Lock()


def _free_vram_mib():
    try:
        import subprocess
        out = subprocess.run(
            ['nvidia-smi', '--query-gpu=memory.free',
             '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return 0


def _pipeline():
    """Load once, reuse. CUDA only with 6 GiB genuinely free."""
    global _pipe, _device
    if _pipe is not None:
        return _pipe, _device
    import torch
    from diffusers import AutoPipelineForText2Image
    if torch.cuda.is_available() and _free_vram_mib() >= 6144:
        _device = 'cuda'
        dtype = torch.float16
    else:
        _device = 'cpu'
        dtype = torch.float32
    _pipe = AutoPipelineForText2Image.from_pretrained(
        MODEL, torch_dtype=dtype, variant='fp16' if _device == 'cuda' else None,
        safety_checker=None)
    _pipe = _pipe.to(_device)
    _pipe.set_progress_bar_config(disable=True)
    return _pipe, _device


def generate(prompt, steps=4, size=512, seed=None, out_dir=None):
    """Generate one image from a prompt. Returns a proof line."""
    prompt = str(prompt or '').strip()
    if not prompt:
        return 'No prompt given; nothing generated.'
    steps = max(1, min(int(steps or 4), 8))
    size = max(256, min(int(size or 512), 768)) // 64 * 64
    out = Path(out_dir) if out_dir else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[^a-z0-9]+', '-', prompt.lower()).strip('-')[:40]
    path = out / f'{slug or "image"}-{int(time.time())}.png'
    if not _LOCK.acquire(timeout=180):
        return ('Image generation busy: another image is still '
                'generating; try again shortly.')
    started = time.time()
    try:
        import torch
        pipe, device = _pipeline()
        generator = (torch.Generator(device).manual_seed(int(seed))
                     if seed is not None else None)
        image = pipe(prompt=prompt, num_inference_steps=steps,
                     guidance_scale=0.0, width=size, height=size,
                     generator=generator).images[0]
        image.save(path)
    except Exception as e:
        return f'Image generation failed honestly: {type(e).__name__}: {e}'
    finally:
        _LOCK.release()
    if not path.is_file() or path.stat().st_size == 0:
        return 'Image generation failed: no file was written.'
    return (f'Image generated: {path} ({path.stat().st_size} bytes, '
            f'{size}x{size}, {steps} steps, {device}, '
            f'{time.time() - started:.1f}s, model {MODEL}).')
