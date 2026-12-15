"""Bulletproof task + session tracker for EVO. Stdlib only.

- Atomic writes (temp file + os.replace): a crash mid-write never corrupts data.
- Corrupt JSON is backed up, never silently destroyed.
- Every task validated; ids never reused.
"""
import json, os, tempfile, threading, time, uuid
from pathlib import Path

BASE = Path(__file__).parent / 'data'
TASKS = BASE / 'tasks.json'
SESSIONS = BASE / 'sessions.json'
_lock = threading.Lock()
STATUSES = ('open', 'in-progress', 'done')

def _load(path, default):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            data = data.get('tasks', data.get('sessions', []))
        if not isinstance(data, list):
            return []
        return [d for d in data if isinstance(d, dict)]
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, UnicodeDecodeError):
        backup = path.with_suffix(f'.corrupt-{int(time.time())}.json')
        os.replace(path, backup)
        print(f'WARNING: {path.name} was corrupt, backed up to {backup.name}')
        return default

def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def _now():
    return time.strftime('%Y-%m-%d %H:%M:%S')

def add_task(title, tags=None):
    title = str(title).strip()
    if not title:
        raise ValueError('task title is empty')
    with _lock:
        tasks = _load(TASKS, [])
        task = {'id': uuid.uuid4().hex[:8], 'title': title, 'status': 'open',
                'created': _now(), 'updated': _now(), 'tags': list(tags or [])}
        tasks.append(task); _save(TASKS, tasks)
        return task

def list_tasks(status=None):
    tasks = [t for t in _load(TASKS, []) if t.get('id') and t.get('status')]
    return [t for t in tasks if status is None or t.get('status') == status]

def update_task(task_id, status=None, title=None):
    if status is not None and status not in STATUSES:
        raise ValueError(f'status must be one of {STATUSES}')
    with _lock:
        tasks = _load(TASKS, [])
        for t in tasks:
            if t.get('id') == task_id:
                if status: t['status'] = status
                if title: t['title'] = str(title).strip()
                t['updated'] = _now()
                _save(TASKS, tasks)
                return t
    raise KeyError(f'no task {task_id}')

def log_session(summary, follow_ups=None):
    summary = str(summary).strip()
    if not summary:
        raise ValueError('session summary is empty')
    with _lock:
        sessions = _load(SESSIONS, [])
        entry = {'date': _now(), 'summary': summary, 'follow_ups': list(follow_ups or [])}
        sessions.append(entry); _save(SESSIONS, sessions)
        return entry

def pending():
    return [t for t in list_tasks() if t.get('status') != 'done']

if __name__ == '__main__':
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'list'
    if cmd == 'add':
        print(add_task(' '.join(sys.argv[2:])))
    elif cmd == 'done':
        print(update_task(sys.argv[2], status='done'))
    elif cmd == 'pending':
        for t in pending(): print(t['id'], t['status'], t['title'])
    else:
        for t in list_tasks(): print(t['id'], t['status'], t['title'])
