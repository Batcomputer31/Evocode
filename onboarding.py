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
        if (2 <= len(words) <= 3 and name in words
                and all(w.isalpha() for w in words)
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
    m = re.search(r"(?<!you can )\bcall me\s+(" + _WORD + r")",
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
    m = re.search(r"\bI (?:press|sell|make|bake|grow|build|roast|"
                  r"brew|produce|mill|weave|carve|cure|smoke|bottle|"
                  r"catch|farm|harvest|ferment|dry|pickle|preserve|distil|"
                  r"fire|glaze)"
                  r"\s+([A-Za-z][A-Za-z \-]{1,40}?)"
                  r"(?=,|\.|;| and (?:my|I)\b| budget|$)",
                  raw, re.I)
    if m and m.group(1).strip().lower().split()[0] not in (
            'and', 'my', 'the', 'budget', 'them', 'it',
            'those', 'these'):
        out['product'] = m.group(1).strip()
    # Round 116: 'I roast coffee beans, and I roast them in
    # a drum roaster' — equipment stored separately so recall
    # can answer product and equipment as two parts.
    m = re.search(r"\bI \w+ (?:them|it) (?:in|on) an? "
                  r"([A-Za-z][A-Za-z \-]{1,30}?)"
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
    if extras.get('agent'):
        profile['agent_name'] = extras['agent']
    if extras.get('colour'):
        profile['theme_colour'] = extras['colour']
        if extras.get('hex'):
            profile['theme_hex'] = extras['hex']
        elif extras['colour'] in THEME_COLOURS:
            profile['theme_hex'] = THEME_COLOURS[extras['colour']]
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
                      r"\$(\d[\d,]*(?:\.\d{2})?)", raw, re.I))
    if not m:
        return ''
    budget = '$' + m.group(1).rstrip(',')
    profile = load_profile(workspace)
    if profile.get('budget') != budget:
        profile['budget'] = budget
        save_profile(workspace, profile)
    return budget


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
    profile = load_profile(workspace) or {}
    step = profile.get('step') or 'intro'

    if step == 'intro':
        # They may already have told us: "Hi, I'm Wiremu" must not
        # earn a re-ask. Only an explicit name pattern counts.
        m = re.search(r"(?:i'?m|i am|my name is|call me|this is)\s+("
                      + _NAME_CAPTURE + r")",
                      str(text or ''), re.I)
        if m and m.group(1).lower() not in _SKIP_WORDS:
            extras = _parse_extras(text)
            if extras.get('agent') or extras.get('colour'):
                profile['user_name'] = m.group(1).strip(' .!,')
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
            return handle_message(
                workspace,
                text if 'call me' in str(text or '').lower()
                else m.group(1))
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
                    r'aloha|salut|hej|ola)'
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
            r'(?:(?:my name is|i am|i\'m)\s+)?'
            r'([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+'
            r'(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+){0,2})\s*,\s*'
            r'call me\s+([A-Za-zÀ-ÖØ-öø-ÿĀ-ſ\'’-]+)', str(text or ''), re.I)
        _extras = _parse_extras(text)
        if not _call88 and not _extras.get('agent') and (
                '?' in str(text or '') or len(
                    _clean_name(text).split()) > 3):
            return INTRO_TEXT
        if _call88:
            name, call88 = _call88.group(1), _call88.group(2)
        elif _extras.get('agent'):
            _nm = re.search(r"(?:i'?m|i am|my name is|this is)\s+("
                            + _NAME_CAPTURE + r")",
                            str(text or ''), re.I)
            name = _nm.group(1).strip(' .!,') if _nm else ''
            call88 = _extras.get('call') or ''
        else:
            name, call88 = _clean_name(text), ''
        profile['user_name'] = name
        profile['call_them'] = call88 or (name.split()[0] if name else '')
        if _extras.get('agent') or _extras.get('colour'):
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
        pick = _clean_name(text).lower()
        colour, hexv = pick_colour(pick)
        if colour is None and (
                '?' in str(text or '')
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
