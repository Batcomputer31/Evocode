"""EVO file tools: ranged read, exact edit, search, quarantine, memory search."""
import datetime
import os
import re
from pathlib import Path

# Tool results reach the model capped at 6000 chars (brain.py _cap).
# Producers must fit that budget themselves: returning 48k meant the
# model saw head+tail with the middle silently trimmed, then re-read.
RESULT_BUDGET = 5600

def read_range(agent, args):
    p = agent.path(args['path'])
    if not p.is_file():
        raise ValueError('Not a regular file: ' + args['path'] + ' (resolved: ' + str(p) + ')')
    try:
        a = max(1, int(args.get('start') or 1)); z = int(args.get('end') or 10**9)
    except ValueError:
        raise ValueError('start and end must be numbers.')
    out, used, last, total = [], 0, None, 0
    with p.open(encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            if i > z: break
            if i < a: continue
            total += 1
            row = '%d: %s' % (i, line)
            if used + len(row) <= RESULT_BUDGET:
                out.append(row); used += len(row); last = i
    if not out:
        return '(no lines in that range)'
    s = ''.join(out)
    if last is not None and total > len(out):
        s += ('\n[truncated: lines %d-%d shown of %d in range; '
              'read again with start=%d for the rest]'
              % (a, last, total, last + 1))
    return s

def edit_exact(agent, args):
    p = agent.path(args['path'])
    if not p.is_file():
        raise ValueError('File not found: ' + args['path'])
    if not args['old']:
        raise ValueError('old text must not be empty.')
    text = p.read_text(encoding='utf-8'); n = text.count(args['old'])
    if n != 1:
        raise ValueError('old text found %d times; it must appear exactly once. Include more surrounding lines.' % n)
    return agent.execute('write_file', {'path': args['path'], 'content': text.replace(args['old'], args['new'])})

def search_in_files(agent, args):
    root = agent.path(args['root'])
    single = root if root.is_file() else None
    if single is not None:
        root = root.parent
    if not root.is_dir():
        raise ValueError('Root directory does not exist: ' + args['root']
                         + ' (resolved: ' + str(root) + ')')
    q = args['query'].lower().strip()
    if not q:
        raise ValueError('Query must not be empty.')
    # Match phrase variants so 'task agent' finds 'Agent Tasks': swapped
    # word order and singular/plural forms. '|' separates alternatives.
    def _variants(phrase):
        words = phrase.split()
        forms = {phrase}
        if len(words) == 2:
            forms.add(words[1] + ' ' + words[0])
        for form in list(forms):
            ws = form.split()
            for i, w in enumerate(ws):
                alt = w[:-1] if w.endswith('s') and len(w) > 3 else w + 's'
                forms.add(' '.join(ws[:i] + [alt] + ws[i+1:]))
        return forms
    queries = set()
    for part in q.split('|'):
        if part.strip():
            queries |= _variants(part.strip())
    skip, hits = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', '.cache'}, []
    total = [0]
    class _Enough(Exception):
        pass
    def _hit(row):
        total[0] += 1
        if total[0] > 5000:
            raise _Enough
        if sum(len(h) + 1 for h in hits) + len(row) <= RESULT_BUDGET:
            hits.append(row)
    def _done():
        if not hits:
            return '(no matches)'
        out = '\n'.join(hits)
        if total[0] > len(hits):
            out += ('\n[truncated: %d of %s%d matches shown; narrow the '
                    'query or search one file/root at a time]'
                    % (len(hits), 'over ' if total[0] > 5000 else '', total[0]))
        return out
    if single is not None:
        try:
            for i, line in enumerate(single.open(encoding='utf-8'), 1):
                if any(v in line.lower() for v in queries):
                    _hit('%s:%d: %s' % (single, i, line.strip()[:200]))
        except (UnicodeDecodeError, OSError, _Enough):
            pass
        return _done()
    for cur, dirs, files in os.walk(root):
        agent.check()
        dirs[:] = [d for d in sorted(dirs) if d not in skip]
        for fname in sorted(files):
            fp = Path(cur) / fname
            try:
                if fp.is_symlink() or fp.stat().st_size > 1000000: continue
                with fp.open(encoding='utf-8') as f:
                    for i, line in enumerate(f, 1):
                        if any(v in line.lower() for v in queries):
                            _hit('%s:%d: %s' % (fp, i, line.strip()[:200]))
            except _Enough:
                return _done()
            except (UnicodeDecodeError, OSError):
                continue
    return _done()

def search_memory(agent, args):
    agent.check()
    q = args['query'].strip()
    if not q:
        raise ValueError('query must not be empty')
    import memory as _memory
    hits = _memory.search_sections(q, agent.memory_path)
    if not hits:
        hits = [f'{name}:{ln}: {text} (score {score})'
                for score, name, ln, text in _memory.semantic_search(q, agent.memory_path)]
    try:
        pats = [x for x in _memory.patterns(agent.memory_path.parent) if q.lower() in x.lower()]
    except Exception:
        pats = []
    hits += ['pattern: ' + x for x in pats]
    return chr(10).join(hits) if hits else '(no memory matches)'

def quarantine_save(agent, args, denied):
    if not agent.approve('quarantine_save', {'name': args['name'], 'content': f"({len(args['content'])} chars)"}):
        return denied
    agent.check()
    qdir = (agent.workspace / 'quarantine').resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r'[^A-Za-z0-9_.-]', '-', Path(args['name']).name).strip('.-') or 'item'
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    target = (qdir / f'{stamp}-{safe_name}').resolve()
    if qdir not in target.parents:
        raise ValueError('quarantine path escape blocked')
    target.write_text(args['content'], encoding='utf-8')
    return f'Quarantined (not executed): {target}'

def sign_pdf(agent, args):
    """Stamp a signature image + date onto a PDF. Original is never
    overwritten; output lands in workspace/signed/. Approval is handled
    by the caller (brain dispatch / authenticated web action)."""
    import io
    pdf = agent.path(args['pdf'])
    sig = agent.path(args['signature'])
    if pdf.suffix.lower() != '.pdf' or not pdf.is_file():
        raise ValueError('PDF not found: ' + str(args['pdf']))
    if sig.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp') \
            or not sig.is_file():
        raise ValueError('Signature image not found (png/jpg): '
                         + str(args['signature']))
    if pdf.stat().st_size > 64 * 1024 * 1024 or sig.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('File too large (PDF max 64 MB, signature max 16 MB).')
    try:
        from pypdf import PdfReader, PdfWriter
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas
        from PIL import Image
    except ImportError as e:
        raise RuntimeError('sign_pdf needs: pip install pypdf reportlab pillow') from e
    # Trim blank borders and drop near-white background so a photo/scan
    # of a signature stamps cleanly.
    img = Image.open(sig).convert('RGBA')
    img.thumbnail((1600, 1600))
    import numpy as np
    arr = np.array(img)
    arr[(arr[:, :, 0] > 242) & (arr[:, :, 1] > 242)
        & (arr[:, :, 2] > 242), 3] = 0
    img = Image.fromarray(arr)
    bbox = img.getchannel('A').getbbox()
    if bbox:
        img = img.crop(bbox)
    sig_buf = io.BytesIO()
    img.save(sig_buf, 'PNG')
    sig_buf.seek(0)
    reader = PdfReader(str(pdf))
    if reader.is_encrypted:
        raise ValueError('PDF is password-protected; unlock it first.')
    pages = len(reader.pages)
    raw_page = str(args.get('page') or 'last').strip().lower()
    page_no = pages if raw_page in ('last', '-1', '') else int(raw_page)
    if not 1 <= page_no <= pages:
        raise ValueError(f'page must be 1-{pages} or last')
    page = reader.pages[page_no - 1]
    width_pt, height_pt = float(page.mediabox.width), float(page.mediabox.height)
    sig_w = min(220.0, max(90.0, width_pt * 0.32))
    sig_h = sig_w * img.height / max(1, img.width)
    if sig_h > 90:
        sig_h = 90.0
        sig_w = sig_h * img.width / max(1, img.height)
    position = str(args.get('position') or 'bottom-left').strip().lower()
    margin = 48.0
    x = width_pt - margin - sig_w if 'right' in position else margin
    y = height_pt - margin - sig_h - 16 if 'top' in position else margin + 18
    date_text = str(args.get('date') or '').strip() or \
        datetime.date.today().strftime('%d %b %Y')
    name_text = str(args.get('name') or '').strip()[:80]
    overlay_buf = io.BytesIO()
    c = canvas.Canvas(overlay_buf, pagesize=(width_pt, height_pt))
    c.drawImage(ImageReader(sig_buf), x, y, width=sig_w, height=sig_h,
                mask='auto', preserveAspectRatio=True)
    c.setFont('Helvetica', 10)
    c.setFillColorRGB(0.1, 0.1, 0.1)
    label = (name_text + '   ' if name_text else '') + date_text
    c.drawString(x, y - 14, label)
    c.save()
    overlay_buf.seek(0)
    writer = PdfWriter(clone_from=reader)
    writer.pages[page_no - 1].merge_page(PdfReader(overlay_buf).pages[0])
    out_dir = agent.workspace / 'signed'
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (pdf.stem + '-signed.pdf')
    n = 2
    while out.exists() or out.resolve() == pdf.resolve():
        out = out_dir / f'{pdf.stem}-signed-{n}.pdf'
        n += 1
    with out.open('wb') as f:
        writer.write(f)
    check = PdfReader(str(out))
    if len(check.pages) != pages or out.stat().st_size == 0:
        raise RuntimeError('signed PDF failed verification')
    return ('Signed PDF saved: %s (page %d of %d, %s, %d bytes). '
            'Original untouched: %s'
            % (out, page_no, pages, date_text, out.stat().st_size, pdf))

