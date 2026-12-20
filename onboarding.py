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
PORTFOLIO_TEXT = (
    "A quick word on what you're looking at. I'm Evo, built by Bat. "
    "He's been building AI and multi-agent systems for about two years "
    "now, built on Linux and Python, back when "
    "putting something like this together solo was genuinely hard. "
    "This is his work, running on his own machine, on a local model. "
    "Have a proper play — that's what you're here for."
)

INTRO_TEXT = "Hi. What's your name? (Or just say skip.)"

CAPABILITIES_TEXT = (
    "Here's how I can help — including things people don't always "
    "think to ask an agent for:\n"
    "1. Monitor your email and flag what actually needs you.\n"
    "2. Surf the web for you — research, compare, and bring back "
    "the short version with sources.\n"
    "3. Create and set up accounts for you, step by step, with "
    "your approval.\n"
    "4. Access services for you — like IRD — with your approval "
    "and your login. I never store your passwords.\n"
    "5. Work with your files: build pages, scripts, documents "
    "and spreadsheets, then verify they're done.\n"
    "6. Remember what matters, set reminders, and follow up so "
    "things don't slip.\n"
    "7. Generate images, and talk with you face to face on the "
    "voice face.\n\n"
    + PORTFOLIO_TEXT +
    "\n\nYou're in your own guest sandbox here, so feel free to "
    "test me properly. What would you like to hand me first?"
)

DEFAULT_AGENT_NAME = 'EVO'
THEME_COLOURS = {
    'green': '#2a7a4a', 'purple': '#8a5fd0', 'gold': '#c9971c',
    'blue': '#2f7fb8', 'red': '#b0483a', 'pink': '#c45f8a',
    'teal': '#1f8a7a', 'orange': '#c46a1c',
}
_SKIP_WORDS = {'skip', 'pass', 'no', 'nope', 'rather not', 'prefer not to say'}
_NAME_PREFIX = re.compile(
    r"^(?:i'?m|i am|my name is|call me|it'?s|this is)\s+", re.I)


def _clean_name(text, limit=40):
    """One tidy name from a chat answer, or '' if they skipped."""
    text = ' '.join(str(text or '').split()).strip(' .!,')
    if text.lower() in _SKIP_WORDS:
        return ''
    text = _NAME_PREFIX.sub('', text).strip(' .!,')
    if text.lower() in _SKIP_WORDS:
        return ''
    return text[:limit].strip()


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
    name = str(profile.get('theme_colour') or 'green').lower()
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
        profile['step'] = 'name'
        save_profile(workspace, profile)
        return INTRO_TEXT

    if step == 'name':
        name = _clean_name(text)
        profile['user_name'] = name
        profile['call_them'] = name.split()[0] if name else ''
        profile['step'] = 'agent_name'
        save_profile(workspace, profile)
        if name:
            first = name.split()[0]
            return (f"Nice to meet you, {first}. My name's Evo, "
                    "but you can call me whatever you like. "
                    "What would you like to call me? "
                    "(Steve, Sally, anything — or say skip to "
                    "keep Evo.)")
        return ("No worries. My name's Evo, but you can call me "
                "whatever you like. What would you like to call "
                "me? (Steve, Sally, anything — or say skip to "
                "keep Evo.)")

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
                "whatever you like. What would you like to call "
                "me? (Steve, Sally, anything — or say skip to "
                "keep Evo.)")

    if step == 'agent_name':
        agent = _clean_name(text) or 'Evo'
        profile['agent_name'] = agent
        profile['step'] = 'colour'
        save_profile(workspace, profile)
        call = profile.get('call_them')
        opener = f"{agent} it is. I like it."
        if call:
            opener = f"{agent} it is. I like it, {call}."
        return (opener + " One more thing — I'm green by default. "
                "Don't like green? Let's go purple. Or gold, blue, "
                "any colour you like. What colour would you "
                "like? (Or say skip to keep green.)")

    if step == 'colour':
        pick = _clean_name(text).lower()
        hexm = re.search(r'#?[0-9a-f]{6}\b', pick)
        colour = next((c for c in THEME_COLOURS if c in pick), None)
        if hexm:
            profile['theme_hex'] = '#' + hexm.group(0).lstrip('#')
            colour = colour or profile['theme_hex']
        elif colour is None and pick and pick not in _SKIP_WORDS:
            # Any colour word works: the UI generates the theme
            # dynamically from it (crimson, teal, whatever they say).
            colour = pick.split()[-1]
        colour = colour or 'green'
        profile['theme_colour'] = colour
        profile.pop('step', None)
        profile['onboarded_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        save_profile(workspace, profile)
        agent = profile.get('agent_name') or 'Evo'
        call = profile.get('call_them')
        opener = f"{colour.capitalize()} it is."
        if call:
            opener = f"{colour.capitalize()} it is, {call}."
        return opener + "\n\n" + CAPABILITIES_TEXT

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
