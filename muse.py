"""Muse ride-along lessons: MUSE.md loading and recording.

Muse teaches Evo by showing real work. Relevant sections ride
owner turns only; ordinary chat pays nothing.
"""
import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOPICS = {
    'github': ('github', 'repo', 'repository', 'star', 'push', 'commit'),
    'email': ('email', 'resend', 'inbox', 'guest code', 'send mail'),
    'dns': ('dns', 'cloudflare', 'dkim', 'spf', 'dmarc', 'domain'),
    'split': ('split', 'refactor', 'module', 'tidy code', 'file structure'),
    'greeting': ('greeting', 'hardcoded', 'canned', 'welcome bubble'),
    'tools': ('tool', 'tools', 'routing', 'registry', 'cleanup'),
    'apk': ('apk', 'android', 'download', 'versioncode', 'gradle'),
    'facebook': ('facebook', 'marketing', 'outreach', 'social media'),
    'youtube': ('youtube', 'video', 'transcript', 'produce'),
    'payments': ('donate', 'donation', 'stripe', 'payment',
                 'credit card', 'checkout', 'bank transfer'),
}

def lessons_block(query='', root=None):
    q = str(query or '').lower()
    wanted = [name for name, words in TOPICS.items()
              if any(w in q for w in words)]
    if not wanted and 'muse' not in q and 'lesson' not in q:
        return ''
    try:
        text = (Path(root) if root else BASE).joinpath(
            'MUSE.md').read_text(encoding='utf-8')
    except Exception:
        return ''
    sections = []
    for chunk in text.split('\n## ')[1:]:
        title = chunk.split('\n', 1)[0].lower()
        if not wanted or any(w in title for w in wanted):
            sections.append('## ' + chunk.strip())
    if not sections:
        return ''
    return ('\nMuse ride-along lessons (apply, verify live):\n'
            + '\n\n'.join(sections))[:3500]

def record(topic, lesson, root=None):
    """Append one dated ride-along lesson under its topic heading."""
    path = (Path(root) if root else BASE) / 'MUSE.md'
    text = path.read_text(encoding='utf-8') if path.is_file() else \
        '# MUSE.md — ride-along lessons\n'
    day = datetime.date.today().isoformat()
    bullet = f'- [{day}] {str(lesson).strip()}'
    heading = f'## {str(topic).strip()}'
    if heading.lower() in text.lower():
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if line.strip().lower() == heading.lower():
                lines.insert(i + 1, bullet)
                break
        text = '\n'.join(lines) + '\n'
    else:
        text = text.rstrip() + f'\n\n{heading}\n{bullet}\n'
    path.write_text(text, encoding='utf-8')
    return bullet
