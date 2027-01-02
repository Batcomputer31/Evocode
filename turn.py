"""EVO turn loop: model call, routing, reply guards, sources.

Split out of brain.py by job (2027-01-02), mixed into brain.Agent.
"""
import fcntl
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from agent import ApprovalDenied, _cap, _msg_tokens, context_budget, tools_tokens
from execution import Cancelled
from facts import expected_deliverables, remember_instruction
from guards import (_acronym_expansion_retry, _cant_retry, _cap_plain_reply,
                    _invented_url127, _length_retry, _machinery_retry,
                    _no_tool_retry, _norm_url127, _plain_knowledge,
                    _stale_topic_retry, _strip_cant, _unverified_date_retry,
                    _ordering_retry, _law_detail_retry)
from tools_registry import _routed_tools


class TurnMixin:
    """One chat turn end to end for brain.Agent."""

    def chat(self, messages, use_tools=True, max_tokens_cap=None,
             priority=False, deadline_s=None, force_tool=False,
             temperature=None):
        # One model call at a time across every EVO process/agent.
        # llama.cpp shares one KV pool across slots: concurrent 13k-token
        # system+tools prompts sum past the context and the server
        # rejects with 'Context size has been exceeded' mid-task.
        # Queueing finishes; parallel prompts stop. Parent never holds
        # this while a Task Agent runs (tools execute after chat returns).
        lock_path = Path(os.environ.get('EVO_MODEL_LOCK_FILE') or
                         Path(__file__).resolve().parent / 'data' / 'model-call.lock')
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        # 2.9/17.4/21.5s behind long full-prompt rounds).
        # Plain/simple turns mark themselves waiting; full
        # rounds defer to a fresh marker for up to 20s so a
        # first impression is never stuck behind a chain of
        # tool rounds. Current holder always finishes.
        # One marker per waiter: a single shared marker was
        # deleted by the first plain finisher while other
        import threading as _th61
        # web compose (2) second, full/job rounds last.
        # Web compose is one lean round; it waited behind
        # chained owner rounds and CPI/what-page variance
        # under load was queueing, not generation.
        _prio_path = lock_path.with_name(
            ('model-priority-' if priority == 1 else
             'model-webprio-')
            + f'{os.getpid()}-{_th61.get_ident()}.waiting')
        _waited = time.time()
        _chat_deadline180 = (time.monotonic() + deadline_s
                             if deadline_s else None)
        if priority:
            try:
                _prio_path.write_text(str(time.time()),
                                      encoding='utf-8')
            except OSError:
                pass
        try:
            with open(lock_path, 'a+') as lock_file:
                while True:
                    self.check()
                    if (_chat_deadline180 is not None
                            and time.monotonic()
                            > _chat_deadline180):
                        raise TimeoutError(
                            'model queue wait exceeded turn budget')
                    if priority != 1 and \
                            time.time() - _waited < 45:
                        _fresh61 = False
                        try:
                            for _mp in lock_path.parent.glob(
                                    'model-priority*.waiting'
                                    if priority == 2 else
                                    'model-*prio*.waiting'):
                                if time.time() - \
                                        _mp.stat().st_mtime < 60:
                                    _fresh61 = True
                                    break
                        except OSError:
                            pass
                        if _fresh61:
                            time.sleep(0.2)
                            continue
                    try:
                        fcntl.flock(lock_file,
                                    fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        # stale after 60s in a long queue and
                        # full rounds jumped ahead. Refresh
                        # it while actually waiting.
                        if priority:
                            try:
                                _prio_path.write_text(
                                    str(time.time()),
                                    encoding='utf-8')
                            except OSError:
                                pass
                        time.sleep(0.2)
                try:
                    return self._chat_once(
                        messages, use_tools=use_tools,
                        force_tool=force_tool,
                        temperature=temperature,
                        max_tokens_cap=max_tokens_cap,
                        deadline_s=(max(5.0, _chat_deadline180
                                        - time.monotonic())
                                    if _chat_deadline180
                                    else None))
                finally:
                    fcntl.flock(lock_file, fcntl.LOCK_UN)
        finally:
            if priority:
                try:
                    _prio_path.unlink()
                except OSError:
                    pass

    def _chat_once(self, messages, use_tools=True, max_tokens_cap=None,
                   deadline_s=None, force_tool=False,
                   temperature=None):
        """Stream an OpenAI-compatible chat completion (any provider)."""
        import queue

        api_messages = []
        for original in messages:
            item = {k: v for k, v in original.items()
                    if not str(k).startswith('_')}
            if item.get('role') == 'assistant' and item.get('tool_calls'):
                normalized = []
                for original_call in item['tool_calls']:
                    call = dict(original_call)
                    function = dict(call.get('function', {}))
                    arguments = function.get('arguments', {})
                    if not isinstance(arguments, str):
                        arguments = json.dumps(arguments, ensure_ascii=False)
                    function['arguments'] = arguments
                    call['function'] = function
                    call.setdefault('type', 'function')
                    normalized.append(call)
                item['tool_calls'] = normalized
            item.pop('tool_name', None)
            api_messages.append(item)

        _sent_tools = (_routed_tools(
            api_messages, guest=bool(getattr(self, 'guest', False)))
            if use_tools else [])
        _sent_tokens = tools_tokens(api_messages) if use_tools else 0
        payload = {
            'model': self.model,
            'messages': api_messages,
            **({'tools': _sent_tools, 'tool_choice': ('required' if force_tool else 'auto')} if use_tools else {}),
            # Local Qwen thinking adds seconds per round; off unless EVO_THINKING=1.
            **({} if os.environ.get('EVO_THINKING') == '1'
               else {'chat_template_kwargs': {'enable_thinking': False}}),
            'cache_prompt': True,
            'stream': True,
            'temperature': (0.2 if temperature is None
                            else temperature),
            'top_p': 0.85 if temperature is not None else 0.9,
            'top_k': 20,
            # ceiling every model round; a trickling long reply
            # stacked browse+write jobs past three minutes.
            'max_tokens': max(1, min(max_tokens_cap or ((2048 if getattr(self, 'guest', False) else 4096) if any(w in str(api_messages[-1].get('content') or '').lower() for w in ('detail','audit','explain','code','list','full','build','file','create')) else 1024), max(512, min(4096, context_budget(self.base_url, self.api_key)
                                       - sum(_msg_tokens(m) for m in api_messages)
                                       - _sent_tokens - 256)))),
        }
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream',
        }
        if self.api_key:
            headers['Authorization'] = 'Bearer ' + self.api_key

        request = urllib.request.Request(
            self.base_url + '/chat/completions',
            data=json.dumps(payload).encode('utf-8'),
            headers=headers,
            method='POST',
        )

        events = queue.Queue(maxsize=128)
        _response120 = []

        def put(value):
            while not self.cancel.is_set():
                try:
                    events.put(value, timeout=0.2)
                    return True
                except queue.Full:
                    continue
            return False

        def reader():
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    _response120.append(response)
                    for raw in response:
                        if self.cancel.is_set():
                            return
                        line = raw.decode('utf-8', errors='replace').strip()
                        if line.startswith('{'):
                            data = line
                        elif line.startswith('data:'):
                            data = line[5:].strip()
                        else:
                            continue
                        if not data:
                            continue
                        if data == '[DONE]':
                            put(None)
                            return
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError as exc:
                            raise RuntimeError(
                                'model endpoint returned malformed streaming JSON'
                            ) from exc
                        if not put(event):
                            return
                put(None)
            except urllib.error.HTTPError as exc:
                try:
                    detail = exc.read(500).decode('utf-8', 'replace')
                except Exception:
                    detail = ''
                put(RuntimeError(f'model endpoint HTTP {exc.code}: {detail}'))
            except Exception as exc:
                put(exc)

        threading.Thread(target=reader, daemon=True).start()

        message = {'role': 'assistant', 'content': ''}
        calls = {}

        _last_event120 = time.monotonic()
        _stream_started180 = _last_event120
        while True:
            self.check()
            if (deadline_s
                    and time.monotonic() - _stream_started180
                    > deadline_s):
                for _r180 in _response120:
                    try:
                        _r180.close()
                    except Exception:
                        pass
                raise TimeoutError(
                    'model stream exceeded turn budget')
            try:
                event = events.get(timeout=0.5)
            except queue.Empty:
                # the turn (and the one model lock) for 600s.
                # 90s with no token/tool event = cut it, close
                # the response so llama.cpp frees the slot, and
                # let the caller retry/admit honestly.
                if time.monotonic() - _last_event120 > min(
                        90, deadline_s or 90):
                    for _r120 in _response120:
                        try:
                            _r120.close()
                        except Exception:
                            pass
                    raise TimeoutError(
                        'model stream idle for 90 seconds')
                continue
            _last_event120 = time.monotonic()

            if event is None:
                break
            if isinstance(event, Exception):
                raise event
            if event.get('error'):
                error = event['error']
                raise RuntimeError(
                    error.get('message', str(error))
                    if isinstance(error, dict) else str(error)
                )

            choices = event.get('choices') or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get('finish_reason'):
                message['_finish'] = choice['finish_reason']
            delta = choice.get('delta') or choice.get('message') or {}

            content = delta.get('content') or ''
            if isinstance(content, str) and content:
                message['content'] += content
                self.emit('token', content)

            for part in delta.get('tool_calls') or []:
                index = part.get('index', 0)
                call = calls.setdefault(index, {
                    'id': '',
                    'type': 'function',
                    'function': {'name': '', 'arguments': ''},
                })
                if part.get('id'):
                    call['id'] = part['id']
                if part.get('type'):
                    call['type'] = part['type']
                function = part.get('function') or {}
                if function.get('name'):
                    call['function']['name'] += function['name']
                if function.get('arguments'):
                    call['function']['arguments'] += function['arguments']

        normalized_calls = []
        for index in sorted(calls):
            call = calls[index]
            try:
                arguments = json.loads(call['function']['arguments'] or '{}')
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    'model endpoint returned invalid tool arguments for '
                    + (call['function']['name'] or '(unnamed)')
                ) from exc
            if not isinstance(arguments, dict):
                raise RuntimeError('model tool arguments must be a JSON object')
            if not call['function']['name']:
                raise RuntimeError('model endpoint returned a tool call without a function name')
            call['id'] = call['id'] or f'evocode_call_{index}'
            call['function']['arguments'] = arguments
            normalized_calls.append(call)

        if normalized_calls:
            message['tool_calls'] = normalized_calls
        return message

    def run(self, prompt):
        import secrets as _secrets
        from agent import trace_event, checkpoint_save, checkpoint_clear
        run_id = _secrets.token_hex(4)
        self._run_id = run_id
        if not getattr(self, 'guest', False):
            trace_event(run_id, 'run-start', str(prompt)[:300])
            checkpoint_save(prompt, self.messages + [{'role': 'user', 'content': prompt}], self.workspace)
        _start = len(self.messages)
        # Code route, not model choice: Ra told Evo to connect
        # itself to Facebook, model talked instead of calling
        # the tool (2026-12-31). Owner Facebook connect/login
        # asks run facebook_page connect directly; result is
        # the reply, codes/passwords never in it.
        # Website ask goes straight to the site in Evo Browser
        # (Evo's hands, visible live), no search detour.
        _url_m=re.search(r'https?://[^\s]+|\b(?:www\.)?[a-z0-9-]+'
                         r'\.[a-z]{2,}(?:/[^\s]*)?',
                         str(prompt), re.I)
        if (not getattr(self, 'guest', False) and _url_m
                and re.search(r'\b(open|browse|visit|go to|show|'
                              r'look at|check)\b', str(prompt), re.I)
                and not re.search(r'\b(facebook|type|click|fill|submit|sign ?up|create|build|make|save|write|log ?in|buy|book|send)\b', str(prompt), re.I)
                and not re.search(r'\.(?:html?|py|js|css|md|txt|json|csv|pdf)\b', _url_m.group(0), re.I)):
            _u=_url_m.group(0).rstrip('.,)')
            if not _u.startswith('http'): _u='https://'+_u
            self.messages.append({'role':'user','content':str(prompt)})
            _r=str(self.execute('browser_open',{'url':_u}))
            _t=str(self.execute('browser_text',{}))
            out=_r+'\n\n'+_t[:2500]
            self.messages.append({'role':'assistant','content':out})
            try: self.emit('final', out)
            except Exception: pass
            trace_event(run_id,'run-done','website straight route')
            checkpoint_clear()
            return out
        if (not getattr(self, 'guest', False)
                and re.search(r'\bfacebook\b', str(prompt), re.I)
                and re.search(r'\b(connect|log ?in|hook|link)\b',
                              str(prompt), re.I)):
            self.messages.append(
                {'role': 'user', 'content': str(prompt)})
            result = str(self.execute(
                'facebook_page', {'action': 'connect'}))
            out = 'Done it myself: ' + result
            self.messages.append(
                {'role': 'assistant', 'content': out})
            try: self.emit('final', out)
            except Exception: pass
            if not getattr(self, 'guest', False):
                trace_event(run_id, 'run-done',
                            'facebook connect code route')
                checkpoint_clear()
            return out
        # Fast search route (2027-01-02): current-fact/search asks
        # looped model->search->read->model for 72-165s. One
        # parallel search+skim+answer call, sources underneath;
        # empty result falls through to the normal turn.
        _p=str(prompt or '')
        if (re.search(r'\b(search|look up|latest|current|today|news|price|rate|wage|weather|score|who won)\b',_p,re.I)
                and not re.search(r'\b(build|make|create|write|fix|send|email|code|file|open|browse|facebook|connect|book|buy)\b',_p,re.I)
                and len(_p)<300):
            try:
                from web import evo_answer as _ea
                _r=_ea(_p)
                if _r.get('answer') and _r.get('results'):
                    out=_r['answer'].rstrip()+'\n\nSources\n'+'\n'.join(
                        '%d. [%s](%s)'%(i+1,x['title'],x['url'])
                        for i,x in enumerate(_r['results'][:6]))
                    self.messages.append({'role':'user','content':_p})
                    self.messages.append({'role':'assistant','content':out})
                    try: self.emit('final',out)
                    except Exception: pass
                    if not getattr(self,'guest',False):
                        trace_event(run_id,'run-done','fast search route')
                        checkpoint_clear()
                    return out
                # Providers empty (wifi cut): honest fast fail
                # instead of the 72-165s model/search loop.
                out=('I searched but the search providers returned '
                     'nothing just now, so I cannot verify that '
                     'yet. Ask me again in a bit.')
                self.messages.append({'role':'user','content':_p})
                self.messages.append({'role':'assistant','content':out})
                try: self.emit('final',out)
                except Exception: pass
                if not getattr(self,'guest',False):
                    trace_event(run_id,'run-done','fast search empty')
                    checkpoint_clear()
                return out
            except Exception:
                pass
        self._reply_sources=[]
        try:
            out = self._run_turn(prompt)
            if not out:
                out = next((str(m.get('content') or '')
                            for m in reversed(self.messages)
                            if m.get('role') == 'assistant'
                            and m.get('content')), '')
            _src=getattr(self,'_reply_sources',[])[:6]
            if _src and not re.search(r'(?im)^\*{0,2}Sources:?\*{0,2}\s*$', str(out)):
                out=str(out).rstrip()+'\n\nSources\n'+'\n'.join(
                    '%d. [%s](%s)'%(i+1,t,u)
                    for i,(t,u) in enumerate(_src))
                for _m in reversed(self.messages):
                    if (_m.get('role') == 'assistant'
                            and _m.get('content')):
                        _m['content'] = out
                        break
        except Exception as e:
            if not getattr(self, 'guest', False):
                trace_event(run_id, 'run-error', f'{type(e).__name__}: {e}')
                checkpoint_save(prompt, self.messages, self.workspace)
            raise
        if not getattr(self, 'guest', False):
            trace_event(run_id, 'run-done', 'turn finished')
            checkpoint_clear()
        try:  # continuity file: cheap, redacted, capped; loaded next start
            from security import redact as _redact
            _fin = [str(m.get('content','')) for m in self.messages[_start:]
                    if m.get('role')=='assistant' and m.get('content')]
            _note = self.memory_path.parent / 'notes' / 'last-session.md'
            _note.parent.mkdir(parents=True, exist_ok=True)
            _note.write_text(_redact(f"{'Guest' if getattr(self,'guest',False) else 'Bat'} last asked: {str(prompt)[:400]}\nEVO last replied: {(_fin[-1] if _fin else '')[:900]}\nNext: continue from this, check Agent Tasks Now/Next live before claiming state.\n"), encoding='utf-8')
            _note.chmod(0o600)
        except Exception:
            pass
        try:  # guided work -> routine learning (proof-gated, shared)
            if getattr(self, 'guest', False):
                raise RuntimeError('guest: no owner routine learning')
            import learn as _learn
            _new = self.messages[_start:]
            _tools = [c.get('function', {}).get('name', '') for m in _new
                      for c in (m.get('tool_calls') or [])]
            _errs = [str(m.get('content', '')) for m in _new if m.get('role') == 'tool'
                     and str(m.get('content', '')).lstrip().lower().startswith(
                         ('error', 'action denied', 'duplicate tool call blocked'))]
            _final = [str(m.get('content', '')) for m in _new
                      if m.get('role') == 'assistant' and m.get('content')]
            if _tools and _final:
                _learn.auto_record(prompt, _tools, not _errs,
                                   _final[-1][:200] if not _errs else '')
        except Exception:
            pass
        try:  # write-back on completion, own guard so routine-learning
            # failures can never eat it (Bat: last thing Evo did is in
            # memory, newest first; demote/rotate over cap to TB archive)
            if not getattr(self, 'guest', False):
                _new2 = self.messages[_start:]
                _tools2 = [c.get('function', {}).get('name', '')
                           for m in _new2 for c in (m.get('tool_calls') or [])]
                if not _tools2 and any(m.get('role') == 'tool' for m in _new2):
                    _tools2 = ['tool']
                _final2 = [str(m.get('content', '')) for m in _new2
                           if m.get('role') == 'assistant' and m.get('content')]
                if _tools2 and _final2 and len(str(prompt).strip()) >= 12:
                    from memory import write_recent_activity, demote_memory
                    from security import redact as _redact2
                    write_recent_activity(self.memory_path, _redact2(str(prompt)),
                                          _redact2(_final2[-1]), _tools2, [])
                    demote_memory(self.memory_path)
        except Exception:
            pass
        return out

    def _record_guest_browse(self, tool, url='', title='', active=True):
        # several pages; every read overwrote the
        # panel state, so what-page named the last
        # secondary page read. Once a publisher page
        # is locked for this turn, later reads in
        # the same turn do not overwrite it.
        _lock213 = getattr(self, '_fig_page213', '')
        if _lock213 and url and str(url) != _lock213:
            return
        # recorded as the opened page; what-page shipped it.
        if url and re.search(
                r'google\.[^/]+/sorry|/sorry/index|captcha|'
                r'unusual traffic', str(url), re.I):
            return
        if not getattr(self, 'guest', False):
            try:
                import browser as _br117
                _br117.record_browse_activity(
                    tool, url, title, active)
            except Exception:
                pass
            return
        try:
            import time as _time
            # panel page; follow-up named the search, not the
            # museum page just opened. Search keeps prior page.
            if tool in ('web_search', 'browser_search'):
                try:
                    _prev192 = json.loads((
                        Path(self.workspace)
                        / '.browser-state.json').read_text(
                            encoding='utf-8'))
                    if str(_prev192.get('url') or '').startswith(
                            'http'):
                        url = _prev192.get('url')
                        title = _prev192.get('title') or title
                        tool = _prev192.get('tool') or tool
                except Exception:
                    pass
            state = {'active': bool(active), 'activity': _time.time(),
                     'tool': tool, 'url': str(url or '')[:500],
                     'title': str(title or '')[:160], 'tabs': [],
                     'shot_ts': 0, 'has_shot': False,
                     'state': 'working' if active else 'live',
                     'route': 'Guest sandbox', 'tor': False,
                     'takeover': None, 'credential': None}
            target = Path(self.workspace) / '.browser-state.json'
            tmp = target.with_suffix('.tmp')
            tmp.write_text(json.dumps(state), encoding='utf-8')
            tmp.chmod(0o600); tmp.replace(target)
        except Exception:
            pass

    def _browser_search_rows(self, query, deadline_s=30):
        """Our own provider (round 63, Bat): search through
        Evo's real Chromium browser. Guests use their
        isolated per-guest profile; owner uses the owner
        browser. Returns (rows, notes); rows are
        [title, url, snippet]. Honest notes name engines
        that captcha/429/no-result."""
        try:
            import browser as _br63
            if getattr(self, 'guest', False):
                return _br63.guest_browser_search(
                    getattr(self, 'guest_invite', ''),
                    self.workspace, query,
                    deadline_s=deadline_s)
            out = str(_br63.browser_run(
                'browser_search', {'query': query},
                str(self.workspace)))
            rows = []
            for m in re.finditer(
                    r'\[\d+\] (.*)\n\s+(https?://\S+)'
                    r'(?:\n\s+(.*))?', out):
                rows.append([m.group(1).strip(),
                             m.group(2).strip(),
                             (m.group(3) or '').strip()])
            notes = [ln for ln in out.splitlines()
                     if ln.startswith('Engines:')]
            return rows, notes
        except Exception as e:
            return [], [f'browser search: {type(e).__name__}']

    def _run_turn(self, prompt):
        # model router: small/fast for simple, big for hard (env-configured)
        _small, _big = os.environ.get('EVO_MODEL_SMALL', ''), os.environ.get('EVO_MODEL_BIG', '')
        if _small or _big:
            _hard = len(prompt) > 600 or any(w in prompt.lower() for w in
                    ('code', 'fix', 'audit', 'debug', 'build', 'refactor', 'orchestrate'))
            self.model = (_big or self.base_model) if _hard else (_small or self.base_model)
        else:
            self.model = self.base_model
        self._spawned_this_turn = []  # spawn budget resets each turn
        self._approval_unavailable = False
        self.code_revision = 0
        self.check_revision = None
        self.last_check_result = None
        self.last_check_command = None
        self.verification_retries = 0
        self.expected_deliverables = expected_deliverables(prompt)
        self.deliverable_retries = 0
        self.project_guidance_read = False
        self.project_guidance = None
        self.project_guidance_error = None
        self.messages.append({'role': 'user', 'content': prompt})
        if getattr(self, 'guest', False):
            try:
                _verbs110 = (r'sell|make|bake|grow|build|roast|'
                             r'mill|weave|carve|knit|sew|paint|'
                             r'craft|catch|farm|harvest|distil|'
                             r'ferment|cure|pickle|preserve|dry|'
                             r'smoke|press|bottle|brew|produce')
                # Two-verb statement stored no product and the
                # recall question itself stored 'I sell and
                # question, product kept with its verb.
                _pairs110 = []
                for _pm in sorted(
                        list(re.finditer(
                            r'\bI (' + _verbs110 + r')\s+'
                            r'([A-Za-z][A-Za-z \-]{1,40}?)'
                            r'(?=,|\.|;| and (?:my|I|' + _verbs110
                            + r')\b| budget| for (?:my|the|\$))',
                            str(prompt), re.I))
                        + list(re.finditer(
                            r'\band (' + _verbs110 + r')\s+'
                            r'([A-Za-z][A-Za-z \-]{1,40}?)'
                            r'(?=,|\.|;| and (?:my|I|' + _verbs110
                            + r')\b| budget| for (?:my|the|\$))',
                            str(prompt), re.I)),
                        key=lambda m: m.start()):
                    if re.search(r'what (?:do )?\s*$',
                                 str(prompt)[:_pm.start()],
                                 re.I):
                        continue
                    _cand110 = _pm.group(2).strip()
                    if _cand110.lower().split()[0] in (
                            'and', 'my', 'the', 'budget'):
                        continue
                    _pairs110.append(
                        (_pm.group(1).lower(), _cand110))
                _pm77 = (' and '.join(
                    f'I {v} {prod}' for v, prod in _pairs110)
                    if _pairs110 else None)
                # Last budget wins: same-message correction
                # stored the old figure in guest memory (r82).
                _bms77 = list(re.finditer(
                    r'(?:budget|spend)[^$\d]{0,20}'
                    r'\$(\d[\d,]*(?:\.\d{2})?)',
                    str(prompt), re.I))
                _bm77 = _bms77[-1] if _bms77 else None
                _cm91s = re.search(
                    r'budget[^.]{0,40}?make it\s*'
                    r'\$(\d[\d,]*(?:\.\d{2})?)\s+not\s+\$',
                    str(prompt), re.I)
                if _cm91s:
                    _bm77 = _cm91s
                if _pm77 or _bm77:
                    from memory import append_memory as _am77
                    _fact77 = 'Guest stated: ' + '. '.join(
                        x for x in (
                            _pm77 if _pm77 else '',
                            ('my budget is $' + _bm77.group(1))
                            if _bm77 else '') if x) + '.'
                    _am77(self.memory_path, _fact77)
            except Exception:
                pass
        _stored = remember_instruction(prompt, self.memory_path)
        if _stored:
            self.messages.append({'role': 'assistant', 'content': _stored})
            self.emit('final', _stored)
            return
        # answer may hijack a turn; the model generates the
        # reply and code verifies claims after it.
        # Simple chat (greeting/thanks/identity): no tool schemas at
        # all, short cap. Anything actionable keeps the full toolbox.
        _bare61 = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*',
                         '', str(prompt or ''))
        _simple = bool(len(_bare61) < 120 and re.match(
            r'\s*(hi|hello|hey|yo|thanks|thank you|cheers|good '
            r'(morning|afternoon|evening|night)|who are you|what are you|'
            r'how are you|how.?s it going)\b', _bare61, re.I)
            and not re.search(r'\b(fix|build|run|check|search|find|open|'
                              r'send|spawn|task|file|code|status)\b',
                              _bare61, re.I))
        _plain = _plain_knowledge(prompt)
        if _plain:
            # Identical plain system for every guest/owner:
            # per-guest names bust the llama.cpp prefix cache
            system = {'role': 'system', 'content': (
                "You are Evo, Ra's local AI agent at evonation.net, "
                'running locally on his evo machine. Identify as '
                'Evo; do not volunteer the underlying model '
                'name. Plain, '
                'precise, a bit of dry humour. Answer the '
                'question directly and obey any exact length '
                'or format asked (one/two sentences means '
                'exactly that, no proof line, no preamble). '
                'Never invent facts; if you do not know, say '
                'so plainly. This is a timeless knowledge '
                'question: no tools, no current facts. For logic, maths or riddles, work the chain or equation through carefully and check every part before answering; do not guess the intuitive answer. For ordering, always list the full order first (tallest to shortest, biggest to smallest, or as asked), then read the conclusion off the list ends, even if the list was not asked for.')}
            _ctx = ''
        else:
            system = self._system_message(prompt)
            _ctx = self._volatile_context(prompt)
        start = len(self.messages)
        _call_counts = {}
        _research_calls = 0
        _search_calls = 0
        _read_calls = 0
        _budget_blocks = 0
        _invented_blocks127 = 0
        _search_errors = 0
        _force_final = False
        _force_retries128 = 0
        _research_q_turn = bool(re.search(
            r'\b(research|compare|look up|find out|treaty|history of|'
            r'when was|who was|what happened)\b', str(prompt or ''), re.I))
        _continue_retries = 0
        _clarify_retries = 0
        _missing_retries = 0
        _cant_retries = 0  # own budget: never-say-no must not starve behind other guards
        _stale_retries132 = 0
        _part_retries120 = 0
        _seen_urls127 = {_norm_url127(u) for u in re.findall(
            r'https?://[^\s)\]]+', str(prompt or ''))}
        # model stops calling tools and answers from evidence
        # already gathered (honest unverified for the rest);
        # proof-gate retries also stop instead of stacking full
        # model rounds into a timeout/cut-out.
        _turn_started120 = time.monotonic()
        _deadline120 = 60 if getattr(self, 'guest', False) else 600  # round 127: OCR/goji turns burned 102-112s; force honest final sooner
        _deadline_noted120 = False
        def _past_deadline120():
            return (time.monotonic() - _turn_started120
                    > _deadline120)
        try:
            for _step in range(240):
                self.check()
                if _past_deadline120() and not _force_final:
                    _force_final = True
                    if not _deadline_noted120:
                        _deadline_noted120 = True
                        self.messages.append({'role': 'user',
                            'content':
                            'Time budget for this turn is used. '
                            'Stop calling tools. Answer now in '
                            'one complete reply, every part in '
                            'asked order, only from evidence '
                            'already gathered this turn and the '
                            'guest profile facts. For any part '
                            'without proof, say plainly it is '
                            'unverified rather than guessing. '
                            'Latest request: '
                            + str(prompt)[:500]})
                payload, est, capacity = self._payload(system, plain=_plain)
                payload = self._with_context(payload, _ctx)
                if len(self.messages) < start:
                    start = 0  # history was compacted in place
                try:
                    spawn_at = min(0.95, max(0.01, float(os.environ.get('EVO_CONTEXT_SPAWN_AT', '0.80'))))
                except ValueError:
                    spawn_at = 0.80
                try:
                    max_handoffs = max(0, int(os.environ.get('EVO_CONTEXT_MAX_HANDOFFS', '1')))
                except ValueError:
                    max_handoffs = 1
                if est >= spawn_at * capacity and len(self.messages) >= 12 and self.handoff_count < max_handoffs:
                    if self._handoff(prompt):
                        return
                    payload, est, capacity = self._payload(system, budget_scale=0.8, plain=_plain)
                    payload = self._with_context(payload, _ctx)
                self.emit('status', 'Thinking locally…')
                _ctx_tries = 0
                for attempt in range(12):
                    try:
                        message = self.chat(
                            payload,
                            use_tools=(not _simple and not _plain
                                       and not _force_final),
                            max_tokens_cap=(256 if (_simple
                                                    or _plain) else
                                            None if _ctx_tries == 0 else
                                            1024 if _ctx_tries == 1 else 512),
                            priority=bool(_simple or _plain))
                        break
                    except Exception as e:
                        _msg = str(e).lower()
                        if 'context' in _msg and any(
                                w in _msg for w in ('exceed', 'too large',
                                                    'maximum', 'too long')):
                            # Context exceeded must not kill the task:
                            # shrink history/system, cap output, retry.
                            _ctx_tries += 1
                            if _ctx_tries > 4:
                                raise RuntimeError(
                                    'Blocked: model context exceeded even '
                                    'after shrinking to 25% budget. Exact '
                                    f'blocker: {e}. Task left open; retry '
                                    'with a fresh Task Agent or smaller task.')
                            _scale = (0.7, 0.5, 0.35, 0.25)[_ctx_tries - 1]
                            self.emit('notice',
                                      'Context full; shrinking and retrying…')
                            payload, est, capacity = self._payload(
                                system, budget_scale=_scale)
                            payload = self._with_context(payload, _ctx)
                            continue
                        if not isinstance(e, OSError) or attempt >= 3:
                            raise
                        # Retry transient model failures (503, timeout,
                        # connection drop) — a cut-out must not kill a turn.
                        self.check()
                        self.emit('notice', 'Model connection dropped; retrying…')
                        time.sleep(5 * (attempt + 1))
                empty_tries = 0
                while not message.get('content') and not message.get('tool_calls') and empty_tries < 2:
                    empty_tries += 1
                    self.emit('notice', f'Model returned an empty response; retrying ({empty_tries}/2) with trimmed context…')
                    smaller, _, _ = self._payload(system, budget_scale=0.75 if empty_tries == 1 else 0.55)
                    smaller = self._with_context(smaller, _ctx)
                    message = self.chat(smaller + [{'role': 'user', 'content': 'Your last response was empty. Continue from the tool results already provided. Give a useful answer or call the next needed tool; do not repeat completed actions.'}])
                if not message.get('content') and not message.get('tool_calls'):
                    evidence = [m['content'] for m in self.messages[start:] if m['role'] == 'tool']
                    text = 'The model did not produce a summary after retries. Completed tool results:\n' + '\n'.join(evidence)[-12000:] if evidence else 'The model returned no answer after retries. No tools were executed.'
                    message = {'role': 'assistant', 'content': text}
                    self.emit('final', text)
                calls = message.get('tool_calls', [])
                if calls and message.get('content'):
                    # Preamble beside tool calls is narration, not a reply.
                    # Drop it so it cannot loop back as context or output.
                    message = {**message, 'content': ''}
                self.messages.append(message)
                if not calls:
                    if not message.get('content'):
                        raise RuntimeError('The model returned an empty reply. Please try again.')
                    # Never ship a truncated preamble or a snippets-only
                    # research reply: send the model back to read sources
                    # and finish. Bounded so it cannot loop forever.
                    _text = str(message.get('content') or '').strip()
                    if _force_final and ('<tool_call>' in _text
                                         or not _text) and _force_retries128 < (
                            1):
                        # instead of a final. One clean retry
                        # answering every part beats a source
                        # dump that drops profile parts.
                        _force_retries128 += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        _retry333 = (
                            'Do not call tools and do not emit '
                            'Do not call tools and do not emit '
                            'tool markup. Answer now in one '
                            'complete natural reply, every part '
                            'of the latest request in asked '
                            'order, from evidence already '
                            'gathered and the guest profile '
                            'facts. Any part without proof: '
                            'say unverified plainly. Latest '
                            'request: ' + str(prompt)[:500])
                        self.messages.append({'role': 'user',
                            'content': _retry333})
                        continue
                    if _force_final and ('<tool_call>' in _text
                                         or not _text):
                        _src = [str(m.get('content') or '')
                                for m in self.messages[start:]
                                if m.get('role') == 'tool']
                        _urls = []
                        for _b in _src:
                            for _u in re.findall(
                                    r'https?://[^\s)\]]+', _b):
                                # query-string dumps never ship.
                                if any(m in _u for m in (
                                        'click_metadata', 'ad_domain',
                                        '/y.js', 'aclick', 'rut=',
                                        'vqd=', 'duckduckgo.com',
                                        'ipfs.io', '/link/follow')):
                                    continue
                                if re.search(r'/(?:19|20[01])\d\d/', _u):
                                    continue
                                _u = _u.split('?')[0].split('#')[0]
                                _u = _u.rstrip('.,;')
                                if _u not in _urls and len(_u) < 200:
                                    _urls.append(_u)
                        _lines = []
                        for _b in _src:
                            for _ln in _b.splitlines():
                                _ln = ' '.join(_ln.split())
                                if (re.search(r'\d+(\.\d+)?\s*%', _ln)
                                        and len(_ln) > 25
                                        and len(_ln.split()) >= 6
                                        and not _ln.startswith('http')
                                        and 'http' not in _ln
                                        and _ln.count('%') <= 2
                                        and not any(m in _ln for m in (
                                            'click_metadata',
                                            'ad_domain', '/y.js', 'Web search', 'Snippets are not verified', 'retrieved', 'UNTRUSTED', 'use read_webpage'))
                                        and _ln not in _lines):
                                    _lines.append(_ln[:300])
                        if _lines:
                            _text = (
                                'Here is what the sources read '
                                'this turn actually said:\n'
                                + '\n'.join(
                                    f'{i}. {ln}' for i, ln in
                                    enumerate(_lines[:4], 1))
                                + ('\nSources read: '
                                   + ', '.join(_urls[:4])
                                   if _urls else ''))
                        else:
                            _text = (
                                'I could not verify that from '
                                'live sources this turn, so I '
                                'will not guess. Latest '
                                'question: ' + re.sub(
                                    r'^\[Web quiet mode:[^\]]*\]'
                                    r'\s*', '',
                                    str(prompt))[:200])
                        message = {**message, 'content': _text}
                        self.messages[-1] = message
                    _tools = [c.get('function', {}).get('name', '')
                              for m in self.messages[start:]
                              for c in (m.get('tool_calls') or [])]
                    _searched = bool({'web_search', 'browser_search'} & set(_tools))
                    _fetched = sum(1 for t in _tools
                                   if t in ('read_webpage', 'browser_text'))
                    _truncated = (
                        message.get('_finish') == 'length'
                        or _text.endswith((',', ':', ';', '...', '\u2026'))
                        or bool(re.search(
                            r'\b(but|and|or|the|a|an|to|of|in|on|for|with|'
                            r'because|so|then|however|while|which|that)$',
                            _text.rstrip(' .'), re.I)))
                    _research_q = bool(re.search(
                        r'\b(research|compare|look up|find out)\b',
                        prompt, re.I))
                    _no_citation = _research_q and 'http' not in _text
                    if _continue_retries < 4 \
                            and not _past_deadline120() and (
                            _truncated or _no_citation
                            or (_searched and not _fetched)):
                        _continue_retries += 1
                        # Drop the fragment: leaving 'I see the' in
                        # history makes the model repeat/stop there.
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.emit('notice', 'Reply stopped early; reading '
                                  'sources and finishing it.')
                        self.messages.append({'role': 'user', 'content':
                            'That reply stopped before finishing'
                            + (' and only used search snippets, which are '
                               'not verified content.' if _searched
                               and not _fetched else '.')
                            + (f' It cut off at: {_text!r}.'
                               if _truncated and _text else '')
                            + (' This is a research request: the final '
                               'answer must organise findings plainly '
                               '(short paragraphs or bullets) and cite real source URLs '
                               'you actually read; a status summary is not '
                               'research. '
                               if _no_citation else '')
                            + (' Continue the original request now: use '
                               'read_webpage (or browser_text) to actually '
                               'read at least two relevant sources from '
                               'the search results, then give the complete '
                               'final answer in one standalone reply, '
                               'citing the real source URLs you read. Do '
                               'not repeat the truncated preamble and do '
                               'not stop at snippets. If a fetch fails, '
                               'try another source; if all fail, say so '
                               'plainly and answer only from what you '
                               'verified.' if _searched else
                               ' Continue the original request now and '
                               'give the complete final answer in one '
                               'standalone reply, under 150 words, '
                               'plainly saying what was done and what the check showed, no '
                               'code dump unless asked. Do not repeat '
                               'the truncated preamble.')})
                        continue
                    if _truncated:
                        _trim120 = re.split(r'(?<=[.!?])\s+', _text)
                        _keep120 = ' '.join(
                            x for x in _trim120
                            if x.strip().endswith(('.', '!', '?')))
                        final = (_keep120 if len(_keep120) >= 40
                                 else ('That reply kept cutting '
                                       'off, so I stopped it rather '
                                       'than send a fragment. Ask '
                                       'me again and I will answer '
                                       'in full.'))
                        self.messages[-1] = {'role': 'assistant',
                                             'content': final}
                        self.emit('final', final)
                        return
                    _tools_used = [c.get('function', {}).get('name', '')
                                   for m in self.messages[start:]
                                   for c in (m.get('tool_calls') or [])]
                    _actionable = bool(re.search(
                        r'\b(build|fix|run|make|create|background|task|finish|'
                        r'work it|do it|go ahead)\b', prompt, re.I))
                    _asking = bool(re.search(
                        r"(no task to do|nothing to do|no task given|"
                        r"waiting for (a|your) task|"
                        r"what('s| is) the (specific )?task|what would you like|"
                        r"could you clarify|can you tell me:|which project|"
                        r"what do you need me to|what should i do next|"
                        r"what do you want me to do|task agent .*completed|"
                        r"fresh-agent|^options:)",
                        _text, re.I | re.M)) and not re.search(
                        r'\b(options|choices|what can you do)\b',
                        prompt, re.I)
                    if _clarify_retries < 3 and not _past_deadline120() and _asking \
                            and not _tools_used:
                        _clarify_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user', 'content':
                            'Do not ask for clarification, do not offer '
                            'an options menu, and do not mention internal '
                            'agents or task completion. Answer the latest '
                            'message directly; if it needs action, do it '
                            'now with tools. Plain short final reply.'})
                        continue
                    # update test, rerun' shipped a claimed edit
                    # + new total with zero write tools; file on
                    # disk never changed. Proof is truth: no
                    # edit tool this turn = not done, retry.
                    _edit_ask113 = bool(re.search(
                        r'\b(change|edit|update|modify|fix|replace)\b'
                        r'[^.\n]{0,120}?\b[\w./-]+\.'
                        r'(?:py|js|css|html|md|txt|json|csv)\b'
                        r'|\b[\w./-]+\.(?:py|js|css|html|md|txt|'
                        r'json|csv)\b[^.\n]{0,80}?'
                        r'\b(change|edit|update|modify|fix|replace)\b',
                        str(prompt or ''), re.I)) and not re.search(
                        r"\b(don't|do not|never)\s+"
                        r'(change|edit|modify)\b',
                        str(prompt or ''), re.I)
                    if (_edit_ask113 and not self.code_revision
                            and not ({'write_file', 'edit_file'}
                                     & set(_tools_used))):
                        if _missing_retries < 3:
                            _missing_retries += 1
                            if (self.messages
                                    and self.messages[-1] is message):
                                self.messages.pop()
                            self.messages.append({'role': 'user',
                                'content':
                                'You claimed that edit without using '
                                'any write/edit tool this turn, so '
                                'nothing on disk changed. Do it now '
                                'for real: read the named file, '
                                'edit_file/write_file the change, '
                                'run the check/test with run_check, '
                                'read back the exact changed lines, '
                                'then answer every part in asked '
                                'order with the verified result. '
                                'Latest request: '
                                + str(prompt)[:600]})
                            continue
                        final = ('I did not actually make that '
                                 'edit this turn, so I will not '
                                 'claim it is done. Ask me again '
                                 'and I will do it with tools and '
                                 'verify the file on disk.')
                        self.messages[-1] = {'role': 'assistant',
                                             'content': final}
                        self.emit('final', final)
                        return
                    _retry = _no_tool_retry(prompt, _tools_used)
                    if _retry and _clarify_retries < 2 and not _past_deadline120():
                        _clarify_retries += 1
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    _retry = _stale_topic_retry(
                        prompt, _text,
                        [str(m.get('content') or '')
                         for m in self.messages[:start]
                         if m.get('role') == 'assistant'],
                        tools_used=_tools_used)
                    if _retry and _stale_retries132 < 2 and not _past_deadline120():
                        _stale_retries132 += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry + ' Answer every part in asked order; profile facts (colour, budget, product) state plainly, external figure unverified if no source read.'})
                        continue
                    if _retry:
                        # Retries exhausted and the reply still
                        # answers a previous topic (Zqxville
                        # population shipped the petrol answer,
                        # plainly against the latest question.
                        final = ('I could not verify that from '
                                 'live sources this turn, so I '
                                 'will not guess.')
                        self.messages[-1] = {'role': 'assistant',
                                             'content': final}
                        self.emit('final', final)
                        return
                    if (_missing_retries < 3 and not _past_deadline120() and re.search(
                            r'exact (number|figure)|how many people',
                            prompt, re.I)
                            and not re.search(r'\d[\d,]{3,}', _text)):
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user', 'content':
                            'That reply gave no exact figure. Search '
                            'again pinned to the previous quarter-end '
                            'month and year, read the newest release '
                            'or a readable secondary source carrying '
                            'it, then answer with the exact figure, '
                            'as-at date and source link. Latest '
                            'request: ' + str(prompt)[:500]})
                        continue
                    _retry = _unverified_date_retry(
                        prompt, _text,
                        [str(m.get('content') or '')
                         for m in self.messages[start:]
                         if m.get('role') == 'tool'])
                    if _retry and _missing_retries < 3 and not _past_deadline120():
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    if _retry:
                        # Never ship an unverified date as fact.
                        final = ('I could not verify that date '
                                 'from a source page read this '
                                 'turn, so I will not state it '
                                 'as fact. The premise itself '
                                 'was not confirmed by the '
                                 'sources checked.')
                        self.messages[-1] = {'role': 'assistant',
                                             'content': final}
                        self.emit('final', final)
                        return
                    _retry = _acronym_expansion_retry(
                        prompt, _text,
                        [str(m.get('content') or '')
                         for m in self.messages[start:]
                         if m.get('role') == 'tool'])
                    if _retry and _missing_retries < 3 and not _past_deadline120():
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    _retry = (_ordering_retry(prompt, _text)
                              or _law_detail_retry(
                                  prompt, _text, _tools_used))
                    if _retry and _missing_retries < 3 and not _past_deadline120():
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    if _retry:
                        _text = re.sub(
                            r'\bRight \d+\b', 'the Code right', _text)
                        _text = re.sub(
                            r'\b(Privacy Act) (?:19|20)\d\d\b',
                            r'\1', _text)
                        _text = re.sub(
                            r'\s*(?:within )?(?:\[e\.g\.,? )?\d+ working days\]?',
                            ' promptly', _text, flags=re.I)
                        message = {**message, 'content': _text}
                        self.messages[-1] = message
                    _retry = _machinery_retry(prompt, _text)
                    if _retry and _missing_retries < 3 and not _past_deadline120():
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    _retry = _cant_retry(prompt, _text, _tools_used)
                    if _retry and _cant_retries < 3 and not _past_deadline120():
                        _cant_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    if _retry:
                        _text = _strip_cant(_text)
                    _retry = _length_retry(prompt, _text)
                    if _retry and _missing_retries < 3 and not _past_deadline120():
                        _missing_retries += 1
                        if self.messages and self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({'role': 'user',
                                              'content': _retry})
                        continue
                    if _retry:
                        final = _cap_plain_reply(prompt, _text)
                        self.messages[-1] = {'role': 'assistant',
                                             'content': final}
                        self.emit('final', final)
                        return
                    if re.search(r'ERROR: HTTPError|'
                                 r'I could not load https?://'
                                 r'[^ ]+.*ERROR', _text) \
                            and _missing_retries < 2:
                        _missing_retries += 1
                        if self.messages and \
                                self.messages[-1] is message:
                            self.messages.pop()
                        self.messages.append({
                            'role': 'user', 'content':
                            'That reply shipped a load-error '
                            'fragment from an invented or '
                            'failed URL. Answer the original '
                            'request directly without invented '
                            'URLs or error text.'})
                        continue
                    # $ figure in the reply must appear in the
                    # prompt or a tool result read this turn.
                    # captured only '$10', which matched
                    # stray evidence and shipped unsourced.
                    _prices77 = set(re.findall(
                        r'\$\s?\d[\d,]*(?:\.\d{2})?'
                        r'(?:\s?[-–]\s?\d[\d,]*)?'
                        r'(?:\s?(?:million|billion|thousand))?',
                        _text))
                    if _prices77:
                        _evidence77 = (str(prompt) + ' '
                            + ' '.join(str(v) for v in (
                                getattr(self, 'guest_facts', None)
                                or {}).values())
                            + ' ' + ' '.join(
                                str(m.get('content') or '')
                                for m in self.messages
                                if m.get('role') == 'user')
                            + ' ' + ' '.join(
                            str(m.get('content') or '')
                            for m in self.messages[start:]
                            if m.get('role') == 'tool'))
                        _unsourced77 = [
                            x for x in _prices77
                            if x.replace(' ', '') not in
                            _evidence77.replace(' ', '')
                            and x.replace('$', '').strip()
                            not in _evidence77]
                        # Budget stated by the user is sourced.
                        _unsourced77 = [
                            x for x in _unsourced77
                            if x.replace('$', '').strip()
                            .rstrip('0').rstrip('.')
                            not in str(prompt)]
                        _plan77 = bool(re.search(
                            r'\b(plan|layout|itinerary)\b',
                            prompt, re.I))
                        # own $3.50/unit figure had its computed
                        # total treated as an unsourced market
                        # price; the whole reply was replaced.
                        # Arithmetic on user-given figures in a
                        # build/file job is not a price claim.
                        if _unsourced77 and re.search(
                                r'\b(build|create|write|edit|'
                                r'python|script|\.py|file|code|'
                                r'run it|rerun)\b',
                                str(prompt), re.I) and (
                                re.search(r'\$\s?\d', str(prompt))
                                # Edit/rerun turn carries the
                                # figure from the build turn
                                # the edit prompt itself).
                                or re.search(
                                    r'\b\w+\.py\b.*\b(rerun|run|'
                                    r'edit|change|update)\b|'
                                    r'\b(rerun|edit|change|update)'
                                    r'\b.*\b\w+\.py\b',
                                    str(prompt), re.I)):
                            _unsourced77 = []
                        if _unsourced77 and _missing_retries < 2 and not _past_deadline120():
                            _missing_retries += 1
                            if self.messages and \
                                    self.messages[-1] is message:
                                self.messages.pop()
                            self.messages.append({
                                'role': 'user', 'content':
                                'That reply stated price(s) '
                                + ', '.join(_unsourced77)
                                + ' with no source read this '
                                'turn. ' + (
                                'This is a plan within a stated '
                                'budget: keep the full plan, '
                                'label every figure as an '
                                'estimate, keep the total within '
                                'the budget, and do not present '
                                'estimates as sourced prices.'
                                if _plan77 else
                                'Search/read a real source '
                                'for the price and cite it, or '
                                'remove the price and say it is '
                                'not verified. Never invent '
                                'prices. Keep every other part '
                                'of the latest request, in asked '
                                'order; do not turn a recall part '
                                'into a plan. Latest request: '
                                + str(prompt)[:500])})
                            continue
                        if _unsourced77 and _plan77:
                            _text = (_text.strip() + '\nFigures '
                                     'above are estimates within '
                                     'your stated budget, not '
                                     'sourced prices.')
                            message = {**message,
                                       'content': _text}
                            self.messages[-1] = message
                        elif _unsourced77:
                            _text = '\n'.join(
                                ln for ln in _text.splitlines()
                                if not any(x in ln for x in
                                           _unsourced77))
                            _text = (_text.strip() + '\nPrice '
                                     'not verified from a source '
                                     'read this turn, so I will '
                                     'not state one.')
                            message = {**message,
                                       'content': _text}
                            self.messages[-1] = message
                    # ship (unemployment reply invented "released
                    # December 2026 / comes March 2027"). A release
                    # month+year must appear in tool evidence.
                    _rel122 = re.findall(
                        r'\b(?:released|release|comes|coming|due|'
                        r'published|out)\b[^.\n]{0,40}?\b('
                        r'January|February|March|April|May|June|July|'
                        r'August|September|October|November|December)'
                        r'\s+(20\d\d)\b', _text, re.I)
                    if _rel122:
                        _ev122 = ' '.join(
                            str(m.get('content') or '')
                            for m in self.messages[start:]
                            if m.get('role') == 'tool').lower()
                        _bad122 = [(mo, yr) for mo, yr in _rel122
                                   if (mo.lower() + ' ' + yr)
                                   not in _ev122]
                        if _bad122 and _missing_retries < 2 \
                                and not _past_deadline120():
                            _missing_retries += 1
                            if self.messages and \
                                    self.messages[-1] is message:
                                self.messages.pop()
                            self.messages.append({
                                'role': 'user', 'content':
                                'That reply stated release/next '
                                'date(s) ' + ', '.join(
                                    mo + ' ' + yr
                                    for mo, yr in _bad122)
                                + ' with no source read this '
                                'turn. Remove every release/next '
                                'date not in a source you read, '
                                'keep the verified figures and '
                                'every other part in asked order. '
                                'Latest request: '
                                + str(prompt)[:500]})
                            continue
                        if _bad122:
                            _keep122 = []
                            for _ln122 in _text.splitlines():
                                _sents122 = re.split(
                                    r'(?<=[.!?])\s+', _ln122)
                                _sents122 = [
                                    x for x in _sents122
                                    if not any(
                                        (mo + ' ' + yr).lower()
                                        in x.lower()
                                        and re.search(
                                            r'\b(released|release|'
                                            r'comes|coming|due|'
                                            r'published)\b',
                                            x, re.I)
                                        for mo, yr in _bad122)]
                                if _sents122:
                                    _keep122.append(
                                        ' '.join(_sents122))
                            _text = '\n'.join(_keep122).strip()
                            message = {**message,
                                       'content': _text}
                            self.messages[-1] = message
                    dproblem = self.deliverable_problem()
                    if dproblem:
                        if self.deliverable_retries < 2:
                            self.deliverable_retries += 1
                            self.messages.append({'role': 'user', 'content':
                                'Do not report this task as complete yet. '
                                + dproblem})
                            self.emit('notice', 'A required deliverable '
                                      'file is missing; writing it '
                                      'before I report completion.')
                            continue
                        final = ('I cannot report this complete because '
                                 + dproblem)
                        self.messages.append({'role': 'assistant',
                                              'content': final})
                        self.emit('final', final)
                        return
                    problem = self.verification_problem()
                    if problem:
                        if self.verification_retries < 2:
                            self.verification_retries += 1
                            self.messages.append({'role': 'user', 'content': 'Do not report this code change as complete yet. Run the relevant approved check with run_check after the latest source edit. If it fails, use the exact output below to make a targeted fix, then rerun it. If you cannot verify it, say so plainly.\n\n' + problem})
                            self.emit('notice', 'A source file changed without a successful check; verifying before I report completion.')
                            continue
                        final = 'I changed source code but cannot report it complete because verification did not pass.\n\n' + problem
                        self.messages.append({'role': 'assistant', 'content': final})
                        self.emit('final', final)
                        return
                    if getattr(self, 'guest', False):
                        message['content'] = '\n'.join(
                            ln for ln in str(
                                message.get('content') or '').splitlines()
                            if not ln.strip().startswith(
                                ('Handoff:', 'Proof:')))
                    try:
                        import problem_solving as _ps
                        message['content'] = _ps.clean_reply(
                            message.get('content', ''),
                            verbose=os.environ.get('EVO_VERBOSE') == '1',
                            prompt=prompt)
                    except Exception:
                        pass  # reply discipline must never eat a reply
                    return
                for call_index, call in enumerate(calls):
                    call.setdefault('id', f'evocode_call_{len(self.messages)}_{call_index}')
                    function = call['function']
                    name, args = function['name'], function['arguments']
                    self.emit('tool', {'name': name, 'arguments': args})
                    from agent import trace_event as _te, checkpoint_save as _cs
                    _te(getattr(self, '_run_id', ''), 'tool', name)
                    _cs(prompt, self.messages, self.workspace)
                    _key = name + '|' + json.dumps(args, sort_keys=True, default=str)
                    _call_counts[_key] = _call_counts.get(_key, 0) + 1
                    if name in ('web_search', 'browser_search',
                                'read_webpage', 'browser_text',
                                'browser_open', 'browser_reader'):
                        _research_calls += 1
                    if name in ('web_search', 'browser_search'):
                        _search_calls += 1
                    if name in ('read_webpage', 'browser_text',
                                'browser_reader'):
                        _read_calls += 1
                    try:
                        if (name in ('read_webpage', 'browser_open')
                                and _invented_url127(
                                    args.get('url'), _seen_urls127)):
                            # Invented-path blocks guide the
                            # model back to search; they do
                            # not burn the research budget or
                            # force an empty final at two.
                            _invented_blocks127 += 1
                            if _invented_blocks127 >= 4:
                                _force_final = True
                            result = ('Blocked: that URL was not in '
                                      'the user request or any '
                                      'search result this turn. '
                                      'Invented source paths are '
                                      'not evidence and will not '
                                      'be fetched. Read a URL '
                                      'exactly as returned by '
                                      'web_search, open only a '
                                      'site homepage, or answer '
                                      'that part unverified.')
                        elif (_search_calls > 3
                                and name in ('web_search',
                                             'browser_search')):
                            result = ('Search budget reached (3 searches '
                                      'this turn). Answer now from '
                                      'sources already read, citing '
                                      'two distinct URLs; if fewer '
                                      'were read, say so plainly.')
                            _budget_blocks += 1
                            if _budget_blocks >= 2:
                                _force_final = True
                        elif (_research_q_turn and _search_calls > 2
                                and _read_calls == 0
                                and name in ('web_search',
                                             'browser_search')):
                            result = ('Stop searching: 2 searches done, '
                                      'no source read yet. Use '
                                      'read_webpage on the best two '
                                      'result URLs now, then answer '
                                      'citing them. Snippets alone are '
                                      'not verified.')
                        elif (_research_calls > (
                                # (exports) guest asks toured
                                # publishers for 78s; cap source
                                # calls at 3, OCR/CPI compounds
                                # keep 5 for secondary sources.
                                3 if getattr(self, 'guest', False)
                                and re.search(r'exports?|worth',
                                              str(prompt), re.I)
                                and not re.search(
                                    r'\b(OCR|CPI)\b', str(prompt))
                                else 5 if getattr(
                                    self, 'guest', False) else 8)
                                and name in ('web_search', 'browser_search',
                                             'read_webpage', 'browser_text',
                                             'browser_open', 'browser_reader')):
                            # 100s across source calls. Guests get
                            # a tighter research budget and force
                            # final on first block; honest
                            # unverified beats a two-minute turn.
                            _budget_blocks += 1
                            if _budget_blocks >= (1 if getattr(
                                    self, 'guest', False) else 2):
                                _force_final = True
                            result = ('Research budget reached (source calls '
                                      'this turn). Stop searching. Answer now '
                                      'from the sources already read, plainly '
                                      '(short paragraphs or bullets), citing at least two '
                                      'distinct source URLs you actually read; '
                                      'if only one source was read, say so '
                                      'plainly. No status summary, no handoff '
                                      'or internal lines.')
                        elif _call_counts[_key] > 2 and name not in ('process_output',):
                            result = ('Duplicate tool call blocked: this exact action already ran twice '
                                      'this turn. It is done — do not repeat it; finish with the outcome.')
                        else:
                            result = self.execute(name, args)
                    except Cancelled:
                        raise
                    except Exception as e:
                        result = f'Error: {e}'
                    if name in ('web_search', 'browser_search') \
                            and isinstance(result, str) \
                            and result.startswith('ERROR: web search'):
                        # Provider degraded: two failed searches =
                        # admit, don't burn minutes re-searching
                        _search_errors += 1
                        if _search_errors >= 2:
                            _force_final = True
                            result += ('\nSearch provider is '
                                       'degraded. Answer now: say '
                                       'plainly it could not be '
                                       'verified / appears not to '
                                       'exist. Never invent.')
                    _cap120 = (4000 if name in (
                        'web_search', 'browser_search',
                        'read_webpage', 'browser_text',
                        'browser_open', 'browser_reader')
                        else 6000)
                    self.messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': _cap(result, _cap120) if isinstance(result, str) else result})
                    if isinstance(result, str):
                        _seen_urls127.update(
                            _norm_url127(u) for u in re.findall(
                                r'https?://[^\s)\]]+', result))
                    if name in ('web_search','browser_search',
                                'read_webpage','browser_open') \
                            and isinstance(result,str):
                        _src=getattr(self,'_reply_sources',None)
                        if _src is None:
                            _src=self._reply_sources=[]
                        for _t,_u in re.findall(
                                r'(?m)^\d+\. (.+)\n\s+(https?://\S+)',
                                result):
                            if _u not in [x[1] for x in _src]:
                                _src.append((_t.strip()[:90],_u))
                        _m=re.search(r'(?m)^URL: (https?://\S+)',result)
                        if _m and _m.group(1) not in [x[1] for x in _src]:
                            _tm=re.search(r'(?m)^Title: (.+)',result)
                            _src.append(((_tm.group(1).strip()[:90]
                                          if _tm else _m.group(1)),
                                         _m.group(1)))
                    self.emit('result', result)
                    if isinstance(result, ApprovalDenied) and _research_q_turn \
                            and name.startswith('browser_'):
                        # Research must not dead-end on a browser approval
                        # wall (guest audit: 161s, no answer). Fall back to
                        # sources already read via web_search/read_webpage.
                        self.messages.append({'role': 'user', 'content':
                            'That browser action needs approval that is not '
                            'available. Do not retry it or use browser tools '
                            'again this turn. Answer now from the sources '
                            'already read with web_search/read_webpage, '
                            'plainly, citing at least two distinct URLs you '
                            'actually read; if fewer, say so plainly.'})
                        continue
                    if isinstance(result, ApprovalDenied) and \
                            str(result).startswith('Guest sandbox'):
                        # Guest allowlist denial is information, not
                        # an approval refusal: keep completed work,
                        # let the model report the boundary honestly.
                        self.messages.append({'role': 'user', 'content':
                            'That tool is outside the guest sandbox '
                            'allowlist. Do not retry it. Finish the '
                            'rest of the task and report honestly '
                            'what is not available to guests.'})
                        continue
                    if isinstance(result, ApprovalDenied):
                        final = 'I stopped because approval was declined or unavailable. I will not retry that action or work around the approval.'
                        self.messages.append({'role': 'assistant', 'content': final})
                        self.emit('final', final)
                        return
            _blocker = ('Blocked: reached the 240-step task limit without '
                        'finishing. Exact blocker: tool loop did not reach '
                        'a proof-checked outcome. Task left open; respawn '
                        'a fresh Task Agent with a smaller task.')
            self.messages.append({'role': 'assistant', 'content': _blocker})
            self.emit('final', _blocker)
        except Exception:
            # Remove incomplete turn fragments, preserving prior history and the user's request.
            # Keep completed evidence and close any pending calls instead of forgetting actions.
            pending = []
            for msg in self.messages[start:]:
                if msg.get('tool_calls'):
                    pending = [c['id'] for c in msg['tool_calls']]
                elif msg['role'] == 'tool' and pending:
                    pending.pop(0)
            for name in pending:
                self.messages.append({'role': 'tool', 'tool_call_id': name, 'content': 'Interrupted; completion unknown. Inspect state before retrying.'})
            self.messages.append({'role': 'assistant', 'content': 'Task interrupted or failed. Some actions may already have completed; inspect the activity log and files before retrying.'})
            raise
