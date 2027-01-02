"""Evo web: search, fetch and read public pages (skim, no popup).

Split from connectors.py by subject (2026-12-29). connectors.py
re-exports these names, including the shared _TOR flag list, so
existing imports keep working and Tor toggles stay shared.
"""
import datetime, html, threading, ipaddress, json, os, re, socket, subprocess, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path
from memory import get_credential
from security import _public_url, _SafeRedirect


import xml.etree.ElementTree as ET
from html.parser import HTMLParser

_TOR = [False]

def _tor_up():
    try:
        socket.create_connection(('127.0.0.1', 9050), 2).close()
        return True
    except OSError:
        return False


_opener = urllib.request.build_opener(_SafeRedirect)

import threading as _threading_fetch
_FETCH_FINAL = _threading_fetch.local()

def _fetch(url, limit=600000, timeout=20):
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
    with _opener.open(req, timeout=timeout) as r:
        ctype = r.headers.get('Content-Type', '')
        raw = r.read(limit)
        # Final URL after redirects: rnz.co.nz lands on
        # www.rnz.co.nz/ and the panel showed that while the
        _FETCH_FINAL.url = r.geturl() or url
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
        self.title_done = False
        self.heading, self.in_h1 = '', False
        self._h1_buf = ''
        self.meta_description = ''
        self.meta_date = ''
        self.embedded = []
        self.embedded_title = ''
    def _embedded(self, value):
        # the real content in a large data-* JSON attribute and
        # an empty app div; the visible-text parser saw nothing
        # and current figures were unverifiable. Extract readable
        # content strings only, never nav/graph CSV/link data.
        try:
            data = json.loads(value)
        except Exception:
            return
        if isinstance(data, dict) and isinstance(
                data.get('Title'), str):
            self.embedded_title = data['Title'].strip()
        wanted = {'content', 'featuredtext', 'metadescription',
                  'description', 'summary', 'body', 'text'}
        skip_keys = {'graphcsvdata', 'seriesdata', 'link',
                     'documentlink', 'url', 'href', 'linkdata'}
        def clean(x):
            x = re.sub(r'</?(?:p|li|h[1-6]|tr|div|br)[^>]*>',
                       '\n', x, flags=re.I)
            x = html.unescape(re.sub(r'<[^>]+>', ' ', x))
            return re.sub(r'\n{3,}', '\n\n', re.sub(
                r'[ \t]+', ' ', x)).strip()
        def walk(x, key='', path='', depth=0):
            if depth > 8 or sum(len(e) for e in self.embedded) > 40000:
                return
            if isinstance(x, dict):
                for k, v in x.items():
                    lk = str(k).lower()
                    if lk in skip_keys or any(
                            b in (path + '/' + lk) for b in
                            ('banner', 'menu', 'nav', 'footer',
                             'header', 'related')):
                        continue
                    walk(v, lk, path + '/' + lk, depth + 1)
            elif isinstance(x, list):
                for v in x[:60]:
                    walk(v, key, path, depth + 1)
            elif isinstance(x, str) and key in (
                    'publicationdate', 'pagedate', 'datestring',
                    'releasedate', 'datepublished') and \
                    not self.meta_date and re.search(
                        r'\d{1,2} (January|February|March|April|'
                        r'May|June|July|August|September|October|'
                        r'November|December) 20\d\d|'
                        r'20\d\d-\d{2}-\d{2}', x):
                # embedded PublicationDate, never in page text;
                # without it the model invented a release day.
                self.meta_date = x.strip()[:40]
            elif isinstance(x, str) and key in wanted:
                t = clean(x)
                if len(t) >= 40:
                    self.embedded.append(t)
        walk(data)
    def handle_starttag(self, tag, attrs):
        ad = {str(k).lower(): (v or '') for k, v in attrs}
        if tag == 'meta' and not self.meta_date and (
                ad.get('name') or ad.get('property') or '') in (
                'article:published_time', 'date', 'pubdate',
                'publishdate', 'dc.date'):
            self.meta_date = ad.get('content', '').strip()[:40]
        if tag == 'meta' and not self.meta_description:
            if (ad.get('name') or ad.get('property') or '') in (
                    'description', 'og:description',
                    'twitter:description'):
                self.meta_description = ad.get('content', '').strip()
        for k, v in ad.items():
            if k.startswith('data-') and len(v) >= 500:
                self._embedded(v)
        if tag in self.SKIP: self.skip += 1
        elif tag == 'title' and not self.skip and not self.title_done: self.in_title = True
        # H1 inside <noscript> is still the page's main heading
        if tag == 'h1' and not self.heading:
            self.in_h1 = True; self._h1_buf = ''
        elif tag in self.BREAK: self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in self.SKIP: self.skip = max(0, self.skip - 1)
        elif tag == 'title' and self.in_title:
            self.in_title = False; self.title_done = True
        elif tag == 'h1':
            self.in_h1 = False
            # Christchurch Art Gallery); keep looking for the
            # first real heading instead of shipping it.
            _cand = ' '.join(self._h1_buf.split()).strip()
            # Date-range H1 is an exhibition date, not the
            # keep looking for a real heading.
            _alpha86 = re.findall(r'[A-Za-z]{3,}', _cand)
            _months86 = {'jan','feb','mar','apr','may','jun',
                         'jul','aug','sep','oct','nov','dec',
                         'january','february','march','april',
                         'june','july','august','september',
                         'october','november','december'}
            if len(_cand) >= 3 and not (
                    _alpha86 and all(
                        w.lower() in _months86
                        for w in _alpha86)):
                self.heading = _cand
            self._h1_buf = ''
        elif tag in self.BREAK: self.parts.append('\n')
    def handle_data(self, d):
        if self.in_title: self.title += d
        elif self.in_h1 and self.skip:
            self._h1_buf += d  # noscript H1: heading, not body
        elif not self.skip:
            if self.in_h1: self._h1_buf += d
            self.parts.append(d)
    def text(self):
        t = re.sub(r'[ \t\r\f\v]+', ' ', ''.join(self.parts))
        t = re.sub(r'\n{3,}', '\n\n', re.sub(
            r' ?\n ?', '\n', t)).strip()
        if len(t) >= 1000:
            return t
        # JS-empty body: meta description + embedded content is
        out = [t] if t else []
        seen = set()
        for extra in [self.meta_description] + self.embedded:
            extra = extra.strip()
            key = ' '.join(extra.lower().split())[:160]
            if extra and key not in seen and extra not in t:
                seen.add(key)
                out.append(extra)
        return '\n\n'.join(out)[:40000]

def _stamp():
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo(
            os.environ.get('EVO_TIMEZONE', 'Pacific/Auckland')))
    except Exception:
        now = datetime.datetime.now().astimezone()
    return now.strftime('%Y-%m-%d %H:%M %Z')


_JUNK_HOSTS = ('bing.com', 'microsoft.com', 'msn.com', 'doubleclick.net',
               'googleadservices.com', 'taboola.com', 'outbrain.com',
               'duckduckgo.com')
# as a force-final source dump. Ad/tracker links are never evidence.
_AD_MARKERS = ('click_metadata', 'ad_domain', 'ad_provider', '/y.js',
               'aclick', 'rut=', 'vqd=')


def _dedupe_results(items, query=''):
    # One result per host for source diversity, but keep the deepest
    # page: a homepage must not shadow the actual article/data page.
    seen_urls, out, slot = set(), [], {}
    for title, link, snip in items:
        parsed = urllib.parse.urlparse(link)
        host = (parsed.hostname or '').lower().removeprefix('www.')
        if not host or link in seen_urls:
            continue
        if any(host == j or host.endswith('.' + j) for j in _JUNK_HOSTS):
            continue
        if any(m in link for m in _AD_MARKERS):
            continue
        if not title.strip() or len(snip.strip()) < 20:
            continue
        # Text-fragment variants are the same page; keep the
        # clean URL (Bing #:~:text= dupes shadowed history).
        link = link.split('#:~:')[0]
        if link in seen_urls:
            continue
        seen_urls.add(link)
        # Same-host winner: deepest page, but a dated release/news
        # page beats a topic hub (Stats NZ population topic shadowed
        # the September 2026 release, stale March figure shipped).
        _months = {m: i for i, m in enumerate(
            ('january','february','march','april','may','june','july',
             'august','september','october','november','december'), 1)}
        def _score(t, l, sn):
            txt = l.lower()
            sc = len([x for x in urllib.parse.urlparse(l).path
                      .split('/') if x])
            if any(k in l for k in ('information-releases', '/news/',
                                    '/stories/', 'release')):
                sc += 3
            _found = [i for m, i in _months.items() if m in txt]
            if _found:
                sc += max(_found) / 12.0
            _years = [int(y) for y in re.findall(r'20\d\d', txt)]
            if _years:
                sc += (max(_years) - 2020) / 10.0
            # post and the exhibitions page beat 'Our history'
            # for an opened/history query on the same host).
            _qkw = {w for w in re.findall(r'[a-z]{4,}',
                    str(query or '').lower())
                    if w not in ('what', 'when', 'where', 'which',
                                 'with', 'from', 'that', 'this',
                                 'latest', 'current', 'zealand')}
            _tl, _sl = t.lower(), sn.lower()
            for w in _qkw:
                if w in _tl:
                    sc += 3
                if w in txt:
                    sc += 2
                if w in _sl:
                    sc += 1
            return sc
        if host in slot:
            prev = out[slot[host]]
            if _score(title, link, snip) >= _score(*prev):
                out[slot[host]] = (title, link, snip)
            continue
        slot[host] = len(out)
        out.append((title, link, snip))
    return out

def _clean(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', s))).strip()

def _ddg_results(q):
    # DuckDuckGo lite: no key, real result pages. Bing RSS alone
    # returned homepages for Stats NZ / RBNZ current-fact queries
    # (21 Dec 2026), so DDG leads and Bing fills gaps.
    raw, _ = _fetch('https://lite.duckduckgo.com/lite/?q='
                    + urllib.parse.quote_plus(q), timeout=8)
    links = re.findall(
        r'href=[\'"]([^\'"]+)[\'"] class=[\'"]result-link[\'"]>'
        r'(.*?)</a>', raw, re.S)
    snips = re.findall(
        r'class=[\'"]result-snippet[\'"]>(.*?)</td>', raw, re.S)
    out = []
    for n, (href, title) in enumerate(links):
        m = re.search(r'uddg=([^&]+)', href)
        link = (urllib.parse.unquote(m.group(1)) if m
                else html.unescape(href))
        if link.startswith('//'):
            link = 'https:' + link
        snip = _clean(snips[n]) if n < len(snips) else ''
        out.append((_clean(title), link.strip(), snip))
    return out


def _mwmbl_results(q):
    # this IP returns rotating junk (calculator.net, adult
    # forums) and DDG times out, while Mwmbl returns real
    # relevant pages in ~1s. Index is smaller/older, so it
    # merges with the others and relevance/date scoring in
    # web_search + figure extraction still decides.
    raw, _ = _fetch('https://api.mwmbl.org/search/?s='
                    + urllib.parse.quote_plus(q), timeout=8)
    out = []
    for r in json.loads(raw)[:10]:
        def _join(parts):
            return ''.join(str(x.get('value') or '')
                           for x in parts or [])
        title = _join(r.get('title')).strip()
        snip = _join(r.get('extract')).strip()
        link = str(r.get('url') or '').strip()
        if title and link.startswith('http'):
            out.append((title, link, snip or title))
    return out


def _bing_html_results(q):
    # Bing HTML ranks dated releases well where RSS returns hubs;
    # DDG lite intermittently bot-challenges. Merge both.
    import base64 as _b64
    raw, _ = _fetch('https://www.bing.com/search?q='
                    + urllib.parse.quote_plus(q), timeout=8)
    out = []
    for m in re.finditer(
            r'<h2[^>]*><a[^>]+href=[\'"]([^\'"]+)[\'"][^>]*>'
            r'(.*?)</a>(.{0,1200}?)(?=<h2|</ol>)', raw, re.S):
        href = html.unescape(m.group(1))
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        v = (qs.get('u') or [''])[0]
        link = href
        if v.startswith('a1'):
            try:
                link = _b64.urlsafe_b64decode(
                    v[2:] + '==').decode('utf-8', 'replace')
            except Exception:
                pass
        snip_m = re.search(r'<p[^>]*>(.*?)</p>', m.group(3), re.S)
        title = _clean(m.group(2))
        snip = _clean(snip_m.group(1)) if snip_m else ''
        if not snip and len(title) > 90:
            # Bing packs caption+snippet into the anchor text.
            cut = re.search(
                r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)'
                r' \d{1,2}, 20\d\d', title)
            if cut and cut.start() > 20:
                snip, title = title[cut.start():], title[:cut.start()]
        snip = snip.split(chr(104)+chr(116)+chr(116)+chr(112))[0].strip()
        if not snip and len(title) > 60:
            # Packed anchor text is title+snippet together;
            # an empty snippet dropped the result in dedupe
            snip = title
        out.append((title, link.strip(), snip))
    return out


# Search result cache: free providers rate-limit under load and
# start returning junk homepages (21 Dec 2026). Good result sets
# (>=3 relevant) are cached; a degraded provider then serves the
# cached set, labelled with its original retrieval stamp, instead
# of feeding the model homepages. Never cached: errors/empty.
_SEARCH_CACHE = (Path(__file__).resolve().parent / 'data'
                 / 'search-cache.json')

def _search_cache_get(q):
    try:
        data = json.loads(_SEARCH_CACHE.read_text())
        ent = data.get(q.lower())
        if ent and time.time() - float(ent['ts']) < 86400:
            return ent['text']
    except Exception:
        pass
    return ''

def _search_cache_put(q, text):
    try:
        _SEARCH_CACHE.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(_SEARCH_CACHE.read_text())
        except Exception:
            data = {}
        data[q.lower()] = {'ts': time.time(), 'text': text}
        if len(data) > 200:
            for k in sorted(data, key=lambda k: data[k]['ts'])[:-200]:
                del data[k]
        tmp = str(_SEARCH_CACHE) + '.tmp'
        Path(tmp).write_text(json.dumps(data))
        os.replace(tmp, _SEARCH_CACHE)
    except Exception:
        pass

def _api_search(q):
    """Optional keyed search provider, only if Bat supplied a key
    (env or vault credential). No key = no call, no fake account.
    Tavily 1,000 credits/mo free, Exa $10/mo credit, Brave $5/mo
    credit (checked Dec 2026). Key values are never logged."""
    def _key(name):
        v = os.environ.get(name, '')
        if not v:
            try:
                v = get_credential(name) or ''
            except Exception:
                v = ''
        return v.strip()
    tav, exa, brave = (_key('EVO_TAVILY_API_KEY'),
                       _key('EVO_EXA_API_KEY'),
                       _key('EVO_BRAVE_API_KEY'))
    out = []
    if tav:
        req = urllib.request.Request(
            'https://api.tavily.com/search',
            data=json.dumps({'api_key': tav, 'query': q,
                             'max_results': 8}).encode(),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
        out += [(str(x.get('title') or ''), str(x.get('url') or ''),
                 str(x.get('content') or '')[:300])
                for x in data.get('results') or []]
    elif exa:
        req = urllib.request.Request(
            'https://api.exa.ai/search',
            data=json.dumps({'query': q, 'numResults': 8,
                             'type': 'lite'}).encode(),
            headers={'Content-Type': 'application/json',
                     'x-api-key': exa})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
        out += [(str(x.get('title') or ''), str(x.get('url') or ''),
                 str(x.get('text') or x.get('summary') or '')[:300])
                for x in data.get('results') or []]
    elif brave:
        req = urllib.request.Request(
            'https://api.search.brave.com/res/v1/web/search?q='
            + urllib.parse.quote_plus(q) + '&count=8',
            headers={'Accept': 'application/json',
                     'X-Subscription-Token': brave})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
        out += [(str(x.get('title') or ''), str(x.get('url') or ''),
                 _clean(str(x.get('description') or ''))[:300])
                for x in ((data.get('web') or {}).get('results')
                          or [])]
    return [r for r in out if r[1].startswith('http')]


def web_search(query, _depth=0, _fast=False):
    q = query.strip()
    # bloated string and providers returned junk/no results for
    # both. Split evidence retrieval per indicator in parallel;
    # model still reads sources and composes the reply.
    if not _depth and re.search(r'\bocr\b|official cash rate', q, re.I) \
            and re.search(r'\b(cpi|consumers price)\b', q, re.I):
        _yr151 = datetime.date.today().year
        _parts151 = {}
        def _one151(label, qq):
            try:
                _parts151[label] = web_search(qq, _depth=1)
            except Exception as e:
                _parts151[label] = 'ERROR: %s' % type(e).__name__
        _ts151 = [threading.Thread(
            target=_one151, args=(label, qq), daemon=True)
            for label, qq in (
                ('OCR', f'New Zealand OCR latest Reserve Bank decision {_yr151}'),
                ('CPI', f'Stats NZ consumers price index latest quarter annual {_yr151}'))]
        for _t151 in _ts151:
            _t151.start()
        for _t151 in _ts151:
            _t151.join(timeout=25)
        return ('Web search split by indicator (snippets are '
                'not verified; read_webpage the sources).\n'
                'OCR results:\n' + _parts151.get('OCR', 'ERROR: timeout')
                + '\nCPI results:\n'
                + _parts151.get('CPI', 'ERROR: timeout'))
    # 2026" and found nothing; CPI is a quarterly release.
    # Normalise the search query at the tool layer (evidence
    # retrieval only; the model still reads and composes).
    if re.search(r'\b(cpi|consumers price)\b', q, re.I):
        import datetime as _dt140
        _cur140 = _dt140.date.today().strftime('%B')
        q = re.sub(r'\b' + _cur140 + r'\b', '', q, flags=re.I)
        q = ' '.join(q.split())
        if 'stats nz' not in q.lower():
            q += ' Stats NZ'
        q += ' Consumers price index quarterly release annual'
    # normalised to CPI-only; OCR evidence never retrieved,
    # reply shipped CPI alone. Both indicators normalise.
    if re.search(r'\bocr\b|official cash rate', q, re.I):
        if 'reserve bank' not in q.lower():
            q += ' Reserve Bank official cash rate decision'
    if not q or len(q) > 300:
        raise ValueError('Query must be 1 to 300 characters.')
    # Fast path: fresh cached set (<30min) returns instantly;
    # providers rate-limit and wifi cuts made repeat searches
    # burn 6-18s for identical evidence (2027-01-02).
    try:
        import json as _j
        _ent=_j.loads(_SEARCH_CACHE.read_text()).get(q.lower())
        if _ent and time.time()-float(_ent['ts'])<1800:
            return _ent['text']
    except Exception:
        pass
    items, errors = [], []
    # Providers in parallel: sequential DDG+Bing+RSS (+pinned
    # re-search) made one web_search take tens of seconds.
    def _rss(qq):
        raw, _ = _fetch('https://www.bing.com/search?format=rss&q='
                        + urllib.parse.quote_plus(qq), timeout=8)
        return [(_clean(i.findtext('title') or ''),
                 (i.findtext('link') or '').strip(),
                 _clean(i.findtext('description') or ''))
                for i in ET.fromstring(raw.encode('utf-8')).iter('item')]
    def _parallel(jobs):
        out, errs = [], []
        def _run(label, fn, qq):
            try:
                out.extend(fn(qq))
            except Exception as e:
                errs.append('%s %s' % (label, type(e).__name__))
        ts = [threading.Thread(target=_run, args=j, daemon=True)
              for j in jobs]
        for t in ts: t.start()
        # One shared 10s deadline, not 25s per provider: a slow
        # provider must not hold the whole search hostage
        _started = time.time()
        _deadline = _started + 9
        # Distinctive query names (Hamilton, Kestrelmere): early
        # exit only once a result actually mentions one, else a
        # fast generic provider fills the quota before the real
        _generic = {'new', 'zealand', 'population', 'latest',
                    'current', 'estimated', 'resident', 'what',
                    'when', 'where', 'which', 'how', 'the'}
        _names = [w.strip('.,?!()[]"').lower()
                  for w in q.split()
                  if len(w.strip('.,?!()[]"')) >= 4
                  and w[:1].isupper()
                  and w.strip('.,?!()[]"').lower()
                  not in _generic]
        while time.time() < _deadline:
            if not any(t.is_alive() for t in ts):
                break
            # Enough results already: do not wait on a hanging
            # provider (DDG timed out at 8s while Bing HTML
            if len(out) >= 6 and time.time() - _started >= 1.2 \
                    and (not _names or any(
                        n.split('-')[0] in
                        (a + ' ' + b + ' ' + c).lower()
                        for a, b, c in out for n in _names)):
                break
            for t in ts:
                t.join(timeout=0.2)
        return out, errs
    _got, _errs = _parallel([('api', _api_search, q),
                             ('mwmbl', _mwmbl_results, q),
                             ('ddg', _ddg_results, q),
                             ('bing-html', _bing_html_results, q),
                             ('bing', _rss, q)])
    items += _got; errors += _errs
    # Latest-figure recall: a plain query can miss the newest
    # quarterly release entirely (Stats NZ Sep 2026 population).
    # Re-search pinned to the previous quarter-end month; dedupe
    # scoring then prefers the dated release over older figures.
    _months = ('january','february','march','april','may','june',
               'july','august','september','october','november',
               'december')
    if (not _fast and len(items) < 5 and re.search(
            r'\b(latest|current|now|today|estimate|rate|'
            r'population|unemployment)\b', q, re.I)
            and not any(m in q.lower() for m in _months)):
        try:
            from zoneinfo import ZoneInfo
            _now = datetime.datetime.now(ZoneInfo(
                os.environ.get('EVO_TIMEZONE', 'Pacific/Auckland')))
            _qm = ((_now.month - 1) // 3) * 3  # prev quarter-end
            _qy = _now.year if _qm else _now.year - 1
            _qm = _qm or 12
            _aq = (re.sub(r"20\d\d", "", q).strip()
                   + ' ' + _months[_qm - 1] + ' ' + str(_qy))
            # Skip the pinned re-search when the first results
            # already carry the previous-quarter release: it
            # doubled search time for no new evidence.
            _have = ' '.join((a + ' ' + b + ' ' + c).lower()
                             for a, b, c in items)
            _names49 = [w.strip('.,?!()[]"').lower()
                        for w in q.split()
                        if len(w.strip('.,?!()[]"')) >= 4
                        and w[:1].isupper()
                        and w.strip('.,?!()[]"').lower() not in
                        {'new', 'zealand', 'population',
                         'latest', 'current', 'estimated',
                         'resident', 'what', 'when', 'where'}]
            # Pinned re-search only helps when the first set is
            # on-topic; junk first set = degraded provider, a
            # second identical round just doubles the wait.
            if not (_months[_qm - 1] in _have
                    and str(_qy) in _have) and (
                    not _names49 or any(
                        n.split('-')[0] in _have
                        for n in _names49)):
                _got2, _ = _parallel(
                    [('mwmbl', _mwmbl_results, _aq),
                     ('bing-html', _bing_html_results, _aq),
                     ('ddg', _ddg_results, _aq)])
                items += _got2
        except Exception:
            pass
    if not items:
        return 'ERROR: web search failed: %s' % ', '.join(errors)
    # Distinctive-name gate: a named place/thing in the query
    # must appear in the result. Generic population pages passed
    # relevance for an invented town that appeared in none of
    _generic_proper = {'new', 'zealand', 'north', 'south', 'east',
                       'west', 'january', 'february', 'march',
                       'april', 'may', 'june', 'july', 'august',
                       'september', 'october', 'november',
                       'december', 'estimated', 'resident',
                       'population', 'unemployment', 'government',
                       'ministry', 'information', 'releases'}
    _distinctive = []
    _first_words = {'what', 'when', 'where', 'which', 'latest',
                    'current', 'how', 'who', 'the', 'estimated'}
    for _i, _tok in enumerate(q.split()):
        if _i == 0 and _tok.strip('.,?!()[]"').lower() \
                in _first_words:
            continue
        _clean_tok = _tok.strip('.,?!()[]"').lower()
        if (len(_clean_tok) >= 4
                and _clean_tok not in _generic_proper
                and (_tok[:1].isupper() or len(_clean_tok) >= 11)
                and _clean_tok not in _distinctive):
            _distinctive.append(_clean_tok)
    if _distinctive:
        items = [r for r in items
                 if any(d.split('-')[0] in
                        (r[0] + ' ' + r[1] + ' ' + r[2]).lower()
                        for d in _distinctive)]
    # Relevance gate: providers under bot/rate pressure return
    # generic homepages and unrelated junk; feeding those to the
    # model wastes minutes and invites hallucination. Require
    # query words in title/snippet/URL.
    _stop = {'what','when','where','which','with','from','that',
             'this','latest','current','right','today','zealand',
             'new','rate','2026','2025'}
    _kw = [w for w in re.findall(r'[a-z]{4,}', q.lower())
           if w not in _stop]
    if _kw:
        def _rel(r):
            txt = (r[0] + ' ' + r[1] + ' ' + r[2]).lower()
            return sum(1 for w in set(_kw) if w in txt)
        _need = 1 if len(set(_kw)) <= 2 else 2
        items = [r for r in items if _rel(r) >= _need]
    # India / Norges Bank / Reserve Bank of Australia rows -
    # 'reserve bank decision' keywords pass relevance while
    # the acronym itself (3 letters) was never checked.
    # An acronym query needs the acronym or its expansion
    # in the result, and an NZ query drops other countries'
    # central banks outright.
    _acr161 = []
    if re.search(r'\bocr\b|official cash rate', q, re.I):
        _acr161.append(r'\bocr\b|official cash rate')
    if re.search(r'\bcpi\b|consumers price', q, re.I):
        _acr161.append(r'\bcpi\b|consumers price|inflation')
    if _acr161:
        items = [r for r in items
                 if any(re.search(p, (r[0] + ' ' + r[1] + ' '
                                       + r[2]).lower())
                        for p in _acr161)]
    if re.search(r'new zealand|\bnz\b|stats nz|rbnz', q, re.I):
        items = [r for r in items if not re.search(
            r'reserve bank of india|reserve bank of australia|'
            r'federal reserve|bank of england|norges bank|'
            r'european central bank|bank of canada|'
            r'bank of japan',
            (r[0] + ' ' + r[1] + ' ' + r[2]).lower())]
    # Homepage junk: rate-limited providers return site homepages
    # for specific queries; they carry no answer and invite
    # hallucination. Drop them for specific queries.
    if len(q.split()) > 3:
        items = [r for r in items
                 if urllib.parse.urlparse(r[1]).path
                 not in ('', '/')]
    items = _dedupe_results(
        [r for r in items if r[1].startswith('http')], q)[:8]
    if len(items) < 3:
        _cached = _search_cache_get(q)
        if _cached:
            return (_cached + '\nNote: search provider degraded '
                    'just now; serving the cached result set '
                    'above with its original retrieval stamp.')
    if not items and _depth < 2 and not _fast:
        # so the simplified retry never fired for either
        # indicator and both shipped unverified. Depth 2 is
        # the hard stop; still one simplified retry, no loop.
        # Providers return junk homepages for long natural
        # 'New Zealand GDP growth latest quarter Stats NZ' junk,
        # 'GDP September 2026 quarter Stats NZ' the release).
        # One simplified retry, never a loop.
        _drop = {'what','when','where','which','latest','current',
                 'today','now','available','figure','source',
                 'period','please','tell','give','new','zealand',
                 'the','and','for','with','from','that','this',
                 'how','many','much','was','were','are','is'}
        _words = []
        for _w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", q):
            if _w.lower() not in _drop and _w.lower() not in [
                    x.lower() for x in _words]:
                _words.append(_w)
        _simple = ' '.join(_words[:7])
        if _simple and _simple.lower() != q.lower() \
                and len(_words) >= 2:
            _retry = web_search(_simple, _depth=_depth + 1)
            if not _retry.startswith('ERROR'):
                return _retry
    if not items:
        return ('ERROR: web search returned no relevant results. '
                'The named thing may not exist, or the provider '
                'may be rate-limited; either way nothing was '
                'verified. Try read_webpage on the official '
                'source directly, or say plainly it could not '
                'be verified / appears not to exist. Never '
                'invent a figure or date.')
    out = ['Web search for "%s" (retrieved %s%s). Snippets are not verified; use read_webpage on the sources.' % (q, _stamp(), ', via Tor' if _TOR[0] else '')]
    for n, (title, link, snip) in enumerate(items, 1):
        out.append('%d. %s\n   %s\n   %s' % (n, title, link, snip[:300]))
    _text = '\n'.join(out)
    if len(items) >= 3:
        _search_cache_put(q, _text)
    return _text

def read_webpage(url, timeout=20):
    # Facts onions) raised Unsupported content type and
    # figures stayed unverified. Extract PDF text with
    # pypdf, bytes fetched direct (decode would corrupt).
    if str(url).lower().split('?')[0].endswith('.pdf'):
        try:
            _public_url(url)
            _data = b''
            _final = url
            for _try103 in range(2):
                _req = urllib.request.Request(
                    url, headers={'User-Agent':
                                  'Mozilla/5.0 (X11; Linux '
                                  'x86_64) AppleWebKit/537.36 '
                                  '(KHTML, like Gecko) '
                                  'Chrome/126.0 Safari/537.36',
                                  'Accept': 'application/pdf,*/*',
                                  'Accept-Language': 'en-NZ,en'})
                with _opener.open(
                        _req, timeout=max(timeout, 15)) as _r:
                    _data = _r.read(12 * 1024 * 1024)
                    _final = _r.geturl() or url
                if _data[:4] == b'%PDF':
                    break
                # Some hosts intermittently serve an HTML
                # challenge for a PDF URL (Fresh Facts,
            if _data[:4] != b'%PDF':
                return ('ERROR: PdfStreamError: host '
                        'returned non-PDF content')
            import io as _io
            from pypdf import PdfReader as _PdfReader
            _reader = _PdfReader(_io.BytesIO(_data))
            _text = '\n'.join(
                (_pg.extract_text() or '')
                for _pg in _reader.pages)
            return ('URL: %s\nTitle: \nHeading: \n'
                    'Retrieved: %s\n\n%s'
                    % (_final, _stamp(), _text[:300000]))
        except Exception as _e:
            return 'ERROR: %s: %s' % (type(_e).__name__,
                                      str(_e)[:300])
    try:
        raw, ctype = _fetch(url, timeout=timeout)
    except ValueError:
        raise
    except Exception as e:
        return 'ERROR: %s: %s' % (type(e).__name__, str(e)[:300])
    low = ctype.lower()
    if 'html' in low or raw.lstrip()[:15].lower().startswith(('<!doctype', '<html')):
        p = _Page(); p.feed(raw); text = p.text()
        # Title segments repeated (gallery title shipped
        _segs = []
        for _seg in re.split(r'[,|]', p.title):
            _seg = ' '.join(_seg.split())
            if _seg and _seg.lower() not in [
                    x.lower() for x in _segs]:
                _segs.append(_seg)
        title = ' | '.join(_segs)
        heading = ' '.join(p.heading.split()) or p.embedded_title
    elif low.startswith('text/') or 'json' in low or 'xml' in low:
        text, title, heading = raw.strip(), '', ''
    else:
        raise ValueError('Unsupported content type: ' + (ctype or 'unknown'))
    more = '\n[page text truncated]' if len(text) > 12000 else ''
    final = getattr(_FETCH_FINAL, 'url', '') or url.strip()
    _pub229 = ''
    try:
        _md229 = str(getattr(p, 'meta_date', '') or '')
        _iso229 = re.match(r'(20\d\d)-(\d{2})-(\d{2})', _md229)
        if _iso229:
            _md229 = datetime.date(
                int(_iso229.group(1)), int(_iso229.group(2)),
                int(_iso229.group(3))).strftime('%-d %B %Y')
        if re.fullmatch(
                r'\d{1,2} (January|February|March|April|May|'
                r'June|July|August|September|October|November|'
                r'December) 20\d\d', _md229):
            _pub229 = 'Published: %s\n' % _md229
    except Exception:
        _pub229 = ''
    return ('URL: %s\nTitle: %s\nHeading: %s\n%sRetrieved: %s\n\n%s%s'
            % (final, title, heading, _pub229, _stamp(),
               text[:12000], more))

def page_links(url):
    """Same-host links on a public page: [(text, url)].

    Lets browse follow a site's own About/History links when a
    fact is not on the page asked about, instead of depending
    on a search provider that may be rate-limited (Te Papa
    opened date, round 51). Same host only (www-insensitive),
    public-URL guard via _fetch, capped."""
    raw, ctype = _fetch(url, timeout=8)
    if 'html' not in ctype.lower() and not raw.lstrip()[:15].lower().startswith(
            ('<!doctype', '<html')):
        return []
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    host = host.removeprefix('www.')
    out, seen = [], set()
    for href, text in re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            raw, re.S | re.I):
        href = html.unescape(href).strip()
        if not href or href.startswith(('#', 'mailto:', 'tel:',
                                         'javascript:')):
            continue
        full = urllib.parse.urljoin(url, href).split('#')[0]
        h = (urllib.parse.urlparse(full).hostname or '').lower()
        if h.removeprefix('www.') != host:
            continue
        if full in seen or full.rstrip('/') == url.rstrip('/'):
            continue
        seen.add(full)
        out.append((_clean(text)[:120], full))
        if len(out) >= 250:
            break
    return out



def _rss_results(q):
    raw,_=_fetch('https://www.bing.com/search?format=rss&q='
                 +urllib.parse.quote_plus(q),timeout=8)
    return [(_clean(i.findtext('title') or ''),
             (i.findtext('link') or '').strip(),
             _clean(i.findtext('description') or ''))
            for i in ET.fromstring(raw.encode()).iter('item')]

def _mojeek_results(q):
    raw,_=_fetch('https://www.mojeek.com/search?q='
                 +urllib.parse.quote_plus(q),timeout=8)
    out=[]
    for href,title,snip in re.findall(
            r'<a[^>]+class="title"[^>]+href="([^"]+)"[^>]*>(.*?)</a>'
            r'(?:.*?<p class="s">(.*?)</p>)?',raw,re.S):
        out.append((_clean(title),html.unescape(href),_clean(snip or '')))
    return out

_EVO_SEARCH_CACHE={}
def evo_search(q):
    """Evo Search: parallel providers, hard deadline, cache.
    Fast as: never wait on a slow provider (was 11-20s)."""
    q=str(q or '').strip()[:200]
    if not q: return []
    hit=_EVO_SEARCH_CACHE.get(q.lower())
    if hit and time.time()-hit[0]<1800: return hit[1]
    # Disk cache: wifi cuts kill every provider; fresh hits are
    # instant and stale hits beat an empty answer (2027-01-02).
    _dc=Path(__file__).resolve().parent/'data'/'evo-search-cache.json'
    _stale=[]
    try:
        _ent=json.loads(_dc.read_text()).get(q.lower())
        if _ent:
            _stale=_ent.get('rows') or []
            if _stale and time.time()-float(_ent['ts'])<1800:
                return _stale
    except Exception:
        pass
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    ex=ThreadPoolExecutor(4)
    futs={ex.submit(fn,q) for fn in
          (_rss_results,_mwmbl_results,_mojeek_results,_ddg_results)}
    rows=[]; deadline=time.time()+9
    while futs and time.time()<deadline:
        done,futs=wait(futs,timeout=max(0,deadline-time.time()),
                       return_when=FIRST_COMPLETED)
        for f in done:
            try: rows+=f.result() or []
            except Exception: pass
        if len(rows)>=6: break
    ex.shutdown(wait=False,cancel_futures=True)
    terms=[t for t in re.findall(r"[a-z0-9]+",q.lower()) if len(t)>2]
    rows.sort(key=lambda r:-sum((r[0]+" "+r[1]+" "+r[2]).lower().count(t) for t in terms))
    seen=set(); out=[]
    for title,link,snip in rows:
        if not link.startswith('http') or link in seen: continue
        seen.add(link)
        out.append({'title':title or link,'url':link,'snippet':snip or ''})
        if len(out)>=12: break
    if out:
        _EVO_SEARCH_CACHE[q.lower()]=(time.time(),out)
        try:
            _dc.parent.mkdir(parents=True,exist_ok=True)
            try: _all=json.loads(_dc.read_text())
            except Exception: _all={}
            _all[q.lower()]={'ts':time.time(),'rows':out}
            if len(_all)>200:
                for _k in sorted(_all,key=lambda k:_all[k]['ts'])[:-200]:
                    del _all[_k]
            _tmp=str(_dc)+'.tmp'; Path(_tmp).write_text(json.dumps(_all)); os.replace(_tmp,_dc)
        except Exception:
            pass
    return out or _stale

def evo_answer(q):
    """AI search: fast results, skim top pages in parallel,
    answer with [n] citations + sources. Copilot/Perplexity shape."""
    q=str(q or '').strip()[:200]
    t0=time.time(); rows=evo_search(q)
    if not rows:
        return {'answer':'','results':[],'seconds':round(time.time()-t0,2)}
    from concurrent.futures import ThreadPoolExecutor, wait
    def skim(r):
        try: return read_webpage(r['url'],timeout=3)[:2000]
        except Exception: return ''
    ex=ThreadPoolExecutor(3)
    futs=[ex.submit(skim,r) for r in rows[:3]]
    wait(futs,timeout=3.5)
    texts=[]
    for f in futs:
        try: texts.append(f.result(timeout=0) if f.done() else '')
        except Exception: texts.append('')
    ex.shutdown(wait=False,cancel_futures=True)
    src='\n\n'.join('[%d] %s\n%s\n%s'%(i+1,r['title'],r['url'],
        texts[i] if i<len(texts) and texts[i] else r['snippet'])
        for i,r in enumerate(rows[:6]))
    answer=''
    try:
        from facts import model_config
        base,model,key=model_config()
        body=json.dumps({'model':model,'max_tokens':400,'chat_template_kwargs':{'enable_thinking':False},
          'temperature':0.2,'messages':[
          {'role':'system','content':'You are Evo Search. Answer '
           'directly and briefly from the sources only. Cite every '
           'fact as [1], [2] matching source numbers. If sources do '
           'not answer, say so plainly. No invented facts/dates.'},
          {'role':'user','content':'Question: '+q+'\n\nSources:\n'+src[:9000]}]}).encode()
        req=urllib.request.Request(base+'/chat/completions',data=body,
          headers={'Content-Type':'application/json',
                   **({'Authorization':'Bearer '+key} if key else {})})
        with urllib.request.urlopen(req,timeout=45) as r:
            answer=json.loads(r.read())['choices'][0]['message']['content'].strip()
    except Exception:
        answer=''
    return {'answer':answer,'results':rows,
            'seconds':round(time.time()-t0,2)}

def evo_proxy(url, download=False):
    """Fetch a public page for the Evo browser frame.
    Returns (body_bytes, content_type, filename). HTML is rewritten
    so links/forms/subresources stay inside Evo browser."""
    _public_url(url)
    req=urllib.request.Request(url,headers={
        'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36',
        'Accept-Language':'en-NZ,en;q=0.9'})
    with _opener.open(req,timeout=15) as r:
        final=r.geturl() or url
        _public_url(final)
        ctype=r.headers.get('Content-Type','application/octet-stream')
        raw=r.read(3500000)
    name=urllib.parse.urlparse(final).path.rsplit('/',1)[-1] or 'page.html'
    if 'text/html' not in ctype:
        return raw,ctype,name
    text=raw.decode('utf-8','replace')
    def absu(u):
        u=html.unescape(u.strip())
        if not u or u.startswith(('data:','blob:','javascript:','#','mailto:','tel:')): return u
        return '/evo-proxy?url='+urllib.parse.quote(urllib.parse.urljoin(final,u),safe='')
    text=re.sub(r'<meta[^>]+http-equiv=["\']?content-security-policy[^>]*>','',text,flags=re.I)
    text=re.sub(r'<base[^>]*>','',text,flags=re.I)
    def attr(m):
        return m.group(1)+m.group(2)+absu(m.group(3))+m.group(2)
    q=chr(34)+chr(39)
    text=re.sub(r'((?:href|src|action|poster)\s*=\s*)(['+q+r'])([^'+q+r']*)\2',attr,text,flags=re.I)
    def srcset(m):
        parts=[]
        for part in m.group(3).split(','):
            bits=part.strip().split()
            if bits: bits[0]=absu(bits[0]); parts.append(' '.join(bits))
        return m.group(1)+m.group(2)+', '.join(parts)+m.group(2)
    text=re.sub(r'(srcset\s*=\s*)(['+q+r'])([^'+q+r']*)\2',srcset,text,flags=re.I)
    text=re.sub(r'url\((['+q+r']?)([^)'+q+r']+)\1\)',
        lambda m:'url('+m.group(1)+absu(m.group(2))+m.group(1)+')',text,flags=re.I)
    inject=("<script>(function(){var F="+repr(final)+";"
      "function abs(u){try{return new URL(u,F).href}catch(e){return u}}"
      "function send(u){parent.postMessage({evoNav:abs(u)},'*')}"
      "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href]');"
      "if(!a)return;var h=a.getAttribute('href');if(!h||h[0]=='#')return;"
      "e.preventDefault();send(h.indexOf('/evo-proxy?url=')==0?decodeURIComponent(h.slice(15)):h)},true);"
      "document.addEventListener('submit',function(e){var f=e.target;"
      "if((f.method||'get').toLowerCase()!='get')return;e.preventDefault();"
      "var u=new URL(abs(f.getAttribute('action')||F));"
      "new FormData(f).forEach(function(v,k){u.searchParams.set(k,v)});send(u.href)},true);"
      "addEventListener('message',function(e){if(e.data&&e.data.evoFind!=null){"
      "var ok=false;try{ok=window.find(e.data.evoFind)}catch(x){}"
      "parent.postMessage({evoFound:ok},'*')}});"
      "parent.postMessage({evoTitle:document.title,evoUrl:F},'*');})()</script>")
    text=text.replace('</body>',inject+'</body>',1) if '</body>' in text else text+inject
    return text.encode(), 'text/html; charset=utf-8', name
