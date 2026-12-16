"""EVO task manager: tracker tasks + session log, atomic JSON.

Own module (Bat asked for task_manager.py clear and separate).
plans.py keeps scheduler, goals, skills and the daemon queue.
Tools unchanged: add_task, list_tasks, update_task, log_session.
"""
import json, os, tempfile, threading, time
import uuid as _tracker_uuid
from pathlib import Path

# ===== TRACKER (folded in): tasks + sessions, atomic JSON, corrupt-file backup =====
import uuid as _tracker_uuid

_TRACKER_BASE = Path(__file__).parent / 'data'
_TASKS = _TRACKER_BASE / 'tasks.json'
_SESSIONS = _TRACKER_BASE / 'sessions.json'
_tracker_lock = threading.Lock()
_TASK_STATUSES = ('open', 'in-progress', 'done')

def _tracker_load(path, default):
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

def _tracker_save(path, data):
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

def _tracker_now():
    return time.strftime('%Y-%m-%d %H:%M:%S')

def add_task(title, tags=None):
    title = str(title).strip()
    if not title:
        raise ValueError('task title is empty')
    with _tracker_lock:
        tasks = _tracker_load(_TASKS, [])
        task = {'id': _tracker_uuid.uuid4().hex[:8], 'title': title, 'status': 'open',
                'created': _tracker_now(), 'updated': _tracker_now(), 'tags': list(tags or [])}
        tasks.append(task); _tracker_save(_TASKS, tasks)
        return task

def list_tasks(status=None):
    tasks = [t for t in _tracker_load(_TASKS, []) if t.get('id') and t.get('status')]
    return [t for t in tasks if status is None or t.get('status') == status]

def update_task(task_id, status=None, title=None):
    if status is not None and status not in _TASK_STATUSES:
        raise ValueError(f'status must be one of {_TASK_STATUSES}')
    with _tracker_lock:
        tasks = _tracker_load(_TASKS, [])
        for t in tasks:
            if t.get('id') == task_id:
                if status: t['status'] = status
                if title: t['title'] = str(title).strip()
                t['updated'] = _tracker_now()
                _tracker_save(_TASKS, tasks)
                return t
    raise KeyError(f'no task {task_id}')

def log_session(summary, follow_ups=None):
    summary = str(summary).strip()
    if not summary:
        raise ValueError('session summary is empty')
    with _tracker_lock:
        sessions = _tracker_load(_SESSIONS, [])
        entry = {'date': _tracker_now(), 'summary': summary, 'follow_ups': list(follow_ups or [])}
        sessions.append(entry); _tracker_save(_SESSIONS, sessions)
        return entry

def pending():
    return [t for t in list_tasks() if t.get('status') != 'done']




def _patch_task(task_id, **fields):
    with _tracker_lock:
        tasks = _tracker_load(_TASKS, [])
        for t in tasks:
            if t.get('id') == task_id:
                t.update(fields); t['updated'] = _tracker_now()
                _tracker_save(_TASKS, tasks)
                return t
    return None


def dispatch_unfinished(agent_factory, max_concurrent=2, retries=1):
    """Assign each unfinished task to a spawned agent to finish it.

    agent_factory(task) -> fresh agent with .run(prompt) and .messages.
    Status tracked (open -> in-progress -> done), result recorded on
    the task, one retry on failure, then escalated back to open with
    the failure noted. Max concurrent agents respected.
    """
    import concurrent.futures
    todo = pending()
    if not todo:
        return 'Task dispatch: no unfinished tasks.'
    max_concurrent = max(1, min(4, int(max_concurrent)))

    def work(task):
        name = 'task-' + task['id']
        last_error = ''
        from agent import live_agent_start, live_agent_update, live_emit
        live_id = live_agent_start(name, task['title'], source='task')
        for attempt in range(1, retries + 2):
            _patch_task(task['id'], status='in-progress', assigned=name,
                        attempts=attempt)
            try:
                agent = agent_factory(task)  # same memory_path as main EVO
                agent.emit = live_emit(live_id)
                agent.run('Finish this task, then report the outcome only: '
                          + task['title']
                          + '\nYou share main EVO memory (same MEMORY.md). '
                          'Your result goes back to the orchestrator/main chat.')
                final = [m.get('content', '') for m in agent.messages
                         if m.get('role') == 'assistant' and m.get('content')]
                result = (final[-1] if final else '').strip()
                if not result:
                    raise RuntimeError('agent returned no result')
                _patch_task(task['id'], status='done', assigned=name,
                            result=result[:1000], attempts=attempt)
                live_agent_update(live_id, status='done', activity='Done.',
                                  result=result)
                return f"✓ {task['id']} done by {name}: {result[:120]}"
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'[:300]
        _patch_task(task['id'], status='open', assigned=name,
                    result='ESCALATED after retries: ' + last_error,
                    attempts=retries + 1)
        live_agent_update(live_id, status='error',
                          activity='Escalated after retries.',
                          result='ESCALATED after retries: ' + last_error)
        return f"✗ {task['id']} escalated to Bat: {last_error[:120]}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_concurrent) as pool:
        lines = list(pool.map(work, todo))
    done = sum(1 for l in lines if l.startswith('✓'))
    return f'Task dispatch: {done}/{len(todo)} finished by spawned agents.\n' + '\n'.join(lines)
