"""Task Agents + context budget: EVO spawns Task Agents, handoff before context chokes."""

class ApprovalDenied(str):
    pass

ACTION_DENIED = ApprovalDenied('Denied by user. Do not retry this action or bypass the denial.')
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
import urllib.error
import urllib.request



# ===== context budget: token-aware fit, summary, handoff threshold =====
def _cap(text, limit):
    if len(text) <= limit:
        return text
    head, tail = limit * 2 // 3, limit // 3
    return text[:head] + f"\n[... {len(text)-head-tail} chars trimmed ...]\n" + text[-tail:]

def _size(m):
    c = m.get("content")
    return len(c) if isinstance(c, str) else len(str(c or "")) + len(str(m.get("tool_calls") or ""))

def estimate_tokens(text) -> int:
    """Conservative token estimate (code/JSON ~3.2 chars/token)."""
    if not isinstance(text, str):
        text = str(text or '')
    return max(1, int(len(text) / 3.2) + 1) if text else 0

def _msg_tokens(m) -> int:
    return estimate_tokens(m.get('content')) + estimate_tokens(m.get('tool_calls')) + 8

_TOOLS_TOKENS = {}

def tools_tokens(messages=None, guest=False) -> int:
    """Tokens for the tool schemas actually sent to the model.

    Round 13: budget math counted every registered schema while
    _chat_once sent only the routed core set, inflating context by
    thousands of tokens and triggering fresh-agent handoffs (and
    early summarising) on ordinary audits. Count what is sent:
    the routed set for these messages, all schemas when no
    messages are given (conservative floor for unknown endpoints).
    """
    import brain as _brain
    tools = (_brain._routed_tools(messages, guest=guest)
             if messages else _brain._wire_tools())
    key = tuple(t['function']['name'] for t in tools)
    if key not in _TOOLS_TOKENS:
        _TOOLS_TOKENS[key] = estimate_tokens(json.dumps(tools))
    return _TOOLS_TOKENS[key]

_BUDGET_CACHE = {}

def context_budget(base_url='', api_key='') -> int:
    """Total model context tokens: env override, llama.cpp /props probe,
    else a conservative 16384 for unknown endpoints."""
    env = os.environ.get('EVO_CONTEXT_TOKENS', '').strip()
    if env.isdigit() and int(env) >= 4096:
        return int(env)
    key = (base_url, bool(api_key))
    if key in _BUDGET_CACHE:
        return _BUDGET_CACHE[key]
    budget = max(16384, tools_tokens() + 12000)  # fixed system+tools must fit
    try:
        root = base_url.rstrip('/').removesuffix('/v1')
        req = urllib.request.Request(root + '/props', headers={
            'Authorization': 'Bearer ' + api_key} if api_key else {})
        with urllib.request.urlopen(req, timeout=2) as r:
            data = json.loads(r.read(65536))
        n = int(data.get('default_generation_settings', {}).get('n_ctx') or 0)
        if n >= 4096:
            budget = n
    except Exception:
        pass
    if budget > max(16384, tools_tokens() + 12000):  # cache real probe only
        _BUDGET_CACHE[key] = budget
    return budget

def summarize_messages(messages, limit_chars=6000) -> str:
    """Extractive compact summary: asks, conclusions, tools, files. No model
    call, so it can never itself blow the context."""
    lines, files = [], []
    for m in messages:
        role, content = m.get('role'), m.get('content')
        if m.get('tool_calls'):
            for call in m['tool_calls']:
                fn = call.get('function', {})
                lines.append(f"- tool {fn.get('name','?')}({str(fn.get('arguments',''))[:160]})")
        if not isinstance(content, str) or not content.strip():
            continue
        text = ' '.join(content.split())
        if role == 'user' and not text.startswith('[compacted context'):
            lines.append('- Bat asked: ' + text[:300])
        elif role == 'assistant':
            lines.append('- EVO said: ' + text[:300])
        elif role == 'tool':
            lines.append('- tool result: ' + text[:220])
        for f in re.findall(r'(?:~|/)[\w./-]+\.(?:py|md|json|txt|toml|yaml|yml|sh)\b', content):
            if f not in files:
                files.append(f)
    if files:
        lines.append('- files touched/seen: ' + ', '.join(files[:20]))
    out = '[compacted context summary — older turns summarized, recent turns follow verbatim]\n' + '\n'.join(lines)
    return _cap(out, limit_chars)

def _clean_head(kept):
    while kept and kept[0].get('role') == 'tool':
        kept.pop(0)
    while kept and kept[0].get('tool_calls'):
        kept.pop(0)
        while kept and kept[0].get('role') == 'tool':
            kept.pop(0)
    return kept

def _fit(messages, usable_tokens, per_message_chars=8000):
    """Token-budget fit. Returns (payload, summary_msg_or_None, recent_kept).
    System + latest kept; older turns summarized, not dropped blindly;
    tool results head/tail capped."""
    msgs = []
    for m in messages:
        m = dict(m)
        if isinstance(m.get('content'), str):
            cap = (min(30000, max(6000, int(usable_tokens * 1.44)))  # system ~25k chars; head/tail cap bust prompt cache
                   if m.get('role') == 'system' else
                   4800 if m.get('role') == 'tool' else per_message_chars)
            m['content'] = _cap(m['content'], cap)
        msgs.append(m)
    if sum(_msg_tokens(m) for m in msgs) <= usable_tokens or len(msgs) <= 2:
        return msgs, None, msgs[1:] if msgs and msgs[0].get('role') == 'system' else msgs
    head = msgs[:1] if msgs[0].get('role') == 'system' else []
    rest = msgs[len(head):]
    head_tokens = sum(_msg_tokens(m) for m in head)
    recent_budget = max(800, int((usable_tokens - head_tokens) * 0.62))
    kept, total = [], 0
    for m in reversed(rest):
        t = _msg_tokens(m)
        if kept and total + t > recent_budget:
            break
        kept.append(m); total += t
    kept.reverse()
    older = rest[:len(rest) - len(kept)]
    kept = _clean_head(kept)
    summary = None
    if older:
        room = usable_tokens - head_tokens - sum(_msg_tokens(m) for m in kept)
        if room > 200:
            summary = {'role': 'user', 'content': summarize_messages(
                older, limit_chars=int(min(room, 1800) * 3.2))}
    payload = head + ([summary] if summary else []) + kept
    # last resort: shrink non-system contents until it fits
    while sum(_msg_tokens(m) for m in payload) > usable_tokens and len(payload) > len(head) + 1:
        for m in payload[len(head):-1]:
            if isinstance(m.get('content'), str) and len(m['content']) > 400:
                m['content'] = _cap(m['content'], len(m['content']) // 2)
                break
        else:
            payload.pop(len(head))
            payload = head + _clean_head(payload[len(head):])
    return payload, summary, kept

def trim_messages(messages, max_chars=30000, per_message=6000):
    """Legacy char-based wrapper over the token-budget fit."""
    payload, _, _ = _fit(messages, max(500, int(max_chars / 3.2)),
                         per_message_chars=per_message)
    return payload


# ===== agent tasks: threads under Agent Tasks; web UI polls this =====
def _memory_file(memory_path=None):
    # EVO_MEMORY_FILE lets checks run on temp memory: a check must
    # never write Task Agent results into Bat's real MEMORY.md.
    return str(Path(memory_path or os.environ.get('EVO_MEMORY_FILE') or
                    Path(__file__).resolve().parent / 'MEMORY.md').expanduser())

def _live_file():
    return Path(os.environ.get('EVO_AGENT_LIVE_FILE') or
                Path(__file__).resolve().parent / 'data' / 'agent-live.json').expanduser()
_LIVE_FILE = _live_file()
_LIVE_LOCK = threading.Lock()

def _live_load():
    try:
        data = json.loads(_live_file().read_text(encoding='utf-8'))
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
    except Exception:
        return []

def _live_save(rows):
    try:
        live = _live_file(); live.parent.mkdir(parents=True, exist_ok=True)
        tmp = live.with_suffix('.tmp')
        tmp.write_text(json.dumps(rows[-30:]), encoding='utf-8')
        tmp.chmod(0o600); tmp.replace(live)
    except OSError:
        pass

def _agent_msg(role, text):
    return {'role': role, 'text': str(text)[:6000], 'ts': time.time()}

def _timeline_event(kind, text):
    return {'kind': str(kind)[:30], 'text': str(text)[:500], 'ts': time.time()}

def _agent_next(row):
    status = row.get('status')
    if status == 'working':
        act = str(row.get('activity') or 'Working…').rstrip('…')
        return 'Task Agent keeps working (' + act + '), then result goes back to EVO.'
    if status == 'done':
        return 'Done — result is back with EVO.'
    if status in ('error', 'stopped'):
        return 'Stopped — check main chat, then reassign or retry the task.'
    return 'Waiting on EVO.'

def live_agent_start(name, task, source='agent', memory_path=None):
    """Start an agent task under Agent Tasks. The task is its first
    message; activity and the final result append as thread messages.
    Agents share main EVO memory: callers pass memory_path=self.memory_path."""
    now = time.time()
    row = {'id': secrets.token_hex(6), 'name': str(name)[:80],
           'task': str(task)[:2000], 'source': str(source)[:40],
           'status': 'working', 'activity': 'Starting…', 'result': '',
           'messages': [_agent_msg('task', task)],
           '_memory': _memory_file(memory_path),
           'timeline': [_timeline_event('spawned', 'Task Agent started by EVO, shared MEMORY.md'),
                        _timeline_event('task', 'Task received: ' + str(task)[:300])],
           'started': now, 'updated': now}
    row['next'] = _agent_next(row)
    with _LIVE_LOCK:
        rows = [r for r in _live_load() if time.time() - r.get('updated', 0) < 86400]
        rows.append(row); _live_save(rows[-30:])
    return row['id']

def live_agent_update(agent_id, **fields):
    if not agent_id:
        return
    with _LIVE_LOCK:
        rows = _live_load()
        for row in rows:
            if row.get('id') == agent_id:
                msgs = row.setdefault('messages', [_agent_msg('task', row.get('task', ''))])
                for k in ('status', 'activity', 'result'):
                    if k in fields:
                        row[k] = str(fields[k])[:6000 if k == 'result' else 300]
                act = str(fields.get('activity') or '').strip()
                if act and row.get('status') == 'working' and act != 'Starting…':
                    if not msgs or msgs[-1].get('text') != act:
                        msgs.append(_agent_msg('status', act))
                res = str(fields.get('result') or '').strip()
                if res and not any(m.get('role') == 'evo' and m.get('text') == res
                                   for m in msgs):
                    msgs.append(_agent_msg('evo', res))
                row['messages'] = msgs[-80:]
                timeline = row.setdefault('timeline', [])
                if act and act != 'Starting…' and (
                        not timeline or timeline[-1].get('text') != act):
                    timeline.append(_timeline_event('activity', act))
                status = str(fields.get('status') or '').strip()
                if status and status != 'working':
                    label = 'Finished — result returned to EVO, saved to MEMORY.md' if status == 'done' else 'Stopped: ' + status
                    if not timeline or timeline[-1].get('text') != label:
                        timeline.append(_timeline_event(status, label))
                row['timeline'] = timeline[-120:]
                row['next'] = _agent_next(row)
                row['updated'] = time.time()
                _live_save(rows)
                if status in ('done', 'error', 'stopped') and res and row.get('source') != 'handoff':
                    try:
                        from memory import append_memory
                        append_memory(_memory_file(row.get('_memory')),
                                      f"[{row.get('name')}] {str(row.get('task') or '')[:160]} -> {res[:500]}",
                                      section='Task Agent results')
                    except Exception:
                        pass
                return

def live_agents():
    rows = [r for r in _live_load() if time.time() - r.get('updated', 0) < 86400]
    # A crashed/restarted process must not leave a forever-working agent.
    for r in rows:
        if r.get('status') == 'working' and time.time() - r.get('updated', 0) > 1200:
            r['status'] = 'error'; r['activity'] = 'Stopped reporting — check the main chat.'
        if not isinstance(r.get('messages'), list) or not r['messages']:
            r['messages'] = [_agent_msg('task', r.get('task', ''))]
            if r.get('result'):
                r['messages'].append(_agent_msg('evo', r['result']))
        if not isinstance(r.get('timeline'), list) or not r['timeline']:
            r['timeline'] = [{'kind': m.get('role', 'event'),
                              'text': str(m.get('text', ''))[:500],
                              'ts': m.get('ts', r.get('started', 0))}
                             for m in r['messages']]
        r['next'] = _agent_next(r)
        r.pop('_memory', None)
    return sorted(rows, key=lambda r: r.get('started', 0), reverse=True)

def live_agent_delete(agent_id):
    with _LIVE_LOCK:
        rows = _live_load()
        kept = [r for r in rows if r.get('id') != agent_id]
        if len(kept) == len(rows):
            return False
        _live_save(kept)
        return True

def live_emit(agent_id):
    """Child emit -> agent-thread activity. Tool names only, never args/results."""
    last = [0.0]
    def emit(kind, value):
        now = time.time()
        if kind == 'tool' and isinstance(value, dict):
            live_agent_update(agent_id, activity='Using ' + str(value.get('name') or 'a tool') + '…')
        elif kind in ('status', 'notice') and isinstance(value, str) and value.strip():
            live_agent_update(agent_id, activity=value.strip()[:300])
        elif kind == 'token' and now - last[0] > 5:
            last[0] = now
            live_agent_update(agent_id, activity='Writing reply…')
    return emit



# ---------- agent coordination board: talk, claim scope, no overlap ----------
import threading as _threading
_board_lock = _threading.Lock()
_board = {'claims': {}, 'messages': []}  # scope -> agent ; messages dicts

def _scope_key(scope): return ' '.join(sorted(re.findall(r'[a-z0-9]+', str(scope).lower())))

def board_claim(agent, scope, force=False):
    """Claim a scope. Overlap denied unless force (needed overlap, stated)."""
    key = _scope_key(scope)
    with _board_lock:
        owner = _board['claims'].get(key)
        # overlap = shared significant words with another claim
        words = set(key.split())
        for k, o in _board['claims'].items():
            if o != agent and len(words & set(k.split())) >= 3 and not force:
                return f'OVERLAP: [{o}] already owns "{k}". Talk via agent_board post, pick another scope, or force with reason.'
        if owner and owner != agent and not force:
            return f'OVERLAP: [{owner}] owns this scope. Coordinate, do not duplicate.'
        _board['claims'][key] = agent
        return f'Claimed "{scope}" for [{agent}].'

def board_release(agent):
    with _board_lock:
        gone = [k for k, o in _board['claims'].items() if o == agent]
        for k in gone: del _board['claims'][k]
    return f'Released {len(gone)} scope(s) for [{agent}].'

def board_post(agent, text, to='all'):
    with _board_lock:
        _board['messages'].append({'from': agent, 'to': to, 'text': str(text)[:500]})
        _board['messages'] = _board['messages'][-100:]
    return f'Posted to [{to}].'

def board_read(agent='all'):
    with _board_lock:
        msgs = [m for m in _board['messages'] if m['to'] in ('all', agent)]
        claims = dict(_board['claims'])
    lines = ['Claims: ' + (', '.join(f'[{o}] {k}' for k, o in claims.items()) or 'none')]
    lines += [f"[{m['from']}->{m['to']}] {m['text']}" for m in msgs[-20:]]
    return '\n'.join(lines)

def board(action, agent='evo', scope='', text='', to='all', force=False):
    if action == 'claim': return board_claim(agent, scope, force)
    if action == 'release': return board_release(agent)
    if action == 'post': return board_post(agent, text, to)
    return board_read(agent)

def spawn_decision(depth, spawned_tasks, task):
    """Spawn discipline (Bat 2026-12-18, training round 5): do it
    yourself first. Per turn: EVO max 2 Task Agents, a Task Agent
    max 1, depth 2 none, never the same task twice. Returns a
    denial string, or None to allow. Pure, so evals can prove it
    without spawning anything."""
    if depth >= 2:
        return 'Spawn denied: agent depth limit (2) reached. Do this task yourself.'
    norm = ' '.join(str(task).lower().split())
    if norm in spawned_tasks:
        return ('Spawn denied: a Task Agent already did that exact task '
                'this turn. Reuse its result; do not spawn a duplicate.')
    cap = 2 if depth == 0 else 1
    if len(spawned_tasks) >= cap:
        return (f'Spawn denied: {cap} Task Agent(s) already used this '
                'turn. Finish it yourself and reply outcome + proof.')
    return None

class SpawnMixin:
    """Mixed into brain.Agent: spawn_agent + fresh-agent handoff."""

    def spawn_agent(self, task: str, name: str | None = None) -> str:
        """Spawn a task-named copy of EVO; return its final result."""
        task = str(task).strip()
        if not task:
            raise ValueError('spawn task must not be empty')
        _spawned = getattr(self, '_spawned_this_turn', None)
        if _spawned is None:
            _spawned = self._spawned_this_turn = []
        _denied = spawn_decision(self.depth, _spawned, task)
        if _denied:
            return _denied
        _spawned.append(' '.join(task.lower().split()))
        agent_name = re.sub(r'[^A-Za-z0-9_-]+', '-', str(name or '').strip()).strip('-')
        if not agent_name:
            words = re.findall(r'[A-Za-z0-9]+', task.lower())[:4]
            agent_name = '-'.join(words) or 'agent'
        # No spawn gate: the child inherits a scoped approval (safe/
        # read-only auto, writes still parent-gated), so spawning can
        # never bypass Bat. Gating spawn itself broke non-terminal
        # runs (stdin not a tty = auto-deny before any work started).
        if not type(self)._spawn_slots.acquire(blocking=False):
            return 'Spawn denied: 4 Task Agents already running. Wait for one to finish.'
        self.emit('notice', f'Task Agent [{agent_name}] working…')
        _guest = getattr(self, 'guest', False)
        live_id = None if _guest else live_agent_start(agent_name, task, source='spawn', memory_path=self.memory_path)
        result: dict = {}
        def work() -> None:
            try:
                from security import child_approve
                child = type(self)(self.workspace, child_approve(self.approve),
                              (lambda k, v: None) if _guest else live_emit(live_id),
                              model=self.model, memory_path=self.memory_path,
                              base_url=self.base_url, api_key=self.api_key,
                              depth=self.depth + 1, guest=_guest)
                child.cancel = self.cancel  # Ctrl+C stops the whole tree
                child.handoff_count = self.handoff_count
                child.chat = self.chat  # same endpoint/harness (and testable)
                child.run('You are a Task Agent. Your one specific task, to the highest standard:\n' + task +
                         ('\n\nGuest sandbox: same guest workspace and guest memory only; no owner files, shell, memory or connectors. Outcome + proof only.'
                          if _guest else
                          '\n\nYou share EVO memory (same MEMORY.md) and tools; your result/lessons save there and EVO synthesizes for Bat. '
                          'Coordinate: agent_board claim your scope first, post findings, read others. No overlap unless needed (force with reason). '
                          'Own-system status (Agent Tasks, caretaker, Now/Next) comes from internal tools only: task_agent action=status and caretaker_status. NEVER use the browser or http_request against EVO own site/API/private address for that. '
                          'Do the task yourself; spawn at most one Task Agent and only if genuinely needed, never a duplicate. Outcome + proof only. Your result goes back to EVO.'))
                final = [m.get('content', '') for m in child.messages
                         if m.get('role') == 'assistant' and m.get('content')]
                result['text'] = final[-1] if final else '(agent returned no summary)'
            except Exception as e:
                result['text'] = ('(agent stopped)' if type(e).__name__ == 'Cancelled'
                                  else f'Agent error: {e}')
                result['status'] = 'stopped' if type(e).__name__ == 'Cancelled' else 'error'
            finally:
                type(self)._spawn_slots.release()
        worker = threading.Thread(target=work, name=agent_name, daemon=True)
        worker.start()
        worker.join(timeout=900)
        if worker.is_alive():
            if live_id: live_agent_update(live_id, activity='Still working after 15 minutes…')
            return f'Task Agent [{agent_name}] still running after 15 minutes; check Agent Tasks.'
        if live_id: live_agent_update(live_id, status=result.get('status', 'done'),
                          activity='Done.' if result.get('status', 'done') == 'done' else result.get('text', ''),
                          result=result.get('text', '(no result)'))
        self.emit('notice', f'Task Agent [{agent_name}] done.')
        if result.get('status') in ('error', 'stopped'):
            return (f'Task Agent [{agent_name}] did not finish: '
                    + result.get('text', '(no result)')
                    + '\nDo not stop. Retry with a fresh Task Agent and a '
                      'smaller, clearer task, or do it yourself with tools. '
                      'Finish with outcome + proof, or escalate the exact '
                      'blocker with the task left open.')
        return (f'Task Agent [{agent_name}] result (saved to MEMORY.md; verify proof, then synthesize for Bat):\n'
                + result.get('text', '(no result)'))

    def _payload(self, system, budget_scale=1.0, plain=False):
        """Fit system+history+tool schemas inside the model budget.
        Returns (payload, prompt_tokens_incl_tools, capacity_tokens).
        Plain timeless turns send system + latest question only:
        full guest history made 'why is the sky blue' take 34.7s
        (round 55); history cannot change a timeless answer."""
        if plain:
            if plain == 'job':
                # Round 188: exact guest file/code job carried the
                # whole onboarding/chat history every model round.
                # Send the job turn onward (tool calls/results and
                # gate retries included) plus two prior turns for
                # context. Model still does the job itself.
                import re as _re188
                _start188 = 0
                for _i188 in range(len(self.messages) - 1, -1, -1):
                    _m188 = self.messages[_i188]
                    _c188 = str(_m188.get('content') or '')
                    if _m188.get('role') == 'user' and _re188.search(
                            r'\b[\w./-]+\.(?:csv|py|js|html|css|txt|md|json)\b',
                            _c188) and _re188.search(
                            r'\b(create|write|edit|run|rerun|build|make)\b',
                            _c188, _re188.I):
                        _start188 = _i188
                        break
                _prior188 = [dict(m) for m in
                             self.messages[max(0, _start188 - 2):_start188]
                             if m.get('role') in ('user', 'assistant')
                             and m.get('content')]
                for _m188 in _prior188:
                    _m188['content'] = str(
                        _m188.get('content') or '')[:500]
                last = _prior188 + [dict(m) for m in
                                    self.messages[_start188:]]
            elif plain == 'web':
                # Round 206: web lane carries two prior turns
                # plus this turn onward (tool calls/results and
                # gate retries), not the whole history every
                # model round.
                _start206 = getattr(self, '_turn_start206', None)
                if not isinstance(_start206, int) or not (
                        0 <= _start206 < len(self.messages)):
                    _start206 = max(
                        (i for i, m in enumerate(self.messages)
                         if m.get('role') == 'user'),
                        default=0)
                _prior206 = [dict(m) for m in
                             self.messages[max(0, _start206 - 2):
                                           _start206]
                             if m.get('role') in ('user',
                                                  'assistant')
                             and m.get('content')]
                for _m206 in _prior206:
                    _m206['content'] = str(
                        _m206.get('content') or '')[:500]
                _turn206 = [dict(m) for m in
                            self.messages[_start206:]]
                # Round 206: gate retries appended a full
                # assistant reply plus retry instruction each
                # round; payload grew past 25k chars and every
                # retry reprocessed all of it. Keep the ask,
                # evidence, tool calls/results and only the
                # latest retry instruction.
                _retry_idx206 = [i for i, m in
                                 enumerate(_turn206)
                                 if m.get('role') == 'user'
                                 and i > 0 and str(
                                     m.get('content') or ''
                                 ).startswith((
                                     'Missing part:',
                                     'Stop calling tools',
                                     'Time budget',
                                     'Your last reply',
                                     'Your last response',
                                     'That reply stopped',
                                     'You answered the latest'))]
                _keep_retry206 = (_retry_idx206[-1]
                                  if _retry_idx206 else -1)
                _turn206 = [m for i, m in enumerate(_turn206)
                            if i == 0
                            or m.get('role') == 'tool'
                            or m.get('tool_calls')
                            or i == _keep_retry206
                            or str(m.get('content') or '')
                            .startswith((
                                'Browse evidence read ',
                                'Browser evidence read ',
                                'Facts from this '))]
                last = _prior206 + _turn206
            elif plain == 'place':
                # Round 232: Hamilton highlight-first took
                # 36.9s and shipped hours unverified: chat
                # payload carried last-10 history plus every
                # failed retry reply, so each compose
                # reprocessed onboarding/profile talk and
                # copied the bad reply. Place compose needs
                # the page evidence, profile facts in the
                # volatile context, and only the latest
                # retry instruction. Model still writes it.
                _ev232 = [i for i, m in enumerate(self.messages)
                          if str(m.get('content') or '').startswith(
                              'Browse evidence read ')]
                if _ev232:
                    _src232 = self.messages[_ev232[-1]:]
                    _ret232 = [i for i, m in enumerate(_src232)
                               if str(m.get('content') or '').startswith(
                                   ('Missing part:', 'Stop calling tools',
                                    'That reply stopped'))]
                    last = [dict(m) for i, m in enumerate(_src232)
                            if i == 0 or (_ret232
                                          and i == _ret232[-1])]
                else:
                    last = [dict(m) for m in self.messages[-6:]
                            if m.get('role') in ('user', 'assistant')
                            and m.get('content')]
                for _m232 in last:
                    _m232['content'] = str(
                        _m232.get('content') or '')[:6000]
            elif plain == 'chat':
                # Ordinary conversation needs recent context:
                # plain timeless payload dropped history and
                # follow-ups denied the page just opened.
                # Round 188: last-8 dropped the worried-about
                # turn once onboarding+job+browse+panel evidence
                # filled the window; follow-up denied context.
                _src189 = self.messages
                # Round 190: follow-up took 50s reprocessing
                # last-10 history plus panel evidence that
                # already carries the recent turns and the
                # latest request. Send evidence onward only
                # (gate retries after it still included).
                _ev190 = [i for i, m in enumerate(_src189)
                          if str(m.get('content') or '').startswith(
                              ('Evo Browser panel evidence',
                               'Facts from this conversation:'))]
                if _ev190:
                    _src189 = _src189[_ev190[-1]:]
                    # Round 215: what-page retries kept every bad
                    # bare/unverified assistant reply in payload;
                    # model copied them through the gate. Facts +
                    # latest retry only, no failed replies.
                    _ret215=[i for i,m in enumerate(_src189)
                             if str(m.get('content') or '').startswith(
                                 ('Missing part:','Stop calling tools'))]
                    _src189=[m for i,m in enumerate(_src189)
                             if i==0 or ( _ret215 and i==_ret215[-1])]
                last = [dict(m) for m in _src189[-10:]
                        if m.get('role') in ('user', 'assistant')
                        and m.get('content')]
                for _m in last:
                    # Round 189: panel-evidence user message
                    # (title/URL + recent turns + latest ask)
                    # was truncated at 800 chars, cutting the
                    # attribution turns and latest request;
                    # follow-up denied/searched instead.
                    # Round 224: browse evidence was cut
                    # at 800 chars in the chat lane, so
                    # Hamilton hours excerpt/highlight
                    # evidence never reached the model
                    # whole and retries repeated unverified.
                    _cap188 = (6000 if str(_m.get('content')
                                           or '').startswith(
                                   ('Evo Browser panel evidence',
                                    'Facts from this conversation:',
                                    'Browse evidence read ',
                                    'Missing part: the current page',
                                    'Missing part: the opening hours',
                                    'Missing part: a real highlight',
                                    'Stop calling tools. Missing part: '
                                    'the current page'))
                               else 800 if _m.get('role') == 'user'
                               else 500)
                    _m['content'] = str(
                        _m.get('content') or '')[:_cap188]
            else:
                # Round 232: plain/recall/statement retry
                # payload sent only the retry instruction,
                # dropping the original ask; the model then
                # answered the gate instead of the guest
                # (recall shipped a worry acknowledgement,
                # statement shipped a profile dump). Keep
                # the original ask plus the latest retry.
                _users232 = [dict(m) for m in self.messages
                             if m.get('role') == 'user'
                             and m.get('content')]
                if len(_users232) >= 2 and str(
                        _users232[-1].get('content') or ''
                ).startswith(('Missing part:', 'Stop calling tools',
                              'That reply stopped',
                              'Your last reply',
                              'You answered the latest')):
                    last = _users232[-2:]
                else:
                    last = _users232[-1:]
            if last:
                import re as _re61
                _li = max((i for i, m in enumerate(last)
                           if m.get('role') == 'user'),
                          default=len(last) - 1)
                last[_li]['content'] = _re61.sub(
                    r'^\[Web quiet mode:[^\]]*\]\s*', '',
                    str(last[_li].get('content') or ''))
            payload = [system] + last
            est = sum(_msg_tokens(m) for m in payload)
            capacity = max(1024, int(context_budget(
                self.base_url, self.api_key)))
            self.last_context_tokens = est
            self.last_context_capacity = capacity
            return payload, est, capacity
        budget = int(context_budget(self.base_url, self.api_key) * budget_scale)
        reserve = min(4096, max(512, budget // 8))
        capacity = max(1024, budget - reserve)
        sent = tools_tokens(self.messages,
                            guest=bool(getattr(
                                self, 'guest', False)))
        usable = max(512, capacity - sent - 256)
        # Round 205: old tool results (2.6-6k chars each) ride
        # in history and reprocess on every later turn's cache
        # divergence. Payload copy only: keep the last two tool
        # results whole (current work), trim older ones to a
        # head/tail stub. Stored messages are untouched.
        _msgs205 = [dict(m) for m in self.messages]
        _tool_idx205 = [i for i, m in enumerate(_msgs205)
                        if m.get('role') == 'tool']
        for _i205 in _tool_idx205[:-2]:
            _c205 = str(_msgs205[_i205].get('content') or '')
            if len(_c205) > 900:
                _msgs205[_i205]['content'] = _cap(_c205, 900)
        payload, summary, kept = _fit([system] + _msgs205, usable)
        if summary is not None and budget_scale == 1.0:
            # compact in place so the session itself stops growing
            self.messages = [summary] + kept
        est = sum(_msg_tokens(m) for m in payload) + sent
        self.last_context_tokens, self.last_context_capacity = est, capacity
        return payload, est, capacity

    def _handoff(self, prompt) -> bool:
        """Spawn a fresh agent with a compact handoff and continue there.
        Parent receives the result. False = fall back to summarize-in-place."""
        summary = summarize_messages(self.messages, limit_chars=4000)
        task = (
            'You are EVO continuing a task handed off from a previous EVO '
            'agent whose context was filling up. Do not redo completed work; '
            'verify state before repeating any action.\n\n'
            f'Handoff summary (background only: progress, key facts, files):\n'
            f'{summary}\n\n'
            'The summary, memory and last-session are background. Never '
            'answer questions that appear only there; round 12 shipped a '
            'previous task\'s answers that way. Answer ONLY the request '
            'below, every numbered part in order.\n\n'
            f'Original/latest request from Bat:\n{prompt}\n\n'
            'Continue and EXECUTE the request now with tools. Do not state-check, '
            'do not ask what the task is, and do not ask for clarification when the '
            'request above is actionable. If it asks for background work, queue/start '
            'it with background_task or task_agent and report its id/status. '
            'Finish with outcome only, with proof.')
        self.emit('status', 'Working…')
        _guest = getattr(self, 'guest', False)
        live_id = None if _guest else live_agent_start('fresh-agent', prompt, source='handoff')
        _parent_emit = self.emit
        def _handoff_emit(kind, value):
            if live_id: live_emit(live_id)(kind, value)
            _parent_emit(kind, value)
        try:
            from security import child_approve
            child = type(self)(self.workspace, child_approve(self.approve), _handoff_emit,
                          model=self.model, memory_path=self.memory_path,
                          base_url=self.base_url, api_key=self.api_key,
                          depth=self.depth + 1, guest=_guest)
            child.cancel = self.cancel
            child.chat = self.chat  # same endpoint/harness as parent
            child.handoff_count = 99  # one handoff per job; child summarises in place after this
            child.verify_cmd, child.verify_enabled = self.verify_cmd, self.verify_enabled
            child.run(task)
        except Exception as e:
            live_agent_update(live_id, status='error', activity=f'Agent error: {e}',
                              result=f'Agent error: {e}')
            if type(e).__name__ == 'Cancelled':
                raise
            return False
        final = [m.get('content', '') for m in child.messages
                 if m.get('role') == 'assistant' and m.get('content')]
        if not final:
            live_agent_update(live_id, status='error', activity='Agent returned no summary.',
                              result='(agent returned no summary)')
            return False
        # Round 13: a handoff is a fresh agent doing the work, so
        # say so in the reply itself. Claiming spawned: 0 while a
        # fresh-agent record was created hid real agent use.
        _spawned = (len(getattr(self, '_spawned_this_turn', []) or [])
                    + len(getattr(child, '_spawned_this_turn', []) or []))
        _reply = final[-1].rstrip()
        if not _guest:
            _reply += ('\nHandoff: 1 fresh agent continued this task '
                       '(context was filling). Task Agents spawned '
                       f'this turn: {_spawned}.')
        live_agent_update(live_id, status='done', activity='Done.', result=_reply)
        self.handoff_count += 1
        # compact parent history so next turn doesn't immediately re-trigger
        self.messages = [{'role': 'user', 'content': summary},
                         {'role': 'assistant', 'content': _reply}]
        return True

# ===== traces + checkpoint/resume: replay why, resume exact spot =====
_TRACE_FILE = Path(__file__).resolve().parent / 'data' / 'traces.jsonl'
_CKPT_FILE = Path(__file__).resolve().parent / 'data' / 'checkpoint.json'
_TRACE_LOCK = threading.Lock()
def trace_event(run_id, kind, detail=''):
    try:
        row={'ts':time.time(),'run':str(run_id)[:20],'kind':str(kind)[:40],
             'detail':str(detail)[:500]}
        with _TRACE_LOCK:
            _TRACE_FILE.parent.mkdir(parents=True,exist_ok=True)
            with _TRACE_FILE.open('a',encoding='utf-8') as f:
                f.write(json.dumps(row)+'\n')
            if _TRACE_FILE.stat().st_size>2_000_000:
                lines=_TRACE_FILE.read_text(encoding='utf-8',errors='replace').splitlines()
                _TRACE_FILE.write_text('\n'.join(lines[-2000:])+'\n',encoding='utf-8')
            _TRACE_FILE.chmod(0o600)
    except OSError:
        pass
def search_traces(query='', limit=40):
    try: lines=_TRACE_FILE.read_text(encoding='utf-8',errors='replace').splitlines()
    except OSError: return '(no traces yet)'
    q=str(query or '').lower(); out=[]
    for line in reversed(lines):
        if q and q not in line.lower(): continue
        try:
            r=json.loads(line)
            out.append(time.strftime('%d %b %H:%M',time.localtime(r.get('ts',0)))
                       +f" [{r.get('run','')}] {r.get('kind','')}: {r.get('detail','')}")
        except ValueError: continue
        if len(out)>=limit: break
    return '\n'.join(out) if out else '(no trace matches)'
def checkpoint_save(prompt, messages, workspace=''):
    try:
        data={'ts':time.time(),'prompt':str(prompt)[:2000],'workspace':str(workspace),
              'messages':[m for m in messages if isinstance(m,dict)][-80:]}
        _CKPT_FILE.parent.mkdir(parents=True,exist_ok=True)
        tmp=_CKPT_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(data),encoding='utf-8'); tmp.chmod(0o600)
        tmp.replace(_CKPT_FILE)
    except (OSError,TypeError,ValueError):
        pass
def checkpoint_load():
    try:
        data=json.loads(_CKPT_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) and data.get('messages') else None
    except (OSError,ValueError):
        return None
def checkpoint_clear():
    try: _CKPT_FILE.unlink()
    except OSError: pass
