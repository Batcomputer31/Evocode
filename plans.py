"""EVO plans: tracker tasks, scheduler, background queue, goals, skills."""
import datetime, json, os, re, threading, time
import tempfile, uuid as _uuid
from pathlib import Path

from memory import (_EVO_BASE, _store_lock, _store, _json_load, _json_save,
                    _sched_file, _goals_file, _skills_dir, _now)

# ---------- tracker/scheduler/goals: the newer core tools ----------
# ===== TRACKER (folded in): tasks + sessions, atomic JSON, corrupt-file backup =====
import uuid as _tracker_uuid

def notify(args):
    import system as _system
    return _system.notify(args)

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


# ===== SCHEDULER + GOALS + SKILLS + SYSTEM + DOCTOR (own code, stdlib) =====
def _parse_every(s):
    m = re.fullmatch(r'\s*(\d+)\s*(s|sec|secs|m|min|mins|h|hr|hrs|d|day|days)?\s*', str(s or ''), re.I)
    if not m:
        raise ValueError('every must look like 30s, 15m, 2h or 1d')
    n, unit = int(m.group(1)), (m.group(2) or 'm').lower()
    secs = n * {'s': 1, 'sec': 1, 'secs': 1, 'm': 60, 'min': 60, 'mins': 60,
                'h': 3600, 'hr': 3600, 'hrs': 3600, 'd': 86400, 'day': 86400, 'days': 86400}[unit]
    if secs < 10:
        raise ValueError('interval must be at least 10 seconds')
    return secs

def _next_at(at, now):
    at = str(at).strip()
    m = re.fullmatch(r'(\d{1,2}):(\d{2})', at)
    if m:
        nxt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        return nxt if nxt > now else nxt + datetime.timedelta(days=1)
    try:
        nxt = datetime.datetime.fromisoformat(at)
    except ValueError:
        raise ValueError('at must be HH:MM or an ISO datetime')
    return nxt.replace(tzinfo=now.tzinfo) if nxt.tzinfo is None else nxt

def schedule_add(args):
    prompt = args['prompt'].strip()
    if not prompt:
        raise ValueError('prompt must not be empty')
    every = _parse_every(args['every']) if args.get('every', '').strip() else None
    at = args.get('at', '').strip() or None
    if not every and not at and not (args.get('watch') or '').strip():
        raise ValueError('give every (e.g. 2h), at (e.g. 09:00), and/or watch (file path)')
    now = _now()
    nxt = _next_at(at, now) if at else (now + datetime.timedelta(seconds=every) if every else now + datetime.timedelta(days=3650))
    item = {'id': _uuid.uuid4().hex[:8], 'name': (args.get('name') or prompt[:40]).strip(),
            'prompt': prompt, 'every_seconds': every, 'at': at,
            'next_run': nxt.isoformat(timespec='seconds'), 'last_run': None,
            'last_result': '', 'enabled': True, 'created': now.isoformat(timespec='seconds'),
            'watch': (args.get('watch') or '').strip(), 'watch_mtime': None}
    with _store_lock:
        items = _json_load(_sched_file()); items.append(item); _json_save(_sched_file(), items)
    return f"Scheduled {item['id']} '{item['name']}' next {item['next_run']}" + (f" every {every}s" if every else '')

def schedule_list():
    items = _json_load(_sched_file())
    if not items:
        return '(no schedules)'
    return '\n'.join(f"{i['id']} | {'on' if i.get('enabled') else 'off'} | next {i.get('next_run')} | "
                      f"{('every ' + str(i['every_seconds']) + 's ') if i.get('every_seconds') else ''}{i.get('name','')} :: {i.get('prompt','')[:80]}"
                      for i in items)

def schedule_cancel(sid):
    with _store_lock:
        items = _json_load(_sched_file())
        keep = [] if sid == 'all' else [i for i in items if i.get('id') != sid]
        if len(keep) == len(items):
            return f'No schedule {sid}.'
        _json_save(_sched_file(), keep)
    return f'Cancelled {len(items) - len(keep)} schedule(s).'

def run_due_schedules(run_prompt, emit=None):
    """Run every due schedule once via run_prompt(prompt)->text. Logs + reschedules."""
    now, lines = _now(), []
    with _store_lock:
        items = _json_load(_sched_file())
        due = [i for i in items if i.get('enabled') and i.get('next_run')
               and datetime.datetime.fromisoformat(i['next_run']) <= now]
        for i in items:
            if i.get('enabled') and i.get('watch') and i not in due:
                try:
                    mtime = Path(i['watch']).expanduser().stat().st_mtime
                except OSError:
                    continue
                if i.get('watch_mtime') is None:
                    i['watch_mtime'] = mtime; _json_save(_sched_file(), items)
                elif mtime != i['watch_mtime']:
                    i['watch_mtime'] = mtime; _json_save(_sched_file(), items); due.append(i)
    for item in due:
        try:
            result = str(run_prompt(item['prompt']) or '(no result)')
            ok = True
        except Exception as e:
            result, ok = f'Error: {e}', False
        stamp = _now()
        with _store_lock:
            items = _json_load(_sched_file())
            for i in items:
                if i.get('id') == item['id']:
                    i['last_run'] = stamp.isoformat(timespec='seconds')
                    i['last_result'] = result[:500]
                    if i.get('every_seconds'):
                        i['next_run'] = (stamp + datetime.timedelta(seconds=i['every_seconds'])).isoformat(timespec='seconds')
                    elif i.get('at') and re.fullmatch(r'\d{1,2}:\d{2}', i['at']):
                        i['next_run'] = _next_at(i['at'], stamp).isoformat(timespec='seconds')
                    elif i.get('watch'):
                        i['enabled'] = True  # file-watch keeps watching
                        i['next_run'] = (stamp + datetime.timedelta(days=3650)).isoformat(timespec='seconds')
                    else:
                        i['enabled'] = False
            _json_save(_sched_file(), items)
        line = f"[schedule {item['id']} {item.get('name','')}] {'✓' if ok else '✗'} {result.splitlines()[0][:160] if result else ''}"
        lines.append(line)
        try:
            log = _store('EVO_SCHEDULE_LOG', _EVO_BASE / 'data' / 'schedule.log')
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open('a', encoding='utf-8') as f:
                f.write(f"{stamp.isoformat(timespec='seconds')} {line}\n{result[:2000]}\n---\n")
        except OSError:
            pass
        if emit:
            emit(line)
        try:
            notify({'title': 'EVO schedule done', 'body': line[:200]})
        except Exception:
            pass
    return lines

# ---------- background daemon queue ----------
def _bg_file(): return _store('EVO_BACKGROUND_FILE', _EVO_BASE / 'data' / 'background.json')
def _bg_log_file(): return _store('EVO_BACKGROUND_LOG', _EVO_BASE / 'data' / 'background.log')

def bg_enqueue(args, workspace=''):
    prompt = str(args.get('prompt', '')).strip()
    if not prompt:
        raise ValueError('prompt must not be empty')
    item = {'id': _uuid.uuid4().hex[:8], 'name': (args.get('name') or prompt[:40]).strip(),
            'prompt': prompt, 'yes': str(args.get('yes', '')).strip() in ('1', 'true', 'yes'),
            'workspace': str(workspace or ''), 'status': 'queued',
            'created': _now().isoformat(timespec='seconds'), 'started': None,
            'finished': None, 'result': ''}
    with _store_lock:
        items = _json_load(_bg_file()); items.append(item); _json_save(_bg_file(), items)
    return f"Queued background task {item['id']} '{item['name']}' (writes {'pre-approved' if item['yes'] else 'denied'}; daemon: evo --daemon)"

def bg_list():
    items = _json_load(_bg_file())
    if not items:
        return '(no background tasks)'
    return '\n'.join(f"{i['id']} | {i.get('status')} | {i.get('created')} | {i.get('name','')} :: {i.get('prompt','')[:80]}"
                     for i in items[-20:])

def bg_status(bid):
    for i in _json_load(_bg_file()):
        if i.get('id') == bid:
            return (f"{i['id']} {i.get('status')} created {i.get('created')} "
                    f"started {i.get('started')} finished {i.get('finished')}\n"
                    f"task: {i.get('prompt','')[:200]}\nresult: {i.get('result','')[:2000]}")
    return f'No background task {bid}.'

def bg_cancel(bid):
    n = 0
    with _store_lock:
        items = _json_load(_bg_file())
        for i in items:
            if i.get('status') == 'queued' and (bid == 'all' or i.get('id') == bid):
                i['status'] = 'cancelled'; i['finished'] = _now().isoformat(timespec='seconds'); n += 1
        _json_save(_bg_file(), items)
    return f'Cancelled {n} queued background task(s).'

def bg_reset_running():
    """Restart-safe: tasks left 'running' by a dead daemon re-queue."""
    with _store_lock:
        items = _json_load(_bg_file()); changed = False
        for i in items:
            if i.get('status') == 'running':
                i['status'] = 'queued'; i['started'] = None; changed = True
        if changed:
            _json_save(_bg_file(), items)

def run_background_queue(run_task, emit=None):
    """Run every queued task once via run_task(item)->text. Log + notify."""
    lines = []
    while True:
        with _store_lock:
            items = _json_load(_bg_file())
            item = next((i for i in items if i.get('status') == 'queued'), None)
            if item is None:
                return lines
            item['status'] = 'running'; item['started'] = _now().isoformat(timespec='seconds')
            _json_save(_bg_file(), items)
        try:
            result, ok = str(run_task(item) or '(no result)'), True
        except Exception as e:
            result, ok = f'Error: {e}', False
        stamp = _now()
        with _store_lock:
            items = _json_load(_bg_file())
            for i in items:
                if i.get('id') == item['id']:
                    i['status'] = 'done' if ok else 'failed'
                    i['finished'] = stamp.isoformat(timespec='seconds')
                    i['result'] = result[:4000]
            _json_save(_bg_file(), items)
        line = f"[background {item['id']} {item.get('name','')}] {'✓' if ok else '✗'} {result.splitlines()[0][:160] if result else ''}"
        lines.append(line)
        try:
            log = _bg_log_file(); log.parent.mkdir(parents=True, exist_ok=True)
            with log.open('a', encoding='utf-8') as f:
                f.write(f"{stamp.isoformat(timespec='seconds')} {line}\n{result[:4000]}\n---\n")
        except OSError:
            pass
        if emit:
            emit(line)
        try:
            notify({'title': 'EVO background done', 'body': line[:200]})
        except Exception:
            pass




def goal_add(args):
    title = args['title'].strip()
    if not title:
        raise ValueError('title must not be empty')
    item = {'id': _uuid.uuid4().hex[:8], 'title': title, 'detail': args.get('detail', '').strip(),
            'status': 'active', 'created': _now().isoformat(timespec='seconds'),
            'updated': _now().isoformat(timespec='seconds')}
    with _store_lock:
        items = _json_load(_goals_file()); items.append(item); _json_save(_goals_file(), items)
    return f"Goal {item['id']}: {title} (active)"

def goal_list(status=''):
    items = _json_load(_goals_file())
    if status:
        items = [i for i in items if i.get('status') == status]
    if not items:
        return '(no goals)'
    return '\n'.join(f"{i['id']} | {i.get('status')} | {i.get('title')}" + (f" — {i['detail']}" if i.get('detail') else '') for i in items)

def goal_update(args):
    status = args['status'].strip().lower()
    if status not in ('active', 'done', 'paused'):
        raise ValueError('status must be active, done or paused')
    with _store_lock:
        items = _json_load(_goals_file())
        for i in items:
            if i.get('id') == args['id'].strip():
                i['status'] = status
                if args.get('detail', '').strip():
                    i['detail'] = args['detail'].strip()
                i['updated'] = _now().isoformat(timespec='seconds')
                _json_save(_goals_file(), items)
                return f"Goal {i['id']}: {i['title']} ({status})"
    return f"No goal {args['id']}."

def goals_summary():
    active = [i for i in _json_load(_goals_file()) if i.get('status') == 'active']
    if not active:
        return ''
    return '\nActive goals (keep in mind, update with goal_update/goal_done):\n' + '\n'.join(
        f"- [{i['id']}] {i['title']}" + (f" — {i['detail']}" if i.get('detail') else '') for i in active[:20])

def _skill_slug(name):
    slug = re.sub(r'[^a-z0-9_-]+', '-', str(name).strip().lower()).strip('-')
    if not slug:
        raise ValueError('skill name must contain letters or numbers')
    return slug

def skill_save(args):
    slug = _skill_slug(args['name'])
    body = args['instructions'].strip()
    if not body:
        raise ValueError('instructions must not be empty')
    d = _skills_dir(); d.mkdir(parents=True, exist_ok=True)
    (d / f'{slug}.md').write_text(f"# {args['name'].strip()}\n\n{body}\n", encoding='utf-8')
    return f'Skill saved: {slug} ({len(body)} chars). Run with skill_run.'

def skill_list():
    d = _skills_dir()
    names = sorted(p.stem for p in d.glob('*.md')) if d.is_dir() else []
    return '\n'.join(names) if names else '(no skills yet — save one with skill_save)'

def skill_run(args):
    slug = _skill_slug(args['name'])
    path = _skills_dir() / f'{slug}.md'
    if not path.is_file():
        return f'No skill {slug}. Available: ' + skill_list().replace(chr(10), ', ')
    text = path.read_text(encoding='utf-8')[:12000]
    task = args.get('task', '').strip()
    return (f'Follow this playbook now{" for: " + task if task else ""}. '
            'Tool actions still need approval; report proof at the end.\n\n' + text)


# ===== daemon: background queue + schedules + caretaker interval =====
def install_daemon(base):
    import shutil as _sh, subprocess as _sp
    unit_dir = Path.home() / '.config' / 'systemd' / 'user'
    unit_dir.mkdir(parents=True, exist_ok=True)
    evo_bin = _sh.which('evo') or str(Path.home() / '.local' / 'bin' / 'evo')
    unit = unit_dir / 'evo.service'
    unit.write_text(
        '[Unit]\nDescription=EVO background daemon\nAfter=network.target\n\n'
        '[Service]\nType=simple\n'
        f'ExecStart={evo_bin} --daemon\nWorkingDirectory={base}\n'
        'Restart=on-failure\nRestartSec=5\n\n'
        '[Install]\nWantedBy=default.target\n', encoding='utf-8')
    print(f'Wrote {unit}')
    if _sh.which('systemctl'):
        for cmd in (['systemctl', '--user', 'daemon-reload'],
                    ['systemctl', '--user', 'enable', '--now', 'evo.service']):
            r = _sp.run(cmd, capture_output=True, text=True, timeout=30)
            print(' '.join(cmd), '->', r.returncode,
                  (r.stdout + r.stderr).strip()[:200])
        r = _sp.run(['systemctl', '--user', 'is-active', 'evo.service'],
                    capture_output=True, text=True, timeout=30)
        print('evo.service:', r.stdout.strip() or r.stderr.strip())
    else:
        print('systemctl not available; unit written, enable it manually.')
    return 0
def run_daemon(args, agent, run_scheduled, safe):
    import fcntl, time as _time
    from brain import Agent
    from security import make_approve
    lock_path = _EVO_BASE / 'data' / 'daemon.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_f = lock_path.open('a+')
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('EVO daemon already running (lock held).'); return 1
    lock_f.write(str(os.getpid())); lock_f.flush()
    bg_reset_running()
    def _run_bg(item):
        child = Agent(item.get('workspace') or args.workspace,
                      make_approve(bool(item.get('yes')) or args.yes),
                      lambda kind, value: None, model=args.model,
                      memory_path=args.memory, base_url=args.base_url)
        child.run(item['prompt'])
        final = [m.get('content', '') for m in child.messages
                 if m.get('role') == 'assistant' and m.get('content')]
        return final[-1] if final else '(no result)'
    print(f"EVO daemon {'once' if args.daemon_once else 'running'} (pid {os.getpid()}); "
          'queued tasks + due schedules; writes denied unless task pre-approved.', flush=True)
    try:
        while True:
            for line in run_background_queue(_run_bg):
                print(safe(line), flush=True)
            for line in run_due_schedules(run_scheduled):
                print(safe(line), flush=True)
            # caretaker pass on interval (default 24h, EVO_CARETAKER_HOURS)
            try:
                import json as _json, time as _t
                _state_f = _EVO_BASE / 'data' / 'caretaker.json'
                _state = _json.loads(_state_f.read_text()) if _state_f.is_file() else {}
                _every = float(os.environ.get('EVO_CARETAKER_HOURS', '24')) * 3600
                if _t.time() - float(_state.get('last', 0)) >= _every:
                    from orchestrator import Caretaker as _Caretaker
                    print(safe(_Caretaker(agent).run(dry_run=False)), flush=True)  # daemon caretaker fixes safe issues
                    _state_f.write_text(_json.dumps({'last': _t.time()}))
            except Exception:
                pass  # caretaker must never kill the daemon
            if args.daemon_once:
                return 0
            _time.sleep(2)
    except KeyboardInterrupt:
        print('EVO daemon stopped.'); return 0
