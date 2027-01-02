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
import random
import re
import tempfile
import os
import fcntl
import difflib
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

INTRO_VARIANTS = (
    "Hi, my name is Evo. Let's get to know each other — what's your name?",
    "Kia ora, I'm Evo. Good to meet you — what should I call you?",
    "Hey there, Evo here. Before we get going, what's your name?",
    "Welcome in, I'm Evo. Let's start properly: what is your name?",
    "Hi, I'm Evo, your local AI mate. What's your name?",
    "Kia ora and welcome — my name's Evo. What name do you go by?",
    "Hey, good to see you. I'm Evo — what's your name?",
    "Hello, Evo here. Let's get acquainted first: what should I call you?",
    "Hi there, I'm Evo. Tell me your name and we'll get started.",
    "Welcome, I'm Evo. First things first — what's your name?",
    "Kia ora, Evo's my name. What is your name?",
    "Hey, I'm Evo. Let's put a name to the conversation — what's yours?",
)
INTRO_TEXT = INTRO_VARIANTS[0]


def intro_text(workspace):
    """One varied opening per guest, stable for that guest.

    Stored in their own profile so the page bubble and a first
    'hi' reply match, while different guests get different
    natural phrasings instead of the same canned line.
    """
    profile = load_profile(workspace) or {}
    text = str(profile.get('intro_text') or '')
    if text in INTRO_VARIANTS:
        return text
    text = random.choice(INTRO_VARIANTS)
    if not profile.get('onboarded_at'):
        profile['intro_text'] = text
        save_profile(workspace, profile)
    return text

def capabilities_text(agent='Evo'):
    # Guest-accurate: own mailbox only, no owner mail/connectors.
    return (
    "Here's what I can do in your guest sandbox:\n"
    "- Research the web and bring back the short version with "
    "sources.\n"
    "- Work with your files here: build pages, scripts, documents "
    "and spreadsheets, then verify they're done.\n"
    "- Connect a website you upload and adapt it by conversation, "
    "with a live preview before anything publishes.\n"
    "- Generate and edit images, describe photos, and transcribe "
    "audio you give me.\n"
    "- Remember what matters in your own guest memory, and run "
    "Task Agents inside your sandbox for bigger jobs.\n"
    "- Use your own Evo Nation mailbox, linked only to you.\n"
    "- Talk with you here in chat, in the colour you picked.\n\n"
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
        # it was listed. Only when the whole answer is the shade.
        words = pick.split()
        # to first word; shade kept whole either order.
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
    # politeness as part of the agent name.
    text = re.sub(r'\s+(?:please|thanks|thank you)$', '', text, flags=re.I).strip(' .!,')
    # shifting colour answer into the agent name.
    # Any trailing polite if-clause ('if that suits you',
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
    # pattern, so the intro re-asked and answers shifted.
    # full name and call-them; most/just count too.
    m = re.search(r"(?<!you can )\b(?:(?:most )?(?:everyone |people |(?:my )?(?:friends |mates |family |whānau ))?(?:just |usually )?"
                  r"calls? me|known as)\s+(" + _WORD + r")",
                  raw, re.I)
    if m:
        out['call'] = m.group(1)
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
    # onboarding message were never stored, so later recall
    # (browse + colour + budget) dropped every part.
    # was not stored; later recall said not told.
    m = re.search(r"budget[^$\d]{0,20}\$(\d[\d,]*(?:\.\d{2})?)"
                  r"|\$(\d[\d,]*(?:\.\d{2})?)\s+to spend"
                  r"|budget[^$\d]{0,20}(\d[\d,]*)\s+dollars",
                  raw, re.I)
    if m:
        out['budget'] = '$' + (m.group(1) or m.group(2)
                               or m.group(3)).rstrip(',')
    # in the all-in-one onboarding message stored the first
    # figure; the correction in the same message wins.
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
                  # ferment cabbage in...' captured through
                  # the equipment clause, recall shipped
                  # pickle cabbage. Product stops at 'and'.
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
        # 'and' as a name (case-insensitive [A-Z]), recall
        # shipped 'your cousin and'. Stopwords are not names.
        _pn201 = _mp195.group(2)
        if _pn201 and _pn201.lower() in (
                'and', 'my', 'the', 'budget', 'but', 'with',
                'who', 'wants', 'want', 'on', 'in', 'with'):
            _pn201 = None
        out['person'] = ('your ' + _mp195.group(1).lower()
                         + ((' ' + _pn201) if _pn201 else ''))
    # a drum roaster' — equipment stored separately so recall
    # can answer product and equipment as two parts.
    m = re.search(r"\bI \w+ (?:them|it) (?:in|on) an? "
                  r"([A-Za-z][A-Za-z \-]{1,30}?)"
                  r"(?=,|\.|;| and |$)", raw, re.I)
    if m:
        out['equipment'] = m.group(1).strip()
    # dehydrator' — use-a equipment was never stored, recall
    # shipped equipment not told though guest stated it.
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\bI (?:use|using) an? "
                      r"([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m:
            out['equipment'] = m.group(1).strip()
    # whole clause as the product and no equipment, so recall
    # shipped equipment not told. In/on-a is equipment too.
    if 'equipment' not in out and 'product' in out:
        m = re.search(r"\b(?:in|on) an? "
                      r"([A-Za-z][A-Za-z \-]{1,30}?)"
                      r"(?=,|\.|;| and |$)", raw, re.I)
        if m:
            out['equipment'] = m.group(1).strip()
    # stone crock' equipment lived only in history.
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
            # stored the crock only; the second item counts
            # unless it starts a new clause (my/the/I).
            _m168 = re.search(
                re.escape(out['equipment'])
                + r' and ([A-Za-z][A-Za-z \-]{1,20}?)'
                r'(?=,|\.|;|$)', raw, re.I)
            if _m168 and _m168.group(1).split()[0].lower() \
                    not in ('my', 'the', 'i'):
                out['equipment'] += ' and ' + _m168.group(1).strip()
    # crock' equipment form was never stored.
    m = re.search(r"\bwhat I \w+ [A-Za-z][A-Za-z \-]{1,30}? "
                  r"in is an? ([A-Za-z][A-Za-z \-]{1,30}?)"
                  r"(?=,|\.|;| and |$)", raw, re.I)
    if m:
        out['equipment'] = m.group(1).strip()
    # stores the kiln as the recalled product/equipment.
    m = re.search(r"\bfor an? ([A-Za-z][A-Za-z \-]{1,30}?)"
                  r" I (?:fire|bake|cook|brew|smoke|cure|distil)"
                  r" [^.,;]*\bin\b", raw, re.I)
    if m:
        out['product'] = m.group(1).strip()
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
         # as a later correction turn.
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
    # am worried about.') overwrote the stored worry with
    # the word 'about'. Recall asks state no new facts.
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


# --- Guest signup: casual yarn, prewritten variants, no model call ---
SIGNUP_QUESTIONS = {
 'name': INTRO_VARIANTS,
 'username': (
  "What would you like to be called here? That'll be your username.",
  "And what name do you want to go by? Pick your username.",
  "What should I call you day to day? That's your username.",
  "Choose a username for yourself — what would you like?",
  "What do you want your username to be?",
  "Give me a username you'd like to use here.",
 ),
 'taken': (
  "That one's taken, sorry. What else would you like to be called?",
  "Someone's already got that username. Try another one?",
  "That username's gone. Pick another?",
  "Can't use that one, it's taken or reserved. What else?",
  "That name's already in use here. Another username?",
  "No good, that one's spoken for. What would you like instead?",
 ),
 'help': (
  "What do you want help with? You can skip this if you like.",
  "What are you hoping to get done here? Skip is fine too.",
  "Tell me what you need a hand with, or just say skip.",
  "What's the main thing you want help with? No pressure, skip works.",
  "What should we work on together? You can skip for now.",
  "Anything in particular you need help with? Skip if not.",
 ),
 'colours': (
  "Last one: what colours do you like? I'll recolour your badge and theme. Skip is fine.",
  "Pick a colour theme — black, pink, turquoise, anything. Or skip.",
  "What colour scheme feels like you? I can match your badge to it. Skip works.",
  "Favourite colours? I'll set your badge and accents to match, or say skip.",
  "Want a colour theme? Name a colour, any colour, or skip.",
  "What colours should your badge wear? Skip if you're happy as is.",
 ),
}
RESERVED_USERNAMES = {'ra','evo','evonation','codes','code','admin','administrator','support','help','postmaster','abuse','root','system','owner','guest','mail','email','info','hello','contact','security','noreply','no-reply','webmaster','hostmaster','billing','sales','team','official','moderator','mod','staff','api','www','login','signup','register','account','settings','dashboard','inbox','sent','drafts','trash','spam','archive','starred','all','primary','social','promotions','donate','donations','payments','stripe','resend','cloudflare','github','facebook','youtube','chatgpt','claude','muse','bat','batcomputer','batcomputer31','tane','rawiri','wihongi'}
# Large hidden named-colour list: any colour a guest says maps instantly.
_NAMED_COLOURS = {
'aliceblue':'#f0f8ff','antiquewhite':'#faebd7','aqua':'#00ffff','aquamarine':'#7fffd4','azure':'#f0ffff','beige':'#f5f5dc','bisque':'#ffe4c4','black':'#000000','blanchedalmond':'#ffebcd','blue':'#0000ff','blueviolet':'#8a2be2','brown':'#a52a2a','burlywood':'#deb887','cadetblue':'#5f9ea0','chartreuse':'#7fff00','chocolate':'#d2691e','coral':'#ff7f50','cornflowerblue':'#6495ed','cornsilk':'#fff8dc','crimson':'#dc143c','cyan':'#00ffff','darkblue':'#00008b','darkcyan':'#008b8b','darkgoldenrod':'#b8860b','darkgray':'#a9a9a9','darkgrey':'#a9a9a9','darkgreen':'#006400','darkkhaki':'#bdb76b','darkmagenta':'#8b008b','darkolivegreen':'#556b2f','darkorange':'#ff8c00','darkorchid':'#9932cc','darkred':'#8b0000','darksalmon':'#e9967a','darkseagreen':'#8fbc8f','darkslateblue':'#483d8b','darkslategray':'#2f4f4f','darkslategrey':'#2f4f4f','darkturquoise':'#00ced1','darkviolet':'#9400d3','deeppink':'#ff1493','deepskyblue':'#00bfff','dimgray':'#696969','dimgrey':'#696969','dodgerblue':'#1e90ff','firebrick':'#b22222','floralwhite':'#fffaf0','forestgreen':'#228b22','fuchsia':'#ff00ff','gainsboro':'#dcdcdc','ghostwhite':'#f8f8ff','gold':'#ffd700','goldenrod':'#daa520','gray':'#808080','grey':'#808080','green':'#008000','greenyellow':'#adff2f','honeydew':'#f0fff0','hotpink':'#ff69b4','indianred':'#cd5c5c','indigo':'#4b0082','ivory':'#fffff0','khaki':'#f0e68c','lavender':'#e6e6fa','lavenderblush':'#fff0f5','lawngreen':'#7cfc00','lemonchiffon':'#fffacd','lightblue':'#add8e6','lightcoral':'#f08080','lightcyan':'#e0ffff','lightgoldenrodyellow':'#fafad2','lightgray':'#d3d3d3','lightgrey':'#d3d3d3','lightgreen':'#90ee90','lightpink':'#ffb6c1','lightsalmon':'#ffa07a','lightseagreen':'#20b2aa','lightskyblue':'#87cefa','lightslategray':'#778899','lightslategrey':'#778899','lightsteelblue':'#b0c4de','lightyellow':'#ffffe0','lime':'#00ff00','limegreen':'#32cd32','linen':'#faf0e6','magenta':'#ff00ff','maroon':'#800000','mediumaquamarine':'#66cdaa','mediumblue':'#0000cd','mediumorchid':'#ba55d3','mediumpurple':'#9370db','mediumseagreen':'#3cb371','mediumslateblue':'#7b68ee','mediumspringgreen':'#00fa9a','mediumturquoise':'#48d1cc','mediumvioletred':'#c71585','midnightblue':'#191970','mintcream':'#f5fffa','mistyrose':'#ffe4e1','moccasin':'#ffe4b5','navajowhite':'#ffdead','navy':'#000080','oldlace':'#fdf5e6','olive':'#808000','olivedrab':'#6b8e23','orange':'#ffa500','orangered':'#ff4500','orchid':'#da70d6','palegoldenrod':'#eee8aa','palegreen':'#98fb98','paleturquoise':'#afeeee','palevioletred':'#db7093','papayawhip':'#ffefd5','peachpuff':'#ffdab9','peru':'#cd853f','pink':'#ffc0cb','plum':'#dda0dd','powderblue':'#b0e0e6','purple':'#800080','rebeccapurple':'#663399','red':'#ff0000','rosybrown':'#bc8f8f','royalblue':'#4169e1','saddlebrown':'#8b4513','salmon':'#fa8072','sandybrown':'#f4a460','seagreen':'#2e8b57','seashell':'#fff5ee','sienna':'#a0522d','silver':'#c0c0c0','skyblue':'#87ceeb','slateblue':'#6a5acd','slategray':'#708090','slategrey':'#708090','snow':'#fffafa','springgreen':'#00ff7f','steelblue':'#4682b4','tan':'#d2b48c','teal':'#008080','thistle':'#d8bfd8','tomato':'#ff6347','turquoise':'#40e0d0','violet':'#ee82ee','wheat':'#f5deb3','white':'#ffffff','whitesmoke':'#f5f5f5','yellow':'#ffff00','yellowgreen':'#9acd32',
'rose':'#ff007f','ruby':'#e0115f','emerald':'#50c878','sapphire':'#0f52ba','jade':'#00a86b','mint':'#3eb489','peach':'#ffe5b4','lilac':'#c8a2c8','mauve':'#e0b0ff','burgundy':'#800020','charcoal':'#36454f','cream':'#fffdd0','rust':'#b7410e','sage':'#bcb88a','copper':'#b87333','bronze':'#cd7f32','slate':'#708090','denim':'#1560bd','mustard':'#ffdb58','terracotta':'#e2725b','ochre':'#cc7722','scarlet':'#ff2400','amber':'#ffbf00','topaz':'#ffc87c','lavender purple':'#967bb6','hot pink':'#ff69b4','baby pink':'#f4c2c2','baby blue':'#89cff0','sky blue':'#87ceeb','navy blue':'#000080','forest green':'#228b22','dark green':'#006400','light green':'#90ee90','mint green':'#98ff98','sea green':'#2e8b57','olive green':'#808000','lime green':'#32cd32','deep purple':'#673ab7','royal purple':'#7851a9','rose gold':'#b76e79','burnt orange':'#cc5500','electric blue':'#7df9ff','powder pink':'#f2c6d8','dusty pink':'#d4a0a7','sage green':'#8aa87a','bottle green':'#006a4e','sunset':'#fd5e53','ocean':'#006994','sky':'#87ceeb','grass':'#7cfc00','lemon':'#fff700','grape':'#6f2da8','berry':'#8e4585','cherry':'#de3163','coffee':'#6f4e37','chocolate brown':'#7b3f00','sand':'#c2b280','stone':'#928e85','smoke':'#738276','pearl':'#eae0c8','opal':'#a8c3bc','onyx':'#353839','jet':'#343434','snow white':'#ffffff','pitch black':'#000000','pure white':'#ffffff','pure black':'#000000',
}
_COLOUR_ALIASES = {'aqua':'cyan','fuchsia':'magenta','grey':'gray','darkgrey':'darkgray','lightgrey':'lightgray','dimgrey':'dimgray','slategrey':'slategray','darkslategrey':'darkslategray','lightslategrey':'lightslategray','aqua blue':'turquoise','teal blue':'turquoise','pinkish':'pink','purplish':'purple','greenish':'green','bluish':'blue','reddish':'red','yellowish':'yellow','orangey':'orange','blackish':'black','whitish':'white','golden':'gold','silvery':'silver','bronze gold':'bronze','neon green':'lime','neon pink':'hotpink','neon blue':'deepskyblue','pastel pink':'lightpink','pastel blue':'lightblue','pastel green':'lightgreen','pastel purple':'lavender','pastel yellow':'lightyellow'}
def _rgb(hexv):
    h=hexv.lstrip('#'); return tuple(int(h[i:i+2],16) for i in (0,2,4))
def _hex(rgb): return '#%02x%02x%02x' % tuple(max(0,min(255,round(x))) for x in rgb)
def _lum(rgb):
    def f(c):
        c=c/255; return c/12.92 if c<=0.03928 else ((c+0.055)/1.055)**2.4
    r,g,b=[f(x) for x in rgb]; return 0.2126*r+0.7152*g+0.0722*b
def colour_scheme(text):
    """Named colour -> readable badge/theme scheme, hidden list."""
    raw=' '.join(str(text or '').lower().replace('-',' ').split()).strip(' .!,')
    raw=re.sub(r'^(?:i like|i love|my favou?rite colou?rs? (?:is|are)|colou?rs?|theme|make it|go with|please)\s+','',raw)
    hexm=re.search(r'#([0-9a-f]{6})\b',raw)
    name=None; hexv=None
    if hexm: name,hexv='#'+hexm.group(1),'#'+hexm.group(1)
    else:
        compact=raw.replace(' ','')
        for cand in sorted(list(_NAMED_COLOURS)+list(_COLOUR_ALIASES),key=len,reverse=True):
            if cand==raw or cand.replace(' ','')==compact or re.search(r'\b'+re.escape(cand)+r'\b',raw):
                name=_COLOUR_ALIASES.get(cand,cand); hexv=_NAMED_COLOURS.get(name); break
        if not hexv:
            words=[w for w in raw.split() if w not in ('and','with','theme','colour','color','please')]
            for w in words:
                close=difflib.get_close_matches(w,list(_NAMED_COLOURS),n=1,cutoff=0.78)
                if close: name=close[0]; hexv=_NAMED_COLOURS[name]; break
    if not hexv: return None
    rgb=_rgb(hexv); lum=_lum(rgb)
    # Badge bg: deep tint of the colour (white/pale colours get dark
    # tint so badge reads on black); border/accent is the colour.
    if lum>0.75: bg=_hex(tuple(c*0.22 for c in rgb))
    elif lum<0.02: bg='#000000'
    else: bg=_hex(tuple(c*0.30 for c in rgb))
    fg='#ffffff' if _lum(_rgb(bg))<0.35 else '#111111'
    border=hexv if lum>0.03 else '#b08d31'
    accent=hexv if lum>0.08 else '#b08d31'
    return {'name':name,'hex':hexv,'bg':bg,'fg':fg,'border':border,'accent':accent}
def normalize_username(text):
    return re.sub(r'[^a-z0-9]+','',str(text or '').lower())
def _accounts_path(workspace):
    env=os.environ.get('EVO_GUEST_ACCOUNTS')
    if env: return Path(env)
    ws=Path(workspace).resolve()
    return ws.parent.parent/'guest-accounts.json'
def _load_accounts(path):
    try:
        d=json.loads(Path(path).read_text(encoding='utf-8'))
        return d if isinstance(d,dict) else {}
    except Exception: return {}
def claim_username(workspace, username, name):
    """Atomically claim normalized username. Returns account or None."""
    local=normalize_username(username)
    if len(local)<2 or len(local)>30 or local in RESERVED_USERNAMES: return None
    path=_accounts_path(workspace); path.parent.mkdir(parents=True,exist_ok=True)
    invite=Path(workspace).resolve().name
    with open(path,'a+',encoding='utf-8') as fh:
        fcntl.flock(fh,fcntl.LOCK_EX)
        fh.seek(0)
        try: data=json.loads(fh.read() or '{}')
        except Exception: data={}
        existing=data.get(local)
        if existing and existing.get('invite')!=invite and existing.get('active',True): return None
        acct={'username':str(username).strip()[:40],'local':local,'email':local+'@evonation.net','name':str(name)[:60],'invite':invite,'active':True,'created_at':time.time()}
        data[local]=acct
        fh.seek(0); fh.truncate(); fh.write(json.dumps(data,indent=2)+'\n'); fh.flush()
        os.chmod(path,0o600)
        return acct
def account_for_workspace(workspace):
    invite=Path(workspace).resolve().name
    for acct in _load_accounts(_accounts_path(workspace)).values():
        if acct.get('invite')==invite and acct.get('active',True): return acct
    return None
def account_for_local(local, base=None):
    local=normalize_username(local)
    path=Path(os.environ.get('EVO_GUEST_ACCOUNTS') or (Path(base)/'data'/'guest-accounts.json' if base else Path(__file__).resolve().parent/'data'/'guest-accounts.json'))
    acct=_load_accounts(path).get(local)
    return acct if acct and acct.get('active',True) else None
def set_account_active(invite, active, base=None):
    path=Path(os.environ.get('EVO_GUEST_ACCOUNTS') or (Path(base)/'data'/'guest-accounts.json' if base else Path(__file__).resolve().parent/'data'/'guest-accounts.json'))
    if not path.exists(): return False
    with open(path,'r+',encoding='utf-8') as fh:
        fcntl.flock(fh,fcntl.LOCK_EX)
        data=json.loads(fh.read() or '{}'); changed=False
        for acct in data.values():
            if acct.get('invite')==str(invite): acct['active']=bool(active); changed=True
        if changed:
            fh.seek(0); fh.truncate(); fh.write(json.dumps(data,indent=2)+'\n')
    return changed
def make_badge(username, scheme=None):
    words=re.findall(r'[A-Za-z0-9]+',str(username or ''))
    initials=''.join(w[0] for w in words[:2]).upper() or 'E'
    if len(initials)==1 and words and len(words[0])>1: initials=words[0][:2].upper()
    sch=scheme or {'name':'green','hex':'#125c34','bg':'#062213','fg':'#ffffff','border':'#b08d31','accent':'#125c34'}
    return {'initials':initials,'bg':sch['bg'],'fg':sch['fg'],'border':sch['border'],'accent':sch['accent'],'scheme':sch['name']}
def badge_png(profile, size=512):
    """Guest badge PNG bytes at exact size, theme colours."""
    from PIL import Image, ImageDraw, ImageFont
    import io
    badge=(profile or {}).get('badge') or make_badge((profile or {}).get('username') or 'Evo')
    size=int(size)
    img=Image.new('RGB',(size,size),(0,0,0)); d=ImageDraw.Draw(img)
    m=max(4,size//24); r=max(8,size//8); w=max(3,size//64)
    d.rounded_rectangle([m,m,size-m-1,size-m-1],radius=r,fill=badge['bg'],outline=badge['border'],width=w)
    initials=str(badge.get('initials') or 'E')[:2]
    font=None
    for fp in ('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf','/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'):
        try: font=ImageFont.truetype(fp,int(size*0.42)); break
        except Exception: pass
    if font is None: font=ImageFont.load_default()
    box=d.textbbox((0,0),initials,font=font)
    d.text(((size-(box[2]-box[0]))/2-box[0],(size-(box[3]-box[1]))/2-box[1]),initials,font=font,fill=badge['fg'])
    out=io.BytesIO(); img.save(out,'PNG'); return out.getvalue()

def _ask(kind): return random.choice(SIGNUP_QUESTIONS[kind])
def _is_skip(text): return ' '.join(str(text or '').lower().split()).strip(' .!,') in _SKIP_WORDS | {'skip it','no thanks','not now','later','none','nothing','dunno',"don't know",'dont know','idk'}
def handle_signup(workspace, text):
    profile=load_profile(workspace) or {}
    step=profile.get('step') or 'signup_name'
    text=str(text or '').replace('\u2019',"'").replace('\u2018',"'")
    if step in ('intro','signup_name'):
        m=re.search(r"(?:i'?m|i am|my name is|my name'?s|name'?s|call me|this is)\s+("+_NAME_CAPTURE+r")",text,re.I)
        candidate=m.group(1) if m else _clean_name(text)
        if _is_skip(text) or not candidate or '?' in text or len(candidate.split())>4 or re.fullmatch(r'(?:hi|hello|hey|kia ora|yo|morning|afternoon|evening|test|testing)(?: there| evo)?',candidate,re.I):
            profile['step']='signup_name'; save_profile(workspace,profile)
            return _ask('name')
        profile['user_name']=candidate; profile['step']='signup_username'; save_profile(workspace,profile)
        return f"Nice to meet you, {candidate.split()[0]}. " + _ask('username')
    if step=='signup_username':
        username=_clean_name(text,40)
        # Strip call-me phrasing, keep display username as chosen.
        username=re.sub(r'^(?:call me|username is|i want|make it)\s+','',username,flags=re.I).strip()
        acct=claim_username(workspace,username,profile.get('user_name') or '') if username and not _is_skip(text) else None
        if not acct:
            profile['step']='signup_username'; save_profile(workspace,profile)
            return _ask('taken')
        badge=make_badge(username)
        profile.update({'username':username,'call_them':username,'email':acct['email'],'badge':badge,'agent_name':'Evo','step':'signup_help'})
        save_profile(workspace,profile)
        return (f"[{badge['initials']}] That's your badge, {username}. "
                f"Your AI agent email is {acct['email']}. " + _ask('help'))
    if step=='signup_help':
        profile['help_topic']='' if _is_skip(text) else ' '.join(text.split())[:300]
        profile['step']='signup_colours'; save_profile(workspace,profile)
        return _ask('colours')
    if step=='signup_colours':
        scheme=None if _is_skip(text) else colour_scheme(text)
        if not _is_skip(text) and scheme is None:
            return _ask('colours')
        if scheme:
            profile['theme_colour']=scheme['name']; profile['theme_hex']=scheme['accent']; profile['scheme']=scheme
            profile['badge']=make_badge(profile.get('username') or profile.get('call_them') or 'Evo',scheme)
        else:
            profile.setdefault('theme_colour','green'); profile.setdefault('theme_hex','#125c34')
        profile.pop('step',None); profile['onboarded_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z')
        save_profile(workspace,profile)
        badge=profile.get('badge') or make_badge(profile.get('username') or 'Evo')
        call=profile.get('username') or profile.get('call_them') or 'there'
        opener=(f"{str(profile.get('theme_colour') or 'green').capitalize()} theme it is, {call}. "
                f"[{badge['initials']}] {profile.get('email','')}")
        return opener+"\n\n"+capabilities_text('Evo')
    return None


def _legacy_handle_message(workspace, text):
    """One onboarding step. Returns the reply to show the guest.

    State lives in the guest profile file itself ('step' until
    'onboarded_at' is set), so a restart mid-intro just resumes.
    The guest's first message (anything) earns the intro; the next
    two answers are their name and the agent's name. Either can
    be skipped.
    """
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
        # my full name is Aroha Ngata' stored 'Kia ora' as
        # the full name. An explicit full-name statement
        # counts and wins over the greeting before call-me.
        m = re.search(r"(?:i'?m|i am|my full name is|my name is|my name'?s|name'?s|call me|this is)\s+("
                      + _NAME_CAPTURE + r")",
                      str(text or ''), re.I)
        if m and m.group(1).lower() not in _SKIP_WORDS:
            extras = _parse_extras(text)
            if extras.get('agent') or extras.get('colour'):
                # are Ruru, colour...' stored user_name=Mere:
                # intro regex matched 'call me' first. A bare
                # name before call-me is the full name.
                _bare189 = re.match(
                    r"\s*([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+"
                    r"(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’-]+){1,2})"
                    r"\s*[,;]\s*(?:please\s+)?calls?\s+me\b",
                    str(text or ''), re.I)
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
            # me Wi' recursed with the name only, so call-them
            # stayed Wiremu. Calls-me keeps the full text.
            return handle_message(
                workspace,
                text if re.search(r'\b(?:(?:most )?(?:(?:my )?(?:mates |friends |family )|everyone |people )?(?:just |usually )?calls? me|known as)\b',
                                  str(text or ''), re.I)
                else m.group(1))
        # me Ria' matched no intro pattern; Toroa became the
        # guest, the colour became the agent, and the colour
        # step swallowed every later ask. A calls-me first
        # message is a name answer, not a greeting.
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
        return intro_text(workspace)

    if step == 'name':
        # A question/long sentence is not a name: reprompt
        # ('Please call yourself Ruru thanks' reprompted,
        # shifting agent/colour).
        # (4 cleaned words), shifting agent/colour answers.
        # shifting agent/colour. Bare name before call-me counts.
        _call88 = re.search(
            r'(?:(?:my name is|my name\'s|name\'s|i am|i\'m)\s+)?'
            r'([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+'
            r'(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+){0,2})'
            # ("Nikau Parata \u2014 call me Nik").
            # ("Kia ora, I am Talia Ropata; please call me Tal"
            # re-asked the intro and shifted every later answer).
            # name is Mataio Ropata (call me Tai)" re-asked the
            # intro, Karearea became the guest, the colour became
            # the agent, and the colour step swallowed every ask).
            r'(?:\s*[,;\u2014\u2013(]\s*|\s+-\s+|\s+and\s+)'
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
            return intro_text(workspace)
        if _full175:
            name = _full175.group(1).strip(' .!,')
            call88 = (_extras.get('call')
                      or (_call88.group(2) if _call88 else ''))
        elif _call88:
            # 'here' as a third name word; it is not part of it.
            name = re.sub(r'\s+here$', '', _call88.group(1),
                          flags=re.I)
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
            return ("Any colour you like — purple, gold, "
                    "teal, anything. What colour would you "
                    "like?")
        if colour is None and pick and pick not in _SKIP_WORDS:
            # Any colour name works, multiword included: the UI
            # generates the theme dynamically from it. Keeping
            # only the last word shortened 'burnt sienna' to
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
    profile = {'step': 'name',
               'intro_text': intro_text(workspace)}
    save_profile(workspace, profile)
    return intro_text(workspace)


def handle_message(workspace, text):
    profile=load_profile(workspace) or {}
    if profile.get('onboarded_at'):
        return _legacy_handle_message(workspace,text)
    if profile.get('step') in ('agent_name','colour','call_them'):
        return _legacy_handle_message(workspace,text)
    return handle_signup(workspace,text)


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
