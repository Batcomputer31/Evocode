"""EVO file tools: ranged read, exact edit, search, quarantine, memory search."""
import datetime
import difflib
import os
import shutil
import re
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

# Tool results reach the model capped at 6000 chars (brain.py _cap).
# Producers must fit that budget themselves: returning 48k meant the
# model saw head+tail with the middle silently trimmed, then re-read.
RESULT_BUDGET = 5600


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

def extract_text(path):
    """Text from an uploaded document, or None for plain text files.

    PDF via pypdf, DOCX/XLSX via their zip/XML innards (stdlib).
    Images return honest guidance instead of crashing read_file.
    """
    ext = path.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            pages = [(pg.extract_text() or "") for pg in PdfReader(str(path)).pages]
            text = "\n".join(f"[page {i + 1}]\n{t}" for i, t in enumerate(pages)).strip()
            return text or "(PDF has no extractable text - may be scanned images.)"
        except Exception as e:
            try:
                r = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                                   capture_output=True, text=True, timeout=60)
                if r.stdout.strip():
                    return r.stdout.strip()
            except Exception:
                pass
            return f"(could not extract PDF text: {e})"
    if ext in (".docx", ".xlsx"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if ext == ".docx":
                    root = ET.fromstring(z.read("word/document.xml"))
                    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                    paras = ["".join(t.text or "" for t in para.findall(".//w:t", ns))
                             for para in root.findall(".//w:p", ns)]
                    return "\n".join(x for x in paras if x.strip()) or "(empty document)"
                shared = []
                ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                if "xl/sharedStrings.xml" in names:
                    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
                    shared = ["".join(t.text or "" for t in si.findall(".//m:t", ns))
                              for si in root.findall("m:si", ns)]
                rows = []
                for name in sorted(n for n in names if n.startswith("xl/worksheets/sheet")):
                    root = ET.fromstring(z.read(name))
                    for row in root.findall(".//m:row", ns):
                        cells = []
                        for c in row.findall("m:c", ns):
                            v = c.find("m:v", ns)
                            val = v.text if v is not None else ""
                            if c.get("t") == "s" and (val or "").isdigit():
                                val = shared[int(val)] if int(val) < len(shared) else val
                            cells.append(val or "")
                        if any(cells):
                            rows.append(",".join(cells))
                return "\n".join(rows) or "(empty spreadsheet)"
        except Exception as e:
            return f"(could not extract {ext} text: {e})"
    more = _extract_more(path)
    if more is not None:
        return more
    if ext in _IMAGE_EXTS:
        return "(image file - use vision_describe to see it; read_file cannot read pixels as text)"
    return None

def read_range(agent, args):
    p = agent.path(args['path'])
    if not p.is_file():
        raise ValueError('Not a regular file: ' + args['path'] + ' (resolved: ' + str(p) + ')')
    try:
        a = max(1, int(args.get('start') or 1)); z = int(args.get('end') or 10**9)
    except ValueError:
        raise ValueError('start and end must be numbers.')
    extracted = extract_text(p)
    if extracted is not None:
        lines = extracted.splitlines() or [extracted]
        out, used = [], 0
        for i, ln in enumerate(lines, 1):
            if not a <= i <= z:
                continue
            row = '%d: %s\n' % (i, ln)
            if used + len(row) > RESULT_BUDGET:
                out.append('[truncated: extracted text continues; read again with start/end slices]\n')
                break
            out.append(row); used += len(row)
        return ''.join(out) or '(no lines in that range)'
    with p.open('rb') as _bf:
        if b'\x00' in _bf.read(8192):
            return '(binary file - cannot read as text; use vision_describe for images)'
    out, used, last, total = [], 0, None, 0
    with p.open(encoding='utf-8', errors='replace') as f:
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
    new_text = text.replace(args['old'], args['new'])
    out = agent.execute('write_file', {'path': args['path'],
                                       'content': new_text})
    # Diff proof (round 110): an edit claim carries the exact
    # changed lines, capped, so verification is not by memory.
    diff = '\n'.join(difflib.unified_diff(
        text.splitlines(), new_text.splitlines(),
        fromfile=args['path'] + ' (before)',
        tofile=args['path'] + ' (after)', lineterm='', n=2))
    return str(out) + '\nDiff:\n' + diff[:2400]

def search_in_files(agent, args):
    root = agent.path(args['root'])
    single = root if root.is_file() else None
    if single is not None:
        root = root.parent
    if not root.is_dir():
        raise ValueError('Root directory does not exist: ' + args['root']
                         + ' (resolved: ' + str(root) + ')')
    # Quoted natural asks ('wraps') kept their quotes and
    # matched nothing (round 59).
    q = args['query'].lower().strip().strip("'\"")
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
    skip, hits = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', '.cache', 'browser-profile', '.browser-profile', 'guest-workspaces'}, []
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
    # Homemade fast path (round 110): ripgrep when present,
    # same variants/caps/skip rules; pure-Python walk stays the
    # fallback so Evo needs no cloud coding dependency. Root is
    # already agent.path-guarded (guest sandbox stays boxed).
    _rg = shutil.which('rg')
    if _rg:
        try:
            _pat = '|'.join(re.escape(v) for v in sorted(queries))
            _cmd = [_rg, '--no-heading', '--line-number',
                    '--ignore-case', '--max-filesize', '1M',
                    '--glob', '!.git', '--glob', '!__pycache__',
                    '--glob', '!node_modules', '--glob', '!.venv',
                    '--glob', '!venv', '--glob', '!.cache',
                    '-e', _pat, str(root)]
            _proc = subprocess.Popen(
                _cmd, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True)
            try:
                for _line in _proc.stdout:
                    _m = re.match(r'(.+?):(\d+):(.*)', _line.rstrip('\n'))
                    if _m:
                        _hit('%s:%s: %s' % (
                            _m.group(1), _m.group(2),
                            _m.group(3).strip()[:200]))
            except _Enough:
                _proc.kill()
            _proc.wait(timeout=10)
            return _done()
        except Exception:
            hits.clear(); total[0] = 0
    for cur, dirs, files in os.walk(root):
        agent.check()
        dirs[:] = [d for d in sorted(dirs) if d not in skip]
        for fname in sorted(files):
            fp = Path(cur) / fname
            try:
                if fp.is_symlink() or fp.stat().st_size > 1000000: continue
                if fp.name in ('code-map.json', 'package-lock.json'):
                    continue  # generated indexes, not source
                # Bytes first (round 110): decode only files
                # that actually match; whole-tree search was
                # 3.8s decoding everything.
                _data = fp.read_bytes()
                if b'\x00' in _data[:8192]:
                    continue
                _low = _data.lower()
                if not any(v.encode() in _low for v in queries):
                    continue
                for i, line in enumerate(
                        _data.decode('utf-8', 'replace')
                        .splitlines(), 1):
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
    # Section search alone returned the Recent activity chunk
    # for a LabX/Radeon query and buried the actual LabX line
    # (round 57). Always merge semantic line hits too.
    for score, name, ln, text in _memory.semantic_search(
            q, agent.memory_path):
        row = f'{name}:{ln}: {text} (score {score})'
        if text not in '\n'.join(hits):
            hits.append(row)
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

def _extract_signature(sig):
    """Photo/scan -> clean transparent signature.

    Soft luminance alpha: paper (bright) becomes transparent, ink stays
    opaque, edges feather instead of a hard white halo. Trimmed to ink.
    Returns (PIL RGBA image, ink_coverage_fraction)."""
    from PIL import Image
    import numpy as np
    img = Image.open(sig).convert('RGB')
    img.thumbnail((1600, 1600))
    arr = np.asarray(img).astype(np.float32)
    lum = arr @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    bg = float(np.percentile(lum, 95))          # paper level
    ink = float(np.percentile(lum, 2))          # darkest ink level
    span = max(40.0, bg - ink)
    alpha = np.clip((bg - lum) / span, 0.0, 1.0)
    alpha[alpha < 0.04] = 0.0                   # kill paper noise
    out = np.dstack([arr, alpha * 255]).astype(np.uint8)
    img = Image.fromarray(out, 'RGBA')
    bbox = img.getchannel('A').getbbox()
    if not bbox:
        raise ValueError('No signature ink found in image - '
                         'use a darker signature on light paper.')
    img = img.crop(bbox)
    coverage = float((np.asarray(img)[:, :, 3] > 127).mean())
    return img, coverage


def sign_pdf(agent, args):
    """Place a signature photo on a PDF, flattened, verified.

    Signature extracted to transparent ink; placed by position preset,
    exact x/y/width in PDF points (origin bottom-left), or above an
    anchor text (e.g. anchor='Signature:'). Inputs must live inside the
    workspace (uploads land in workspace/quarantine); output goes to
    workspace/signed/, original never overwritten. Approval is handled
    by the caller (brain dispatch / authenticated web action)."""
    import hashlib
    import io
    root = Path(agent.workspace).resolve()
    pdf = agent.path(args['pdf']).resolve()
    sig = agent.path(args['signature']).resolve()
    for p, label in ((pdf, 'PDF'), (sig, 'signature')):
        if not p.is_relative_to(root):
            raise ValueError(f'{label} must be inside the workspace '
                             '(upload it first so it lands in quarantine).')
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
    except ImportError as e:
        raise RuntimeError('sign_pdf needs: pip install pypdf reportlab pillow') from e
    before = hashlib.sha256(pdf.read_bytes()).hexdigest()
    img, coverage = _extract_signature(sig)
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
    sig_w = float(args.get('width') or 0) or \
        min(220.0, max(90.0, width_pt * 0.32))
    sig_w = min(max(sig_w, 30.0), width_pt - 24.0)
    sig_h = sig_w * img.height / max(1, img.width)
    if sig_h > 120:
        sig_h = 120.0
        sig_w = sig_h * img.width / max(1, img.height)
    anchor = str(args.get('anchor') or '').strip()
    x = y = None
    if anchor:
        hits = []

        def _visit(text, cm, tm, font, size):
            if anchor.lower() in (text or '').lower():
                hits.append((tm[4] * cm[0] + cm[4], tm[5] * cm[3] + cm[5]))
        page.extract_text(visitor_text=_visit)
        if not hits:
            raise ValueError(f'anchor text not found on page {page_no}: '
                             f'{anchor!r}')
        x, y = hits[0][0], hits[0][1] + 16   # sit just above the label line
    if args.get('x') not in (None, ''):
        x = float(args['x'])
    if args.get('y') not in (None, ''):
        y = float(args['y'])
    if x is None or y is None:
        position = str(args.get('position') or 'bottom-left').strip().lower()
        margin = 48.0
        if x is None:
            x = width_pt - margin - sig_w if 'right' in position else margin
        if y is None:
            y = height_pt - margin - sig_h - 16 if 'top' in position \
                else margin + 18
    x = min(max(x, 6.0), max(6.0, width_pt - sig_w - 6.0))
    y = min(max(y, 20.0), max(20.0, height_pt - sig_h - 6.0))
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
    c.drawString(x, y - (32 if anchor else 14), label)
    c.save()
    overlay_buf.seek(0)
    writer = PdfWriter(clone_from=reader)
    writer.pages[page_no - 1].merge_page(PdfReader(overlay_buf).pages[0])
    out_dir = root / 'signed'
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (pdf.stem + '-signed.pdf')
    n = 2
    while out.exists() or out.resolve() == pdf:
        out = out_dir / f'{pdf.stem}-signed-{n}.pdf'
        n += 1
    with out.open('wb') as f:
        writer.write(f)
    # Verify: flattened output readable, same pages, signature image
    # embedded on the target page, original byte-identical.
    check = PdfReader(str(out))
    images = 0
    try:
        images = len(check.pages[page_no - 1].images)
    except Exception:
        images = 0
    if len(check.pages) != pages or out.stat().st_size == 0 or images == 0:
        raise RuntimeError('signed PDF failed verification '
                           f'(pages={len(check.pages)}/{pages}, '
                           f'images on page={images})')
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != before:
        raise RuntimeError('original PDF changed during signing')
    return ('Signed PDF saved: %s (page %d of %d, %s, %d bytes). '
            'Signature extracted transparent (ink %.0f%% of trimmed image), '
            'placed at x=%.0f y=%.0f, %.0fx%.0fpt, flattened and verified '
            '(image embedded, original untouched: %s)'
            % (out, page_no, pages, date_text, out.stat().st_size,
               coverage * 100, x, y, sig_w, sig_h, pdf))



_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".opus", ".aac"}
_ARCHIVE_EXTS = {".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".7z", ".rar"}
_LEGACY_EXTS = {".doc", ".xls", ".ppt"}

def _strip_tags(xml):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml)).strip()

def _zip_xml_text(path, members):
    out = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            if any(name.startswith(m) and name.endswith(".xml") for m in members):
                root = ET.fromstring(z.read(name))
                texts = [e.text for e in root.iter()
                         if e.text and e.text.strip()
                         and e.tag.rsplit("}", 1)[-1] in ("t", "p", "h", "span")]
                # leaf text nodes only, de-duplicated in order
                seen = []
                for t in texts:
                    if t not in seen:
                        seen.append(t)
                if seen:
                    out.append(" ".join(seen))
    return "\n".join(out)

def _extract_more(path):
    ext = path.suffix.lower()
    try:
        if ext == ".pptx":
            return _zip_xml_text(path, ["ppt/slides/slide"]) or "(empty presentation)"
        if ext in (".odt", ".ods", ".odp"):
            return _zip_xml_text(path, ["content.xml"]) or "(empty document)"
        if ext == ".epub":
            out = []
            with zipfile.ZipFile(path) as z:
                for name in sorted(z.namelist()):
                    if name.endswith((".xhtml", ".html", ".htm")):
                        out.append(_strip_tags(z.read(name).decode("utf-8", "replace")))
            return "\n".join(x for x in out if x) or "(empty ebook)"
        if ext == ".rtf":
            raw = path.read_text(encoding="utf-8", errors="replace")
            raw = re.sub(r"\\par[d]?\b", "\n", raw)
            raw = re.sub(r"\\[a-z]+-?\d* ?", "", raw).replace("{", "").replace("}", "")
            return re.sub(r"\n{3,}", "\n\n", raw).strip() or "(empty rtf)"
        if ext == ".eml":
            import email
            from email import policy
            msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        body += part.get_payload(decode=True).decode("utf-8", "replace")
            else:
                payload = msg.get_payload(decode=True)
                body = payload.decode("utf-8", "replace") if payload else str(msg.get_payload())
            return ("From: %s\nTo: %s\nSubject: %s\nDate: %s\n\n%s"
                    % (msg.get("From"), msg.get("To"), msg.get("Subject"),
                       msg.get("Date"), body.strip()))
        if ext in _ARCHIVE_EXTS:
            names = []
            if ext == ".zip":
                with zipfile.ZipFile(path) as z:
                    names = [f"{i.filename} ({i.file_size} bytes)" for i in z.infolist()]
            elif ext in (".tar", ".tgz", ".gz", ".bz2", ".xz"):
                import tarfile
                try:
                    with tarfile.open(path) as t:
                        names = [f"{m.name} ({m.size} bytes)" for m in t.getmembers()]
                except tarfile.ReadError:
                    return "(compressed file - not a tar archive; contents not listed)"
            else:
                return f"({ext} archive - listing not supported; convert to zip/tar)"
            return "Archive contents (%d entries):\n%s" % (len(names), "\n".join(names[:200]))
        if ext in _AUDIO_EXTS:
            return "(audio file - use audio_transcribe to hear it as text)"
        if ext in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
            return "(video file - extract audio/frames first; not read as text)"
        if ext in _LEGACY_EXTS:
            return ("(legacy %s binary format - convert to %sx or PDF for reliable reading)"
                    % (ext, ext))
    except Exception as e:
        return f"(could not extract {ext} text: {e})"
    return None

def _backup(agent, p):
    import shutil
    bdir = agent.workspace / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = bdir / f"{p.stem}-{stamp}{p.suffix}"
    shutil.copy2(p, dest)
    return dest

def edit_document(agent, args):
    """Replace exact text in any readable document. Original backed up
    to workspace/backups first; read-back verified after the edit."""
    p = agent.path(args["path"])
    if not p.is_file():
        raise ValueError("File not found: " + args["path"])
    old, new = args["old"], args["new"]
    if not old:
        raise ValueError("old text must not be empty.")
    ext = p.suffix.lower()
    if ext in (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"):
        backup = _backup(agent, p)
        count = 0
        tmp = p.with_suffix(p.suffix + ".tmp")
        with zipfile.ZipFile(p) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.endswith((".xml", ".xhtml", ".html")):
                    text = data.decode("utf-8", "replace")
                    if old in text:
                        count += text.count(old)
                        data = text.replace(old, new).encode("utf-8")
                zout.writestr(item, data)
        if count == 0:
            tmp.unlink(missing_ok=True)
            raise ValueError("old text not found in document text.")
        tmp.replace(p)
        after = extract_text(p) or ""
        if new not in after:
            raise RuntimeError("edit verification failed: new text not read back")
        return (f"Edited {p.name}: {count} replacement(s), verified by read-back. "
                f"Original backed up: {backup}")
    if ext == ".pdf":
        # PDFs are not rewritten in place: annotated corrected copy.
        from pypdf import PdfReader, PdfWriter
        from reportlab.pdfgen import canvas
        import io
        reader = PdfReader(str(p))
        text = extract_text(p) or ""
        if old not in text:
            raise ValueError("old text not found in PDF text.")
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.setFont("Helvetica-Bold", 13); c.drawString(56, 770, "Correction")
        c.setFont("Helvetica", 11)
        c.drawString(56, 740, f"Replace: {old}"[:110])
        c.drawString(56, 720, f"With: {new}"[:110])
        c.save(); buf.seek(0)
        writer = PdfWriter(clone_from=reader)
        writer.add_page(PdfReader(buf).pages[0])
        out_dir = agent.workspace / "edited"; out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / (p.stem + "-edited.pdf")
        with out.open("wb") as f:
            writer.write(f)
        if new not in (extract_text(out) or ""):
            raise RuntimeError("PDF edit verification failed")
        return (f"PDF annotated copy saved: {out} (correction page added; "
                f"original untouched: {p}). Verified by read-back.")
    if ext in _IMAGE_EXTS or ext in _AUDIO_EXTS or ext in _ARCHIVE_EXTS or ext in _LEGACY_EXTS:
        raise ValueError(f"{ext} is not text-editable; use image_edit/audio_transcribe/archive_extract.")
    # plain text / code / csv / json / yaml / html / md ...
    backup = _backup(agent, p)
    result = edit_exact(agent, args)
    if new not in p.read_text(encoding="utf-8"):
        raise RuntimeError("edit verification failed")
    return f"{result} Original backed up: {backup}. Verified by read-back."

def image_edit(agent, args):
    """Crop/resize/convert/rotate an image with PIL. New file, original kept."""
    p = agent.path(args["path"])
    if p.suffix.lower() not in _IMAGE_EXTS or not p.is_file():
        raise ValueError("Image not found: " + args["path"])
    from PIL import Image
    img = Image.open(p)
    action = str(args.get("action") or "convert").lower()
    if action == "resize":
        w = int(args.get("width") or img.width); h = int(args.get("height") or img.height)
        img = img.resize((max(1, w), max(1, h)))
    elif action == "crop":
        box = [int(x) for x in str(args.get("box", "")).split(",")]
        if len(box) != 4:
            raise ValueError("crop needs box=left,top,right,bottom")
        img = img.crop(tuple(box))
    elif action == "rotate":
        img = img.rotate(float(args.get("degrees") or 90), expand=True)
    fmt = str(args.get("format") or "png").lower().lstrip(".")
    if fmt not in ("png", "jpg", "jpeg", "webp", "bmp", "gif"):
        raise ValueError("format must be png/jpg/webp/bmp/gif")
    if fmt in ("jpg", "jpeg") and img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGB")
    out_dir = agent.workspace / "images"; out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{p.stem}-{action}.{fmt}"
    img.save(out)
    check = Image.open(out)
    return (f"Image {action} saved: {out} ({check.width}x{check.height}, "
            f"{out.stat().st_size} bytes). Original untouched: {p}")

def archive_extract(agent, args):
    """Safely extract zip/tar into workspace/extracted/<stem>. No traversal."""
    p = agent.path(args["path"])
    if not p.is_file():
        raise ValueError("Archive not found: " + args["path"])
    dest = (agent.workspace / "extracted" / p.stem).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    names = []
    _total = [0]
    def _cap(count, size):
        _total[0] += size
        if count > 2000:
            raise ValueError("archive has too many files (2000 cap)")
        if _total[0] > 64 * 1024 * 1024:
            raise ValueError("archive too large uncompressed (64 MB cap)")
    def _safe(name):
        target = (dest / name).resolve()
        if dest not in target.parents and target != dest:
            raise ValueError(f"archive path escape blocked: {name}")
        return target
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            _cap(len(z.infolist()), 0)
            for item in z.infolist():
                _cap(0, item.file_size)
                if item.is_dir():
                    continue
                target = _safe(item.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(item.filename))
                names.append(item.filename)
    elif p.suffix.lower() in (".tar", ".tgz", ".gz", ".bz2", ".xz"):
        import tarfile
        with tarfile.open(p) as t:
            members = t.getmembers()
            _cap(len(members), 0)
            for m in members:
                _cap(0, m.size if m.isfile() else 0)
                if not m.isfile():
                    continue
                target = _safe(m.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(t.extractfile(m).read())
                names.append(m.name)
    else:
        raise ValueError("Only zip/tar archives can be extracted.")
    return f"Extracted {len(names)} file(s) to {dest}: " + ", ".join(names[:50])

def audio_transcribe(agent, args):
    p = agent.path(args["path"])
    if p.suffix.lower() not in _AUDIO_EXTS or not p.is_file():
        raise ValueError("Audio file not found: " + args["path"])
    import voice as _voice
    text = _voice._voice_transcribe(str(p))
    return text or "(no speech detected)"
