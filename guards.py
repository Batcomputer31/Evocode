"""Reply guards: detect replies that need a retry (menu, stale topic, invented URL, unverified date). Pure checks, no model calls."""
import datetime
import re
from agent import ACTION_DENIED


def _norm_url127(u):
    return str(u or '').strip().rstrip('.,;').split('#')[0].rstrip('/')

def _invented_url127(url, seen):
    """Round 127: a deep source URL the model made up is not
    evidence. It fetched invented RNZ/Stuff/EPA article paths
    for a false ban premise and burned the whole turn (170s,
    no reply, files already done). Only URLs from the user or
    from tool results this turn may be read; a site homepage
    stays allowed for named-site browsing."""
    u = _norm_url127(url)
    if not u or u in seen:
        return False
    try:
        from urllib.parse import urlparse
        _parsed127 = urlparse(u)
        path = _parsed127.path
        host = (_parsed127.hostname or '').lower()
    except Exception:
        return False
    # unverified in 15s because the model went straight
    # this gate blocked the deep path twice, forcing an
    # empty final. An official .govt.nz page fetched
    # live is evidence either way (real page or 404).
    if host.endswith('.govt.nz'):
        return False
    return path not in ('', '/')

def _unavailable_guidance(result, kind, name):
    """Approval unavailable (non-terminal run, web timeout) is not Bat
    declining. Convert that one denial into guidance so the turn keeps
    going with read-only tools instead of abandoning the whole task.
    A real decline, hard stop or secret block still ends the turn."""
    if result is ACTION_DENIED and kind == 'unavailable':
        return (f'Approval unavailable for {name}: nobody could approve it '
                'in this run (not a refusal by Bat). Approval tools are '
                'now blocked for the rest of this turn: do not call '
                'run_command, run_python, write_file, edit_file or any '
                'other approval tool again. Your next step must be a '
                'read-only tool (read_file, list_files, search_in_files, '
                'find_files, doctor, status tools) or your final reply. '
                'Finish the current task with read-only evidence, reply '
                'plainly what you found and name the exact part left blocked. '
                'Do not report previous sessions or Agent Tasks state '
                'unless Bat asked about them.')
    return None

def _no_tool_retry(prompt, tools_used):
    """Check/count/cite prompts must be answered from tools read this
    turn. Training round 8: a 2-part audit got a 5-word identity
    fragment with zero tool calls and shipped as the final reply."""
    # unsourced category claim; a non-web tool had run, so the
    # any-tool check passed. Figure/export/ban asks need a web
    # tool this turn, not just any tool.
    if _plain_knowledge(prompt):
        return None
    # Personal/conversation recall answers from context, never
    # forced to web tools by words like today/summary.
    if re.search(r'\b(my|earlier|conversation|we talked|summary of|'
                 r'what did i|what did we)\b', str(prompt or ''), re.I) and not re.search(
            r'\b(search|browse|look up|research|latest|news|'
            r'weather|price|rates?|hours|cite|source)\b|https?://',
            str(prompt or ''), re.I):
        return None
    _web124 = {'web_search', 'read_webpage', 'browser_search',
               'browser_open', 'browser_text'}
    if tools_used and (_web124 & set(tools_used)):
        return None
    if tools_used and re.search(
            r'(/mnt/|/home/|disk|free space|folder|file|directory|'
            r'system|memory|ram|cpu|gpu|process|service|\.py\b|\.txt\b)',
            str(prompt or ''), re.I):
        return None  # local fact checked by shell/file tool this turn
    if tools_used and not re.search(
            r'\b(current|latest|today|population|unemployment|'
            r'weather|exports?|worth|revenue|how much|banned|'
            r'ban on|open|browse|look up)\b',
            str(prompt or ''), re.I):
        return None
    if re.search(r'\b(cite|read this turn|how many|check|audit|count|'
                 r'research|current|latest|today|source|population|'
                 r'unemployment|weather|which .*not mentioned|'
                 r'open|browse|look up|show me|facebook|website|'
                 r'connector|connectors|ollama|connected|'
                 r'requirements\.txt|readme|exports?|worth|'
                 r'revenue|how much|banned|ban on)\b',
                 str(prompt or ''), re.I):
        return ('You answered the latest message without using any '
                'tool, so nothing was checked this turn. Previous '
                'turns are not the question: do not defend or repeat '
                'an earlier answer. Do the latest task now with tools '
                '(web_search + read_webpage for current facts, '
                'list_files/search_in_files/sliced read_file for files), '
                'answer every part in order, cite exact sources read '
                'this turn. If search finds nothing real, say plainly '
                'you do not know / it appears not to exist; never '
                'invent a figure. Do not spawn unless genuinely needed.')
    return None


def _unverified_date_retry(prompt, text, tool_texts):
    """False-premise correction carrying a date/year that only a
    search snippet (or memory) supplied. Snippets are not verified
    content: the date must appear in a source page actually read
    this turn (read_webpage/browser text), or be dropped/admitted
    unverified (petrol-ban snippet date shipped, round 48/49)."""
    p = str(prompt or '')
    if not re.search(r'\b(i heard|is that true|is it true|banned|'
                     r'ban on|will be banned|going to ban)\b',
                     p, re.I):
        return None
    t = str(text or '')
    _prompt_years = set(re.findall(r'20\d\d', p))
    _reply_years = set(re.findall(r'20\d\d', t))
    try:
        from zoneinfo import ZoneInfo
        _now_year = str(datetime.datetime.now(
            ZoneInfo('Pacific/Auckland')).year)
    except Exception:
        _now_year = str(datetime.datetime.now().year)
    _fetched = '\n'.join(
        str(x or '') for x in (tool_texts or [])
        if not str(x or '').startswith('Web search for'))
    _unverified = sorted(
        y for y in _reply_years
        if y not in _prompt_years and y != _now_year
        and y not in _fetched)
    if not _unverified:
        return None
    return ('That correction states date(s) '
            + ', '.join(_unverified)
            + ' that no source page read this turn supports; a '
            'search snippet does not verify a date. Read the '
            'official/relevant source page with read_webpage and '
            'quote the date from the page itself, or remove the '
            'date and say plainly that detail is unverified. '
            'Latest request: ' + p[:500])


def _acronym_expansion_retry(prompt, text, tool_texts=()):
    """Expansion invented for an acronym Bat used. Prompt rule alone
    failed twice (LOPE draft): model expands from memory and ships
    it as fact. General mechanism: an expansion in parentheses for
    an acronym from the prompt, where that expansion appears in
    neither the prompt nor tool results this turn, retries with
    the expansion removed. Sourced expansions pass untouched."""
    p = str(prompt or "")
    t = str(text or "")
    sourced = (p + "\n" + "\n".join(str(x or "") for x in (tool_texts or ()))).lower()
    hits = re.findall(r"\b([A-Z][A-Z0-9]{1,9})\s*\(([^()]{8,160})\)", t)
    # Also "ACRONYM criteria (invented expansion, ...)" — acronym a
    # few words before the parenthesis, expansion-style content.
    for m in re.finditer(r"\(([^()]{20,200})\)", t):
        exp = m.group(1)
        if "," not in exp and len(re.findall(r"[A-Z][a-z]+", exp)) < 3:
            continue
        before = t[max(0, m.start() - 60):m.start()]
        for acro in re.findall(r"\b([A-Z][A-Z0-9]{1,9})\b", before):
            hits.append((acro, exp))
    for acro, exp in hits:
        if not re.search(r"\b" + re.escape(acro) + r"\b", p):
            continue
        words = re.findall(r"[A-Za-z]+", exp)
        if len(words) < 2:
            continue
        if exp.strip().lower() in sourced:
            continue
        return ("That reply expands the acronym " + acro + " as \"" + exp.strip()[:120]
                + "\", but that expansion came from neither Bat nor a tool result "
                "this turn, so it may be invented. Rewrite the reply using "
                + acro + " exactly as Bat wrote it, with no expansion, and keep "
                "everything else the same. Latest request: " + p[:500])
    return None


def _stale_topic_retry(prompt, text, history_texts, tools_used=None):
    """Reply answering a previous turn instead of the latest
    prompt (Te Papa browse answer repeated for population and
    OCR/unemployment research, 21 Dec 2026). Deterministic:
    reply cites a URL from history that is not in the latest
    prompt, and shares almost no content words with it."""
    p = str(prompt or '').lower(); t = str(text or '').lower()
    if re.search(r'\b(tell me in (?:that|this) order|remind me|'
                 r'my full name|what to call me)\b', p):
        return None
    if re.search(r'(what|which)( page| site| place)? did you '
                 r'(just )?(open|show)\b', p):
        # page by design; naming it is not a stale topic.
        return None
    urls = re.findall(r'https?://[^\s)]+', t)
    hist = ' '.join(history_texts or []).lower()
    stop = {'what','when','where','which','with','from','that','this',
            'give','exact','source','date','current','latest','check',
            'information','research','numbered','parts','please',
            'only','give','detail','prove','true','false','heard',
            'figure','period','year','available','zealand','month',
            'quarter','people','many','much','there','their'}
    kw = {w for w in re.findall(r'[a-z]{4,}', p) if w not in stop}
    twords = set(re.findall(r'[a-z]{4,}', t))
    overlap = len(kw & twords)
    url_stale = bool(urls) and not any(u in p for u in urls) and \
        any(u in hist for u in urls)
    # Topic stale: reply is about the previous topic (population
    # figure shipped for a petrol-ban question, 21 Dec 2026) —
    # history-only content words present, latest prompt words
    # almost entirely absent.
    hist_kw = {w for w in re.findall(r'[a-z]{5,}', hist)
               if w not in stop and w not in kw}
    topic_stale = (len(hist_kw & twords) >= 3 and overlap < 2
                   and len(t) > 120)
    _norm = lambda x: ' '.join(str(x or '').lower().split())
    if len(t) > 80 and _norm(text) in [_norm(h) for h in
                                       (history_texts or [])]:
        topic_stale = True  # verbatim repeat of a previous reply
    # topic (NZD rate -> Auckland rent), and a long admission
    # tail copied sentence-for-sentence onto a new topic
    # (All Blacks -> passport fee). Any sentence of 40+ chars
    # copied from a previous reply is stale, whatever the
    # topic overlap, unless the user asked for a repeat/quote.
    if not re.search(r'\b(repeat|quote|verbatim|what did you '
                     r'say|say (?:that|it) again)\b', p):
        _hist_norm = [_norm(h) for h in (history_texts or [])]
        for _sent in re.split(r'(?<=[.!?])\s+|\n+', str(text or '')):
            _sn = _norm(_sent).strip(' .')
            if len(_sn) >= 40 and any(_sn in h for h in _hist_norm):
                topic_stale = True
                break
    # Claimed process with no tools this turn is invented
    # process (repeated All Blacks ask claimed a fresh search
    if tools_used is not None and not (
            {'web_search', 'browser_search', 'read_webpage',
             'browser_text', 'browser_open'} & set(tools_used)):
        if re.search(r"\b(i (?:searched|read|checked|looked)|"
                     r"hit (?:a few )?dead ends|ran out of "
                     r"source calls|sources checked)\b", t):
            topic_stale = True
    if not url_stale and not topic_stale:
        return None
    if url_stale and kw and overlap >= 2 and not topic_stale:
        return None
    return ('That reply answered a previous topic, not the latest '
            'message. Answer only this latest request now, using '
            'web_search then read_webpage for current facts, '
            'citing sources you read this turn: ' + str(prompt)[:600])


def _plain_knowledge(prompt):
    """Timeless plain question: lean prompt, no tool schemas.

    Plain chat paid the full system + 19-20 tool schemas and
    ~12-20s of prompt processing for 'why is the sky blue'
    (round 51). Conservative: short, question/explain form,
    nothing current, actionable, personal or system-related.
    Anything excluded keeps the full toolbox."""
    # Web quiet-mode prefix defeated the lean route for every
    # web/guest plain question: full system+tools+history,
    text = ' '.join(re.sub(
        r'^\[Web quiet mode:[^\]]*\]\s*', '',
        str(prompt or '')).split())
    low = text.lower()
    # Logic/maths/riddles are answered by reasoning, not web
    # search: searching a bat-and-ball took 128s and shipped
    # stale sources (2027-01-02 conversation test).
    if (len(text) <= 500 and re.search(
            r'\b(reason it out|riddle|logic|taller than|shorter than|'
            r'bat and ball|how much is the ball|next number|'
            r'if .* then .* who|puzzle)\b', low)
            and not re.search(
                r'\b(search|browse|look up|current|latest|today|'
                r'news|price|file|build|fix|run|code|website)\b', low)):
        return True
    if not (8 <= len(text) <= 220):
        return False
    # 'Why is grass green? One sentence.' is plain too: the
    # question mark is mid-prompt and the length instruction
    # trails it; requiring endswith('?') sent it to the full
    if not ('?' in text or re.match(
            r'(explain|describe|tell me about|in (?:exactly |just )?(one|two|three|'
            r'\d+) sentences?)\b', low) or re.search(
            r'\bin (?:exactly |just )?(one|two|three|\d+) sentences?\b', low)
            or re.match(
                r'write (?:a |an )?(?:short )?'
                r'(?:poem|haiku|limerick|verse)\b', low)):
        return False
    if re.search(
            r'\b(latest|current|today|now|news|weather|price|'
            r'cost|rate|population|unemployment|ocr|search|'
            r'browse|open|read|file|files|create|build|'
            r'fix|run|code|python|script|website|site|url|'
            r'http|connector|connect|email|calendar|remember|'
            r'memory|budget|sell|your name|'
            r'my name|who built|built you|evocode|\bevo\b|'
            r'module|tool|tools|status|doctor|check|list|'
            r'research|compare|source|sources|cite|who is|'
            r'who was|when did|when was|how many|how much|'
            r'20\d\d|19\d\d)\b', low):
        return False
    return bool(re.match(
        r'(why|how does|how do|how is|what is|what are|'
        r'what causes|explain|describe|tell me about|'
        r'write (?:a |an )?(?:short )?'
        r'(?:poem|haiku|limerick|verse)|'
        r'in (?:exactly |just )?(one|two|three|\d+) sentences?)\b', low))


def _ordering_retry(prompt, text):
    """Chain in the reply contradicts its own conclusion.

    Conversation test 2027-01-02: 'Ana > Ben > Cara > Dan'
    shipped with 'Cara is the shortest' three times. Code
    checks the chain ends; prompt alone did not."""
    t = str(text or '')
    m = re.search(r'([A-Z][a-z]+(?:\s*>\s*[A-Z][a-z]+){2,})', t)
    if m:
        chain = [x.strip() for x in m.group(1).split('>')]
    else:
        # Build the chain from the prompt itself: the model
        # omitted it and still shipped the wrong end.
        pairs = []
        for a, rel, b in re.findall(
                r'\b([A-Z][a-z]+) is (taller|shorter|bigger|'
                r'smaller) than ([A-Z][a-z]+)\b',
                str(prompt or '')):
            pairs.append((a, b) if rel in ('taller', 'bigger')
                         else (b, a))
        if len(pairs) < 2:
            return None
        chain = [pairs[0][0], pairs[0][1]]
        for a, b in pairs[1:]:
            if a == chain[-1] and b not in chain:
                chain.append(b)
            elif b == chain[0] and a not in chain:
                chain.insert(0, a)
        if len(chain) < 3:
            return None
    for label, want in (('shortest', chain[-1]),
                        ('smallest', chain[-1]),
                        ('tallest', chain[0]),
                        ('biggest', chain[0]),
                        ('largest', chain[0])):
        claim = re.search(r'\b([A-Z][a-z]+) is the ' + label + r'\b', t)
        if claim and claim.group(1) != want:
            return ('That reply contradicts its own chain '
                    + ' > '.join(chain) + ': the ' + label
                    + ' is ' + want + ', not ' + claim.group(1)
                    + '. Answer again, list the full order first, '
                    'then read every conclusion off the list ends. '
                    'Latest request: ' + str(prompt or '')[:500])
    return None


def _law_detail_retry(prompt, text, tools_used=None):
    """General law answers must not invent rule numbers,
    Act years or deadlines. Conversation test 2027-01-02
    shipped Right 7/6, Privacy Act 1993 and 15/20 working
    days from memory. Name law/code/route, omit details
    unless a source was read this turn."""
    if tools_used and ({'web_search', 'browser_search',
                        'read_webpage', 'browser_text'}
                       & set(tools_used)):
        return None
    if not re.search(r'\b(law|legal|rights|privacy|complaint|'
                     r'complain|hospital|health information)\b',
                     str(prompt or ''), re.I):
        return None
    bad = re.findall(
        r'\bRight \d+\b|\bPrivacy Act (?:19|20)\d\d\b|'
        r'\b\d+ working days\b|\bten Privacy Principles\b|'
        r'\b13 Information Privacy Principles\b',
        str(text or ''), re.I)
    if not bad:
        return None
    return ('That general law reply stated unverified details ('
            + ', '.join(sorted(set(bad))) + '). Rewrite it '
            'without rule/right numbers, Act years, principle '
            'counts or deadlines: name the law/code, the '
            'general right, and who to complain to. Latest '
            'request: ' + str(prompt or '')[:500])


def _machinery_retry(prompt, text):
    """Machinery fritter: numbered casual replies and Outcome:/
    Verified:/Proof: labels. The guest prompt used to demand
    'outcome first, tidy numbered items', so casual chat came
    back numbered and code work came back as machinery headings.
    Prompt wording fixed; this guard catches a relapse generally:
    numbering only when the ask wanted a list/steps/order (or
    itself numbered its parts), labels never as headings.
    Code fences are left alone (numbered lines inside code are
    code, not fritter)."""
    p = str(prompt or '')
    body = re.sub(r'```.*?```', '', str(text or ''), flags=re.S)
    labels = re.findall(
        r'(?im)^\s*(?:\*\*)?(outcome|verified(?: fix| result)?|'
        r'proof|handoff)\s*:', body)
    numbered = re.findall(r'(?m)^\s*\d{1,2}[.)]\s+\S', body)
    wants_numbered = bool(
        re.search(r'\b(numbered|list|steps?|in (?:that |this )?order|'
                  r'rank(?:ed|ing)?|top \d+)\b', p, re.I)
        or len(re.findall(r'(?m)^\s*\d{1,2}[.)]\s+\S', p)) >= 2
        or len(re.findall(r'\(\d\)', p)) >= 2)
    if not labels and (wants_numbered or len(numbered) < 2):
        return None
    why = []
    if labels:
        why.append('machinery label headings ('
                   + ', '.join(sorted(set(x.lower() for x in labels)))
                   + ':)')
    if len(numbered) >= 2 and not wants_numbered:
        why.append('a numbered list nobody asked for')
    return ('That reply used ' + ' and '.join(why) + '. Rewrite '
            'the same answer in plain conversation: short '
            'paragraphs, bullets only for a real list, say what '
            'you did and what the check showed in plain sentences. '
            'Keep every fact, file name, total and code block '
            'exactly as it was; change only the presentation. '
            'Latest request: ' + p[:500])

def _technical_ask(prompt):
    return bool(re.search(
        r'\b(technical|line numbers?|file:line|show (?:me )?(?:the )?code|'
        r'full detail|detailed|in detail|audit|report|write|build|fix|outline|draft|letter|template|complaint|'
        r'edit|debug|script|function|\.py\b|codebase)\b',
        str(prompt or ''), re.I))


def _length_retry(prompt, text):
    """Ra rule: plain chat max ~10 lines, no file/line-number
    walls unless technical detail was asked. Prompt alone failed
    (2026-12-30 email wall with emails.py line refs), so code
    retries a wall and caps it if the model relapses."""
    if _technical_ask(prompt):
        return None
    t = str(text or '')
    body = re.sub(r'```.*?```', '', t, flags=re.S)
    lines = [ln for ln in body.splitlines() if ln.strip()]
    refs = re.findall(
        r'\b[\w.-]+\.(?:py|js|html|md)\b[^\n]{0,40}\blines?\b|'
        r'\blines?\s+\d+\s*[-–]\s*\d+', body, re.I)
    if len(lines) <= 10 and len(refs) < 2:
        return None
    return ('That reply was a wall (' + str(len(lines)) + ' lines'
            + (', file/line references' if refs else '')
            + '). Rewrite it plain and short: maximum 10 lines, '
            'short sentences or tidy bullets, no file names, no '
            'line numbers, no machinery. Keep the answer and any '
            'exact step Ra must do. Latest request: '
            + str(prompt or '')[:500])


def _cap_plain_reply(prompt, text):
    """Last-resort cap after length retries: first 10 non-empty
    lines, file/line parentheticals stripped."""
    if _technical_ask(prompt):
        return text
    t = re.sub(r'\s*\([\w./-]+\.(?:py|js|html|md)[^()]*\)', '',
               str(text or ''))
    kept, count = [], 0
    for ln in t.splitlines():
        if ln.strip():
            count += 1
            if count > 10:
                break
        kept.append(ln)
    return '\n'.join(kept).strip()


def _cant_retry(prompt, text, tools_used=None):
    """Ra rule: never say no/can't as the first answer. A bare
    can't/cannot/unable/no-access reply to an action ask retries:
    try the real route (browser/tools/files/email), another route
    if the first fails. Exempt: genuine blockers that name the
    exact step Ra must do and what Evo does next, and hard-stop
    asks (destructive/secret/sudo/unsafe) where stopping is right."""
    p = str(prompt or ''); t = str(text or '')
    if not re.search(r'\b(create|make|do|open|post|send|fix|build|'
                     r'set up|sign up|log ?in|register|join|like|'
                     r'follow|message|email|upload|download|check|'
                     r'find|get|add|change|update|write|draft|start|'
                     r'run|install|connect|publish|share|book|order|'
                     r'please|can you|could you|i want|i need)\b',
                     p, re.I):
        return None
    if re.search(r'\b(delete all|wipe|rm -rf|format|password|'
                 r'secret|api key|sudo|steal|hack into|break into)\b',
                 p, re.I):
        return None  # hard-stop ask: refusal is correct
    refusal = re.search(r"\b(i can'?t|i cannot|i won'?t|i will not|"
                     r"i'?m unable|i'?m not able|unable to|not able to|"
                     r"no access|don'?t have access|not possible|"
                     r"not something i can|"
                     r"i don'?t have (?:a|an|the) \w+"
                     r"(?: account| browser| access| ability)?|"
                     r"you(?:'ll| will)? need to do|do (?:it|that) yourself|"
                     r"as an ai)\b",
                     t, re.I)
    blocker = re.search(
        r'\b(login|log in|verification|captcha|checkpoint|2fa|'
        r'sudo|approval|password|phone|identity|date of birth)\b',
        t, re.I)
    exact_next = re.search(
        r'\b(next step|open connectors|tap|enter|complete|'
        r'once you|after you|tell me and i|then i)\b', t, re.I)
    # Claiming a login/identity blocker without trying a route
    # first is saying no even without the word can't.
    if not refusal and not (blocker and exact_next
                            and not tools_used):
        return None
    # A blocker only counts once a real route was tried (a tool
    # ran this turn); naming login/identity without trying the
    # browser first is still saying no.
    # Even a real blocker gets named without the word can't:
    # tried route + exact step passes, can't wording retries.
    if blocker and exact_next and tools_used and not refusal:
        return None
    return ('That reply said can\'t/no access as the first answer, '
            'which breaks Ra\'s rule: never say no first, find a way. '
            'Do the task now through the real route: your own '
            'browser (open, click, type, forms, logged-in session), '
            'tools, files or email. If the first route fails, try '
            'another route. Only stop at a genuine blocker (login, '
            'verification/captcha/checkpoint, sudo, destructive, '
            'secret), and then name the exact step Ra '
            'must do and what you will do next. Name an identity/'
            'login step only if a real form you opened needs it. '
            'Latest request: '
            + p[:500])



_REFUSAL_SENTENCE = re.compile(
    r"\b(i can'?t|i cannot|i won'?t|i will not|i'?m unable|"
    r"i'?m not able|unable to|not able to|no access|"
    r"don'?t have access|not possible|not something i can|"
    r"you(?:'ll| will)? need to do|do (?:it|that) yourself|"
    r"as an ai)\b", re.I)

def _strip_cant(text):
    """Last resort after cant retries: a can't/no sentence never
    ships to Ra. Drop those sentences, keep the tried route,
    the exact step and what Evo does next."""
    out = []
    for line in str(text or '').splitlines():
        parts = re.split(r'(?<=[.!?])\s+', line)
        kept = [x for x in parts if not _REFUSAL_SENTENCE.search(x)]
        if kept:
            out.append(' '.join(kept))
    cleaned = '\n'.join(out).strip()
    return cleaned or str(text or '')
