"""Guest onboarding: the Muse-style intro, for invited guests only.

Bat's own owner entry never runs this. When a guest comes in with an
invite code, their first chat messages walk through a short intro —
who they are, what to call them, what they'd like to call the agent —
before normal chat starts. The profile lives in that guest's own
sandbox workspace (profile.json), never globally, so it cannot bleed
into the owner's identity.

Preview it in a terminal (uses a temp profile, touches nothing real):
    ~/evo_env/bin/python ~/evocode/onboarding.py
"""
import json
import re
import tempfile
import time
from pathlib import Path

# --- Portfolio framing. Bat: edit this text freely, it is the one place
# --- the story is told. Showcase, not sales: no pitch, no pricing.
def portfolio_text(agent='Evo'):
    return (
    f"A quick word on what you're looking at. I'm {agent}, built by Bat. "
    "He's been building AI and multi-agent systems for about two years "
    "now, built on Linux and Python, back when "
    "putting something like this together solo was genuinely hard. "
    "This is his work, running on his own machine, on a local model. "
    "Have a proper play — that's what you're here for."
    )


PORTFOLIO_TEXT = portfolio_text()

INTRO_TEXT = "Hi, I'm Evo. What's your name?"

def capabilities_text(agent='Evo'):
    # Guest-accurate only: no email/accounts/IRD/reminders/owner
    # connectors are offered to guests, so none are claimed here.
    return (
    "Here's what I can do in your guest sandbox:\n"
    "1. Research the web and bring back the short version with "
    "sources.\n"
    "2. Work with your files here: build pages, scripts, documents "
    "and spreadsheets, then verify they're done.\n"
    "3. Connect a website you upload and adapt it by conversation, "
    "with a live preview before anything publishes.\n"
    "4. Generate and edit images, describe photos, and transcribe "
    "audio you give me.\n"
    "5. Remember what matters in your own guest memory, and run "
    "Task Agents inside your sandbox for bigger jobs.\n"
    "6. Talk with you here in chat, in the colour you picked.\n\n"
    + portfolio_text(agent) +
    "\n\nYou're in your own guest sandbox here, so feel free to "
    "test me properly. What would you like to hand me first?"
    )


CAPABILITIES_TEXT = capabilities_text()

DEFAULT_AGENT_NAME = 'EVO'
THEME_COLOURS = {
    'green': '#2a7a4a', 'purple': '#8a5fd0', 'gold': '#c9971c',
    'blue': '#2f7fb8', 'red': '#b0483a', 'pink': '#c45f8a',
    'teal': '#1f8a7a', 'orange': '#c46a1c', 'crimson': '#dc143c',
    'magenta': '#c2188a', 'cyan': '#1597b8', 'lime': '#7ab648',
    'indigo': '#4b4fc4', 'violet': '#7c4fc4', 'turquoise': '#1fa8a0',
    'coral': '#e06a4f', 'amber': '#d99413', 'maroon': '#8a2a35',
    'navy': '#2a4a8a', 'olive': '#7a8430', 'silver': '#9aa5ad',
    'black': '#111111', 'white': '#f5f5f0', 'brown': '#7a4a2a',
    'grey': '#6b7280', 'gray': '#6b7280', 'yellow': '#d9a514',
    'burgundy': '#800020', 'lavender': '#9678c8', 'peach': '#e8a87c',
    'mint': '#5fc8a8', 'charcoal': '#3a4149', 'cream': '#e8dcc0',
    'rust': '#b5502a', 'sage': '#8aa87a', 'plum': '#7a3a6e',
    'khaki': '#a89a5a', 'beige': '#c9b896', 'ivory': '#ece5d0',
    'scarlet': '#d92b20', 'azure': '#2a7ac8', 'emerald': '#1f9a6a',
    'sapphire': '#2a4a9a', 'ruby': '#b01a3a', 'topaz': '#d9a514',
    'slate': '#5a6a7a', 'bronze': '#a8763a', 'copper': '#b56a3a',
    'lilac': '#b89ad6', 'mauve': '#a87a9a', 'ochre': '#c48a1c',
    'terracotta': '#c46a4f', 'mustard': '#c8a81c', 'denim': '#3a5a8a',
    'sienna': '#a0522d',
}
MULTI_COLOURS = {
    'dark blue': '#1e3a6e', 'sky blue': '#5aa7d6',
    'hot pink': '#e5488c', 'rose gold': '#c98a7a',
    'forest green': '#1e5c38', 'mint green': '#7fd6ae',
    'deep purple': '#4b2a7a', 'bright red': '#d92b20',
    'dark green': '#14532d', 'light blue': '#8ec9e8',
    'sage green': '#8aa87a', 'bottle green': '#0f5132',
    'navy blue': '#1e3a6e', 'dusty pink': '#c99aa6',
    'burnt orange': '#cc5500', 'electric blue': '#2979ff',
    'burnt sienna': '#e97451', 'powder blue': '#b0e0e6',
}


def pick_colour(text):
    """(name, hex) from a colour answer, or (None, '').

    Negation wins over mention order ('not green, purple' and
    'purple, not green' both pick purple); multiword colours
    ('dark blue') beat their last word; a bare hex needs a digit
    so words like 'facade' are not colours."""
    pick = ' '.join(str(text or '').lower().split()).strip(' .!,')
    hexm = re.search(r'#([0-9a-f]{6})\b', pick) or re.search(
        r'\b(?=[0-9a-f]*\d)([0-9a-f]{6})\b', pick)
    negated = set()
    for m in re.finditer(
            r"(?:not|no|never|don't like|dont like|hate|anything but)"
            r"\s+(?:the\s+)?([a-z ]+?)(?:,|\.|$|\s+but\s+|\s+please)",
            pick):
        negated.add(m.group(1).strip())
    candidates = []
    for name in list(MULTI_COLOURS) + list(THEME_COLOURS):
        for m in re.finditer(r'\b' + re.escape(name) + r'\b', pick):
            if name in negated or any(
                    name in n.split() for n in negated):
                continue
            candidates.append((m.end(), len(name), name))
    if candidates:
        # Last non-negated mention wins; multiword beats its
        # last word (same end, longer name).
        candidates.sort(key=lambda c: (c[0], c[1]))
        name = candidates[-1][2]
        # Unknown shade kept whole: 'seafoam green' shortened to
        # 'green' (round 59), same fault as burnt sienna before
        # it was listed. Only when the whole answer is the shade.
        words = pick.split()
        # Round 109: 'copper fern'/'burgundy wine' truncated
        # to first word; shade kept whole either order.
        # Round 228: 'muted sage green' shortened to
        # 'sage green' -- multiword name is not one word
        # in the answer, so the modifier was dropped.
        if (2 <= len(words) <= 4
                and (pick.endswith(name)
                     or pick.startswith(name + ' '))
                and all(w.isalpha() for w in words)
                and not any(w in ('please', 'thanks', 'not',
                                  'no', 'never')
                            for w in words)
                and not negated):
            return pick, MULTI_COLOURS.get(name) or THEME_COLOURS[name]
        return name, MULTI_COLOURS.get(name) or THEME_COLOURS[name]
    if hexm:
        return '#' + hexm.group(1), '#' + hexm.group(1)
    return None, ''
_SKIP_WORDS = {'skip', 'pass', 'no', 'nope', 'rather not', 'prefer not to say'}
_NAME_PREFIX = re.compile(
    r"^(?:i'?m|i am|my name is|name'?s|the name'?s|call me|it'?s|this is|"
    r"please be|please call yourself|you can be|you can call yourself|call yourself|name yourself|your name is|you are|"
    r"you'?re|be called|go by)\s+", re.I)


def _clean_name(text, limit=40):
    """One tidy name from a chat answer, or '' if they skipped."""
    text = ' '.join(str(text or '').split()).strip(' .!,')
    if text.lower() in _SKIP_WORDS:
        return ''
    text = _NAME_PREFIX.sub('', text).strip(' .!,')
    # Round 84: 'Call yourself Pukeko please' stored the
    # politeness as part of the agent name.
    text = re.sub(r'\s+(?:please|thanks|thank you)$', '', text, flags=re.I).strip(' .!,')
    # Round 85: 'Karearea, if that is alright' reprompted,
    # shifting colour answer into the agent name.
    # Any trailing polite if-clause ('if that suits you',
    # round 86) is not part of the name.
    text = re.sub(
        r"[,\s]+if\b[^,]*$", '', text, flags=re.I).strip(' .!,')
    if text.lower() in _SKIP_WORDS:
        return ''
    return text[:limit].strip()


_WORD = r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+"
_NAME_CAPTURE = (_WORD + r"(?:\s+(?!(?:call|and|make|please|"
                 r"thanks|colour|color)\b)" + _WORD + r"){0,2}")


def _parse_extras(text):
    """Agent name / call-them / colour told in the same message.

    Round 110: "I'm Sefina Tuilagi, call me Fina, call yourself
    Talanoa and make my colour sunset coral" kept only the name
    and then reprompted for the agent name the guest had just
    given, shifting every later answer. Anything already told
    in one message is taken in that message.
    """
    raw = str(text or '')
    out = {}
    # Round 168: 'everyone calls me Ria' was not a call-them
    # pattern, so the intro re-asked and answers shifted.
    # Round 169: 'known as Tane' is a call-them too.
    # Round 171: 'most people just call me Wai' lost the
    # full name and call-them; most/just count too.
    m = re.search(r"(?<!you can )\b(?:(?:most )?(?:everyone |people |(?:my )?(?:friends |mates |family |whānau ))?(?:just |usually )?"
                  r"calls? me|known as)\s+(" + _WORD + r")",
                  raw, re.I)
    if m:
        out['call'] = m.group(1)
    # Round 112: 'you are Lagi, colour hibiscus red' was
    # not parsed, onboarding reprompted and swallowed every
    # later answer. 'you are X' + bare 'colour Y' count.
    m = re.search(r"\b(?:call yourself|name yourself|your name is|"
                  r"you can be|be called|go by|call you|you are|"
                  r"you're)\s+("
                  + _NAME_CAPTURE + r")", raw, re.I)
    if m:
        out['agent'] = _clean_name(m.group(1))
    m = re.search(r"\b(?:make (?:my )?(?:colou?r|theme)|"
                  r"my colou?r is|colou?r is|theme is|make it)\s+"
                  r"([A-Za-z][A-Za-z -]{2,40})", raw, re.I)
    if m:
        seg = re.sub(r"\s+(?:please|thanks|thank you)$", '',
                     m.group(1).strip(' .!,'), flags=re.I)
        seg = ' '.join(seg.split()[:3]).lower()
        colour, hexv = pick_colour(seg)
        if colour:
            out['colour'] = colour
            if hexv:
                out['hex'] = hexv
        elif seg and len(seg.split()) <= 3:
            out['colour'] = seg
    # Round 114: budget/product told in the all-in-one
    # onboarding message were never stored, so later recall
    # (browse + colour + budget) dropped every part.
    # Round 115: 'budget is 640 dollars' at onboarding
    # was not stored; later recall said not told.
    m = re.search(r"budget[^$\d]{0,20}\$(\d[\d,]*(?:\.\d{2})?)"
                  r"|\$(\d[\d,]*(?:\.\d{2})?)\s+to spend"
                  r"|budget[^$\d]{0,20}(\d[\d,]*)\s+dollars",
                  raw, re.I)
    if m:
        out['budget'] = '$' + (m.group(1) or m.group(2)
                               or m.group(3)).rstrip(',')
    # Round 154: 'budget is $1,840, actually make that $1,975'
    # in the all-in-one onboarding message stored the first
    # figure; the correction in the same message wins.
    # Round 167: 'budget is $2,315, sorry, $2,480' stored the
    # old figure; sorry / i-mean corrections count too.
    m = re.search(r"budget[^.]{0,60}?\b(?:actually|now|sorry|i mean)\b"
                  r"[^$\d]{0,20}(?:make (?:it|that)|is)?\s*"
                  r"\$(\d[\d,]*(?:\.\d{2})?)", raw, re.I)
    if m:
        out['budget'] = '$' + m.group(1).rstrip(',')
    m = re.search(r"\bI (?:press|sell|make|bake|grow|build|roast|"
                  r"brew|produce|mill|weave|carve|cure|smoke|bottle|"
                  r"catch|farm|harvest|ferment|dry|pickle|preserve|distil|"
                  r"fire|glaze|dye|knit|crochet|sew|paint|craft|embroider|stitch|quilt|sculpt)"
                  r"\s+([A-Za-z][A-Za-z \-]{1,40}?)"
                  # Round 153: 'I pickle onions and what I
                  # ferment cabbage in...' captured through
                  # the equipment clause, recall shipped
                  # pickle cabbage. Product stops at 'and'.
                  # Round 167: that truncated 'I ferment
                  # cabbage and beetroot' to cabbage. Stop
                  # only when 'and' starts a new clause
                  # (and I / and my / and what), keep
                  # 'cabbage and beetroot' whole.
                  r"(?=,|\.|;| and (?:I|my|what)\b| with\b| in an?\b| on an?\b| for\b| budget|$)",
                  raw, re.I)
    if m and m.group(1).strip().lower().split()[0] not in (
            'and', 'my', 'the', 'budget', 'them', 'it',
            'those', 'these'):
        out['product'] = m.group(1).strip()
    # Round 195: 'I weave harakeke kete for my auntie' stored
    # product but not who it is for; recall/follow-up said
    # unverified/not told. Stated person is a profile fact.
    _mp195 = (re.search(
        r"\bmy (cousin|friend|sister|brother|neighbour|"
        r"neighbor|auntie|uncle|mother|father|partner|"
        r"nephew|niece|dad|mum|son|daughter) "
        r"([A-Z][A-Za-z]+)\b[^.]{0,40}?\bwants?\b", raw)
        or re.search(
        r"\bfor my (cousin|friend|sister|brother|neighbour|"
        r"neighbor|auntie|uncle|mother|father|partner|"
        r"nephew|niece|dad|mum|son|daughter)"
        r"(?: ([A-Z][A-Za-z]+))?\b", raw, re.I))
    if _mp195:
        # Round 201: 'for my cousin and my budget' captured
        # 'and' as a name (case-insensitive [A-Z]), recall
        # shipped 'your cousin and'. Stopwords are not names.
        _pn201 = _mp195.group(2)
        if _pn201 and _pn201.lower() in (
                'and', 'my', 'the', 'budget', 'but', 'with',
                'who', 'wants', 'want', 'on', 'in', 'with'):
            _pn201 = None
        out['person'] = ('your ' + _mp195.group(1).lower()
                         + ((' ' + _pn201) if _pn201 else ''))
    # Round 116: 'I roast coffee beans, and I roast them in
    # a drum roaster' — equipment stored separately so recall
    # can answer product and equipment as two parts.
    m = re.search(r"\bI \w+ (?:them|it) (?:in|on) an? "
                  r"([A-Za-z][A-Za-z \-]{1,30}?)"
                  r"(?=,|\.|;| and |$)", raw, re.I)
    if m:
        out['equipment'] = m.group(1).strip()
    # Round 157: 'I dry horopito and I use a solar
    # dehydrator' — use-a equipment was never stored, recall
    # shipped equipment not told though guest stated it.
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\bI (?:use|using) an? "
                      r"([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m:
            out['equipment'] = m.group(1).strip()
    # Round 170: 'I cure olives in a brine tank' stored the
    # whole clause as the product and no equipment, so recall
    # shipped equipment not told. In/on-a is equipment too.
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\b(?:in|on) an? "
                      r"([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m:
            out['equipment'] = m.group(1).strip()
    # Round 167: 'I ferment cabbage and beetroot with a
    # stone crock' equipment lived only in history.
    # Round 236: 'on wooden needles' (no article) stored
    # no equipment; recall shipped equipment unverified.
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\b(?:on|in) ([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m and m.group(1).strip().lower().split()[0] not in (
                'my', 'the', 'a', 'an'):
            out['equipment'] = m.group(1).strip()
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\bwith an? "
                      r"([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m:
            out['equipment'] = m.group(1).strip()
            # Round 168: 'with a stoneware crock and weights'
            # stored the crock only; the second item counts
            # unless it starts a new clause (my/the/I).
            _m168 = re.search(
                re.escape(out['equipment'])
                + r' and ([A-Za-z][A-Za-z \-]{1,20}?)'
                r'(?=,|\.|;|$)', raw, re.I)
            if _m168 and _m168.group(1).split()[0].lower() \
                    not in ('my', 'the', 'i'):
                out['equipment'] += ' and ' + _m168.group(1).strip()
    # Round 153: 'what I ferment cabbage in is a stone
    # crock' equipment form was never stored.
    m = re.search(r"\bwhat I \w+ [A-Za-z][A-Za-z \-]{1,30}? "
                  r"in is an? ([A-Za-z][A-Za-z \-]{1,30}?)"
                  r"(?=,|\.|;| and |$)", raw, re.I)
    if m:
        out['equipment'] = m.group(1).strip()
    # Round 115: 'budget $X for a kiln I fire pottery in'
    # stores the kiln as the recalled product/equipment.
    m = re.search(r"\bfor an? ([A-Za-z][A-Za-z \-]{1,30}?)"
                  r" I (?:fire|bake|cook|brew|smoke|cure|distil)"
                  r" [^.,;]*\bin\b", raw, re.I)
    if m:
        out['product'] = m.group(1).strip()
    # Round 208: worry stated in the intro ('worried the dye
    # will fade') lived only in a turn the lean follow-up lane
    # drops, so follow-up denied any worry. Stated worry is a
    # profile fact like person/budget.
    _mw208 = re.search(
        r"\b(?:worried|nervous|anxious|afraid) "
        r"(?:about |that )?([^.,;?]+)", raw, re.I)
    if _mw208 and _mw208.group(1).strip().lower() not in (
            'about', 'that') and not _mw208.group(
            1).strip().lower().startswith(
            ('one short', 'what', 'who', 'which', 'about ')):
        out['worry'] = _mw208.group(1).strip()
    if 'colour' not in out:
        # Round 214: 'use deep teal' in the first message was
        # missed, colour step then swallowed later asks and
        # 'Testing' became the colour. Use/go-with + a known
        # colour counts in the same message.
        m = re.search(r"\b(?:use|go with)\s+"
                      r"([A-Za-z][A-Za-z -]{2,40})", raw, re.I)
        if m:
            seg = ' '.join(m.group(1).strip(' .!,').split()[:3]).lower()
            colour, hexv = pick_colour(seg)
            if colour:
                out['colour'] = colour
                if hexv:
                    out['hex'] = hexv
    if 'colour' not in out:
        m = re.search(r"\bcolou?r\s+([A-Za-z][A-Za-z -]{2,40})",
                      raw, re.I)
        if m:
            seg = ' '.join(m.group(1).strip(' .!,').split()[:3]).lower()
            colour, hexv = pick_colour(seg)
            if colour:
                out['colour'] = colour
                if hexv:
                    out['hex'] = hexv
            elif seg and len(seg.split()) <= 3:
                # Round 113: bare 'colour forest fern' (no known
                # colour word) was dropped, onboarding stuck on
                # the colour step swallowing every later ask.
                # Any colour name works; theme is dynamic.
                out['colour'] = seg
    return out


def _apply_extras(workspace, profile, extras, greeting=''):
    """Store extras; return a reply if onboarding can advance
    past the agent-name step, else None."""
    if extras.get('budget'):
        profile['budget'] = extras['budget']
    if extras.get('product'):
        profile['product'] = extras['product']
    if extras.get('equipment'):
        profile['equipment'] = extras['equipment']
    if extras.get('person'):
        profile['person'] = extras['person']
    if extras.get('worry'):
        profile['worry'] = extras['worry']
    if extras.get('agent'):
        profile['agent_name'] = extras['agent']
    if extras.get('colour'):
        profile['theme_colour'] = extras['colour']
        if extras.get('hex'):
            profile['theme_hex'] = extras['hex']
        elif extras['colour'] in THEME_COLOURS:
            profile['theme_hex'] = THEME_COLOURS[extras['colour']]
    # Round 178: extras told in the first message (product,
    # budget) were set on the profile dict but never saved
    # when no agent name yet, so recall said not told.
    save_profile(workspace, profile)
    agent = profile.get('agent_name')
    colour = profile.get('theme_colour')
    call = profile.get('call_them')
    if agent and colour:
        profile.pop('step', None)
        profile['onboarded_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        save_profile(workspace, profile)
        opener = (greeting + f"{agent} it is. I like it. "
                  f"{colour.capitalize()} it is.")
        return opener + "\n\n" + capabilities_text(agent)
    if agent:
        profile['step'] = 'colour'
        save_profile(workspace, profile)
        opener = greeting + f"{agent} it is. I like it."
        if call and not greeting:
            opener = f"{agent} it is. I like it, {call}."
        return (opener + " One more thing — I'm green by default. "
                "Don't like green? Let's go purple. Or gold, blue, "
                "any colour you like. What colour would you like?")
    return None


def update_budget_correction(workspace, prompt):
    """Round 125: 'budget is not $X, it is $Y' updated the
    reply but not the profile, so the next turn shipped the
    stale budget. Persist corrections; return new budget."""
    raw = str(prompt or '')
    m = (re.search(r"budget[^$\d]{0,30}not\s*\$[\d,]+"
                   r"[^$\d]{0,20}(?:it is|is|make it)\s*"
                   r"\$(\d[\d,]*(?:\.\d{2})?)", raw, re.I)
         or re.search(r"(?:actually|now)[^$]{0,30}budget"
                      r"[^$\d]{0,20}\$(\d[\d,]*(?:\.\d{2})?)",
                      raw, re.I)
         or re.search(r"budget[^$\d]{0,20}(?:is now|make it|"
                      r"change(?:d)? to)\s*"
                      r"\$(\d[\d,]*(?:\.\d{2})?)", raw, re.I)
         # Round 154: 'budget is $X, actually make that $Y'
         # as a later correction turn.
         # Round 167: 'budget is $X, sorry, $Y' likewise.
         or re.search(r"budget[^.]{0,60}?\b(?:actually|now|sorry|i mean)\b"
                      r"[^$\d]{0,20}(?:make (?:it|that)|is)?\s*"
                      r"\$(\d[\d,]*(?:\.\d{2})?)", raw, re.I))
    if not m:
        return ''
    budget = '$' + m.group(1).rstrip(',')
    profile = load_profile(workspace)
    if profile.get('budget') != budget:
        profile['budget'] = budget
        save_profile(workspace, profile)
    return budget


def update_stated_facts(workspace, prompt):
    """Round 165: product/equipment stated after onboarding
    ('I smoke eel and I use a drum smoker') lived only in
    chat history; recall shipped equipment not told. Persist
    stated budget/product/equipment into the guest profile
    so recall evidence is proven, not history luck."""
    raw = str(prompt or '').replace('\u2019', "'")
    if '?' in raw:
        return
    # Round 233: a recall ask ('tell me in order ... what I
    # am worried about.') overwrote the stored worry with
    # the word 'about'. Recall asks state no new facts.
    # Round 236: any 'tell me' blocked stated facts in a
    # browse ask ('Tell me a highlight... I carve...'), so
    # recall said product/budget/worry not told.
    if re.search(r'\b(remind me|in this order|in order|'
                 r'what i am worried about|who it is for)\b',
                 raw, re.I):
        return
    extras = _parse_extras(raw)
    keep = {k: extras[k] for k in ('budget', 'product',
                                    'equipment', 'person',
                                    'worry')
            if extras.get(k)}
    if not keep:
        return
    profile = load_profile(workspace) or {}
    if any(profile.get(k) != v for k, v in keep.items()):
        profile.update(keep)
        save_profile(workspace, profile)


def profile_path(workspace):
    return Path(workspace) / 'profile.json'


def load_profile(workspace):
    """Guest profile dict, or None if onboarding hasn't happened."""
    try:
        data = json.loads(profile_path(workspace).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_profile(workspace, profile):
    path = profile_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(profile, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(path)
    path.chmod(0o600)


def needs_onboarding(workspace):
    profile = load_profile(workspace)
    return not profile or not profile.get('onboarded_at')


def theme(workspace):
    """(colour_name, hex) chosen in onboarding, green by default."""
    profile = load_profile(workspace) or {}
    name = str(profile.get('theme_colour') or '').lower()
    hexv = str(profile.get('theme_hex') or '')
    if re.fullmatch(r'#[0-9a-f]{6}', hexv):
        return name, hexv
    return name, THEME_COLOURS.get(name, '')


def identity(workspace):
    """(agent_name, call_them) for a guest session, with safe defaults."""
    profile = load_profile(workspace) or {}
    return (profile.get('agent_name') or DEFAULT_AGENT_NAME,
            profile.get('call_them') or 'there')


def handle_message(workspace, text):
    """One onboarding step. Returns the reply to show the guest.

    State lives in the guest profile file itself ('step' until
    'onboarded_at' is set), so a restart mid-intro just resumes.
    The guest's first message (anything) earns the intro; the next
    two answers are their name and the agent's name. Either can
    be skipped.
    """
    # Round 165: a curly apostrophe ("I\u2019m Nikau Parata
    # \u2014 call me Nik") matched no name pattern, so the
    # intro re-asked and every later answer shifted a step.
    # Phones autocorrect apostrophes; normalise before parsing.
    text = str(text or '').replace('\u2019', "'").replace(
        '\u2018', "'")
    profile = load_profile(workspace) or {}
    step = profile.get('step') or 'intro'

    if step == 'intro':
        # They may already have told us: "Hi, I'm Wiremu" must not
        # earn a re-ask. Only an explicit name pattern counts.
        # Round 175: 'Kia ora, most people just call me Aro,
        # my full name is Aroha Ngata' stored 'Kia ora' as
        # the full name. An explicit full-name statement
        # counts and wins over the greeting before call-me.
        m = re.search(r"(?:i'?m|i am|my full name is|my name is|my name'?s|name'?s|call me|this is)\s+("
                      + _NAME_CAPTURE + r")",
                      str(text or ''), re.I)
        if m and m.group(1).lower() not in _SKIP_WORDS:
            extras = _parse_extras(text)
            if extras.get('agent') or extras.get('colour'):
                # Round 189: 'Mereana Hohepa, call me Mere, you
                # are Ruru, colour...' stored user_name=Mere:
                # intro regex matched 'call me' first. A bare
                # name before call-me is the full name.
                _bare189 = re.match(
                    r"\s*([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+"
                    r"(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+){1,2})"
                    r"\s*[,;]\s*(?:please\s+)?calls?\s+me\b",
                    str(text or ''), re.I)
                # Round 197: bare-name capture took
                # "I'm Aroha Ngata" whole; I'm is not a
                # name word in either capture.
                profile['user_name'] = re.sub(
                    r"^(?:i'?m|i am)\s+", '',
                    (_bare189.group(1).strip(' .!,')
                     if _bare189
                     else m.group(1).strip(' .!,')), flags=re.I)
                if _bare189 and not extras.get('call'):
                    extras['call'] = m.group(1).strip(' .!,')
                profile['call_them'] = (
                    extras.get('call')
                    or profile['user_name'].split()[0])
                greeting = (f"Nice to meet you, "
                            f"{profile['call_them']}. ")
                reply = _apply_extras(workspace, profile, extras,
                                      greeting)
                if reply:
                    return reply
                profile['step'] = 'agent_name'
                save_profile(workspace, profile)
                return (greeting + "My name's Evo, but you can "
                        "call me whatever you like. What would "
                        "you like to call me?")
            profile['step'] = 'name'
            save_profile(workspace, profile)
            # Round 168: 'I am Wiremu Parata, everyone calls
            # me Wi' recursed with the name only, so call-them
            # stayed Wiremu. Calls-me keeps the full text.
            return handle_message(
                workspace,
                text if re.search(r'\b(?:(?:most )?(?:(?:my )?(?:mates |friends |family )|everyone |people )?(?:just |usually )?calls? me|known as)\b',
                                  str(text or ''), re.I)
                else m.group(1))
        # Round 168: 'Riaana Parata here, though everyone calls
        # me Ria' matched no intro pattern; Toroa became the
        # guest, the colour became the agent, and the colour
        # step swallowed every later ask. A calls-me first
        # message is a name answer, not a greeting.
        # Round 169: 'Tane Mahuta-Wiki here \u2014 known as
        # Tane' matched no intro pattern and shifted every
        # later answer; known-as is a name answer too.
        if re.search(r'\b(?:(?:most )?(?:(?:my )?(?:mates |friends |family )|everyone |people )?(?:just |usually )?calls? me|known as)\b',
                     str(text or ''), re.I):
            profile['step'] = 'name'
            save_profile(workspace, profile)
            return handle_message(workspace, text)
        # First message is often just their name in the visible
        # browser; swallowing it shifted name/agent/colour (r78).
        _first = ' '.join(str(text or '').strip(' .!').split())
        if (_first and len(_first.split()) <= 3
                and '?' not in _first
                and _first.lower() not in _SKIP_WORDS
                and not re.fullmatch(
                    r'(?:hi|hello|hey|kia ora|yo|morning|'
                    r'afternoon|evening|greetings|talofa|'
                    r'malo|bula|namaste|bonjour|hola|ciao|'
                    r'aloha|salut|hej|ola|testing|test|'
                    r'anyone there|you there)'
                    r'(?: there| everyone| all| team| evo)?',
                    _first, re.I)  # greeting is not a name (r80)
                and re.fullmatch(
                    r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+"
                    r"(?: [A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+){0,2}",
                    _first)):
            profile['step'] = 'name'
            save_profile(workspace, profile)
            return handle_message(workspace, _first)
        profile['step'] = 'name'
        save_profile(workspace, profile)
        return INTRO_TEXT

    if step == 'name':
        # A question/long sentence is not a name: reprompt
        # warmly instead of storing it (round 49).
        # Round 84: guard on cleaned name, not raw phrase
        # ('Please call yourself Ruru thanks' reprompted,
        # shifting agent/colour).
        # Round 88: 'My name is Elspeth, call me Els' reprompted
        # (4 cleaned words), shifting agent/colour answers.
        # Round 109: bare 'Jessamine, call me Jess' reprompted,
        # shifting agent/colour. Bare name before call-me counts.
        _call88 = re.search(
            r'(?:(?:my name is|my name\'s|name\'s|i am|i\'m)\s+)?'
            r'([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+'
            r'(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+){0,2})'
            # Round 165: em-dash separator counts too
            # ("Nikau Parata \u2014 call me Nik").
            # Round 166: semicolon + please counts too
            # ("Kia ora, I am Talia Ropata; please call me Tal"
            # re-asked the intro and shifted every later answer).
            # Round 167: parenthetical counts too ("Hello, my
            # name is Mataio Ropata (call me Tai)" re-asked the
            # intro, Karearea became the guest, the colour became
            # the agent, and the colour step swallowed every ask).
            r'(?:\s*[,;\u2014\u2013(]\s*|\s+-\s+|\s+and\s+)'
            # Round 168: 'though everyone calls me Ria' too.
            # Round 176: 'but my mates just call me Whina'
            # and 'and my family call me Wi' / bare 'full name X'
            # re-asked too; and-separator and bare full-name count.
            # re-asked the intro; my mates/friends/family count.
            r'(?:though\s+|but\s+)?(?:please\s+)?'
            r'(?:(?:most\s+)?(?:everyone\s+|people\s+|(?:my\s+)?(?:friends\s+|mates\s+|family\s+|whānau\s+))?(?:just\s+|usually\s+)?calls?\s+me|known\s+as)\s+'
            r'([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+)', str(text or ''), re.I)
        _extras = _parse_extras(text)
        _full175 = re.search(
            r"(?:my )?full name (?:is )?\s*(" + _NAME_CAPTURE + r")",
            str(text or ''), re.I)
        if not _call88 and not _full175 and not _extras.get('agent') and (
                '?' in str(text or '') or len(
                    _clean_name(text).split()) > 3):
            return INTRO_TEXT
        if _full175:
            name = _full175.group(1).strip(' .!,')
            call88 = (_extras.get('call')
                      or (_call88.group(2) if _call88 else ''))
        elif _call88:
            # Round 168: 'Riaana Parata here, though...' captured
            # 'here' as a third name word; it is not part of it.
            name = re.sub(r'\s+here$', '', _call88.group(1),
                          flags=re.I)
            # Round 197: "I'm Hanaia Ropata, call me Hana"
            # stored user_name="I'm Hanaia Ropata" (optional
            # prefix let I'm be captured as a name word).
            name = re.sub(r"^(?:i'?m|i am)\s+", '', name,
                          flags=re.I)
            call88 = _call88.group(2)
        elif _extras.get('agent'):
            _nm = re.search(r"(?:i'?m|i am|my name is|my name'?s|this is)\s+("
                            + _NAME_CAPTURE + r")",
                            str(text or ''), re.I)
            name = _nm.group(1).strip(' .!,') if _nm else ''
            call88 = _extras.get('call') or ''
        else:
            name, call88 = _clean_name(text), ''
        profile['user_name'] = name
        profile['call_them'] = call88 or (name.split()[0] if name else '')
        # Round 178: product/budget told with the name were
        # dropped here unless agent/colour also present, so
        # recall said not told. Always apply extras (saves).
        if True:
            greeting = (f"Nice to meet you, {profile['call_them']}. "
                        if name else "Nice to meet you. ")
            reply = _apply_extras(workspace, profile, _extras,
                                  greeting)
            if reply:
                return reply
        profile['step'] = 'agent_name'
        save_profile(workspace, profile)
        if name:
            first = profile['call_them']
            return (f"Nice to meet you, {first}. My name's Evo, "
                    "but you can call me whatever you like. "
                    "What would you like to call me?")
        return ("Nice to meet you. My name's Evo, but you can call me "
                "whatever you like. What would you like to call me?")

    if step == 'call_them':
        # Profiles mid-intro from the old flow resume cleanly here.
        call = _clean_name(text)
        if not call and profile.get('user_name'):
            call = profile['user_name'].split()[0]
        profile['call_them'] = call
        profile['step'] = 'agent_name'
        save_profile(workspace, profile)
        greeting = f"Nice to meet you, {call}. " if call else ""
        return (greeting + "My name's Evo, but you can call me "
                "whatever you like. What would you like to call me?")

    if step == 'agent_name':
        _extras = _parse_extras(text)
        # Round 164: bare 'call me Pan' at the agent-name step
        # was stored as the agent's name and call-them stayed
        # the first name; every later answer shifted. A bare
        # call-me is the guest's own name, not the agent's.
        if (_extras.get('call') and not _extras.get('agent')
                and _clean_name(text).lower()
                == str(_extras['call']).lower()):
            profile['call_them'] = _extras['call']
            save_profile(workspace, profile)
            return (f"{_extras['call']} it is. My name's Evo, "
                    "but you can call me whatever you like. "
                    "What would you like to call me?")
        if not _extras.get('agent') and ',' in str(text or ''):
            _head, _, _tail = str(text).partition(',')
            _c, _h = pick_colour(_tail.strip().lower())
            if _c and len(_clean_name(_head).split()) <= 3:
                _extras['agent'] = _clean_name(_head)
                _extras['colour'] = _c
                if _h:
                    _extras['hex'] = _h
        if not _extras.get('agent') and ('?' in str(text or '')
                or len(_clean_name(text).split()) > 3):
            return ("My name's Evo, but you can call me "
                    "whatever you like. What would you like "
                    "to call me?")
        agent = _extras.get('agent') or _clean_name(text) or 'Evo'
        profile['agent_name'] = agent
        reply = _apply_extras(workspace, profile, _extras)
        if reply:
            return reply
        profile['step'] = 'colour'
        save_profile(workspace, profile)
        call = profile.get('call_them')
        opener = f"{agent} it is. I like it."
        if call:
            opener = f"{agent} it is. I like it, {call}."
        return (opener + " One more thing — I'm green by default. "
                "Don't like green? Let's go purple. Or gold, blue, "
                "any colour you like. What colour would you "
                "like?")

    if step == 'colour':
        # Round 164: bare 'call me X' at the colour step is
        # the guest's own name, never a colour.
        _ce = _parse_extras(text)
        if (_ce.get('call') and not _ce.get('colour')
                and _clean_name(text).lower()
                == str(_ce['call']).lower()):
            profile['call_them'] = _ce['call']
            save_profile(workspace, profile)
            return (f"{_ce['call']} it is. Any colour you "
                    "like — purple, gold, teal, anything. "
                    "What colour would you like?")
        pick = _clean_name(text).lower()
        colour, hexv = pick_colour(pick)
        if colour is None and (
                pick in ('testing', 'test', 'ping', 'hello',
                         'hi', 'hey', 'ok', 'okay', 'yes')
                or '?' in str(text or '')
                or 'http' in str(text or '').lower()
                or len(str(text or '').split()) > 3
                or len(pick.split()) > 2):
            # A question or long sentence is not a colour
            # ("Who built you?" became colour "You?", a budget
            # sentence became "Is", round 49). Reprompt.
            return ("Any colour you like — purple, gold, "
                    "teal, anything. What colour would you "
                    "like?")
        if colour is None and pick and pick not in _SKIP_WORDS:
            # Any colour name works, multiword included: the UI
            # generates the theme dynamically from it. Keeping
            # only the last word shortened 'burnt sienna' to
            # 'sienna' and 'powder blue' to 'blue' (round 57).
            colour = pick
        colour = colour or 'green'
        profile['theme_colour'] = colour
        if hexv:
            profile['theme_hex'] = hexv
        elif colour in THEME_COLOURS:
            profile['theme_hex'] = THEME_COLOURS[colour]
        profile.pop('step', None)
        profile['onboarded_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        save_profile(workspace, profile)
        agent = profile.get('agent_name') or 'Evo'
        call = profile.get('call_them')
        opener = f"{colour.capitalize()} it is."
        if call:
            opener = f"{colour.capitalize()} it is, {call}."
        return opener + "\n\n" + capabilities_text(agent)

    # Unknown step (hand-edited profile): restart the intro cleanly.
    profile = {'step': 'name'}
    save_profile(workspace, profile)
    return INTRO_TEXT


def _preview():
    """Terminal preview with a throwaway profile. Owner-safe."""
    with tempfile.TemporaryDirectory() as tmp:
        print('(preview only — temp profile, nothing saved for real)\n')
        reply = handle_message(tmp, 'hi')
        while True:
            print(reply + '\n')
            if not needs_onboarding(tmp):
                break
            try:
                answer = input('You › ')
            except (EOFError, KeyboardInterrupt):
                print('\nPreview stopped; nothing was saved.')
                return 0
            reply = handle_message(tmp, answer)
        print('\nProfile that would be saved for the guest:')
        print(json.dumps(load_profile(tmp), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(_preview())
