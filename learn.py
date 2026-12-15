"""EVO learns: record what worked / failed, recall lessons next time."""
import datetime
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILE = BASE / 'data' / 'learn.json'


def _load():
    try:
        data = json.loads(FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(items[-500:], indent=1), encoding='utf-8')
    tmp.replace(FILE)


def record(task, outcome, lesson):
    items = _load()
    items.append({
        'ts': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'task': str(task)[:300],
        'outcome': 'success' if str(outcome).lower().startswith(('s', 'ok', 'pass')) else 'failure',
        'lesson': str(lesson)[:500],
    })
    _save(items)
    return f"Lesson saved ({items[-1]['outcome']}): {items[-1]['lesson'][:160]}"


def lessons(query='', limit=10):
    items = _load()
    if query:
        q = query.lower()
        items = [i for i in items if q in (i['task'] + ' ' + i['lesson']).lower()]
    if not items:
        return '(no lessons yet — learn_record after a task, win or fail)'
    return '\n'.join(f"{i['ts'][:10]} [{i['outcome']}] {i['task'][:80]} — {i['lesson'][:160]}"
                     for i in items[-limit:])


def prompt_block(limit=5):
    items = _load()[-limit:]
    if not items:
        return ''
    return '\nLessons from past work (apply them):\n' + '\n'.join(
        f"- [{i['outcome']}] {i['lesson'][:200]}" for i in items)
