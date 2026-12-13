"""The tool shed: every tool the agent can grab. Add new tools here."""

def tool(name, description, properties, required):
    return {'type': 'function', 'function': {'name': name, 'description': description,
        'parameters': {'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in properties.items()},
                       'required': required, 'additionalProperties': False}}}

TOOLS = [
    tool("web_search", "Search the public web without an API key. Returns titles, URLs and snippets; read sources to verify claims. Queries are sent to a public search provider.", {"query": "Public search terms; never include secrets or private file contents"}, ["query"]),
    tool("read_webpage", "Fetch a public webpage and extract text without an API key. Does not execute JavaScript or access logged-in accounts.", {"url": "Public http(s) URL"}, ["url"]),
    tool("system_info", "Inspect the actual host: OS, CPU, memory, disks, failed services and listening ports. Read-only; no workspace restriction.", {}, []),
    tool("read_memory", "Read persistent MEMORY.md notes.", {}, []),
    tool("remember", "Append a durable fact or user preference to MEMORY.md. Never store secrets or unverified claims.", {"note": "Fact to remember"}, ["note"]),
    tool('new_workspace', 'Create a scratch workspace under ~/evocode/workspace/<name> and switch to it. Use for tests and experiments.', {'name': 'Short folder name'}, ['name']),
    tool('browser_open', 'Open an http(s) URL in a real headless browser (session persists across calls). localhost works for testing your own apps.', {'url': 'Full URL'}, ['url']),
    tool('browser_text', 'Read the current page: URL, title, visible text, and numbered clickable/typeable elements. Call this after every action to see the result.', {}, []),
    tool('browser_click', 'Click an element. Target is a number from browser_text, or a CSS / text= selector. User approval required.', {'target': 'Element number or selector'}, ['target']),
    tool('browser_type', 'Type into a field (replaces its contents). Target is a number from browser_text or a selector. User approval required.', {'target': 'Element number or selector', 'text': 'Text to type'}, ['target', 'text']),
    tool('browser_key', 'Press a key in the page: Enter, Tab, Escape, PageDown, Control+a. User approval required.', {'key': 'Key name'}, ['key']),
    tool('browser_screenshot', 'Save a PNG screenshot of the page to a file. User approval required.', {'path': 'File path, e.g. shot.png'}, ['path']),
    tool('browser_close', 'Close the browser and discard the session.', {}, []),
    tool('edit_file', 'Replace one exact piece of text in an existing file. Safer than write_file for small changes. Fails if the old text is missing or appears more than once, so include enough surrounding lines to be unique. User approval required.', {'path': 'File path', 'old': 'Exact existing text to replace', 'new': 'Replacement text'}, ['path', 'old', 'new']),
    tool('start_process', 'Start a long-running command (dev server, watcher) in the background, in the workspace. Returns an id and first output. Approval required. Stop it with stop_process when done.', {'command': 'Exact bash command'}, ['command']),
    tool('process_output', 'Show recent output and status of a background process.', {'id': 'Id from start_process', 'lines': 'Optional number of lines, default 40'}, ['id']),
    tool('stop_process', 'Stop a background process started with start_process.', {'id': 'Id from start_process'}, ['id']),
    tool('http_request', 'Make an HTTP request (for testing APIs). GET/HEAD to localhost needs no approval; anything else does.', {'url': 'http(s) URL', 'method': 'Optional: GET (default), POST, PUT, PATCH, DELETE, HEAD', 'headers': 'Optional JSON object string of headers', 'body': 'Optional request body'}, ['url']),
    tool('browser_back', 'Go back one page in the browser history.', {}, []),
    tool('search_in_files', 'Search inside text files for a word or phrase and return matching lines with file name and line number. Use this to find where something is defined or used. Skips .git, node_modules and caches. Read-only, no approval needed.', {'root': 'Directory to search, absolute or workspace-relative', 'query': 'Text to look for, case-insensitive'}, ['root', 'query']),
    tool('tor_mode', 'Route web_search, read_webpage and the browser through Tor for anonymous browsing. Modes: on, off, status. While on, localhost pages bypass Tor. Tor is slower and some sites block it.', {'mode': 'on, off or status'}, ['mode']),
    tool('list_files', 'List a directory. Absolute, ~ or workspace-relative path.', {'path': 'Relative directory; use . for workspace'}, ['path']),
    tool('read_file', 'Read a UTF-8 text file anywhere. Absolute, ~ or workspace-relative path (up to 48000 characters). Use optional start and end line numbers to read a slice of a big file.', {'path': 'Relative file path', 'start': 'Optional first line number (1-based) to read a slice of a big file', 'end': 'Optional last line number'}, ['path']),
    tool('write_file', 'Create or replace a UTF-8 file. User approval required; show complete intended contents.', {'path': 'Relative file path', 'content': 'Complete new file contents'}, ['path', 'content']),
    tool('run_command', 'Run a general Bash command on this computer, starting in the workspace. User approval required. This is NOT sandboxed. For code verification, use run_check.', {'command': 'Exact bash command'}, ['command']),
    tool('run_check', 'Run a project test, lint, build, or syntax check after a code change. User approval required. Its exit result is recorded to prevent unverified completion claims.', {'command': 'Exact project check command'}, ['command']),
    tool('run_python', 'Execute Python code using the current Python interpreter, with the selected workspace as the working directory. User approval required. Can access host files and installed modules with your account permissions; not sandboxed.', {'code': 'Complete Python source code to execute'}, ['code']),
    tool('find_files', 'Search for files matching a name/glob substring under a root directory (read-only). Caps output to avoid huge trees.', {'root': 'Starting directory path (e.g. . or /home/maxb7777)', 'pattern': 'Case-insensitive substring or glob pattern (use * for all)'}, ['root', 'pattern']),
]

# ===== SHED CODE: everything behind the tools above =====
import atexit, collections, datetime, html, ipaddress, json, os, queue, re, signal, socket, subprocess, threading, time, types
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

_TOR = [False]

def _tor_up():
    try:
        socket.create_connection(('127.0.0.1', 9050), 2).close()
        return True
    except OSError:
        return False

def _public_url(url):
    u = urllib.parse.urlparse(url.strip())
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise ValueError('Only public http and https URLs are allowed. For localhost use browser_open or http_request.')
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ValueError('Could not resolve host: ' + u.hostname)
    for i in infos:
        if not ipaddress.ip_address(i[4][0].split('%')[0]).is_global:
            raise ValueError('Refusing non-public address. For localhost use browser_open or http_request.')

class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

_opener = urllib.request.build_opener(_SafeRedirect)

def _fetch(url, limit=600000):
    if _TOR[0]:
        u = urllib.parse.urlparse(url.strip()); h = (u.hostname or '').lower()
        if u.scheme not in ('http', 'https') or not h or h == 'localhost' or h.endswith('.local'):
            raise ValueError('Only public http and https URLs are allowed.')
        try:
            ip = ipaddress.ip_address(h)
        except ValueError:
            ip = None
        if ip is not None and not ip.is_global:
            raise ValueError('Refusing non-public address.')
        r = subprocess.run(['curl', '-sS', '-L', '--max-redirs', '5', '--max-time', '40', '--max-filesize', str(limit + 1000), '--socks5-hostname', '127.0.0.1:9050',
                            '-A', 'Mozilla/5.0 (Windows NT 10.0; rv:128.0) Gecko/20100101 Firefox/128.0',
                            '-w', '\n%{content_type}', url.strip()], capture_output=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError('Tor fetch failed: ' + r.stderr.decode('utf-8', 'replace')[:200])
        body, _, ctype = r.stdout.rpartition(b'\n')
        return body[:limit].decode('utf-8', 'replace'), ctype.decode('utf-8', 'replace')
    _public_url(url)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) evocode/1.0', 'Accept-Language': 'en'})
    with _opener.open(req, timeout=20) as r:
        ctype = r.headers.get('Content-Type', '')
        raw = r.read(limit)
        try:
            return raw.decode(r.headers.get_content_charset() or 'utf-8', 'replace'), ctype
        except LookupError:
            return raw.decode('utf-8', 'replace'), ctype

class _Page(HTMLParser):
    SKIP = {'script', 'style', 'noscript', 'svg', 'template'}
    BREAK = {'p', 'div', 'br', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article', 'header', 'footer', 'pre', 'table', 'ul', 'ol'}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self.skip, self.in_title = [], '', 0, False
    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP: self.skip += 1
        elif tag == 'title': self.in_title = True
        elif tag in self.BREAK: self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in self.SKIP: self.skip = max(0, self.skip - 1)
        elif tag == 'title': self.in_title = False
        elif tag in self.BREAK: self.parts.append('\n')
    def handle_data(self, d):
        if self.in_title: self.title += d
        elif not self.skip: self.parts.append(d)
    def text(self):
        t = re.sub(r'[ \t\r\f\v]+', ' ', ''.join(self.parts))
        return re.sub(r'\n{3,}', '\n\n', re.sub(r' ?\n ?', '\n', t)).strip()

def _stamp():
    return datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')

def _clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', s))).strip()

def web_search(query):
    q = query.strip()
    if not q or len(q) > 300:
        raise ValueError('Query must be 1 to 300 characters.')
    try:
        raw, _ = _fetch('https://www.bing.com/search?format=rss&q=' + urllib.parse.quote_plus(q))
        items = [(_clean(i.findtext('title') or ''), (i.findtext('link') or '').strip(), _clean(i.findtext('description') or ''))
                 for i in ET.fromstring(raw.encode('utf-8')).iter('item')]
    except Exception as e:
        return 'ERROR: web search failed: %s: %s' % (type(e).__name__, str(e)[:200])
    items = [r for r in items if r[1].startswith('http')][:8]
    if not items:
        return 'ERROR: web search returned nothing.'
    out = ['Web search for "%s" (retrieved %s%s). Snippets are not verified; use read_webpage on the sources.' % (q, _stamp(), ', via Tor' if _TOR[0] else '')]
    for n, (title, link, snip) in enumerate(items, 1):
        out.append('%d. %s\n   %s\n   %s' % (n, title, link, snip[:300]))
    return '\n'.join(out)

def read_webpage(url):
    try:
        raw, ctype = _fetch(url)
    except ValueError:
        raise
    except Exception as e:
        return 'ERROR: %s: %s' % (type(e).__name__, str(e)[:300])
    low = ctype.lower()
    if 'html' in low or raw.lstrip()[:15].lower().startswith(('<!doctype', '<html')):
        p = _Page(); p.feed(raw); text, title = p.text(), p.title.strip()
    elif low.startswith('text/') or 'json' in low or 'xml' in low:
        text, title = raw.strip(), ''
    else:
        raise ValueError('Unsupported content type: ' + (ctype or 'unknown'))
    more = '\n[page text truncated]' if len(text) > 12000 else ''
    return 'URL: %s\nTitle: %s\nRetrieved: %s\n\n%s%s' % (url.strip(), title, _stamp(), text[:12000], more)

# ---------- browser: one worker thread owns Playwright ----------
_b_jobs, _b_lock, _b_thread = queue.Queue(), threading.Lock(), None

SNAP_JS = r"""() => {
  document.querySelectorAll('[data-evo-ref]').forEach(e => e.removeAttribute('data-evo-ref'));
  const sel = 'a[href],button,input,textarea,select,summary,[role=button],[role=link],[role=tab],[role=checkbox],[onclick],[contenteditable=true]';
  const out = []; let i = 0;
  for (const e of document.querySelectorAll(sel)) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || s.visibility === 'hidden' || s.display === 'none' || e.type === 'hidden') continue;
    i++; e.setAttribute('data-evo-ref', i);
    const v = e.type === 'password' ? '' : e.value;
    const label = (e.innerText || v || e.placeholder || e.getAttribute('aria-label') || e.title || e.name || '').trim().replace(/\s+/g, ' ').slice(0, 60);
    const kind = e.tagName.toLowerCase() + (e.tagName === 'INPUT' ? ':' + (e.type || 'text') : '');
    const href = e.tagName === 'A' ? ' -> ' + (e.getAttribute('href') || '').slice(0, 80) : '';
    out.push('[' + i + '] ' + kind + ' "' + label + '"' + href);
    if (i >= 80) break;
  }
  return out;
}"""

def _b_launch(pw):
    px = {'server': 'socks5://127.0.0.1:9050'} if _TOR[0] else None
    try:
        return pw.chromium.launch(headless=True, proxy=px)
    except Exception as first:
        for exe in ('/snap/bin/chromium', '/usr/bin/chromium', '/usr/bin/chromium-browser'):
            if Path(exe).exists():
                try:
                    return pw.chromium.launch(headless=True, executable_path=exe, args=['--no-sandbox'], proxy=px)
                except Exception:
                    pass
        raise RuntimeError('Browser failed to launch. Run: ~/evo_env/bin/playwright install chromium. ' + str(first)[:300])

def _b_worker():
    st = {}
    def page():
        pg = st.get('page')
        if pg is not None and not pg.is_closed():
            return pg
        if 'browser' in st and st['browser'].is_connected() and st.get('ctx') is not None:
            op = [p for p in st['ctx'].pages if not p.is_closed()]
            st['page'] = op[-1] if op else st['ctx'].new_page()
            return st['page']
        if 'pw' not in st:
            from playwright.sync_api import sync_playwright
            st['pw'] = sync_playwright().start()
        st['browser'] = _b_launch(st['pw'])
        ctx = st['browser'].new_context(viewport={'width': 1280, 'height': 800})
        ctx.set_default_timeout(15000)
        ctx.on('page', lambda p: st.__setitem__('page', p))
        st['ctx'] = ctx
        st['page'] = ctx.new_page()
        return st['page']
    while True:
        job = _b_jobs.get()
        if job is None:
            break
        fn, box, done = job
        try:
            box['ok'] = None if box.get('cancelled') else fn(page)
        except BaseException as e:
            box['err'] = e
        done.set()
    for k in ('ctx', 'browser'):
        try: st[k].close()
        except Exception: pass
    try: st['pw'].stop()
    except Exception: pass

def _b_call(fn, timeout=90):
    global _b_thread
    with _b_lock:
        if _b_thread is None or not _b_thread.is_alive():
            _b_thread = threading.Thread(target=_b_worker, daemon=True, name='evo-browser')
            _b_thread.start()
    box, done = {}, threading.Event()
    _b_jobs.put((fn, box, done))
    if not done.wait(timeout):
        box['cancelled'] = True
        raise TimeoutError('Browser action timed out after %ss' % timeout)
    if 'err' in box:
        raise box['err']
    return box['ok']

def browser_close():
    global _b_thread
    with _b_lock:
        if _b_thread is not None and _b_thread.is_alive():
            _b_jobs.put(None)
            _b_thread.join(10)
        _b_thread = None

atexit.register(browser_close)

def _b_settle(p):
    try: p.wait_for_load_state('domcontentloaded', timeout=5000)
    except Exception: pass
    p.wait_for_timeout(250)

def _b_loc(p, target):
    t = target.strip()
    return p.locator('[data-evo-ref="%s"]' % t).first if re.fullmatch(r'\d+', t) else p.locator(t).first

def browser_run(name, args, ws):
    try:
        if name == 'browser_open':
            u = args['url'].strip()
            if not re.match(r'^[a-z][a-z0-9+.-]*://', u, re.I):
                u = ('http://' if re.match(r'^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|\[::1\])', u) else 'https://') + u
            if not re.match(r'^https?://', u, re.I):
                raise ValueError('Only http and https URLs are allowed.')
            def f(page):
                p = page(); resp = p.goto(u, wait_until='domcontentloaded')
                return 'Opened %s (HTTP %s) | %s' % (p.url, resp.status if resp else 'no response', p.title())
        elif name == 'browser_text':
            def f(page):
                p = page(); _b_settle(p)
                try: body = p.inner_text('body')
                except Exception: body = '(no readable body)'
                more = '\n[page text truncated]' if len(body) > 10000 else ''
                items = p.evaluate(SNAP_JS)
                return 'URL: %s\nTitle: %s\n\n%s%s\n\nInteractive elements (use the number as target):\n%s' % (p.url, p.title(), body[:10000], more, '\n'.join(items) or '(none)')
        elif name == 'browser_click':
            def f(page):
                _b_loc(page(), args['target']).click(); q = page(); _b_settle(q)
                return 'Clicked %s. Now at %s' % (args['target'], q.url)
        elif name == 'browser_type':
            def f(page):
                p = page(); loc = _b_loc(p, args['target'])
                try: loc.fill(args['text'])
                except Exception: loc.click(); p.keyboard.type(args['text'])
                return 'Typed %d characters into %s' % (len(args['text']), args['target'])
        elif name == 'browser_key':
            def f(page):
                page().keyboard.press(args['key']); q = page(); _b_settle(q)
                return 'Pressed %s. Now at %s' % (args['key'], q.url)
        elif name == 'browser_screenshot':
            out = (Path(ws) / Path(args['path']).expanduser()).resolve()
            if not out.is_relative_to(Path(ws).resolve()):
                raise ValueError('Screenshot path must stay inside the workspace.')
            out.parent.mkdir(parents=True, exist_ok=True)
            def f(page):
                page().screenshot(path=str(out))
                return 'Saved %s (%d bytes)' % (out, out.stat().st_size)
        elif name == 'browser_back':
            def f(page):
                p = page()
                if p.go_back(wait_until='domcontentloaded') is None:
                    return 'No earlier page in history. Still at ' + p.url
                return 'Went back. Now at ' + p.url
        elif name == 'browser_close':
            browser_close()
            return 'Browser closed. The next browser tool starts a fresh session.'
        else:
            raise ValueError('Unknown browser tool: ' + name)
        return _b_call(f)
    except Exception as e:
        msg = ' '.join(str(e).split('\n')[:2])[:400]
        hint = ' Run browser_text again for fresh element numbers.' if 'imeout' in type(e).__name__ + msg else ''
        return 'ERROR: %s: %s%s' % (type(e).__name__, msg, hint)

# ---------- background processes and HTTP ----------
_procs, _plock, _pcount = {}, threading.Lock(), [0]

def _pump(proc, buf):
    try:
        for line in proc.stdout:
            buf.append(line.rstrip('\n')[:500])
    except Exception:
        pass

def _pstatus(e):
    rc = e['proc'].poll()
    return 'running' if rc is None else 'exited with code %s' % rc

def _ptail(e, n):
    return '\n'.join(list(e['buf'])[-n:]) or '(no output yet)'

def _pget(pid):
    if pid not in _procs:
        raise ValueError('No such process id: %s. Known: %s' % (pid, ', '.join(_procs) or 'none'))
    return _procs[pid]

def process_run(name, args, cwd):
    if name == 'start_process':
        with _plock:
            if sum(1 for e in _procs.values() if e['proc'].poll() is None) >= 5:
                raise ValueError('Too many running processes (5). Stop one first.')
            _pcount[0] += 1; pid = 'p%d' % _pcount[0]
        proc = subprocess.Popen(['/bin/bash', '-c', args['command']], cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace', start_new_session=True)
        e = {'proc': proc, 'buf': collections.deque(maxlen=500)}
        threading.Thread(target=_pump, args=(proc, e['buf']), daemon=True).start()
        _procs[pid] = e
        time.sleep(1.0)
        return 'Started process %s (pid %d), %s.\nFirst output:\n%s' % (pid, proc.pid, _pstatus(e), _ptail(e, 20))
    if name == 'process_output':
        try:
            n = max(1, min(200, int(args.get('lines') or 40)))
        except ValueError:
            raise ValueError('lines must be a number.')
        e = _pget(args['id'])
        return 'Status: %s\n%s' % (_pstatus(e), _ptail(e, n))
    if name == 'stop_process':
        e = _pget(args['id']); p = e['proc']
        if p.poll() is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try: os.killpg(p.pid, sig)
                except ProcessLookupError: break
                try: p.wait(3); break
                except subprocess.TimeoutExpired: continue
        return 'Stopped %s (exit code %s). Last output:\n%s' % (args['id'], p.poll(), _ptail(e, 10))
    raise ValueError('Unknown tool: ' + name)

def stop_all_processes():
    for e in list(_procs.values()):
        if e['proc'].poll() is None:
            try: os.killpg(e['proc'].pid, signal.SIGKILL)
            except Exception: pass

atexit.register(stop_all_processes)

def _loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

def is_safe_read(args):
    host = (urllib.parse.urlparse(args.get('url', '')).hostname or '').lower()
    return (args.get('method') or 'GET').upper() in ('GET', 'HEAD') and _loopback(host)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def http_request(args):
    url = args['url'].strip()
    if not re.match(r'^https?://', url, re.I):
        raise ValueError('Only http and https URLs are allowed.')
    method = (args.get('method') or 'GET').upper()
    if method not in ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE'):
        raise ValueError('Unsupported method: ' + method)
    headers = {}
    if args.get('headers'):
        try:
            headers = json.loads(args['headers'])
        except ValueError:
            raise ValueError('headers must be a JSON object string.')
        if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
            raise ValueError('headers must be a JSON object of strings.')
    body = args.get('body')
    req = urllib.request.Request(url, data=body.encode() if body else None, method=method, headers={'User-Agent': 'evocode/1.0', **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=20) as r:
            status, hdrs, raw = r.status, r.headers, r.read(20001)
    except urllib.error.HTTPError as e:
        status, hdrs, raw = e.code, e.headers, e.read(20001)
    except Exception as e:
        return 'ERROR: %s: %s' % (type(e).__name__, str(e)[:300])
    keep = ['%s: %s' % (k, hdrs[k]) for k in ('Content-Type', 'Location') if hdrs.get(k)]
    more = '\n[body truncated at 20000 bytes]' if len(raw) > 20000 else ''
    return 'HTTP %s\n%s\n\n%s%s' % (status, '\n'.join(keep), raw[:20000].decode('utf-8', 'replace'), more)

# ---------- the part core.py calls for the newer tools ----------
def shed_run(agent, name, args):
    """Returns None for tools that core.py handles itself."""
    import core
    if name == 'read_file' and (args.get('start') or args.get('end')):
        p = agent.path(args['path'])
        if not p.is_file():
            raise ValueError('Not a regular file.')
        try:
            a = max(1, int(args.get('start') or 1)); z = int(args.get('end') or 10**9)
        except ValueError:
            raise ValueError('start and end must be numbers.')
        out = []
        with p.open(encoding='utf-8') as f:
            for i, line in enumerate(f, 1):
                if i > z: break
                if i >= a: out.append('%d: %s' % (i, line))
        s = ''.join(out)
        return (s[:48000] + ('\n[truncated]' if len(s) > 48000 else '')) if s else '(no lines in that range)'
    if name == 'edit_file':
        p = agent.path(args['path'])
        if not p.is_file():
            raise ValueError('File not found: ' + args['path'])
        if not args['old']:
            raise ValueError('old text must not be empty.')
        text = p.read_text(encoding='utf-8'); n = text.count(args['old'])
        if n != 1:
            raise ValueError('old text found %d times; it must appear exactly once. Include more surrounding lines.' % n)
        return agent.execute('write_file', {'path': args['path'], 'content': text.replace(args['old'], args['new'])})
    if name == 'search_in_files':
        root = Path(args['root']).expanduser()
        if not root.is_absolute():
            root = agent.workspace / root
        if not root.is_dir():
            raise ValueError('Root directory does not exist: ' + args['root'])
        q = args['query'].lower()
        if not q.strip():
            raise ValueError('Query must not be empty.')
        skip, hits = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', '.cache'}, []
        for cur, dirs, files in os.walk(root):
            agent.check()
            dirs[:] = [d for d in sorted(dirs) if d not in skip]
            for fname in sorted(files):
                fp = Path(cur) / fname
                try:
                    if fp.is_symlink() or fp.stat().st_size > 1000000: continue
                    with fp.open(encoding='utf-8') as f:
                        for i, line in enumerate(f, 1):
                            if q in line.lower():
                                hits.append('%s:%d: %s' % (fp, i, line.strip()[:200]))
                                if len(hits) >= 200:
                                    return '\n'.join(hits + ['[truncated at 200 matches]'])
                except (UnicodeDecodeError, OSError):
                    continue
        return '\n'.join(hits) if hits else '(no matches)'
    if name == 'tor_mode':
        mode = args['mode'].strip().lower()
        if mode == 'status':
            return 'Tor mode is %s. Tor service %s.' % ('ON' if _TOR[0] else 'OFF', 'is running' if _tor_up() else 'is NOT running')
        if mode == 'on':
            if not _tor_up():
                return 'ERROR: Tor service is not running. Ask the user to run: sudo systemctl enable --now tor'
            _TOR[0] = True; browser_close()
            try:
                raw, _ = _fetch('https://check.torproject.org/api/ip')
                return 'Tor mode ON. Browser restarted through Tor. Exit check: ' + raw.strip()[:200]
            except Exception as e:
                _TOR[0] = False
                return 'ERROR: Tor is running but the connection test failed, mode left OFF: ' + str(e)[:200]
        if mode == 'off':
            _TOR[0] = False; browser_close()
            return 'Tor mode OFF. Browser restarted with a direct connection.'
        raise ValueError('mode must be on, off or status.')
    if name in ('start_process', 'process_output', 'stop_process'):
        if name == 'start_process' and not agent.approve(name, dict(args)):
            return core.ACTION_DENIED
        agent.check()
        return process_run(name, args, agent.workspace)
    if name == 'http_request':
        if not is_safe_read(args) and not agent.approve(name, dict(args)):
            return core.ACTION_DENIED
        agent.check()
        return http_request(args)
    return None

# names core.py imports
browser_tools = types.SimpleNamespace(run=browser_run, close=browser_close)
web_tools = types.SimpleNamespace(web_search=web_search, read_webpage=read_webpage)
