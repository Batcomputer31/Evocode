"""EVO task manager: tracker tasks + session log, atomic JSON.

Own module (Bat asked for task_manager.py clear and separate).
plans.py keeps scheduler, goals, skills and the daemon queue.
Tools unchanged: add_task, list_tasks, update_task, log_session.
"""
import json, os, tempfile, threading, time
import uuid as _tracker_uuid
from pathlib import Path

# ===== TRACKER (folded in): tasks + sessions, atomic JSON, corrupt-file backup =====

_TRACKER_BASE = Path(__file__).parent / 'data'
def _tasks_file(): return Path(os.environ.get('EVO_TASKS_FILE') or _TRACKER_BASE / 'tasks.json').expanduser()
def _sessions_file(): return Path(os.environ.get('EVO_SESSIONS_FILE') or _TRACKER_BASE / 'sessions.json').expanduser()
_TASKS = _tasks_file()
_SESSIONS = _sessions_file()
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
        tasks = _tracker_load(_tasks_file(), [])
        task = {'id': _tracker_uuid.uuid4().hex[:8], 'title': title, 'status': 'open',
                'created': _tracker_now(), 'updated': _tracker_now(), 'tags': list(tags or []),
                'now': 'Waiting for Task Agent', 'next': 'Task Agent spawns an agent to finish it',
                'timeline': [{'ts': _tracker_now(), 'text': 'Task created'}]}
        tasks.append(task); _tracker_save(_tasks_file(), tasks)
        return task

def list_tasks(status=None):
    tasks = [t for t in _tracker_load(_tasks_file(), []) if t.get('id') and t.get('status')]
    return [t for t in tasks if status is None or t.get('status') == status]

def update_task(task_id, status=None, title=None):
    if status is not None and status not in _TASK_STATUSES:
        raise ValueError(f'status must be one of {_TASK_STATUSES}')
    with _tracker_lock:
        tasks = _tracker_load(_tasks_file(), [])
        for t in tasks:
            if t.get('id') == task_id:
                if status: t['status'] = status
                if title: t['title'] = str(title).strip()
                t['updated'] = _tracker_now()
                _tracker_save(_tasks_file(), tasks)
                return t
    raise KeyError(f'no task {task_id}')

def log_session(summary, follow_ups=None):
    summary = str(summary).strip()
    if not summary:
        raise ValueError('session summary is empty')
    with _tracker_lock:
        sessions = _tracker_load(_sessions_file(), [])
        entry = {'date': _tracker_now(), 'summary': summary, 'follow_ups': list(follow_ups or [])}
        sessions.append(entry); _tracker_save(_sessions_file(), sessions)
        return entry

def patch_task(task_id, **fields):
    return _patch_task(task_id, **fields)

def task_event(task_id, text, now=None, nxt=None):
    return _event(task_id, text, now=now, nxt=nxt)

def pending():
    return [t for t in list_tasks() if t.get('status') != 'done']




def _patch_task(task_id, **fields):
    with _tracker_lock:
        tasks = _tracker_load(_tasks_file(), [])
        for t in tasks:
            if t.get('id') == task_id:
                t.update(fields); t['updated'] = _tracker_now()
                _tracker_save(_tasks_file(), tasks)
                return t
    return None


def dispatch_unfinished(agent_factory, max_concurrent=2, retries=2, only_ids=None):
    """Give each unfinished task to a Task Agent to finish it.

    agent_factory(task) -> fresh agent with .run(prompt) and .messages.
    Status tracked (open -> in-progress -> done), result recorded on
    the task, one retry on failure, then escalated back to open with
    the failure noted. Max concurrent agents respected.
    """
    import concurrent.futures
    todo = [t for t in pending() if only_ids is None or t['id'] in only_ids]
    if not todo:
        return 'Task dispatch: no unfinished tasks.'
    max_concurrent = max(1, min(4, int(max_concurrent)))

    def work(task):
        name = 'task-' + task['id']
        last_error = ''
        from agent import live_agent_start, live_agent_update, live_emit
        live_id = None  # started after factory: agent memory_path owns the result
        for attempt in range(1, retries + 2):
            _patch_task(task['id'], status='in-progress', assigned=name,
                        attempts=attempt)
            _event(task['id'], f'Attempt {attempt}: Task Agent {name} working (shared MEMORY.md)',
                   now=f'Task Agent {name} working (attempt {attempt})',
                   nxt='Proof-check result, then done or retry')
            try:
                agent = agent_factory(task)  # same memory_path as main EVO
                if live_id is None:
                    live_id = live_agent_start(
                        name, task['title'], source='task',
                        memory_path=getattr(agent, 'memory_path', None))
                agent.emit = live_emit(live_id)
                agent.run('Finish this task: ' + task['title']
                          + '\nIf it asks a question or an exact/short answer, just give that answer. '
                          'If it asks for work, do it and say plainly what you changed and what the check showed. '
                          'Your result goes back to EVO.')
                final = [m.get('content', '') for m in agent.messages
                         if m.get('role') == 'assistant' and m.get('content')]
                result = (final[-1] if final else '').strip()
                ok, why = proof_check(result, task['title'])
                if not ok:
                    raise RuntimeError('proof check failed: ' + why)
                _patch_task(task['id'], status='done', assigned=name,
                            result=result[:1000], attempts=attempt)
                _event(task['id'], 'Proof check passed, task done',
                       now='Done, proof checked', nxt='Result back with EVO')
                live_agent_update(live_id, status='done', activity='Done.',
                                  result=result)
                return f"✓ {task['id']} done by {name}: {result[:120]}"
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'[:300]
        _patch_task(task['id'], status='open', assigned=name,
                    result='ESCALATED after retries: ' + last_error,
                    attempts=retries + 1)
        _event(task['id'], 'Escalated after retries: ' + last_error[:200],
               now='Escalated, needs Bat/EVO', nxt='Respawn or fix blocker, then retry')
        live_agent_update(live_id, status='error',
                          activity='Escalated after retries.',
                          result='ESCALATED after retries: ' + last_error)
        return f"✗ {task['id']} escalated to Bat: {last_error[:120]}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_concurrent) as pool:
        lines = list(pool.map(work, todo))
    done = sum(1 for l in lines if l.startswith('✓'))
    return f'{done}/{len(todo)} finished by Task Agents (saved to MEMORY.md).\n' + '\n'.join(lines)

# ===== Task Agents: EVO tracks unfinished work =====
import re as _re
_PROOF = _re.compile(r'(verified|exit code: 0|\u2713|test(s)? (pass|ok)|doctor|health|https?://|\b(active|running|healthy|passed|passes)\b|'
                     r'background task [0-9a-f]{8}|screenshot|'
                     r'[\w./-]+\.(py|md|json|txt|pdf|png|html)\b|\b\d+(\.\d+)?\s*(tools|files|lines|bytes|%)\b)', _re.I)
def proof_check(result, task=''):
    """Work claims need evidence; a plain answer is the deliverable.

    Demanding test/file/URL proof for every result failed exact
    and short answers ("Reply with exactly: background-ok" ->
    "result too short", retried three times, escalated) and
    pushed the model into tool tours to manufacture proof.
    Proof is required when the task asked for work to be done or
    checked; when it asked a question or for an exact/short
    answer, a non-empty answer that does not report failure is
    done. No task given keeps the old strict behaviour."""
    text=str(result or '').strip()
    if not text: return False,'empty result'
    if _re.match(r'(error|escalated|blocked|failed)\b', text, _re.I):
        return False,'result reports failure'
    ask=str(task or '')
    exact=bool(_re.search(r'\b(reply|answer|say|respond)\b[^.\n]{0,30}\bexactly\b', ask, _re.I))
    work=bool(_re.search(
        r'\b(create|write|edit|fix|build|run|test|check|count|audit|'
        r'file|files|script|code|install|delete|move|copy|download|'
        r'send|search|research|find|list|status|verify|update|change|'
        r'make|generate|deploy|restart|backup|clean|repair|inspect|'
        r'read|open|browse|look up)\b', ask, _re.I))
    if ask and (exact or not work):
        return True,'answer is the deliverable'
    if len(text)<20 and not _PROOF.search(text):
        return False,'result too short to prove the work'
    if _re.search(r'\b(no proof|without proof|could not|failed|blocked|not done|unable)\b',text,_re.I) and not _re.search(r'(exit code: 0|\u2713|verified|https?://|pass)',text,_re.I):
        return False,'result reports failure without proof'
    if not _PROOF.search(text) and not _re.search(r'\b\d+(\.\d+)?\b', text):
        return False,'no proof in result (need test/exit/file/count/URL evidence)'
    return True,'proof present'
def _event(task_id, text, now=None, nxt=None):
    with _tracker_lock:
        tasks=_tracker_load(_tasks_file(),[])
        for t in tasks:
            if t.get('id')==task_id:
                t.setdefault('timeline',[]).append({'ts':_tracker_now(),'text':str(text)[:300]})
                t['timeline']=t['timeline'][-60:]
                if now: t['now']=now
                if nxt: t['next']=nxt
                t['updated']=_tracker_now(); _tracker_save(_tasks_file(),tasks); return t
    return None
def agent_health():
    """Track Task Agents: working / stale / error, from Agent Tasks."""
    try:
        from agent import live_agents
        rows=live_agents()
    except Exception:
        rows=[]
    return {'working':[r for r in rows if r.get('status')=='working'],
            'error':[r for r in rows if r.get('status') in ('error','stopped')],
            'done':[r for r in rows if r.get('status')=='done']}
class TaskAgent:
    """EVO tracks unfinished tasks, Task Agents finish them,
    proof-checks results, retries, escalates. EVO stays free:
    run() blocks only its own thread; start() runs in background."""
    def __init__(self, agent_factory, max_concurrent=2, retries=2):
        self.factory=agent_factory; self.max_concurrent=max_concurrent; self.retries=retries
    def status(self):
        todo=pending(); health=agent_health()
        lines=[f"{len(todo)} unfinished task(s), "
               f"{len(health['working'])} Task Agent(s) working, {len(health['error'])} stopped/error."]
        for t in todo:
            lines.append(f"- {t['id']} [{t.get('status')}] {t['title']} | Now: {t.get('now','?')} | Next: {t.get('next','?')}")
        for r in health['error'][:5]:
            lines.append(f"- Task Agent {r.get('name')} stopped: {str(r.get('result') or r.get('activity'))[:120]}")
        return '\n'.join(lines)
    def run(self):
        health=agent_health()
        note=''
        if health['error']:
            note=f" ({len(health['error'])} stopped Task Agent(s); tasks stay open)"
        return dispatch_unfinished(self.factory,max_concurrent=self.max_concurrent,
                                   retries=self.retries)+note
    def start(self):
        t=threading.Thread(target=self.run,name='task-agent',daemon=True); t.start(); return t
def task_agent_run(agent_factory, max_concurrent=2):
    return TaskAgent(agent_factory,max_concurrent=max_concurrent).run()
def task_agent_status():
    return TaskAgent(None).status()
