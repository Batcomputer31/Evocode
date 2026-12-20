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

INTRO_TEXT = (
    "Hey! I'm your personal agent, not just a regular assistant. "
    "I can help take things off your plate.\n\n"
    + PORTFOLIO_TEXT +
    "\n\nBefore we get started, what's your name? "
    "(Or just say skip.)"
)

CAPABILITIES_TEXT = (
    "A few things to know about me:\n"
    "- I have my own computer, so I can get things done while you're away.\n"
    "- With your approval, I can work with your files, browse the web, "
    "and use connected apps like email and calendar.\n"
    "- I remember what matters, so you don't have to re-explain things.\n"
    "- You're in your own guest sandbox here, so feel free to test me properly."
)

SUGGESTIONS_TEXT = (
    "Want to hand me something on your list? A few good first tries:\n"
    "- \"Research a topic for me and give me the short version with sources\"\n"
    "- \"Build me a small web page / script / spreadsheet\"\n"
    "- \"Plan something for me — a trip, a project, a week of meals\"\n"
    "- \"Show me what you can do\" — and I'll prove it live, not just list it"
)

DEFAULT_AGENT_NAME = 'EVO'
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
    three answers are name, call-them, and agent name. Any of them
    can be skipped.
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
        profile['step'] = 'call_them'
        save_profile(workspace, profile)
        if name:
            first = name.split()[0]
            return (f"Nice to meet you, {first}. "
                    "What should I call you? "
                    f"(Enter \"{first}\" if that's fine, or say skip.)")
        return ("No worries. What should I call you? "
                "(Or say skip and I'll keep it casual.)")

    if step == 'call_them':
        call = _clean_name(text)
        if not call and profile.get('user_name'):
            call = profile['user_name'].split()[0]
        profile['call_them'] = call
        profile['step'] = 'agent_name'
        save_profile(workspace, profile)
        greeting = f"Got it, {call}. " if call else "Got it. "
        return (greeting + "What would you like to call me? "
                "You can always change this later. "
                f"(Say \"{DEFAULT_AGENT_NAME}\" to keep my name, "
                "pick your own, or skip.)")

    if step == 'agent_name':
        agent = _clean_name(text) or DEFAULT_AGENT_NAME
        profile['agent_name'] = agent
        profile.pop('step', None)
        profile['onboarded_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        save_profile(workspace, profile)
        call = profile.get('call_them')
        opener = f"{agent} it is. I like it."
        if call:
            opener = f"{agent} it is. I like it, {call}."
        return opener + "\n\n" + CAPABILITIES_TEXT + "\n\n" + SUGGESTIONS_TEXT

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
