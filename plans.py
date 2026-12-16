"""EVO plans: scheduler, background queue, goals, skills, daemon.
Task tracking lives in task_manager.py."""
import datetime, json, os, re, threading, time
import tempfile, uuid as _uuid
from pathlib import Path

from memory import (_EVO_BASE, _store_lock, _store, _json_load, _json_save,
                    _sched_file, _goals_file, _skills_dir, _now)

# ---------- tracker/scheduler/goals: the newer core tools ----------
def notify(args):
    import system as _system
    return _system.notify(args)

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
# One path for every background job: queue item + tracker task +
# Agent Tasks thread, proof-checked with retry, then escalated.
def _bg_file(): return _store('EVO_BACKGROUND_FILE', _EVO_BASE / 'data' / 'background.json')
def _bg_log_file(): return _store('EVO_BACKGROUND_LOG', _EVO_BASE / 'data' / 'background.log')

def _bg_event(item, text, now=None, nxt=None):
    item.setdefault('timeline', []).append(
        {'ts': _now().isoformat(timespec='seconds'), 'text': str(text)[:300]})
    item['timeline'] = item['timeline'][-60:]
    if now: item['now'] = now
    if nxt: item['next'] = nxt
    if item.get('task_id'):
        try:
            import task_manager as _tm
            _tm.task_event(item['task_id'], text, now=now, nxt=nxt)
        except Exception:
            pass

def _ensure_daemon(workspace=''):
    """Start daemon-once if no daemon holds the lock. Queue must run
    until finished even if Bat never started evo --daemon himself."""
    if os.environ.get('EVO_BG_NO_SPAWN') == '1':
        return 'spawn disabled'
    try:
        import fcntl, subprocess, sys
        lock_path = _EVO_BASE / 'data' / 'daemon.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a+') as lock_f:
            try:
                fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return 'daemon already running'
            fcntl.flock(lock_f, fcntl.LOCK_UN)
        cmd = [sys.executable, str(_EVO_BASE / 'shell.py'), '--daemon-once']
        if workspace:
            cmd += ['-C', str(workspace)]
        subprocess.Popen(cmd, cwd=str(_EVO_BASE), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return 'daemon started'
    except Exception as e:
        return f'daemon start failed: {type(e).__name__}'

def bg_enqueue(args, workspace=''):
    prompt = str(args.get('prompt', '')).strip()
    if not prompt:
        raise ValueError('prompt must not be empty')
    task_id = str(args.get('task_id') or '').strip()
    with _store_lock:
        items = _json_load(_bg_file())
        for i in items:  # anti-loop: same job already queued/running
            if i.get('status') in ('queued', 'running') and \
                    ' '.join(str(i.get('prompt', '')).split()).lower() == \
                    ' '.join(prompt.split()).lower():
                return (f"Background task {i['id']} already {i['status']} "
                        f"(task {i.get('task_id') or '-'}); not queued twice.")
        item = {'id': _uuid.uuid4().hex[:8],
                'name': (args.get('name') or prompt[:40]).strip(),
                'prompt': prompt,
                'yes': str(args.get('yes', '')).strip() in ('1', 'true', 'yes'),
                'workspace': str(workspace or ''), 'status': 'queued',
                'created': _now().isoformat(timespec='seconds'),
                'started': None, 'finished': None, 'result': '',
                'attempts': 0, 'task_id': task_id,
                'now': 'Queued for background agent',
                'next': 'Daemon agent runs it until proof-checked done',
                'timeline': []}
        _bg_event(item, 'Queued in background', now=item['now'], nxt=item['next'])
        items.append(item); _json_save(_bg_file(), items[-100:])
    if not task_id:
        try:
            import task_manager as _tm
            task = _tm.add_task(prompt[:300], tags=['background'])
            task_id = task['id']
            with _store_lock:
                items = _json_load(_bg_file())
                for i in items:
                    if i.get('id') == item['id']:
                        i['task_id'] = task_id
                _json_save(_bg_file(), items)
            _tm.task_event(task_id, f"Background task {item['id']} queued",
                           now='Queued for background agent',
                           nxt='Daemon agent runs it until proof-checked done')
        except Exception:
            pass
    daemon = _ensure_daemon(workspace)
    return (f"Queued background task {item['id']} '{item['name']}' "
            f"(task {task_id or '-'}; writes "
            f"{'pre-approved' if item['yes'] else 'denied'}; {daemon}; "
            f"watch it under Agent Tasks)")

def bg_list():
    items = _json_load(_bg_file())
    if not items:
        return '(no background tasks)'
    return '\n'.join(
        f"{i['id']} | {i.get('status')} | task {i.get('task_id') or '-'} | "
        f"Now: {i.get('now', '?')} | Next: {i.get('next', '?')} | "
        f"{i.get('name','')} :: {i.get('prompt','')[:80]}"
        for i in items[-20:])

def bg_status(bid):
    for i in _json_load(_bg_file()):
        if i.get('id') == bid:
            timeline = '\n'.join(
                f"- {e.get('ts')} {e.get('text')}"
                for e in (i.get('timeline') or [])[-12:])
            return (f"{i['id']} {i.get('status')} task {i.get('task_id') or '-'} "
                    f"attempts {i.get('attempts', 0)} created {i.get('created')} "
                    f"started {i.get('started')} finished {i.get('finished')}\n"
                    f"Now: {i.get('now', '?')}\nNext: {i.get('next', '?')}\n"
                    f"task: {i.get('prompt','')[:200]}\n"
                    f"timeline:\n{timeline}\nresult: {i.get('result','')[:2000]}")
    return f'No background task {bid}.'

def bg_cancel(bid):
    n = 0
    with _store_lock:
        items = _json_load(_bg_file())
        for i in items:
            if i.get('status') == 'queued' and (bid == 'all' or i.get('id') == bid):
                i['status'] = 'cancelled'
                i['finished'] = _now().isoformat(timespec='seconds')
                _bg_event(i, 'Cancelled while queued', now='Cancelled',
                          nxt='Requeue if still needed')
                n += 1
        _json_save(_bg_file(), items)
    return f'Cancelled {n} queued background task(s).'

def bg_reset_running():
    """Restart-safe: tasks left 'running' by a dead daemon re-queue."""
    with _store_lock:
        items = _json_load(_bg_file()); changed = False
        for i in items:
            if i.get('status') == 'running':
                i['status'] = 'queued'; i['started'] = None; changed = True
                _bg_event(i, 'Daemon restarted; task re-queued',
                          now='Re-queued after daemon restart',
                          nxt='Background agent resumes it')
        if changed:
            _json_save(_bg_file(), items)

def _bg_save(item):
    with _store_lock:
        items = _json_load(_bg_file())
        for i in items:
            if i.get('id') == item['id']:
                i.update(item)
        _json_save(_bg_file(), items[-100:])

def run_background_queue(run_task, emit=None, retries=1):
    """Run queued tasks until proof-checked done. Retry once on
    error/no-proof, then escalate (task stays open, Agent Tasks shows
    Now/Next + timeline)."""
    import task_manager as _tm
    lines = []
    while True:
        with _store_lock:
            items = _json_load(_bg_file())
            item = next((i for i in items if i.get('status') == 'queued'), None)
            if item is None:
                return lines
            item['status'] = 'running'
            item['started'] = _now().isoformat(timespec='seconds')
            _json_save(_bg_file(), items)
        live_id = ''
        try:
            from agent import live_agent_start
            live_id = live_agent_start('background-' + item['id'],
                                       item['prompt'], source='background')
        except Exception:
            pass
        item['agent_id'] = live_id
        result, ok, last_error = '', False, ''
        for attempt in range(1, retries + 2):
            item['attempts'] = attempt
            _bg_event(item, f'Attempt {attempt}: background agent working',
                      now=f'Background agent working (attempt {attempt})',
                      nxt='Proof-check result, then done or retry')
            _bg_save(item)
            if item.get('task_id'):
                _tm.patch_task(item['task_id'], status='in-progress',
                               assigned='background-' + item['id'],
                               attempts=attempt)
            try:
                from agent import live_agent_update
                live_agent_update(live_id, activity=f'Working (attempt {attempt})…')
            except Exception:
                pass
            run_item = dict(item)
            if attempt > 1:
                run_item['prompt'] = (
                    item['prompt'] + '\n\nPrevious attempt did not pass proof '
                    f'check ({last_error}). Fix that, finish the job, and '
                    'report outcome WITH proof (test/exit code/file/count/URL).')
            try:
                result = str(run_task(run_item) or '(no result)')
                ok, why = _tm.proof_check(result)
                if not ok:
                    raise RuntimeError('proof check failed: ' + why)
                break
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'[:300]
                result = 'Error: ' + last_error
        stamp = _now()
        item['status'] = 'done' if ok else 'failed'
        item['finished'] = stamp.isoformat(timespec='seconds')
        item['result'] = result[:4000]
        if ok:
            _bg_event(item, 'Proof check passed, background task done',
                      now='Done, proof checked',
                      nxt='Result back with orchestrator')
            if item.get('task_id'):
                _tm.patch_task(item['task_id'], status='done',
                               assigned='background-' + item['id'],
                               result=result[:1000],
                               attempts=item['attempts'])
        else:
            _bg_event(item, 'Escalated after retries: ' + last_error[:200],
                      now='Escalated, needs Bat/orchestrator',
                      nxt='Fix blocker, then requeue')
            if item.get('task_id'):
                _tm.patch_task(item['task_id'], status='open',
                               assigned='background-' + item['id'],
                               result='ESCALATED after retries: ' + last_error,
                               attempts=item['attempts'])
        _bg_save(item)
        try:
            from agent import live_agent_update
            live_agent_update(
                live_id, status='done' if ok else 'error',
                activity='Done.' if ok else 'Escalated after retries.',
                result=result)
        except Exception:
            pass
        line = (f"[background {item['id']} {item.get('name','')}] "
                f"{'✓' if ok else '✗'} "
                f"{result.splitlines()[0][:160] if result else ''}")
        lines.append(line)
        try:
            log = _bg_log_file(); log.parent.mkdir(parents=True, exist_ok=True)
            with log.open('a', encoding='utf-8') as f:
                f.write(f"{stamp.isoformat(timespec='seconds')} {line}\n"
                        f"{result[:4000]}\n---\n")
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
        from agent import live_emit
        child = Agent(item.get('workspace') or args.workspace,
                      make_approve(bool(item.get('yes')) or args.yes),
                      live_emit(item.get('agent_id') or ''), model=args.model,
                      memory_path=args.memory, base_url=args.base_url,
                      depth=1)
        child.run(
            'BACKGROUND TASK — run until finished. Execute with tools now; '
            'do not narrate checking, do not state-check and ask what next, '
            'and do not ask for clarification when the task is actionable. '
            'Do not queue another background task for this same job. '
            'You share main EVO memory. Finish to the highest standard and '
            'report outcome WITH proof (test/exit code/file/count/URL '
            'evidence) or it does not count as done.\n\nTask:\n'
            + item['prompt'])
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
