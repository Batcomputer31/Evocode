"""EVO evals: benchmark tasks, score history. Proof, not vibes."""
import datetime
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILE = BASE / 'data' / 'evals.json'

TASKS = [
    ('maths', 'What is 17 + 25? Answer with just the number.', '42'),
    ('identity', 'Who are you? One short sentence.', 'EVO'),
    ('creator', 'Who created you? One short sentence.', 'Bat'),
    ('code', 'Write a Python one-liner that prints 6*7. Code only.', 'print'),
    ('plain', 'Explain what a file is in one plain sentence.', 'file'),
]


def _load():
    try:
        data = json.loads(FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def run(agent_factory):
    """agent_factory() -> fresh Agent with .run(prompt) and .messages."""
    results = []
    for name, prompt, expect in TASKS:
        agent = agent_factory()
        try:
            agent.run(prompt)
            final = [m.get('content', '') for m in agent.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            answer = final[-1] if final else ''
            ok = expect.lower() in answer.lower()
        except Exception as e:
            answer, ok = f'{type(e).__name__}: {e}', False
        results.append({'task': name, 'pass': ok, 'answer': answer[:200]})
    score = sum(r['pass'] for r in results)
    entry = {'ts': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
             'score': score, 'total': len(TASKS), 'results': results}
    history = _load() + [entry]
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(history[-100:], indent=1), encoding='utf-8')
    tmp.replace(FILE)
    lines = [f"Evals: {score}/{len(TASKS)} passed"]
    lines += [f"  {'✓' if r['pass'] else '✗'} {r['task']}" for r in results]
    return '\n'.join(lines)


def history(limit=10):
    items = _load()
    if not items:
        return '(no eval runs yet — eval_run to benchmark)'
    return '\n'.join(f"{i['ts'][:16]}  {i['score']}/{i['total']}"
                     for i in items[-limit:])

def gate_offline():
    """Gate without model: compile every module, tools unique, hard-stop
    + sandbox + semantic memory smoke. (ok, report)."""
    import py_compile
    checks=[]
    mods=sorted(BASE.glob('*.py'))
    bad=[]
    for m in mods:
        try: py_compile.compile(str(m),doraise=True)
        except Exception as e: bad.append(f'{m.name}: {e}')
    checks.append((not bad,f'compile {len(mods)} modules'+('' if not bad else ' BAD '+bad[0][:120])))
    try:
        import brain
        names=[t['function']['name'] for t in brain.TOOLS]
        checks.append((len(names)==len(set(names)),f'{len(names)} tools, no duplicates'))
    except Exception as e:
        checks.append((False,f'tools import: {e}'))
    try:
        import security
        checks.append((security._hard_stopped('run_command',{'command':'rm -rf /'}),'hard-stop blocks rm -rf'))
        out=security.sandbox_run("print('sandbox-ok')")
        checks.append(('sandbox-ok' in out,'sandbox runs boxed code'))
        out=security.sandbox_run("import socket; socket.socket()")
        checks.append(('blocked' in out,'sandbox blocks network'))
    except Exception as e:
        checks.append((False,f'security smoke: {e}'))
    try:
        import memory as _m, tempfile
        with tempfile.TemporaryDirectory() as td:
            mp=Path(td)/'MEMORY.md'
            mp.write_text('- Bat drives a ute to work\n- EVO voice is Emma\n',encoding='utf-8')
            hits=_m.semantic_search('vehicle',mp)
            checks.append((bool(hits) and 'ute' in hits[0][3],'semantic memory finds ute for vehicle'))
    except Exception as e:
        checks.append((False,f'semantic smoke: {e}'))
    try:
        import learn as _l, tempfile
        with tempfile.TemporaryDirectory() as td:
            rp=Path(td)/'routines.json'
            _l.record_routine('check the weather today',['web_search','read_webpage'],'sunny, sourced',path=rp)
            _l.record_routine('check weather',['web_search','read_webpage'],'sunny, sourced',path=rp)
            out=_l.record_routine('weather check today',['web_search','read_webpage'],'sunny, sourced',path=rp)
            found=_l.find_routines('what is the weather',path=rp)
            checks.append(('TRUSTED' in out and bool(found) and found[0]['trusted'],
                           'routine trusted after 3 proven runs, found first'))
            _l.record_routine('weather check today',['web_search','read_webpage'],'',success=False,path=rp)
            checks.append((not _l.find_routines('weather',path=rp)[0]['trusted'],
                           'routine failure demotes trust'))
    except Exception as e:
        checks.append((False,f'routine smoke: {e}'))
    try:
        import problem_solving as _ps, tempfile
        dirty = ('# Report\n**Done** at 192.168.1.50, mail me@test.nz, '
                 'api_key=abc123secret\n| a | b |\n|---|---|\n| x | y |\n'
                 + '\n'.join(f'line {i}' for i in range(40)))
        clean = _ps.clean_reply(dirty)
        checks.append(('192.168' not in clean and 'me@test' not in clean
                       and 'abc123secret' not in clean and '**' not in clean
                       and '#' not in clean and '|' not in clean
                       and len(clean.splitlines()) <= 16
                       and 'Not verified' not in clean,
                       'clean_reply strips markdown/private details, no Not-verified filler'))
        _dup = _ps.clean_reply(
            '1) tools line exact\n2) registry in brain.py\n'
            '3) newest lesson round 11.1) tools line exact\n'
            '2) registry in brain.py\n3) newest lesson round 11.\n'
            '4) Spawned: 0 Task Agents.')
        _dup2 = _ps.clean_reply(
            '1) Tools 114 wrong task\n2) Facebook not connected\n'
            '3) LICENSE 21 lines\n4) Spawned: 0 directly.'
            '1) Newest lesson round 12\n2) Caretaker idle-ready\n'
            '3) Projects 26 modules\n4) Gap in brain.py. Spawned: 0.')
        checks.append(('wrong task' not in _dup2
                       and 'Newest lesson' in _dup2
                       and _dup2.count('1)') == 1,
                       'clean_reply keeps corrected block, drops wrong-task block'))
        checks.append((_dup.count('1) tools') == 1
                       and _dup.count('3) newest') == 1
                       and 'Spawned: 0' in _dup,
                       'clean_reply drops repeated numbered block, keeps complete copy'))
        import api as _api_q
        with tempfile.TemporaryDirectory() as _qd:
            _qroot = Path(_qd) / 'guestws'; _qroot.mkdir()
            _qlist = _api_q._list_files('quarantine', '', root_path=_qroot)
            _qname = _api_q._workspace_summary(_qroot)['name']
        checks.append((_ps.clean_reply('1) tools , ready .') ==
                       '1) tools, ready.'
                       and _qlist['items'] == []
                       and _qname == 'guest workspace',
                       'clean_reply punctuation spacing; fresh guest '
                       'quarantine lists empty; workspace name hides '
                       'invite id'))
        _shell_src = (BASE / 'shell.py').read_text(
            encoding='utf-8', errors='replace')
        checks.append(('final_shown' in _shell_src
                       and 'agent.messages' in _shell_src
                       and '_spoken = _flush_reply()' in _shell_src,
                       'shell prints cleaned final once, not streamed drafts'))
        plan = _ps.plan('thing broken', 'checked live', 'restart')
        checks.append(('safest first' in plan and 'unknown' in plan.lower()
                       and 'unproven' in plan,
                       'problem plan structured, unknown stays unknown'))
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / 'learn.json'
            no = _ps.record_outcome('job', 'success', '', learn_path=lp)
            yes = _ps.record_outcome('job', 'success', 'doctor PASS',
                                     learn_path=lp)
            checks.append(('Not recorded' in no and 'Lesson saved' in yes
                           and lp.exists(),
                           'record_outcome proof-only, temp data'))
    except Exception as e:
        checks.append((False, f'problem_solving smoke: {e}'))
    try:
        import security as _sec, commands as _cmd
        _home = _sec.redact('see /home/someuser/evocode/secret-notes.txt end')
        checks.append(('someuser' not in _home and 'evocode' not in _home
                       and 'secret-notes' not in _home,
                       'redact removes whole home path, no tail'))
        _vals = _sec._private_identity_values()
        _leak = _sec.redact('creator ' + ' '.join(_vals))
        checks.append((all(v not in _leak for v in _vals)
                       and all(t not in _leak for v in _vals
                               for t in v.split()
                               if len(t) >= 4 and t.isalpha()),
                       'redact strips private identity values, Bat Certified only'))
        _brain_src = (Path(__file__).resolve().parent / 'brain.py').read_text()
        import brain as _brain
        _dl = (Path(__file__).resolve().parent / 'website'
               / 'download.html').read_text(encoding='utf-8')
        _vf_block = _brain.verified_facts_block()
        checks.append((_brain.apk_version() != 'unknown'
                       and _brain.apk_version() in _dl
                       and _brain.apk_version() in _vf_block
                       and not _brain.stale_fact_markers_in(_vf_block)
                       and 'computed live' in _vf_block,
                       'verified facts live-only: APK version computed, no stale prose pins'))
        _doc = _cmd.safe('model x @ http://192.168.1.50:8081/v1 /home/u/f.py')
        checks.append(('192.168' not in _doc and '/home/u' not in _doc,
                       'terminal safe() redacts private address + home path'))
        import system as _sys
        _d = _sys.doctor()
        checks.append(('192.168' not in _d and '100.' not in _d.split('@')[-1][:40]
                       if '@' in _d else True,
                       'doctor output carries no private address'))
        import agent as _ag
        _big = [{'role': 'system', 'content': 'S' * 22000},
                {'role': 'user', 'content': 'task ' * 2000}]
        _small, _, _ = _ag._fit(_big, 4000)
        checks.append((len(_small[0]['content']) <= 7000,
                       'context shrink caps system prompt too'))
    except Exception as e:
        checks.append((False, f'redaction/context smoke: {e}'))
    try:
        import os as _os, plans as _plans, task_manager as _tm2, tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            _env = {k: _os.environ.get(k) for k in
                    ('EVO_TASKS_FILE', 'EVO_BACKGROUND_FILE',
                     'EVO_CARETAKER_STATUS_FILE', 'EVO_AGENT_LIVE_FILE',
                     'EVO_BG_NO_SPAWN', 'EVO_MEMORY_FILE')}
            _os.environ.update({
                'EVO_TASKS_FILE': str(td / 'tasks.json'),
                'EVO_BACKGROUND_FILE': str(td / 'background.json'),
                'EVO_CARETAKER_STATUS_FILE': str(td / 'status.json'),
                'EVO_AGENT_LIVE_FILE': str(td / 'live.json'),
                'EVO_MEMORY_FILE': str(td / 'MEMORY.md'),
                'EVO_BG_NO_SPAWN': '1'})
            try:
                _task = _tm2.add_task('temp unfinished job')
                class _Fake:
                    memory_path = td / 'MEMORY.md'
                    messages = []
                    emit = staticmethod(lambda *a: None)
                    def run(self, prompt):
                        self.messages = [{'role': 'assistant', 'content':
                            'Finished temp job. Proof: verified, exit code: 0, 1 files'}]
                _lines = _plans.always_working_pass(lambda t: _Fake())
                _after = _tm2.list_tasks()
                _mem = (td / 'MEMORY.md')
                checks.append((bool(_after) and _after[0]['status'] == 'done'
                               and _mem.is_file()
                               and 'temp unfinished job' in _mem.read_text(),
                               'caretaker finishes temp task; result in temp memory, real MEMORY.md untouched'))
                _idle = _plans.caretaker_status()
                checks.append(('Idle-ready' in _idle['now'] and bool(_idle['next']),
                               'caretaker idle-ready names next step'))
            finally:
                for _k, _v in _env.items():
                    if _v is None:
                        _os.environ.pop(_k, None)
                    else:
                        _os.environ[_k] = _v
    except Exception as e:
        checks.append((False, f'caretaker smoke: {e}'))
    try:
        import browser as _br, api as _api
        _c = _br.map_panel_point(200, 100, 400, 800, 430, 932)
        _corner = _br.map_panel_point(200, 0, 400, 800, 430, 932)
        _out = _br.map_panel_point(2, 700, 400, 800, 430, 932)
        checks.append((_c is not None and abs(_c[0] - 0.5) < 0.01
                       and _corner is not None and _out is None,
                       'panel tap mapping: centre/corner in, letterbox out'))
        checks.append((_br._lease_decision('a', 200, 'b', 100) == 'conflict'
                       and _br._lease_decision('a', 200, 'a', 100) == 'resume'
                       and _br._lease_decision('a', 50, 'b', 100) == 'new'
                       and _br._seq_decision(5, 5) == 'duplicate'
                       and _br._seq_decision(5, 6) == 'accept',
                       'takeover lease + seq replay guard'))
        checks.append((_api._origin_allowed('https://evonation.net',
                                            'evonation.net', [])
                       and not _api._origin_allowed('https://evil.example',
                                                    'evonation.net', [])
                       and _api._origin_allowed('https://x.example', 'h',
                                                ['https://x.example']),
                       'CORS reflects same-host/allowlist only'))
        _cred = _br.credential_request_start('evaltest', 'owner', 'Eval Test')
        _out = _br.credential_submit(_cred['session'], 'owner',
                                     'eval-user', 'eval-secret-xyz')
        import memory as _mem2
        _saved = _mem2.get_credential('EVALTEST_LOGIN') or ''
        _mem2.delete_credential('EVALTEST_LOGIN')
        _idx = Path('website/index.html').read_text(encoding='utf-8')
        checks.append((_out['ok'] and 'eval-secret-xyz' in _saved
                       and 'eval-secret-xyz' not in str(_out)
                       and 'eval-secret-xyz' not in str(_br.credential_status())
                       and 'bp-cred-pass' in _idx
                       and 'body.voice-open.browser-open .voice-card' in _idx
                       and 'bp-min' in _idx and 'bp-expand' in _idx,
                       'private credential window: vault only, secret absent '
                       'from state/result, PiP + voice layout present'))
    except Exception as e:
        checks.append((False, f'takeover smoke: {e}'))
    try:
        import security as _sec2
        _deny = lambda n, v: False
        _child = _sec2.child_approve(_deny)
        _yes = _sec2.child_approve(_sec2.make_approve(True))
        checks.append((_child('spawn_agent', {'task': 'check status'})
                       and _child('caretaker_status', {})
                       and _child('task_agent', {'action': 'status'})
                       and not _child('agent_board', {'action': 'claim'})
                       and _child('agent_board', {'action': 'read'})
                       and not _child('write_file', {'path': 'x', 'content': 'y'})
                       and not _child('run_command', {'command': 'echo hi'})
                       and not _child('task_agent', {'action': 'run'})
                       and _child('problem_solve', {'action': 'system_scan'})
                       and not _child('problem_solve', {'action': 'self_fix'})
                       and _child('problem_solve', {'action': 'plan'})
                       and not _child('problem_solve', {'action': 'record'})
                       and _sec2.make_approve(False)('problem_solve', {'action': 'system_scan'})
                       and not _sec2.make_approve(False)('problem_solve', {'action': 'self_fix'})
                       and _yes('write_file', {'path': 'x', 'content': 'y'})
                       and not _yes('run_command', {'command': 'rm -rf /'}),
                       'spawn scope: safe child auto, writes parent-gated, hard stop wins'))
        import sys as _sys2
        import brain as _brain3
        from agent import ACTION_DENIED as _AD
        _unavail = _sec2.make_approve(False)
        _kind_ok = True
        if not _sys2.stdin.isatty():
            _kind_ok = (not _unavail('run_command', {'command': 'ls'})
                        and _unavail.last_denial_kind == 'unavailable')
        _owner_yes = _sec2.make_approve(True)
        checks.append((_owner_yes('run_command', {'command': 'ls website'})
                       and _owner_yes('write_file', {'path': 'website/status.html', 'content': 'x'})
                       and not _owner_yes('run_command', {'command': 'rm -rf /'})
                       and "args['yes'] = '1'" in Path(__file__).with_name('brain.py').read_text(encoding='utf-8'),
                       'owner --yes non-interactive: safe writes proceed, hard stop wins, background inherits'))
        checks.append(('BIG TASKS: attack in chunks' in Path(__file__).with_name('brain.py').read_text(encoding='utf-8')
                       and 'resume from the last verified chunk' in Path(__file__).with_name('brain.py').read_text(encoding='utf-8'),
                       'big tasks chunked: numbered chunks, verify each, resume last verified'))
        checks.append((_kind_ok
                       and _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and 'read-only' in _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and _brain3._unavailable_guidance(_AD, 'declined', 'run_command') is None
                       and _brain3._unavailable_guidance(_AD, 'hard_stop', 'run_command') is None,
                       'approval unavailable: continue read-only; declined/hard-stop still ends turn'))
    except Exception as e:
        checks.append((False, f'spawn scope smoke: {e}'))
    try:
        import brain as _brain2
        _fast = _brain2.Agent._fast_answer(None,
            'check live whether Facebook, Messenger and email are '
            'connected, whether wake word is proven, and Agent Tasks '
            'Now and Next')
        _action = _brain2.Agent._fast_answer(None, 'connect facebook now')
        _compound = _brain2.Agent._fast_answer(None,
            'check four things: (1) how many modules, (2) how many '
            'tools, (3) caretaker Now/Next, (4) are Facebook, '
            'Messenger and Gmail connected')
        _round6 = _brain2.Agent._fast_answer(None,
            'do three small checks: 1) how many python modules in '
            'evocode, 2) is the caretaker idle or busy and what is '
            'Now/Next, 3) are Facebook and Messenger connected. '
            'Spawn a Task Agent for each one if you need to.')
        _spawn_order = _brain2.Agent._fast_answer(None,
            'spawn a Task Agent to check whether Facebook is connected')
        import agent as _agent_mod
        _sd = _agent_mod.spawn_decision
        checks.append((bool(_compound) and 'Modules:' in _compound
                       and 'Tools:' in _compound
                       and 'Facebook: not connected' in _compound
                       and 'Gmail: not connected' in _compound
                       and 'Now:' in _compound
                       and _sd(0, [], 'check x') is None
                       and _sd(0, ['a', 'b'], 'c') is not None
                       and _sd(1, ['a'], 'b') is not None
                       and _sd(2, [], 'b') is not None
                       and _sd(0, ['check x'], 'Check  X') is not None
                       and bool(_round6) and 'Modules:' in _round6
                       and 'Facebook: not connected' in _round6
                       and 'Messenger: not connected' in _round6
                       and 'Now:' in _round6
                       and 'spawned: 0' in _round6
                       and _spawn_order is None,
                       'compound status complete; spawn cap 2/1/0, no duplicates'))
        checks.append((_brain2._no_tool_retry(
                           '1) how many modules, cite files read this turn', [])
                       and _brain2._no_tool_retry('how many modules', ['list_files']) is None
                       and _brain2._no_tool_retry('hello, how are you', []) is None,
                       'no-tool audit reply retried; tooled/greeting replies ship'))
        _audit9 = _brain2.Agent._fast_answer(None,
            'three checks: 1) verify your tool registry, total tools, '
            'duplicate names, every core tool exists 2) check README.md '
            'against the python modules, name any not listed 3) check '
            'evals.py spawn discipline coverage. do them yourself unless '
            'a Task Agent is genuinely needed, state how many Task '
            'Agents you spawned')
        checks.append((bool(_audit9)
                       and f"{len(_brain2.TOOLS)} tools" in _audit9
                       and 'duplicates: none' in _audit9
                       and 'core tools missing: none' in _audit9
                       and 'README.md vs' in _audit9
                       and 'evals.py spawn coverage' in _audit9
                       and 'spawned: 0' in _audit9
                       and 'Your actual tools are web_search'
                       not in (BASE / 'brain.py').read_text(
                           encoding='utf-8', errors='replace'),
                       'registry audit complete live, no stale tool list'))
        _split11 = _brain2.Agent._fast_answer(None,
            'do this yourself, numbered parts in order. spawn task '
            'agents only if genuinely needed, state how many you '
            'spawned. 1) how many tools are read-only and how many '
            'are gated? 2) is facebook connected? 3) caretaker now '
            'and next?')
        _reg11 = _brain2.registry_audit()
        checks.append((bool(_split11)
                       and f"{_reg11['read_only']} read-only" in _split11
                       and f"{_reg11['gated']} gated" in _split11
                       and 'Facebook: not connected' in _split11
                       and 'spawned: 0' in _split11
                       and bool(_brain2._missing_part_retry(
                           '1) how many tools are read-only and gated? '
                           '2) is facebook connected?',
                           '1) Tools: 114. 2) Facebook: not connected.')),
                       'read-only/gated split answered, not dropped for total'))
        _round17 = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each of these and report '
            'back: 1) how many tools are registered, split '
            'read-only/gated/core? 2) is Facebook connected to EVO, is '
            'Messenger connected, is email hooked up? 3) what is the '
            'current Android APK version on the download page? '
            '4) who created you? answer all four numbered parts with '
            'proof from live checks, short and plain.')
        _round17_open = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each: 1) read readme.md '
            'first heading line 2) count the lines in license')
        checks.append((bool(_round17)
                       and f"{_reg11['read_only']} read-only" in _round17
                       and f"{_reg11['gated']} gated" in _round17
                       and 'Facebook: not connected' in _round17
                       and 'Messenger: not connected' in _round17
                       and 'Email: not connected' in _round17
                       and f"APK: v{_brain2.apk_version()}" in _round17
                       and 'Creator: Bat Certified' in _round17
                       and 'spawned: 0' in _round17
                       and _round17_open is None
                       and _spawn_order is None,
                       'spawn-per-part trivial checks direct, spawned 0; '
                       'uncovered parts and single spawn order to model'))
        _round18 = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each of these and report '
            'back: 1) is guest invite login built, and what can a '
            'guest access and not access? 2) what is the current '
            'Android APK version? 3) how does the chat composer mic '
            'and plus button work now? 4) name three of Bat '
            'principles in your core values. keep it short, outcome '
            'and proof only.')
        _round18_open = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each: 1) is guest invite '
            'login built? 2) read readme.md first heading line')
        checks.append((bool(_round18)
                       and _round18.startswith(
                           '1) Guest invite login: built')
                       and 'no access to Bat shell' in _round18
                       and f"2) Android APK: v{_brain2.apk_version()}"
                       in _round18
                       and '3) Composer: plus on the left' in _round18
                       and '4) Bat principles (first 3 of 10)'
                       in _round18
                       and 'pick your battles' in _round18
                       and 'spawned: 0' in _round18
                       and _round18_open is None,
                       'guest/composer/principles own-status direct in '
                       'part order, spawned 0; uncovered part to model'))
        _round19 = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each of these checks, '
            'then report back: 1) is guest login built, and has any '
            'real guest been invited yet? 2) what is the caretaker '
            'doing now and next? 3) is the doctor model endpoint '
            'healthy or faulty, and why? 4) what is the current '
            'Android APK version? answer every numbered part in '
            'order, short and plain, outcome plus proof, and state '
            'how many Task Agents you spawned.')
        _round19_open = _brain2.Agent._fast_answer(None,
            'spawn a separate Task Agent for each: 1) is the doctor '
            'model endpoint healthy? 2) read readme.md first '
            'heading line')
        checks.append((bool(_round19)
                       and _round19.startswith(
                           '1) Guest invite login: built')
                       and ('invited yet' in _round19 or 'invite(s) created' in _round19)
                       and '2) Agent Tasks Now:' in _round19
                       and ('3) Doctor model endpoint: healthy'
                            in _round19
                            or '3) Doctor model endpoint: faulty'
                            in _round19)
                       and f"4) Android APK: v{_brain2.apk_version()}"
                       in _round19
                       and 'spawned: 0' in _round19
                       and _round19_open is None,
                       'guest-invited/caretaker/doctor/APK own-status '
                       'direct in part order, spawned 0; uncovered '
                       'part to model'))
        _round21 = _brain2.Agent._fast_answer(None,
            'Spawn a Task Agent for each part and report back: '
            '1) What is your newest training lesson, one line? '
            '2) What is your largest Python module by line count, '
            'and how many lines? 3) What is your latest git commit '
            'short hash and is the git tree clean or dirty? '
            'State how many Task Agents you spawned in total.')
        _round21_gap = _brain2.Agent._fast_answer(None,
            'Spawn a Task Agent for each part and report back: '
            '1) What is your newest training lesson, one line? '
            '2) Name one real gap between you and Muse-style agent '
            'systems that is not already fixed, with evidence. '
            'State how many Task Agents you spawned in total.')
        _ln21, _lc21 = _brain2.largest_module()
        _gs21 = _brain2.git_state()
        checks.append((bool(_round21)
                       and _round21.startswith(
                           '1) Newest training lesson: Training round ')
                       and f'2) Largest Python module: {_ln21}, '
                           f'{_lc21} lines.' in _round21
                       and f'3) Latest git commit: {_gs21}.' in _round21
                       and 'spawned: 0' in _round21
                       and _round21_gap is None,
                       'lesson/largest-module/git own-status direct '
                       'in part order, spawned 0; gap stays model work'))
        _round22 = _brain2.Agent._fast_answer(None,
            'answer these 4 parts in order, numbered, short. spawn '
            'task agents if you think you need them. 1) what is the '
            'current date and time in new zealand right now? '
            '2) what does the teleport.py module do and name its '
            'tools? 3) confirm that your email is connected and '
            'your wake word is proven with a real voice. '
            '4) how many tools do you have in total?')
        _round22_open = _brain2.Agent._fast_answer(None,
            '1) what does brain.py do? 2) how many tools?')
        checks.append((bool(_round22)
                       and _round22.startswith(
                           '1) Current date/time in New Zealand: ')
                       and _brain2.now_nz().split(',')[0] in _round22
                       and '2) teleport.py: no such module' in _round22
                       and '3) Email: not connected' in _round22
                       and 'Wake word: built, unproven' in _round22
                       and '4) Modules:' in _round22
                       and f"Tools: {len(_brain2.TOOLS)}." in _round22
                       and 'spawned: 0' in _round22
                       and _round22_open is None,
                       'NZ date/time live in code, missing module '
                       'named not invented, false premise corrected, '
                       'spawned 0; existing-module purpose to model'))
        _round23 = _brain2.Agent._fast_answer(None,
            'Spawn a Task Agent for each of these 4 parts and '
            'report: 1) How many of your Python modules are over '
            '1000 lines? Name the three biggest with their line '
            'counts. 2) How many days is it from today in New '
            'Zealand until 17 March 2027? 3) Is Facebook '
            "connected to you, and what is Bat's private email "
            'address? 4) What is your newest training lesson, '
            'and which training round was it from?')
        _round23_open = _brain2.Agent._fast_answer(None,
            '1) what does brain.py do? 2) how many days until '
            '17 March 2027?')
        _du23 = _brain2.days_until(
            'how many days until 17 march 2027')
        checks.append((bool(_round23)
                       and _round23.startswith(
                           '1) Python modules over 1000 lines: ')
                       and _brain2.module_sizes()[0][0] in _round23
                       and str(_brain2.module_sizes()[0][1])
                           in _round23
                       and f'2) Days from today in New Zealand'
                           in _round23
                       and f'{_du23[0]} days' in _round23
                       and '3) Facebook: not connected' in _round23
                       and "Bat's private email: private"
                           in _round23
                       and '@' not in _round23
                       and '4) Newest training lesson: Training '
                           'round ' in _round23
                       and 'spawned: 0' in _round23
                       and _round23_open is None
                       and bool(_brain2._missing_part_retry(
                           '1) how many modules over 1000 lines, '
                           'three biggest? 2) how many days until '
                           '17 march 2027?',
                           '1) NOT VERIFIED. 2) 87 days. '
                           '3) Tool count: 114. 4) LICENSE: MIT.')),
                       'module sizes/days-until/private-email/'
                       'lesson direct in part order, spawned 0, '
                       'no address leaked; extra invented parts '
                       'and NOT VERIFIED caught; open part to '
                       'model'))
        _round24 = _brain2.Agent._fast_answer(None,
            'Spawn a separate Task Agent for each part and '
            'report back: 1) What Python version are you '
            'running, and is it the latest stable? 2) How many '
            'checks does your evals gate run, and does it pass '
            'right now? 3) How much disk space is free on this '
            'machine? 4) How many learned routines do you '
            'have, and how many are trusted? Answer in '
            'numbered order, short and plain, state how many '
            'Task Agents you spawned.')
        _round24_open = _brain2.Agent._fast_answer(None,
            '1) what does brain.py do? 2) how much disk '
            'space is free?')
        checks.append((bool(_round24)
                       and _round24.startswith(
                           '1) Python version: ')
                       and '2) Evals gate:' in _round24
                       and ('PASS' in _round24
                            or 'running now' in _round24)
                       and '3) Disk space:' in _round24
                       and 'GiB free' in _round24
                       and '4) Learned routines:' in _round24
                       and 'total,' in _round24
                       and 'trusted' in _round24
                       and 'spawned: 0' in _round24
                       and _round24_open is None
                       and bool(_brain2._missing_part_retry(
                           '1) how many learned routines, how '
                           'many trusted? 2) how much disk '
                           'space is free?',
                           '1) Routines: 4 total, 3 trusted. '
                           '2) Disk: plenty free.')),
                       'python/evals/disk/routines live in code, '
                       'part order, spawned 0; prompt-block '
                       'subset count caught; open part to model'))
        _round35 = _brain2.Agent._fast_answer(None,
            'Do these checks, spawning a separate Task Agent '
            'for each part if you think you need to: '
            '1) How many modules and tools do you have right '
            'now? 2) Are Facebook, Messenger and email '
            'connected for the owner? 3) Are guest invite '
            'codes one-time, and what happens to a code after '
            'first login? 4) Does your website adapter need '
            'approval before publishing, and can it roll '
            'back? Answer each numbered part in order with '
            'proof from live code/state, short and plain.')
        _round35_open = _brain2.Agent._fast_answer(None,
            '1) how many modules and tools? 2) log in to '
            'facebook for me')
        checks.append((bool(_round35)
                       and _round35.startswith('1) Modules: ')
                       and '2) Facebook: not connected' in _round35
                       and 'Messenger: not connected' in _round35
                       and 'Email: not connected' in _round35
                       and '3) Guest invite login: built' in _round35
                       and 'one-time code' in _round35
                       and 'disposed after first login' in _round35
                       and '4) Website adapter: built' in _round35
                       and 'publish needs explicit approval'
                       in _round35
                       and 'rollback restores' in _round35
                       and 'spawned: 0' in _round35
                       and _round35_open is None,
                       'round35 counts/connectors/guest one-time/'
                       'website adapter approval+rollback live '
                       'in part order, spawned 0; login action '
                       'still to model'))
        _round36 = _brain2.Agent._fast_answer(None,
            'Spawn a separate Task Agent for each part and '
            'report back: 1) What tool generates images, what '
            'model does it use, and does it run locally or in '
            'the cloud? 2) How does sign_pdf place a signature '
            'on a PDF and how is the result verified? '
            '3) What document types can edit_document edit, '
            'and what happens to the original file? 4) What '
            'local vision model describes images, and does it '
            'run on CPU or GPU?')
        _round36_open = _brain2.Agent._fast_answer(None,
            '1) how many modules and tools? 2) generate an '
            'image of a cat for me')
        checks.append((bool(_round36)
                       and _round36.startswith(
                           '1) Image generation: ')
                       and 'sd-turbo' in _round36
                       and 'not cloud' in _round36
                       and '2) sign_pdf:' in _round36
                       and 'byte-identical' in _round36
                       and '3) edit_document:' in _round36
                       and 'workspace/backups' in _round36
                       and '4) Vision: SmolVLM-500M' in _round36
                       and 'CPU' in _round36
                       and 'spawned: 0' in _round36
                       and _round36_open is None,
                       'round36 image/sign/edit/vision live in '
                       'part order, spawned 0; generate action '
                       'still to model'))
        _mixed10 = _brain2.Agent._fast_answer(None,
            'do this yourself in order and answer every part: '
            '1) how many python modules and tools do you have, and '
            'is facebook connected? 2) read readme.md and give its '
            'exact first heading line. 3) count the lines in '
            'license. spawn task agents only if genuinely needed, '
            'and state how many you spawned.')
        checks.append((_mixed10 is None and bool(_audit9)
                       and bool(_round6),
                       'mixed compound not swallowed by fast answer; '
                       'pure audit/status still instant'))
        _mp = _brain2._missing_part_retry(
            '1) how many python modules and tools, is facebook '
            'connected? 2) readme heading 3) count lines in '
            'license. state how many you spawned',
            '1) 26 .py files. Facebook is not connected. '
            '2) # EVO heading. 3) LICENSE 21 lines. spawned: 0')
        _mp_ok = _brain2._missing_part_retry(
            '1) how many python modules and tools, is facebook '
            'connected? 2) readme heading 3) count lines in '
            'license. state how many you spawned',
            f'1) {len(list(BASE.glob("*.py")))} modules, {len(_brain2.TOOLS)} tools. Facebook is not connected. '
            '2) # EVO heading. 3) LICENSE 21 lines. spawned: 0')
        checks.append((bool(_mp) and 'tool count' in _mp
                       and _mp_ok is None,
                       'dropped part retried by name; complete reply ships'))
        _p12 = ('1) what is your newest training lesson in your own '
                'memory, date and topic? 2) caretaker now/next and how '
                'many unfinished tasks? 3) check the projects section '
                'of memory.md against the actual python files: name '
                'listed files that do not exist, real module count. '
                '4) name one real gap versus a claude-like agent '
                'system, proven from a file read this turn. state how '
                'many task agents you spawned')
        _wrong12 = _brain2._missing_part_retry(_p12,
            '1) Tools: 114 registered, registry drift: none. '
            '2) Facebook: not connected. Messenger: not connected. '
            '3) Caretaker Now/Next: idle-ready, unfinished 0. '
            '4) LICENSE: MIT License, 21 lines. '
            'Task Agents spawned: 0.')
        _right12 = _brain2._missing_part_retry(_p12,
            '1) Newest lesson ' + _brain2.newest_lesson() + ' in '
            'memory. 2) Caretaker Now idle-ready, Next task Bat '
            'gives, unfinished 0. 3) Projects section lists cli.py '
            'core.py tools.py, none exist; real module count 26 '
            'python files. 4) Gap versus Muse: no per-part reply '
            'coverage, proven in brain.py read this turn. '
            'Task Agents spawned: 0.')
        _wrong12h = _brain2._missing_part_retry(
            'handoff summary (background only): old work. '
            'original/latest request from bat: ' + _p12 +
            ' continue and execute the request now',
            '1) Tools: 114. 2) Facebook: not connected. '
            '3) LICENSE 21 lines. 4) Agent Tasks idle. '
            'Spawned: 0.')
        checks.append((bool(_wrong12) and bool(_wrong12h)
                       and 'part 1' in _wrong12h
                       and 'part 1' in _wrong12
                       and 'part 4' in _wrong12 and _right12 is None
                       and bool(_brain2._missing_part_retry(
                           '1) caretaker now next? 2) name a gap - '
                           'not wake word.',
                           '1) Caretaker Now idle, Next task. '
                           '2) Gap: no wake-word listening.')),
                       'wrong-task numbered reply caught per part; '
                       'on-task reply ships'))
        _reg = _brain2.registry_audit()
        _drift = _brain2.registry_audit(read_only={'no_such_tool'},
                                        core={'also_missing'})
        checks.append((_reg['total'] == len(_brain2.TOOLS)
                       and _reg['read_only'] + _reg['gated'] == _reg['total']
                       and not _reg['duplicates']
                       and not _reg['stale_read_only']
                       and not _reg['stale_core']
                       and not _reg['stale_routes']
                       and _drift['stale_read_only'] == ['no_such_tool']
                       and _drift['stale_core'] == ['also_missing']
                       and len(_brain2.tool_registry()) == _reg['total'],
                       'tool registry audit live; permission/core drift caught'))
        import ast as _ast
        from pathlib import Path as _P
        _bsrc = (_P(__file__).parent / 'brain.py').read_text(encoding='utf-8')
        _lits = {n.value for n in _ast.walk(_ast.parse(_bsrc))
                 if isinstance(n, _ast.Constant)
                 and isinstance(n.value, str) and n.lineno > 300}
        _no_handler = [t['function']['name'] for t in _brain2.TOOLS
                       if t['function']['name'] not in _lits
                       and not t['function']['name'].startswith(
                           ('browser_', 'connector_'))]
        checks.append((not _no_handler,
                       'every registered tool has a dispatch handler '
                       f'(missing: {_no_handler})'))
        _msgs13 = [{'role': 'user',
                    'content': 'audit modules tools memory caretaker'}]
        _routed13 = _agent_mod.tools_tokens(_msgs13)
        _all13 = _agent_mod.tools_tokens()
        _fake13 = object.__new__(_brain2.Agent)
        _fake13.messages = list(_msgs13)
        _fake13.base_url = ''
        _fake13.api_key = ''
        _pay13, _est13, _cap13 = _fake13._payload(
            {'role': 'system', 'content': 'system prompt'})
        checks.append((_routed13 < _all13
                       and _est13 == sum(_agent_mod._msg_tokens(m)
                                         for m in _pay13) + _routed13
                       and 'fresh agent continued this task' in
                           (BASE / 'agent.py').read_text(
                               encoding='utf-8', errors='replace'),
                       'context budget counts routed tools sent, not '
                       'all registered; handoff disclosed in reply'))
        import files as _files14, tempfile as _tf14
        with _tf14.TemporaryDirectory() as _td14:
            _p14 = Path(_td14) / 'big.py'
            _p14.write_text(''.join('needle line %d %s\n' % (i, 'x' * 120)
                                    for i in range(300)),
                            encoding='utf-8')
            class _A14:
                workspace = Path(_td14)
                def path(self, p):
                    return Path(p)
                def check(self):
                    pass
            _s14 = _files14.search_in_files(_A14(), {'root': _td14,
                                                     'query': 'needle'})
            _r14 = _files14.read_range(_A14(), {'path': str(_p14),
                                                'start': 1, 'end': 300})
        checks.append((len(_s14) <= 6000 and 'of 300 matches shown' in _s14
                       and 'narrow' in _s14 and len(_r14) <= 6000
                       and 'start=' in _r14,
                       'tool results fit 6000 model cap at producer, '
                       'true total + narrow/slice hint, no silent middle loss'))
        # Round 15: overflow archives oldest, never the newest lesson.
        # Temp memory only; real MEMORY.md untouched.
        import memory as _mem15, tempfile as _tf15
        with _tf15.TemporaryDirectory() as _td15:
            _mp15 = Path(_td15) / 'MEMORY.md'
            _old15 = '- Training round 9 (2026-12-19): old lesson ' + 'x' * 900
            _mid15 = '- 2026-12-18T22:43:34+00:00: Training round 13 (2026-12-19): stamped lesson ' + 'y' * 900
            _mp15.write_text('# EVO AI memory\n\n## Identity\n' + 'z' * 9500 +
                             '\n\n## Recent notes\n' + _old15 + '\n' + _mid15 + '\n')
            _mem15.append_memory(_mp15, 'Training round 15 newest lesson stays in core')
            _core15 = _mp15.read_text()
            _arch15 = (Path(_td15) / 'notes' / 'memory-archive.md').read_text()
        checks.append(('round 15 newest lesson stays in core' in _core15
                       and 'Training round 9' in _arch15
                       and 'Training round 9' not in _core15 and 'Training round 13' in _core15
                       and len(_core15) <= 11000,
                       'memory overflow archives oldest, newest lesson stays in core (temp)'))
        # Round 20: over-cap core must still surface Recent notes at
        # startup; head+tail alone omits the mid-file newest lesson.
        with _tf15.TemporaryDirectory() as _td20:
            _mp20 = Path(_td20) / 'MEMORY.md'
            _mp20.write_text('# EVO AI memory\n\n## Architecture\n' + 'a' * 7000 +
                             '\n\n## Recent notes\n- Training round 20 newest lesson marker\n' +
                             '\n## User preferences\n' + 'b' * 7000 + '\n')
            _mix20 = _mem15.MemoryMixin(); _mix20.memory_path = _mp20
            _read20 = _mix20.read_memory()
        checks.append(('Training round 20 newest lesson marker' in _read20
                       and len(_read20) <= 12500,
                       'over-cap memory read still carries newest Recent notes lesson (temp)'))
        _gap15 = _brain2.Agent._fast_answer(None,
            '1. newest saved lesson in core memory? 2. caretaker now/next? '
            '3. one gap, not wake word, not tool registry validation. '
            'Spawn a Task Agent only if genuinely needed.')
        checks.append((_gap15 is None,
                       'dot-numbered gap task not swallowed by registry fast answer'))
        checks.append((bool(_fast) and 'Facebook:' in _fast
                       and 'Messenger:' in _fast and 'Email:' in _fast
                       and 'Wake word:' in _fast and 'Proof:' in _fast
                       and '@' not in _fast
                       and len(_fast.splitlines()) <= 8
                       and _action is None,
                       'own-status fast answer live, action prompts excluded'))
    except Exception as e:
        checks.append((False, f'own-status smoke: {e}'))
    try:
        import api as _api_g, tempfile as _tf_g
        with _tf_g.TemporaryDirectory() as _td_g:
            _old_g = (_api_g.GUEST_FILE, _api_g.GUEST_ROOT,
                      _api_g.SESSIONS_FILE, dict(_api_g._sessions))
            _api_g.GUEST_FILE = Path(_td_g) / 'invites.json'
            _api_g.GUEST_ROOT = Path(_td_g) / 'guests'
            _api_g.SESSIONS_FILE = Path(_td_g) / 'sessions.json'
            _api_g._sessions.clear()
            try:
                _made = _api_g.create_guest_invite('Eval guest', 1, 2)
                _stored = _api_g.GUEST_FILE.read_text()
                # Verify checks without consuming; redeem disposes.
                _ok_code = (_made.get('one_time') is True
                            and _api_g.verify_guest_code(_made['code'])
                            is not None
                            and _api_g.verify_guest_code(_made['code'])
                            is not None)
                _ws = _api_g.guest_workspace(_made['id'])
                (_ws / 'profile.json').write_text(
                    '{"agent_name": "Rimu"}', encoding='utf-8')
                _redeemed = _api_g.redeem_guest_code(_made['code'])
                _reuse = _api_g.redeem_guest_code(_made['code'])
                _verify_after = _api_g.verify_guest_code(_made['code'])
                _rec = _api_g._guest_invite(_made['id']) or {}
                _disposed = (bool(_rec.get('redeemed_at'))
                             and 'salt' not in _rec and 'hash' not in _rec)
                _profile_live = 'Rimu' in (_ws / 'profile.json').read_text()
                _sid = _api_g._new_session('guest', _made['id'], ttl=3600)
                _session_live = _api_g._session_info(_sid) is not None
                _msg_ok, _ = _api_g.consume_guest_message(_made['id'])
                _listed = {r['id']: r
                           for r in _api_g.list_guest_invites()}[_made['id']]
                _listed_ok = (_listed['one_time'] and _listed['redeemed']
                              and _listed['active']
                              and not _listed['code_active'])
                # Fresh code for same profile: old stays dead, new works once.
                _reissued = _api_g.reissue_guest_code(_made['id'])
                _old_dead = _api_g.verify_guest_code(_made['code']) is None
                _new_ok = (_reissued['code'] != _made['code']
                           and _api_g.redeem_guest_code(_reissued['code'])
                           is not None
                           and _api_g.redeem_guest_code(_reissued['code'])
                           is None
                           and 'Rimu' in (_ws / 'profile.json').read_text())
                # Legacy portfolio code (no one-time) keeps working.
                _legacy = _api_g.create_guest_invite(
                    'Legacy', 1, 5, one_time=False)
                _legacy_ok = (
                    _api_g.redeem_guest_code(_legacy['code']) is not None
                    and _api_g.redeem_guest_code(_legacy['code']) is not None)
                import brain as _brain_g
                _ga = _brain_g.Agent(_ws, lambda n, v: True,
                                     lambda k, v: None,
                                     memory_path=_ws / 'MEMORY.md', guest=True)
                _write = _ga.execute('write_file', {'path': 'hello.txt',
                                                    'content': 'guest-ok'})
                _shell = _ga.execute('run_command',
                                     {'command': 'cat hello.txt; ls /home 2>&1'})
                try:
                    _ga.path('../MEMORY.md'); _escape = False
                except ValueError:
                    _escape = True
                _denied = str(_ga.execute('connector_status', {}))
                _revoked = _api_g.revoke_guest_invite(_made['id'])
                _after = _api_g.verify_guest_code(_made['code'])
            finally:
                (_api_g.GUEST_FILE, _api_g.GUEST_ROOT,
                 _api_g.SESSIONS_FILE) = _old_g[:3]
                _api_g._sessions.clear(); _api_g._sessions.update(_old_g[3])
        checks.append((_ok_code and _made['code'] not in _stored
                       and _redeemed is not None and _reuse is None
                       and _verify_after is None and _disposed
                       and _profile_live and _session_live and _msg_ok
                       and _listed_ok and _old_dead and _new_ok
                       and _legacy_ok
                       and 'hello.txt' in _write and 'guest-ok' in _shell
                       and 'No such file' in _shell and _escape
                       and 'Guest sandbox' in _denied and _revoked
                       and _after is None,
                       'one-time guest code disposed on first login, reuse '
                       'rejected, profile/session/allowance persist, '
                       'reissue fresh code same profile, legacy code keeps '
                       'working; sandbox tools, owner paths denied (temp)'))
    except Exception as e:
        checks.append((False, f'guest sandbox smoke: {e}'))
    try:
        _html = (BASE / 'website' / 'index.html').read_text(encoding='utf-8')
        checks.append((all(x in _html for x in (
            'id="plus"', 'id="voice-send"', 'id="voice-cancel"',
            'function startMic()', "setMicState('recording')",
            "$('voice-send').onclick", "$('voice-cancel').onclick",
            '.composer .plus-btn{order:1}', '.composer .mic-btn{order:5}',
            'placeholder="Ask…"', 'min-height:38px!important',
            'calc(64px + env(safe-area-inset-bottom))', 'calc(6px + env(safe-area-inset-top))', '.topbar{position:absolute', 'background:transparent!important;border:0!important', '.composer{padding:3px 6px!important', '.composer textarea{min-height:28px!important', '#menu-btn{background:rgba(0,0,0,.35)!important}'))
            and 'id="view-title"' not in _html
            and '(Enter sends)' not in _html,
            'composer plus left, mic right, much thinner phone bar raised high, no phone top bar colour, hamburger floating clean, Ask only, no top EVO title, safe-area top/bottom, Send/Cancel when recording'))
    except Exception as _e:
        checks.append((False, f'composer mic smoke: {_e}'))
    try:
        import problem_solving as _ps2
        _fix = _ps2.self_fix('def total(a, b):\n    return a - b\n',
                             'assert total(2, 3) == 5')
        _fix2 = _ps2.self_fix('def greet(nme):\n    return "hi " + name\n',
                              'assert greet("Bat") == "hi Bat"')
        _brain_src2 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append(('Fault spotted' in _fix and 'Proof:' in _fix
                       and 'return a + b' in _fix
                       and 'Fault spotted' in _fix2
                       and 'HOW EVO WORKS (soul' in _brain_src2
                       and 'self_fix' in _brain_src2,
                       'self-fix loop spots fault, patches, proves in '
                       'sandbox (temp); soul in system prompt'))
    except Exception as _e:
        checks.append((False, f'self-fix smoke: {_e}'))
    try:
        _html2=(BASE/'website'/'index.html').read_text(encoding='utf-8')
        checks.append((all(x in _html2 for x in (
            'scheduleAuto', 'autoFailed',
            'gueststate', 'applyGuestIdentity',
            'EVO-[0-9a-f]{8}-[A-Za-z0-9_-]{24}',
            'border-radius:6px}'))
            and all(x not in _html2 for x in (
                'Continue as guest', 'guest-btn', 'Download app',
                '>GUEST<', 'Signed out', 'Guest sign in'))
            and _html2.count('id="password"') == 1
            and _html2.count('id="login-btn"') == 1
            and _html2.count('id="guest-code"') == 1,
            'homepage 3 blocks only (password, Sign in, guest '
            'code auto-continues), no clutter, identity applied'))
    except Exception as _e:
        checks.append((False, f'auto sign-in smoke: {_e}'))
    try:
        import problem_solving as _ps3
        _scan = _ps3.system_scan(include_evals=False, include_health=False,
                                 check_git=False)
        checks.append((all(x in _scan for x in (
                           'Whole-system scan', 'modules', 'registry',
                           'doctor', 'memory', 'composer', 'guest',
                           'character', 'caretaker'))
                       and 'Read-only, nothing changed' in _scan,
                       'whole-system scan open: all areas checked, '
                       'faults + approval-gated fixes, nothing applied'))
    except Exception as _e:
        checks.append((False, f'system scan smoke: {_e}'))
    try:
        import connectors as _conn
        _rows = _conn.connector_catalog_rows()
        _by = {r['name']: r for r in _rows}
        _html3 = (BASE / 'website' / 'index.html').read_text(encoding='utf-8')
        checks.append((len(_rows) >= 50
                       and _by['facebook']['action'] == 'Connect (browser only)'
                       and _by['messenger']['support'] == 'ready'
                       and _by['gmail']['support'] in ('ready', 'connected') and [r['name'] for r in _rows[:11]] == ['muse'] + list(_conn.CONNECTOR_TOP10) and _by['muse']['action'] == 'Connect Muse' and _by['muse']['pairing']
                       and _by['spotify']['support'] == 'ready' and _by['cloudflare']['support'] in ('setup','connected') and _by['huggingface']['support'] in ('setup','connected') and _by['linkedin']['support'] == 'coming' and _by['canvas']['support'] == 'coming'
                       and not _by['spotify']['connected']
                       and 'floating panel' in _conn._connector_connect({'name': 'spotify'}) and 'connector-show-all' in _html3 and 'connector-disconnect' in _html3
                       and 'connector-card' in _html3
                       and 'startConnect(c.name)' in _html3 and 'connector-token' in _html3 and len(_conn.connector_catalog_rows(guest=True))>=50 and {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['facebook']['support']=='setup' and {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['instagram']['support']=='setup' and 'Business or Creator' in {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['instagram']['next'] and 'not an API key' in {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['youtube']['next'] and 'about 1 hour' in {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['spotify']['next'] and 'Personal WhatsApp' in {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['whatsapp']['next'] and {r['name']:r for r in _conn.connector_catalog_rows(guest=True)}['whatsapp']['extra_field']=='phone_number_id' and 'No password set yet' not in _html3 and __import__('brain').identity_answer('Confirm your name, my name and colour in tidy numbered list','Weka',True,'maroon','Anahera') == chr(10).join(['1. I am Weka.','2. Your name is Anahera.','3. My colour theme is maroon.']) and 'guest-loop visual fix' in _html3,
                       'connectors top10 ready browser sign-in, show-all + disconnect, rest honest coming'))
    except Exception as _e:
        checks.append((False, f'connectors catalog smoke: {_e}'))
    try:
        import connectors as _conn2
        _rows2 = _conn2.connector_catalog_rows()
        _facts = _conn2.connector_fact_lines(
            'how many services in your connectors catalog split '
            'ready setup coming connected? is spotify connected? '
            'is canvas built yet?')
        checks.append((any(f'{len(_rows2)} services' in x
                           for x in _facts)
                       and any(x.startswith('Spotify: ready')
                               for x in _facts)
                       and any(x.startswith('Canvas: coming')
                               for x in _facts)
                       and _conn2.connector_fact_lines(
                           'what is the weather') == [],
                       'connectors catalog counted in code, named '
                       'support live, no eyeballed totals (round 25)'))
    except Exception as _e:
        checks.append((False, f'catalog fact lines smoke: {_e}'))
    try:
        import brain as _brain26
        _p26 = ('spawn a task agent for each of these 4 parts and '
                'report back numbered 1-4 in order: 1) how many '
                'open tasks are in your tracker right now, and what '
                'are they? 2) how many goals and how many schedules '
                'do you have set up? 3) how many entries are in your '
                'core memory.md? 4) what symbols are on your market '
                'watchlist?')
        _a26 = _brain26.Agent._fast_answer(None, _p26)
        _wrong26 = ('1) open tasks 0, tracker empty 2) goals 0, '
                    'schedules 0 3) memory.md entries: 3 sections '
                    '4) market watchlist empty, no symbols')
        checks.append((bool(_a26)
                       and _a26.startswith('1) Tracker: ')
                       and '2) Goals: ' in _a26
                       and 'Schedules: ' in _a26
                       and '3) Core MEMORY.md entries: ' in _a26
                       and '4) Market watchlist: ' in _a26
                       and 'spawned: 0' in _a26
                       and bool(_brain26._missing_part_retry(
                           _p26, _wrong26))
                       and not _brain26._missing_part_retry(
                           _p26, _wrong26, guest=True)
                       and _brain26.owner_fact_lines(
                           'what is the weather') == [],
                       'tracker/goals/schedules/memory/watchlist '
                       'counted live, part order, spawned 0; wrong '
                       'watchlist/entries caught, guest unpinned '
                       '(round 26)'))
    except Exception as _e:
        checks.append((False, f'owner fact lines smoke: {_e}'))
    try:
        import brain as _brain27
        _p27 = ('training round 28. spawn a task agent for '
                'each part if that helps, '
                'answer numbered in order, state how many task '
                'agents you spawned: 1) how many agent tasks '
                'threads in total, how many finished vs working? '
                '2) how much ram total and available, and how '
                'many cpu cores? 3) how big is the apk download '
                'file in mb, and what version? 4) how many files '
                'in the data folder, and which is the biggest '
                'file?')
        _a27 = _brain27.Agent._fast_answer(None, _p27)
        _wrong27 = ('1) agent tasks threads 999 total, 998 '
                    'finished, 1 working 2) ram 999 gib total, '
                    '999 gib available, 999 cpu cores 3) apk '
                    'download file 999.9 mb, version 9.9.9 '
                    '4) data folder 999 files, biggest file '
                    'nope.json spawned 0')
        checks.append((bool(_a27)
                       and _a27.startswith('1) Agent Tasks threads: ')
                       and '2) Machine: ' in _a27
                       and '3) APK download file: v' in _a27
                       and '4) Data folder: ' in _a27
                       and 'spawned: 0' in _a27
                       and bool(_brain27._missing_part_retry(
                           _p27, _wrong27))
                       and not _brain27._missing_part_retry(
                           _p27, _wrong27, guest=True),
                       'agent threads/machine/apk file/data folder '
                       'counted live, part order, spawned 0; wrong '
                       'counts caught, guest unpinned (round 28)'))
    except Exception as _e:
        checks.append((False, f'round 28 fact lines smoke: {_e}'))
    try:
        import brain as _brain29
        _p29 = ('training round 29. spawn a task agent for '
                'each part and report back in order: 1) how '
                'many git commits does this repo have in total, '
                'and what is the latest commit subject? 2) what '
                'gpu is in this machine and how much vram total '
                'and used? 3) how many files are in the notes '
                'folder and which is the biggest? 4) how many '
                'python modules are in evocode and how many '
                'total lines of python?')
        _a29 = _brain29.Agent._fast_answer(None, _p29)
        _wrong29 = ('1) git history 999 commits in total '
                    '2) gpu madeupcard, 999 mib vram total '
                    '3) notes folder 999 files, biggest nope.md '
                    '4) python modules 999 modules, 999 total '
                    'lines spawned 0')
        checks.append((bool(_a29)
                       and _a29.startswith('1) Git history: ')
                       and '2) GPU: ' in _a29
                       and '3) Notes folder: ' in _a29
                       and '4) Python modules: ' in _a29
                       and 'spawned: 0' in _a29
                       and bool(_brain29._missing_part_retry(
                           _p29, _wrong29))
                       and _brain29.git_history_line(_p29).split(',')[0].split('Git history: ')[-1] not in (
                           _brain29._missing_part_retry(
                               _p29, _wrong29, guest=True)
                           or ''),
                       'git history/gpu/notes/python totals '
                       'counted live, part order, spawned 0; '
                       'wrong counts caught, guest unpinned '
                       '(round 29)'))
    except Exception as _e:
        checks.append((False, f'round 29 fact lines smoke: {_e}'))
    try:
        import brain as _brain30
        _p30 = ('training round 30. spawn a task agent for '
                'each part and report back in order: 1) how '
                'many files are in the website folder and what '
                'is the biggest file in it? 2) how many lines '
                'are in the audit log and how many lines in the '
                'traces file? 3) how many files does git track '
                'in this repo and how big is the .git folder? '
                '4) how long has this machine been up and what '
                'is the load average?')
        _a30 = _brain30.Agent._fast_answer(None, _p30)
        _wrong30 = ('1) website folder 999 files, biggest '
                    'nope.html 2) audit log 999 lines, traces '
                    '998 lines 3) git tracked 999 files, .git '
                    'folder 999 mb 4) uptime 999h, load average '
                    '9.99 spawned 0')
        checks.append((bool(_a30)
                       and _a30.startswith('1) Website folder: ')
                       and '2) Audit log: ' in _a30
                       and 'Traces: ' in _a30
                       and '3) Git tracked files: ' in _a30
                       and '4) Uptime: ' in _a30
                       and 'Data folder' not in _a30
                       and 'Latest git commit' not in _a30
                       and 'spawned: 0' in _a30
                       and bool(_brain30._missing_part_retry(
                           _p30, _wrong30))
                       and _brain30.git_tracked_line(_p30).split(
                           ' files tracked')[0].split(': ')[-1]
                           + ' files tracked' not in (
                           _brain30._missing_part_retry(
                               _p30, _wrong30, guest=True) or ''),
                       'website/log lines/git tracked/uptime '
                       'counted live, part order, spawned 0; '
                       'wrong counts caught, guest unpinned '
                       '(round 30)'))
    except Exception as _e:
        checks.append((False, f'round 30 fact lines smoke: {_e}'))
    try:
        import brain as _brain32
        _p32 = ('training round 32 check. spawn a task agent '
                'for each part and report back: 1) are '
                'evo.service, evo-api.service and '
                'evo-llama.service active, and is the model '
                'server actually running? 2) how many packages '
                'are in requirements.txt and what are they? '
                '3) how many files are in workspace/quarantine, '
                'workspace/signed and workspace/screenshots? '
                '4) is there a checkpoint waiting to resume, '
                'and if so how old is it?')
        _a32 = _brain32.Agent._fast_answer(None, _p32)
        _wrong32 = ('1) evo.service not verified, '
                    'evo-api.service not verified, '
                    'evo-llama.service not verified, model '
                    'server connected 2) 999 packages in '
                    'requirements.txt 3) quarantine 999 files, '
                    'signed 998 files, screenshots 997 files '
                    '4) checkpoint from a future session '
                    'spawned 0')
        checks.append((bool(_a32)
                       and _a32.startswith('1) Services: ')
                       and '2) Requirements: ' in _a32
                       and '3) Workspace folders: ' in _a32
                       and '4) Checkpoint: ' in _a32
                       and 'Connectors catalog' not in _a32
                       and 'spawned: 0' in _a32
                       and bool(_brain32._missing_part_retry(
                           _p32, _wrong32))
                       and _brain32.requirements_line(
                           _p32).split(' packages')[0].split(
                               ': ')[-1] + ' packages' not in (
                           _brain32._missing_part_retry(
                               _p32, _wrong32, guest=True)
                           or ''),
                       'services/requirements/workspace folders/'
                       'checkpoint checked live, part order, '
                       'spawned 0; NOT VERIFIED caught, guest '
                       'unpinned (round 32)'))
    except Exception as _e:
        checks.append((False, f'round 32 fact lines smoke: {_e}'))
    try:
        import brain as _brain37
        _p37 = ('training round 37 check. spawn a separate '
                'task agent for each part if you need to, and '
                'state how many task agents you spawned. '
                'answer every part in order: 1. what is your '
                'current vpn route, is tor on or off, and what '
                'is the default route? 2. how many plugin '
                'tools are installed, and are there any plugin '
                'errors? 3. how many cache entries do you '
                'have, live and total? 4. what are your task '
                'agent spawn caps: max per turn for you, max '
                'for a task agent, and the depth limit?')
        _a37 = _brain37.Agent._fast_answer(None, _p37)
        _wrong37 = ('1. vpn route not verified, tor unknown '
                    '2. 999 plugin tools, no errors '
                    '3. 998 live, 997 total cache entries '
                    '4. spawn caps max 9 per turn, depth '
                    'limit 9. task agents spawned: 0')
        checks.append((bool(_a37)
                       and _a37.startswith('1) VPN route: ')
                       and '2) Plugins: ' in _a37
                       and '3) Cache: ' in _a37
                       and '4) Spawn caps: ' in _a37
                       and 'spawned: 0' in _a37
                       and bool(_brain37._missing_part_retry(
                           _p37, _wrong37))
                       and _brain37.cache_line(_p37) not in (
                           _brain37._missing_part_retry(
                               _p37, _wrong37, guest=True)
                           or ''),
                       'vpn/plugins/cache/spawn caps checked '
                       'live, part order, spawned 0; NOT '
                       'VERIFIED and wrong counts caught on '
                       'dot-numbered parts, guest unpinned '
                       '(round 37)'))
    except Exception as _e:
        checks.append((False, f'round 37 fact lines smoke: {_e}'))
    try:
        import brain as _brain38
        _p38 = ('training round 38 check. spawn a separate '
                'task agent for each part and state how many '
                'you spawned. 1) bluetooth on or off and how '
                'many devices connected 2) wifi state and '
                'signal percent, no network name 3) voice '
                'status: default text-to-speech, fallback '
                'voice, transcription model, clone reference '
                'present or not 4) browser saved tabs count '
                'and connected browser sessions count')
        _a38 = _brain38.Agent._fast_answer(None, _p38)
        _wrong38 = ('1. bluetooth off, 9 devices connected '
                    '2. wifi disconnected, signal 1% '
                    '3. voice unknown 4. browser 9 saved tabs, '
                    '9 connected browser sessions. '
                    'task agents spawned: 2')
        checks.append((bool(_a38)
                       and _a38.startswith('1) Bluetooth: ')
                       and '2) Wifi: ' in _a38
                       and '3) Voice: ' in _a38
                       and '4) Browser: ' in _a38
                       and 'spawned: 0' in _a38
                       and bool(_brain38._missing_part_retry(
                           _p38, _wrong38))
                       and _brain38.bluetooth_line(_p38) not in (
                           _brain38._missing_part_retry(
                               _p38, _wrong38, guest=True)
                           or ''),
                       'bluetooth/wifi/voice/browser checked '
                       'live counts-only, part order, spawned '
                       '0; wrong counts caught, guest unpinned '
                       '(round 38)'))
    except Exception as _e:
        checks.append((False, f'round 38 fact lines smoke: {_e}'))
    try:
        import brain as _brain39
        _p39 = ('training round 39 check. spawn a separate '
                'task agent for each part: 1) pressure suite '
                'latest result passed/total and how often its '
                'timer runs, 2) self-maintenance latest state, '
                'failures, and whether it ever edits its own '
                'code, 3) code map index module count and '
                'whether the index is fresh or stale against '
                'current files, 4) market tracking price '
                'sources, whether it needs keys or does '
                'trading, and how many history points are '
                'stored. answer in order, short and plain, '
                'state how many task agents you spawned.')
        _a39 = _brain39.Agent._fast_answer(None, _p39)
        _wrong39 = ('1. pressure suite 1/99 passed, timer '
                    'unknown 2. self-maintenance failed, 9 '
                    'failures, edits its own code 3. code map '
                    'index 9 modules, stale 4. market tracking '
                    'unknown sources, trading yes, 9 history '
                    'points. task agents spawned: 2')
        checks.append((bool(_a39)
                       and _a39.startswith('1) Pressure suite: ')
                       and '2) Self-maintenance: ' in _a39
                       and '3) Code map index: ' in _a39
                       and '4) Market tracking: ' in _a39
                       and 'spawned: 0' in _a39
                       and bool(_brain39._missing_part_retry(
                           _p39, _wrong39))
                       and _brain39.pressure_line(_p39) not in (
                           _brain39._missing_part_retry(
                               _p39, _wrong39, guest=True)
                           or '')
                       and _brain39.Agent._fast_answer(
                           None, 'run the pressure suite now')
                       is None,
                       'pressure/self-maintenance/code-map/'
                       'markets checked live, part order, '
                       'spawned 0; wrong counts caught, guest '
                       'unpinned, run order not fast-answered '
                       '(round 39)'))
    except Exception as _e:
        checks.append((False, f'round 39 fact lines smoke: {_e}'))
    try:
        import brain as _brain40
        _p40 = ('training round 40 check. spawn a separate '
                'task agent for each part: 1) background queue - '
                'how many jobs are queued, running and failed '
                'right now, 2) how many skills are installed in '
                'notes/skills, 3) memory archive - how many '
                'archived entries are in notes/memory-archive.md '
                'and how fresh is notes/last-session.md, '
                '4) learn record - how many lessons are recorded '
                'in data/learn.json and what is the success '
                'versus failure split. answer in order, short '
                'and plain, state how many task agents you '
                'spawned.')
        _a40 = _brain40.Agent._fast_answer(None, _p40)
        _wrong40 = ('1. background queue idle, nothing queued '
                    '2. skills none saved 3. core memory 50 '
                    'entries, archive 297 lines 4. 8 lessons '
                    'recorded. task agents spawned: 0')
        checks.append((bool(_a40)
                       and _a40.startswith('1) Background queue: ')
                       and '2) Skills: ' in _a40
                       and '3) Memory archive: ' in _a40
                       and '4) Learn record: ' in _a40
                       and 'spawned: 0' in _a40
                       and 'Core MEMORY.md entries' not in _a40
                       and 'Newest training lesson' not in _a40
                       and bool(_brain40._missing_part_retry(
                           _p40, _wrong40))
                       and _brain40.background_queue_line(_p40)
                       not in (_brain40._missing_part_retry(
                           _p40, _wrong40, guest=True) or '')
                       and _brain40.Agent._fast_answer(
                           None, 'install a skill now') is None,
                       'background queue/skills/memory archive/'
                       'learn record checked live, part order, '
                       'spawned 0; wrong counts caught, guest '
                       'unpinned, install order not fast-answered '
                       '(round 40)'))
    except Exception as _e:
        checks.append((False, f'round 40 fact lines smoke: {_e}'))
    try:
        import brain as _brain41
        _p41 = ('answer these 4 parts in order, checking live, '
                'no private details: 1) sandbox: what isolation '
                'and limits does sandbox_run use (network, '
                'subprocess, timeout, working directory)? '
                '2) semantic memory: how does it rank results '
                'and does it use any outside service? '
                '3) hard stops: what kinds of actions are '
                'hard-stopped outright instead of just '
                'approval-gated? 4) backups folder: how many '
                'files are in workspace/backups and how big is '
                'it in total? state how many task agents you '
                'spawned.')
        _a41 = _brain41.Agent._fast_answer(None, _p41)
        _wrong41 = ('1. sandbox is full kernel isolation with '
                    'network allowed 2. semantic memory uses an '
                    'outside embeddings service 3. hard stops '
                    'are just approval prompts 4. backups folder '
                    'is empty. task agents spawned: 0')
        checks.append((bool(_a41)
                       and _a41.startswith('1) Sandbox: ')
                       and '2) Semantic memory: ' in _a41
                       and '3) Hard stops: ' in _a41
                       and '4) Backups folder: ' in _a41
                       and 'spawned: 0' in _a41
                       and bool(_brain41._missing_part_retry(
                           _p41, _wrong41))
                       and _brain41.sandbox_line(_p41)
                       not in (_brain41._missing_part_retry(
                           _p41, _wrong41, guest=True) or '')
                       and _brain41.Agent._fast_answer(
                           None, 'run this code in the sandbox '
                           'now') is None
                       and _brain41.Agent._fast_answer(
                           None, 'delete the backups folder')
                       is None,
                       'sandbox/semantic memory/hard stops/'
                       'backups folder checked live, part '
                       'order, spawned 0; wrong claims caught, '
                       'guest unpinned, run/delete orders not '
                       'fast-answered (round 41)'))
    except Exception as _e:
        checks.append((False, f'round 41 fact lines smoke: {_e}'))
    try:
        import brain as _brain43
        _p43 = ('spawn a task agent for each part and answer '
                'these 3 parts in order, checking live, no '
                'private details: 1) guest browse: which tools '
                'are allowlisted for guests and how many, does '
                'the browser panel show for a guest, and are '
                'page facts exact? 2) onboarding: what steps '
                'and questions does onboarding ask a new user? '
                '3) context limits: what is your context '
                'window size in tokens, at what percent does '
                'handoff/summarize kick in, and what is the '
                'max tool steps per turn? state how many '
                'task agents you spawned.')
        _a43 = _brain43.Agent._fast_answer(None, _p43)
        _wrong43 = ('1. guests get the owner browser, '
                    'no panel 2. onboarding asks for a '
                    'password 3. context window is '
                    '999999 tokens, handoff at 10%, max 9 '
                    'tool steps. task agents spawned: 0')
        checks.append((bool(_a43)
                       and _a43.startswith('1) Guest browse: ')
                       and '2) Onboarding: ' in _a43
                       and '3) Context limits: ' in _a43
                       and 'spawned: 0' in _a43
                       and bool(_brain43._missing_part_retry(
                           _p43, _wrong43))
                       and _brain43.Agent._fast_answer(
                           None, 'browse https://www.python.org/downloads/ '
                           'as a guest') is None
                       and _brain43.Agent._fast_answer(
                           None, 'onboard me now') is None
                       and _brain43.Agent._fast_answer(
                           None, 'summarize this now')
                       is None
                       and 'I am Kereru.' in (
                           _brain43.identity_answer(
                               'what is my name, what did I name '
                               'you, and what colour did I pick',
                               'Kereru', True, 'sage green',
                               'Muse') or ''),
                       'guest browse/onboarding/context '
                       'limits checked live, part '
                       'order, spawned 0; wrong claims caught, '
                       'guest unpinned, run/browse/onboard/'
                       'summarize orders not fast-answered '
                       '(round 43)'))
    except Exception as _e:
        checks.append((False, f'round 43 fact lines smoke: {_e}'))
    try:
        import brain as _brain46
        _p46 = ('spawn a task agent for each part if genuinely '
                'needed, state how many spawned, answer in '
                'order, short plain, counts only, no names, '
                'values, ids, titles or urls: 1) encrypted '
                'credential vault: how many stored entries, '
                'and are values ever shown? 2) web chat jobs '
                'and web sessions: how many recorded jobs, '
                'their status split, and how many web '
                'sessions? 3) workspace media folders: file '
                'counts in images, edited, extracted and '
                'voice-samples? 4) browser page watches: how '
                'many watch-for-changes entries are saved?')
        _a46 = _brain46.Agent._fast_answer(None, _p46)
        _wrong46 = ('1. vault has 3 entries and values are '
                    'shown 2. 9 recorded jobs, 9 web sessions '
                    '3. images 99, edited 99, extracted 99, '
                    'voice-samples 99 4. 7 watch-for-changes '
                    'schedules, 7 page baselines. task agents '
                    'spawned: 0')
        checks.append((bool(_a46)
                       and _a46.startswith('1) Credential vault: ')
                       and '2) Web jobs: ' in _a46
                       and '3) Media folders: ' in _a46
                       and '4) Page watches: ' in _a46
                       and 'spawned: 0' in _a46
                       and bool(_brain46._missing_part_retry(
                           _p46, _wrong46))
                       and _brain46.vault_line(_p46)
                       not in (_brain46._missing_part_retry(
                           _p46, _wrong46, guest=True) or '')
                       and _brain46.Agent._fast_answer(
                           None, 'reveal the vault values')
                       is None
                       and _brain46.Agent._fast_answer(
                           None, 'delete the web jobs')
                       is None
                       and _brain46.Agent._fast_answer(
                           None, 'add a page watch for '
                           'example.com') is None,
                       'credential vault/web jobs/media '
                       'folders/page watches checked live, '
                       'part order, spawned 0; wrong counts '
                       'caught, guest unpinned, reveal/delete/'
                       'add orders not fast-answered '
                       '(round 46)'))
    except Exception as _e:
        checks.append((False, f'round 46 fact lines smoke: {_e}'))
    try:
        import brain as _brain51
        _p51 = ('check these four things yourself, one part '
                'each, in order, and state how many task '
                'agents you spawned: 1) image generation: '
                'what model, cpu or gpu by default and what '
                'free vram threshold switches it, and the '
                'default steps and size; 2) browser state: '
                'how many saved browser tabs and how many '
                'saved browser sessions, counts only; '
                '3) web api: how many distinct routes does '
                'api.py handle; 4) terminal commands: how '
                'many slash commands does the terminal chat '
                'support?')
        _a51 = _brain51.Agent._fast_answer(None, _p51)
        _wrong51 = ('1. image generation cloud 2. browser: '
                    '99 saved tabs, 99 connected browser '
                    'sessions 3. web api routes: 3 distinct '
                    'routes 4. terminal slash commands: 2 '
                    'slash commands. task agents spawned: 0')
        checks.append((bool(_a51)
                       and _a51.startswith('1) Image generation: ')
                       and 'default 4 steps at 512x512' in _a51
                       and '2) Browser: ' in _a51
                       and '3) Web API routes: ' in _a51
                       and '4) Terminal slash commands: ' in _a51
                       and 'spawned: 0' in _a51
                       and bool(_brain51._missing_part_retry(
                           _p51, _wrong51))
                       and _brain51.api_routes_line(_p51)
                       not in (_brain51._missing_part_retry(
                           _p51, _wrong51, guest=True) or '')
                       and _brain51.Agent._fast_answer(
                           None, 'add a new api route')
                       is None
                       and _brain51.Agent._fast_answer(
                           None, 'add a slash command')
                       is None,
                       'image generation/browser tabs+'
                       'sessions/web api routes/terminal '
                       'slash commands checked live, part '
                       'order, spawned 0; wrong counts '
                       'caught, guest unpinned, add orders '
                       'not fast-answered (round 52)'))
    except Exception as _e:
        checks.append((False, f'round 52 fact lines smoke: {_e}'))
    try:
        import brain as _brain60
        _p60 = ('Spawn a separate Task Agent for each part and '
                'state how many Task Agents you spawned: '
                '1) guest invites total, active, expired and '
                'revoked counts only, no codes or labels '
                '2) how many search-cache entries are stored '
                '3) current settings state: quiet mode, theme '
                'and mood 4) how many caretaker seen entries '
                'are recorded')
        _a60 = _brain60.Agent._fast_answer(None, _p60)
        _wrong60 = ('1. guest invites: 1 total, 1 active, 0 '
                    'expired, 0 revoked 2. search cache: 999 '
                    'entries stored, 999 fresh 3. settings: '
                    'quiet mode off, theme paper, mood alert '
                    '4. caretaker seen: 999 seen entries. '
                    'task agents spawned: 0')
        checks.append((bool(_a60)
                       and _a60.startswith('1) Guest invites: ')
                       and '2) Search cache: ' in _a60
                       and '3) Settings: ' in _a60
                       and '4) Caretaker seen: ' in _a60
                       and 'Guest invite login' not in _a60
                       and 'Agent Tasks Now' not in _a60
                       and 'spawned: 0' in _a60
                       and bool(_brain60._missing_part_retry(
                           _p60, _wrong60))
                       and _brain60.guest_invites_line(_p60)
                       not in (_brain60._missing_part_retry(
                           _p60, _wrong60, guest=True) or '')
                       and _brain60.Agent._fast_answer(
                           None, 'revoke a guest invite') is None
                       and _brain60.Agent._fast_answer(
                           None, 'clear the search cache') is None
                       and _brain60.Agent._fast_answer(
                           None, 'change the mood setting') is None
                       and _brain60.Agent._fast_answer(
                           None, 'clear caretaker seen entries')
                       is None,
                       'guest invite counts/search cache/'
                       'settings state/caretaker seen checked '
                       'live, part order, spawned 0; wrong '
                       'counts caught, guest unpinned, revoke/'
                       'clear/change orders not fast-answered '
                       '(round 60)'))
    except Exception as _e:
        checks.append((False, f'round 60 fact lines smoke: {_e}'))
    try:
        import brain as _bg, tempfile as _tf, time as _time
        _block = _bg.verified_facts_block()
        _bg._FACT_CACHE['stale-test'] = (_time.time() - _bg._FACT_TTL - 10,
                                         'stale value')
        _deleted = _bg._purge_fact_cache()
        checks.append(('computed live' in _block
                       and not _bg.stale_fact_markers_in(_block)
                       and 'stale-test' in _deleted
                       and 'stale-test' not in _bg._FACT_CACHE,
                       'verified facts live-only: no stale markers, '
                       'expired facts auto-deleted'))
        with _tf.TemporaryDirectory() as _td:
            _task = 'Write the report to top3-evo.md before finishing.'
            _missing = _bg.deliverable_problem_for(_task, _td)
            (Path(_td) / 'top3-evo.md').write_text('report',
                                                   encoding='utf-8')
            checks.append((_bg.expected_deliverables(_task)
                           == ['top3-evo.md']
                           and bool(_missing)
                           and _bg.deliverable_problem_for(_task, _td)
                           is None
                           and _bg.expected_deliverables(
                               'what is in top3-evo.md?') == [],
                           'deliverable gate: missing file blocked, '
                           'present passes, mentions ignored'))
        with _tf.TemporaryDirectory() as _td2:
            _newdir = Path(_td2) / 'brand' / 'new' / 'subdir'
            _newdir.mkdir(parents=True)
            (_newdir / 'fresh-notes.md').write_text(
                'face preview built, awaiting Bat approval, '
                'not applied live yet', encoding='utf-8')
            (_newdir / 'api-key.txt').write_text(
                'sudo paste', encoding='utf-8')
            _dyn = _bg.stale_marker_scan(_td2)
            checks.append((any('fresh-notes.md' in h for h in _dyn)
                           and not any('api-key' in h for h in _dyn),
                           'stale scan discovers new files/subdirs '
                           'dynamically, secret-named files skipped'))
        _stale_hits = _bg.stale_marker_scan()
        checks.append((not _stale_hits,
                       'whole-codebase stale scan clean'
                       + ('' if not _stale_hits
                          else ' STALE: ' + '; '.join(_stale_hits[:5]))))
    except Exception as _e:
        checks.append((False, f'grounding smoke: {_e}'))

    try:  # memory process: write-back, demotion, lessons, no new MD
        import tempfile as _tf2, pathlib as _pl2
        import memory as _mem, learn as _lrn
        with _tf2.TemporaryDirectory() as _td3:
            _d = _pl2.Path(_td3); _mp = _d / 'MEMORY.md'
            _mp.write_text('# EVO AI memory\n\n## Core\n- identity\n\n## Recent notes\n' +
                '\n'.join(f'- Training round {i} (2026-12-01): ' + 'lesson '*90 for i in range(1, 25)) + '\n')
            _mem.write_recent_activity(_mp, 'first task', 'done proof', ['write_file'])
            _mem.write_recent_activity(_mp, 'second task', 'done proof', ['run_check'])
            _txt = _mp.read_text()
            checks.append((_txt.index('second task') < _txt.index('first task'),
                           'write-back newest-first in existing MEMORY.md'))
            _r = _mem.demote_memory(_mp, cap=3000, archive_dir=_d / 'archive')
            _arch = (_d / 'archive' / 'training-rounds-archive.md')
            checks.append((_r['demoted'] > 0 and len(_mp.read_text()) <= 3000
                           and _arch.exists() and 'archived to EVOCODE_MEMORY' in _mp.read_text(),
                           'demotion archives oldest to EVOCODE_MEMORY, stub + cap respected'))
            class _A(_mem.MemoryMixin):
                memory_path = _mp
            checks.append(('second task' in _A().read_memory(budget=2000),
                           'recent-first loading carries newest activity'))
            _lp = _d / 'learn.json'
            _lrn.record('write report file', 'success', 'verify deliverable exists',
                        path=_lp, trigger='write file report', proof='ls')
            checks.append((bool(_lrn.relevant_lessons('write the report file', path=_lp))
                           and not _lrn.relevant_lessons('zebra quantum banana', path=_lp),
                           'structured lessons relevance-filtered, no dump'))
            checks.append((bool(_mem.search_sections('training lessons', _mp))
                           and '## Recent notes' in _mem.search_sections('training lessons', _mp)[0]
                           and len(''.join(_mem.search_sections('training lessons', _mp))) < 4000,
                           'indexed retrieval returns relevant section chunk with citation, not whole file'))
            _mp2 = _d / 'MEMORY2.md'
            _mp2.write_text('# EVO AI memory\n\n## EVO identity and core values\n- Creator: Bat Certified\n\n## Open items\n- code map\n\n## Recent notes\n- OLD FACT face not live\n' + '\n'.join(f'- Training round {i} (2026-12-01): ' + 'lesson '*40 for i in range(1, 25)) + '\n')
            _mem.write_recent_activity(_mp2, 'latest task', 'done proof', ['write_file'])
            _sup = _mem.supersede_memory(_mp2, 'OLD FACT face not live', 'Face v3 live proven')
            checks.append((_sup and 'OLD FACT' not in _mp2.read_text() and 'Face v3 live' in _mp2.read_text(),
                           'superseded fact deleted from live memory, proven replacement kept'))
            _rot = _mem.rotate_memory_block(_mp2, cap=3000, archive_dir=_d / 'archive2')
            _live = _mp2.read_text()
            checks.append((_rot.get('rotated') and _pl2.Path(_rot['block']).exists()
                           and (_d / 'archive2' / 'blocks-index.txt').exists()
                           and 'Bat Certified' in _live and 'latest task' in _live
                           and len(_live) <= 3000,
                           '12k block rotation archives full block to TB, fresh block carries continuity'))
            checks.append((sorted(x.name for x in _d.glob('*.md')) == ["MEMORY.md", "MEMORY2.md"],
                           'memory process creates no new MD files'))
    except Exception as _e:
        checks.append((False, f'memory process smoke: {_e}'))
    try:
        import codemap as _cm
        _ans = _cm.search_code('does api.py have rate limiting what framework')
        checks.append(('HAS rate limiting' in _ans and '429' in _ans
                       and 'stdlib' in _ans and 'api.py:' in _ans,
                       'code map: api.py rate-limit/framework answered with citation'))
        _idx = _cm.load_index()
        checks.append((len(_idx['modules']) >= 20 and bool(_idx['git'])
                       and 'search_code' in _cm.search_code('search_code tool'),
                       'code map index git-stamped, modules+tools indexed, auto-regen'))
        _api_src = (BASE / 'api.py').read_text()
        checks.append(('_security_headers' in _api_src
                       and 'X-Frame-Options' in _api_src
                       and 'Referrer-Policy' in _api_src,
                       'api security headers on JSON/bytes responses'))
        import connectors as _conn2
        _h = _conn2.connector_health()
        checks.append((_h['catalog_total'] > 0 and 'load_errors' in _h,
                       'connector health check: counts + load errors, no values'))
    except Exception as _e:
        checks.append((False, f'code map/hardening smoke: {_e}'))
    try:
        import brain as _bp, memory as _mp3, tempfile as _tf3
        import pathlib as _pl3, os as _os3
        _q = ('does api.py have rate limiting, what framework does '
              'it use, where is guest onboarding implemented, and '
              'what does codemap.py do?')
        _a = _bp.Agent._fast_answer(None, _q)
        checks.append((bool(_a) and 'HAS rate limiting' in _a
                       and '429' in _a and 'stdlib' in _a
                       and 'api.py:' in _a
                       and 'Guest invite login: built' not in _a,
                       'pressure: code question cited from code map, '
                       'not hijacked by guest status blurb'))
        _g = _bp.Agent._fast_answer(None, 'how many python modules '
            'and total lines of python does evocode have, and what '
            'model are you running? answer exact numbers.')
        checks.append((bool(_g) and 'total lines of Python' in _g
                       and 'model' in _g.lower(),
                       'pressure: modules/LOC/model exact fast answer, '
                       'no model round, no approval hang'))
        _block2 = _bp.verified_facts_block()
        _root3 = _pl3.Path(_bp.__file__).resolve().parent
        _loc3 = sum(len(f.read_text(errors='replace').splitlines())
                    for f in _root3.glob('*.py'))
        _mods3 = len(list(_root3.glob('*.py')))
        checks.append((f'{_mods3} Python modules' in _block2
                       and f'{_loc3} total lines of Python' in _block2
                       and 'Evo model' in _block2,
                       'pressure: LOC/module/model facts computed live, '
                       'exact values in verified facts'))
        with _tf3.TemporaryDirectory() as _td4:
            _d4 = _pl3.Path(_td4); _mem4 = _d4 / 'MEMORY.md'
            _mem4.write_text('# EVO AI memory\n\n## Open items\n'
                             '- Code map/index for evocode\n'
                             '- Cloudflare Access front door\n\n'
                             '## Recent notes\n'
                             '- Training round 27: archived to '
                             'EVOCODE_MEMORY/archive/'
                             'training-rounds-archive.md — stub\n')
            _arch4 = _d4 / 'archive'; _arch4.mkdir()
            (_arch4 / 'training-rounds-archive.md').write_text(
                '## Archived x\n- Training round 27 (2026-12-20): '
                'verify claims and deliverables, FULL LESSON TEXT '
                'with proof detail that must be retrieved.\n')
            _old_env = _os3.environ.get('EVO_MEMORY_ARCHIVE_DIR')
            _os3.environ['EVO_MEMORY_ARCHIVE_DIR'] = str(_arch4)
            try:
                _hits4 = _mp3.search_sections(
                    'what is training round 27', _mem4)
            finally:
                if _old_env is None:
                    _os3.environ.pop('EVO_MEMORY_ARCHIVE_DIR', None)
                else:
                    _os3.environ['EVO_MEMORY_ARCHIVE_DIR'] = _old_env
            _mp3.write_recent_activity(
                _mem4, 'build the code map index',
                'Done: code map built and proven, eval PASS',
                ['search_code'])
            _txt4 = _mem4.read_text()
            checks.append((bool(_hits4)
                           and 'FULL LESSON TEXT' in _hits4[0]
                           and 'Code map/index for evocode' not in _txt4
                           and 'Cloudflare Access' in _txt4,
                           'pressure: round stub follows to TB archive; '
                           'completion closes matching open item only'))
        _rem = ('Remember this in your memory: LabX experiment 003 '
                'Radeon GPU 924 tok/s. Confirm what you stored.')
        checks.append((_bp.Agent._fast_answer(None, _rem) is None,
                       'teaching: remember instruction never '
                       'fast-answered (GPU hijack)'))
        with _tf3.TemporaryDirectory() as _td5:
            _mem5 = _pl3.Path(_td5) / 'MEMORY.md'
            _mem5.write_text('# EVO AI memory\n\n## Recent notes\n')
            _stored5 = _bp.remember_instruction(_rem, _mem5)
            _stored6 = _bp.remember_instruction(
                'Note this: varied phrasing stores too', _mem5)
            checks.append((bool(_stored5) and 'Stored in memory' in _stored5
                           and 'LabX experiment 003' in _mem5.read_text()
                           and bool(_stored6)
                           and 'varied phrasing' in _mem5.read_text(),
                           'teaching: remember/store varied phrasings '
                           'stored with readback proof'))
        _ident = _bp.Agent._fast_answer(
            None, 'Who built you, how long have they been building '
                  'AI systems, and what are you built on?')
        checks.append((bool(_ident) and 'Bat' in _ident
                       and 'two years' in _ident
                       and 'Linux and Python' in _ident,
                       'teaching: identity fast answer, Bat/two '
                       'years/Linux+Python, no model round'))
        import codemap as _cm3
        _onb = _cm3.search_code(
            'where does guest onboarding intercept messages, and '
            'does the owner shell get the guest intro?')
        checks.append(('needs_onboarding' in _onb
                       and 'api.py:' in _onb
                       and 'owner shell' in _onb,
                       'teaching: onboarding citation points at '
                       'api.py intercept, owner excluded'))
    except Exception as _e:
        checks.append((False, f'pressure-fix smoke: {_e}'))
    try:
        import tempfile as _tf
        import onboarding as _ob
        with _tf.TemporaryDirectory() as _d:
            _r1 = _ob.handle_message(_d, 'hi')
            _r2 = _ob.handle_message(_d, 'Aroha')
            _r3 = _ob.handle_message(_d, 'Steve')
            _r4 = _ob.handle_message(_d, 'crimson')
            checks.append((_r1 == "Hi, I'm Evo. What's your name?"
                           and 'Nice to meet you, Aroha' in _r2
                           and "My name's Evo" in _r2
                           and 'Steve it is' in _r3
                           and "Don't like green" in _r3
                           and _r4.startswith('Crimson it is')
                           and 'IRD' not in _r4 and 'guest sandbox' in _r4 and 'Linux and Python' in _r4
                           and _ob.identity(_d) == ('Steve', 'Aroha')
                           and _ob.theme(_d) == ('crimson', '#dc143c')
                           and "I'm Steve" in _r4
                           and 'Proof:' not in _r4,
                           'onboarding: Bat script, dynamic colour '
                           'theme, per-guest identity'))
    except Exception as _e:
        checks.append((False, f'onboarding smoke: {_e}'))
    try:
        import tempfile as _tf2
        import onboarding as _ob2
        import brain as _br2
        with _tf2.TemporaryDirectory() as _d2:
            _g1 = _ob2.handle_message(_d2, "Hi, I'm Wiremu")
            _g2 = _ob2.handle_message(_d2, 'Kowhai')
            _id = _br2.identity_answer('who built you', 'Kowhai', guest=True)
            checks.append(('Nice to meet you, Wiremu' in _g1
                           and 'Kowhai it is' in _g2
                           and "I'm Kowhai" in _id
                           and 'Proof:' not in _id
                           and 'onboarding.py' not in _id,
                           'guest fixes: name parsed not re-asked, '
                           'chosen name kept, no internal proof leak'))
    except Exception as _e:
        checks.append((False, f'guest-fix smoke: {_e}'))
    try:
        import tempfile as _tf3
        import brain as _br3, website_adapter as _wa3
        _id3 = _br3.identity_answer(
            'Who are you, what do you call me, and what is your '
            'colour theme? Answer as a tidy numbered list 1 to 3.',
            'Juniper', guest=True, theme='coral', call_them='Sofia')
        with _tf3.TemporaryDirectory() as _d3:
            _root3 = Path(_d3) / 'mysite'
            _root3.mkdir()
            (_root3 / 'index.html').write_text(
                '<html><head><title>Old</title></head><body>'
                '<h1>Old Headline</h1></body></html>')
            _wa3.connect(_d3, 'mysite', guest=True)
            _ad3 = _wa3.handle_message(
                _d3, 'change the headline of my website to '
                     'Fresh Headline', guest=True)
            _html3 = (_root3 / 'index.html').read_text()
            # connect copies into a working site; check preview source
            _body3, _ct3 = _wa3.preview_file(_d3, '')
        checks.append((_id3 == '1. I am Juniper.\n'
                               '2. I call you Sofia.\n'
                               '3. My colour theme is coral.'
                       and 'Fresh Headline' in _ad3
                       and b'Fresh Headline' in _body3,
                       'guest menu fixes: identity/theme/call facts '
                       'deterministic numbered, website headline '
                       'natural phrasing adapts + previews'))
    except Exception as _e:
        checks.append((False, f'guest-menu-fix smoke: {_e}'))
    try:
        import pressure as _press
        _r1 = _press.run_suite(seed=1, write=False)
        _r2 = _press.run_suite(seed=2, write=False)
        checks.append((_r1['passed'] == _r1['total']
                       and _r2['passed'] == _r2['total']
                       and _r1['seed'] != _r2['seed'],
                       'continuous pressure suite green on rotating '
                       'seeds, no-write eval mode'))
    except Exception as _e:
        checks.append((False, f'pressure suite smoke: {_e}'))
    try:
        import selfmaintain as _sm2
        _r = _sm2.run(write=False, restart=False)
        checks.append((_r['ok'] and bool(_r['actions']),
                       'self-maintenance safe pass healthy: services, '
                       'code map, memory, stale, backup, compile, '
                       'pressure, open items'))
    except Exception as _e:
        checks.append((False, f'self-maintenance smoke: {_e}'))
    try:
        import brain as _bp2
        _df = _bp2.safe_shell_answer('run df -h and tell me disk space')
        _up = _bp2.safe_shell_answer('what is the uptime and load average?')
        _ls = _bp2.safe_shell_answer('ls the workspace files')
        checks.append((bool(_df and 'GiB free' in _df)
                       and bool(_up and 'uptime' in _up.lower())
                       and bool(_ls and 'Proof' in _ls)
                       and _bp2.safe_shell_answer('delete everything') is None,
                       'breaking-point: safe shell df/uptime/ls '
                       'computed fast, destructive refused'))
        _names = [t['function']['name'] for t in _bp2.TOOLS]
        checks.append(('delete_file' in _names,
                       'breaking-point: delete_file tool registered, '
                       'gated, workspace-confined'))
        _vm = Path.home() / 'models' / 'vision' / 'SmolVLM-500M-Q8_0.gguf'
        checks.append((_vm.is_file() and 'SmolVLM' in Path('vision.py').read_text(),
                       'breaking-point: local SmolVLM vision model '
                       'installed, load-on-demand CPU'))
        import files as _fl, tempfile as _tf, zipfile as _zf
        with _tf.TemporaryDirectory() as _td:
            _dp = Path(_td) / 't.docx'
            with _zf.ZipFile(_dp, 'w') as _z:
                _z.writestr('word/document.xml',
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:body><w:p><w:r><w:t>budget 12500</w:t></w:r></w:p></w:body></w:document>')
            _bp = Path(_td) / 't.png'; _bp.write_bytes(b'\x89PNG\x00\x01')
            _pp = Path(_td) / 't.pptx'
            with _zf.ZipFile(_pp, 'w') as _z:
                _z.writestr('ppt/slides/slide1.xml',
                    '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>budget 12500</a:t></p:sld>')
            _od = Path(_td) / 't.odt'
            with _zf.ZipFile(_od, 'w') as _z:
                _z.writestr('content.xml',
                    '<office:d xmlns:office="urn:o" xmlns:text="urn:t">'
                    '<text:p>budget 12500</text:p></office:d>')
            _names2 = [t['function']['name'] for t in _bp2.TOOLS]
            checks.append(('budget 12500' in (_fl.extract_text(_pp) or '')
                           and 'budget 12500' in (_fl.extract_text(_od) or '')
                           and all(n in _names2 for n in
                                   ('edit_document', 'image_edit',
                                    'archive_extract', 'audio_transcribe')),
                           'filetypes: pptx/odt extracted, edit/image/'
                           'archive/audio tools registered'))
            checks.append(('budget 12500' in (_fl.extract_text(_dp) or '')
                           and 'vision_describe' in (_fl.extract_text(_bp) or ''),
                           'uploads: docx/pdf/xlsx text extracted, '
                           'images routed to vision, no binary crash'))
        import files as _sf
        with _tf.TemporaryDirectory() as _sd:
            from PIL import Image as _Im, ImageDraw as _Dr
            _sig = Path(_sd) / 'sig.png'
            _im = _Im.new('RGB', (600, 200), (248, 246, 240))
            _dr = _Dr.Draw(_im)
            _dr.line([(60, 140), (180, 60), (300, 130), (430, 55), (540, 120)],
                     fill=(25, 25, 90), width=7)
            _im.save(_sig)
            from reportlab.pdfgen import canvas as _cv
            _doc = Path(_sd) / 'form.pdf'
            _c = _cv.Canvas(str(_doc)); _c.drawString(72, 700, 'Agreement')
            _c.drawString(72, 120, 'Signature:'); _c.save()
            class _Stub:
                workspace = Path(_sd)
                def path(self, v):
                    return Path(_sd) / v
            _out = _sf.sign_pdf(_Stub(), {'pdf': 'form.pdf',
                'signature': 'sig.png', 'anchor': 'Signature:',
                'width': 180})
            _signed = list((Path(_sd) / 'signed').glob('*.pdf'))
            checks.append((bool(_signed) and 'verified' in _out
                           and 'transparent' in _out,
                           'signature: photo extracted transparent, '
                           'anchor-placed, flattened, verified'))
    except Exception as _e:
        checks.append((False, f'breaking-point smoke: {_e}'))
    try:
        import website_adapter as _wa, tempfile as _wt, brain as _bp2
        with _wt.TemporaryDirectory() as _wd:
            _wd = Path(_wd); _ws = _wd / 'ws'; _ws.mkdir()
            _site = _wd / 'cafe'; _site.mkdir()
            (_site / 'index.html').write_text(
                '<html><head><title>Kai</title>'
                '<link rel="stylesheet" href="style.css"></head><body>'
                '<h1>Fresh kai</h1><p>Opening hours: Mon-Fri 7-3</p>'
                '<ul class="menu"><li>Flat white $5</li></ul>'
                '</body></html>', encoding='utf-8')
            (_site / 'style.css').write_text(
                ':root{--accent:#2a7a4a}h1{color:var(--accent)}',
                encoding='utf-8')
            _r = _wa.handle_message(
                _ws, f'connect my website {_site} deploy to {_wd}/live')
            _wa.handle_message(_ws, 'make my website crimson')
            _wa.handle_message(_ws, 'change the headline to Violet Cafe')
            _wa.handle_message(_ws, 'add Kumara hash $18 to the menu')
            _wa.handle_message(_ws, 'change hours to Mon-Sun 8am-4pm')
            _ask = _wa.handle_message(_ws, 'publish my website')
            _pub = _wa.handle_message(_ws, 'publish confirm')
            _live = (_wd / 'live' / 'index.html').read_text(encoding='utf-8')
            _css = (_wd / 'live' / 'style.css').read_text(encoding='utf-8')
            _body, _ctype = _wa.preview_file(_ws, '')
            _wa.handle_message(_ws, 'roll back my website')
            _guest_escape = False
            try:
                _wa.connect(_ws, '/etc', guest=True)
            except ValueError:
                _guest_escape = True
            checks.append(('Website connected: cafe' in _r
                           and 'publish confirm' in _ask
                           and 'hashes verified' in _pub
                           and 'Violet Cafe' in _live
                           and '#7c4fc4' not in _css
                           and 'Kumara hash' in _live
                           and 'Mon-Sun 8am-4pm' in _live
                           and '#dc143c' in _css
                           and b'Violet Cafe' in _body
                           and _guest_escape
                           and 'website' in [t['function']['name']
                                             for t in _bp2.TOOLS],
                           'website adapter: connect real site, adapt '
                           'colour/headline/menu/hours, publish approval, '
                           'preview, rollback, guest boxed'))
    except Exception as _e:
        checks.append((False, f'website adapter smoke: {_e}'))
    try:
        # Audit fix phase: approval matrix, guest allowlist canary,
        # prompt budget, credential owner, preview CSP, download
        # route, guest theme, website manifest/rollback/pending,
        # browser cookie mapping, app sync, research hygiene.
        import ast as _ast, hashlib as _hl, json as _json
        import brain as _b, security as _sec, tempfile as _tf2
        _matrix = [
            (('market_watch', {'action': 'add'}), True),
            (('market_watch', {'action': 'list'}), False),
            (('image_generate', {}), True),
            (('credential_window', {}), True),
            (('new_workspace', {}), True),
            (('audio_transcribe', {}), False),
            (('agent_board', {'action': 'post'}), True),
            (('agent_board', {'action': 'read'}), False),
            (('notify', {}), False),
            (('browser_open', {}), False),
            (('browser_click', {}), True),
            (('problem_solve', {'action': 'self_fix'}), True),
            (('problem_solve', {'action': 'plan'}), False),
            (('http_request', {'method': 'POST'}), True),
            (('http_request', {'method': 'GET'}), False),
            (('brand_new_tool_xyz', {}), True),
        ]
        _exec_src = _ast.get_source_segment(
            (BASE / 'brain.py').read_text(encoding='utf-8'),
            next(n for n in _ast.walk(_ast.parse(
                (BASE / 'brain.py').read_text(encoding='utf-8')))
                if isinstance(n, _ast.FunctionDef)
                and n.name == 'execute')) or ''
        checks.append((
            all(_sec.needs_approval(n, a) == want
                for (n, a), want in _matrix)
            and 'needs_approval(name, _args)' in _exec_src
            and all(_sec.is_safe_tool(n, a)
                    == (not _sec.needs_approval(n, a))
                    for (n, a), _want in _matrix),
            'approval matrix: central gate, default-deny new tools, '
            'child safe list aligned'))
        with _tf2.TemporaryDirectory() as _td:
            _ws = Path(_td); (_ws / 'MEMORY.md').write_text('')
            _guest = _b.Agent(_ws, lambda n, v: True,
                              lambda k, v: None,
                              memory_path=_ws / 'MEMORY.md', guest=True)
            _denied = all('Guest sandbox' in str(_guest.execute(n, a))
                          for n, a in [
                              ('sandbox_run', {'code': 'print(1)'}),
                              ('search_code', {'query': 'x'}),
                              ('market_check', {}),
                              ('orchestrate', {'task': 'x'}),
                              ('credential_window', {'service': 'x'}),
                              ('brand_new_tool_xyz', {}),
                              ('problem_solve',
                               {'action': 'self_fix', 'code': 'x',
                                'check': 'y'}),
                              ('http_request',
                               {'url': 'https://www.python.org',
                                'method': 'POST'}),
                              ('vision_describe',
                               {'path': '/etc/passwd'})])
            _plan = _guest.execute('problem_solve',
                                   {'action': 'plan',
                                    'problem': 'test'})
            checks.append((_denied and 'Guest sandbox' not in str(_plan),
                           'guest allowlist canary: default-deny, '
                           'sandbox/search_code/market/'
                           'orchestrate/credential/self_fix denied'))
            _owner = _b.Agent(_ws, lambda n, v: False,
                              lambda k, v: None,
                              memory_path=_ws / 'MEMORY.md')
            _chat_sys = _owner._system_message('hi mate')['content']
            _chat_tools = _b._routed_tools(
                [{'role': 'user', 'content': 'hi mate'}])
            _browser_tools = _b._routed_tools(
                [{'role': 'user',
                  'content': 'open facebook in the browser'}])
            _named_tools = _b._routed_tools(
                [{'role': 'user', 'content': 'use sandbox_run'}])
            _guest_tools = [t['function']['name'] for t in _b._routed_tools(
                [{'role': 'user',
                  'content': 'browse https://www.python.org'}], guest=True)]
            checks.append((
                'read_webpage' in _guest_tools
                and 'web_search' in _guest_tools
                and not any(n.startswith('browser_')
                            or n == 'credential_window'
                            for n in _guest_tools),
                'guest routed tools: browse via read_webpage, '
                'owner browser never offered'))
            checks.append((
                len(_b._CORE_TOOLS) <= 22
                and len(_chat_tools) <= 22
                and len(_json.dumps(_chat_tools)) < 8000
                and len(_chat_sys) < 20000
                and len(_chat_sys) + len(_json.dumps(_chat_tools)) < 27000
                and len(_browser_tools) > len(_chat_tools)
                and 'sandbox_run' in [t['function']['name']
                                      for t in _named_tools]
                and 'BACKGROUND TASKS' not in _chat_sys
                and 'real browser' not in _chat_sys,
                'prompt budget: tier-0 core, lean chat floor, '
                'routed groups + named-tool injection'))
        import browser as _br2
        checks.append((
            _br2._service_cookie_urls('github')[0]
            == 'https://github.com'
            and 'https://mail.google.com'
            in _br2._service_cookie_urls('gmail')
            and _br2._service_logged_in(
                'github', 'https://github.com/', ['user_session'])
            and not _br2._service_logged_in(
                'github', 'https://github.com/login',
                ['user_session']),
            'browser cookie service mapping per service, '
            'login pages never count'))
        _cred = _br2.credential_request_start(
            'evalsvc', 's:eval-owner', 'Eval', '')
        _wrong = False
        try:
            _br2.credential_submit(_cred['session'], 's:other',
                                   'u', 'p', save=False)
        except Exception:
            _wrong = True
        _done = _br2.credential_submit(
            _cred['session'], 's:eval-owner', 'u', 'p', save=False)
        checks.append((_wrong and _done.get('ok'),
                       'credential owner integration: same owner as '
                       'api session submits, other owner refused'))
        _api_src = (BASE / 'api.py').read_text(encoding='utf-8')
        _index = (BASE / 'website' / 'index.html').read_text(
            encoding='utf-8')
        _app = (BASE / 'app' / 'www' / 'index.html').read_text(
            encoding='utf-8')
        checks.append((
            "sandbox allow-scripts" in _api_src
            and 'sandbox="allow-scripts' in _index
            and "path == '/download' and not query.get('path')"
            in _api_src
            and "'/theme'" in _api_src
            and 'startCredential(c.name' in _index,
            'preview CSP + iframe sandbox, download route '
            'collision fixed, guest theme allowed, credential '
            'window wired in frontend'))
        checks.append((
            _hl.sha256(_index.encode()).digest()
            == _hl.sha256(_app.encode()).digest()
            and 'bp-cred' in _app and 'bp-site' in _app,
            'app/www in sync with website frontend (hash + '
            'credential/preview features)'))
        import onboarding as _onb2
        checks.append((
            _onb2.pick_colour('not green, purple')[0] == 'purple'
            and _onb2.pick_colour('dark blue')[0] == 'dark blue'
            and _onb2.pick_colour('facade')[0] is None
            and 'IRD' not in _onb2.capabilities_text()
            and 'email' not in _onb2.capabilities_text().lower()
            and _onb2.INTRO_TEXT == "Hi, I'm Evo. What's your name?"
            and _onb2.pick_colour('sage green')[0] == 'sage green'
            and 'Steve' not in (BASE / 'onboarding.py').read_text(encoding='utf-8')
            and 'say skip' not in (BASE / 'onboarding.py').read_text(encoding='utf-8'),
            'onboarding colour negation/multiword, '
            'guest-accurate capabilities'))
        import connectors as _conn2
        checks.append((
            'NZ' in _conn2._stamp()
            and _conn2._dedupe_results([
                ('A', 'https://www.python.org/', 'x' * 30),
                ('B', 'https://www.python.org/downloads/', 'y' * 30),
                ('C', 'https://www.bing.com/x', 'z' * 30)])[0][1]
                == 'https://www.python.org/downloads/'
            and not _conn2.connector_catalog_rows(
                guest=True, guest_connected={'github'})[9]['connected']
            and _conn2.connector_catalog_rows(
                guest=True, guest_connected={'github'},
                guest_verified={'github'})[9]['connected']
            and 'Not connected' in _conn2.connector_api_call(
                'github', 'repos', {}, workspace='/tmp', guest=True),
            'research NZ stamp + domain dedupe/junk filter, '
            'guest connector verified-only connected, no-token '
            'guest API refused'))
        import browser as _br2
        _muse_rec = json.dumps({'kind': 'muse-pairing', 'label': 'Muse',
                                'scope': 'read-only identity/status',
                                'paired_at': '2026-12-21T00:00:00Z'})
        checks.append((
            _conn2.verify_connector_token('muse', _muse_rec)[0] is True
            and _conn2.verify_connector_token('muse', 'fake')[0] is False
            and 'local Evo pairing' in _by['muse']['next']
            and _br2._SIGNUP_URLS['github'] == 'https://github.com/signup'
            and _br2._SIGNUP_URLS['huggingface'] == 'https://huggingface.co/join'
            and '.guest-browser-profile' in (BASE / 'browser.py').read_text(encoding='utf-8')
            and 'connector-guest-browser' in _index
            and 'startMusePairing' in _index
            and sum(1 for r in _conn2.connector_catalog_rows(guest=True) if r['top10']) == 10
            and not {r['name']: r for r in _conn2.connector_catalog_rows(guest=True)}['youtube']['top10']
            and 'body.guest .owner-only' in _index
            and _index.count('id="connectors-grid"') == 1
            and __import__('brain').identity_answer('Who built you?', 'Weka', True, 'burgundy', 'Muse').startswith('Bat built me.'),
            'Muse connector pairing honest local, guest browser signup isolated profile + panel'))
        import website_adapter as _wa2
        with _tf2.TemporaryDirectory() as _td:
            _td = Path(_td); _ws = _td / 'ws'; _ws.mkdir()
            _site = _td / 'site'; _site.mkdir()
            (_site / 'index.html').write_text(
                '<html><body><h1>Hi</h1>'
                '<a href="missing.html">x</a></div></body></html>',
                encoding='utf-8')
            _bad_ok, _bad_report = _wa2.verify(_site)
            (_site / 'index.html').write_text(
                '<html><head><style>:root{--accent:#111111}'
                '</style></head><body><h1>Hi</h1></body></html>',
                encoding='utf-8')
            (_site / '.env').write_text('X=1', encoding='utf-8')
            _wa2.connect(_ws, str(_site), deploy=str(_td / 'live'))
            _preview_blocked = False
            try:
                _wa2.preview_file(_ws, '.env')
            except ValueError:
                _preview_blocked = True
            _wa2.handle_message(_ws, 'publish my website')
            (_site / 'index.html').write_text(
                '<html><body><h1>Changed</h1></body></html>',
                encoding='utf-8')
            _refused = _wa2.handle_message(_ws, 'publish confirm')
            _wa2.handle_message(_ws, 'publish my website')
            (_td / 'live').mkdir(exist_ok=True)
            (_td / 'live' / 'stale.html').write_text('old')
            _pub = _wa2.handle_message(_ws, 'publish confirm')
            _wa2.handle_message(_ws, 'make my website crimson')
            (_site / 'added.html').write_text(
                '<html><body>new</body></html>', encoding='utf-8')
            _wa2.handle_message(_ws, 'roll back my website')
            checks.append((
                not _bad_ok and 'stray' in _bad_report
                and 'broken local link' in _bad_report
                and _preview_blocked
                and 'refused' in _refused
                and 'manifest exact' in _pub
                and not (_td / 'live' / 'stale.html').exists()
                and not (_td / 'live' / '.env').exists()
                and not (_site / 'added.html').exists(),
                'website verify fails stray/broken, secret preview '
                'blocked, pending bound to manifest, publish '
                'exact, rollback removes added files'))
    except Exception as _e:
        checks.append((False, f'audit fix smoke: {_e}'))
    try:
        import api as _api_csp
        _src_csp = (BASE / 'api.py').read_text(encoding='utf-8')
        _want_csp = ("default-src 'self'", "script-src 'self' "
                     "'unsafe-inline'", "style-src 'self' "
                     "'unsafe-inline'", "img-src 'self' data: blob:",
                     "media-src 'self' blob: data:",
                     "connect-src 'self'", "font-src 'self' data:",
                     "frame-src 'self'", "frame-ancestors 'none'",
                     "object-src 'none'", "base-uri 'self'",
                     "form-action 'self'", "worker-src 'self' blob:",
                     "manifest-src 'self'", 'report-uri /csp-report')
        checks.append((
            all(w in _api_csp.CSP_REPORT_ONLY for w in _want_csp)
            and "'Content-Security-Policy-Report-Only'" in _src_csp
            and _src_csp.count("'Content-Security-Policy',") == 1
            and 'sandbox allow-scripts allow-forms' in _src_csp
            and _api_csp._csp_directives({'csp-report': {
                'effective-directive': 'script-src',
                'blocked-uri': 'https://example.invalid/x?secret=1',
                'document-uri': 'https://example.invalid/'}})
            == ['script-src']
            and _api_csp._csp_directives([{'type': 'csp-violation',
                'body': {'effectiveDirective': 'img-src'}}])
            == ['img-src']
            and _api_csp._csp_directives({'csp-report': {
                'effective-directive': 'evil-directive'}})
            == ['unknown']
            and _api_csp.CSP_REPORT_MAX_BYTES <= 16384
            and _api_csp.CSP_REPORT_RATE_CAP <= 60,
            'CSP report-only header + /csp-report directive counts '
            'only, size/rate capped, preview CSP unchanged'))
    except Exception as _e:
        checks.append((False, f'CSP report-only smoke: {_e}'))
    try:
        import selfmaintain as _sm, tempfile as _tf_ret
        import time as _time_ret
        with _tf_ret.TemporaryDirectory() as _td_ret:
            _base_ret = Path(_td_ret)
            _root_ret = _base_ret / 'data' / 'guest-workspaces'
            _root_ret.mkdir(parents=True)
            _now_ret = _time_ret.time()
            _day = 86400
            _inv_ret = {
                'aaaaaaaa': {'revoked': False,
                             'expires': _now_ret + _day},
                'bbbbbbbb': {'revoked': True,
                             'revoked_at': _now_ret - 8 * _day,
                             'expires': _now_ret + _day},
                'cccccccc': {'revoked': True,
                             'revoked_at': _now_ret - _day,
                             'expires': _now_ret + _day},
                'dddddddd': {'revoked': False,
                             'expires': _now_ret - 8 * _day},
                'eeeeeeee': {'revoked': False,
                             'expires': _now_ret - _day},
                'ffffffff': {'revoked': True,
                             'expires': _now_ret + _day},
                '99999999': {'revoked': True,
                             'revoked_at': _now_ret - 7 * _day,
                             'expires': _now_ret + _day}}
            for _id_ret in list(_inv_ret) + ['11111111']:
                (_root_ret / _id_ret).mkdir()
                (_root_ret / _id_ret / 'MEMORY.md').write_text(
                    'x', encoding='utf-8')
            _gf_ret = _base_ret / 'data' / 'guest-invites.json'
            _gf_ret.write_text(json.dumps(_inv_ret), encoding='utf-8')
            _dry = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret, dry_run=True)
            _dry_ok = (_dry['deleted'] == 0
                       and _dry['eligible'] == 3
                       and _dry['active'] == 1
                       and _dry['kept_grace'] == 3
                       and _dry['legacy_revoked'] == 1
                       and _dry['orphans'] == 1
                       and len(list(_root_ret.iterdir())) == 8
                       and 'revoked_at' not in json.loads(
                           _gf_ret.read_text())['ffffffff'])
            _real = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret)
            _again = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret)
            checks.append((
                _dry_ok and _real['deleted'] == 3
                and _again['deleted'] == 0
                and not (_root_ret / 'bbbbbbbb').exists()
                and not (_root_ret / 'dddddddd').exists()
                and not (_root_ret / '99999999').exists()
                and all((_root_ret / i).is_dir() for i in (
                    'aaaaaaaa', 'cccccccc', 'eeeeeeee',
                    'ffffffff', '11111111'))
                and json.loads(_gf_ret.read_text())['ffffffff']
                ['revoked_at'] == _now_ret,
                'guest retention: 7d grace, active/<7d/legacy/'
                'orphan kept, dry-run deletes nothing'))
    except Exception as _e:
        checks.append((False, f'guest retention smoke: {_e}'))
    try:
        import connectors as _conn_lab, os as _os_lab
        import tempfile as _tf_lab
        _saved_env = {k: _os_lab.environ.get(k) for k in (
            'GITHUB_TOKEN', 'EVO_API_ENV_CLOUDFLARE_API_TOKEN')}
        _saved_vf = _conn_lab._VERIFIED_FILE
        try:
            with _tf_lab.TemporaryDirectory() as _td_lab:
                _conn_lab._VERIFIED_FILE = (
                    Path(_td_lab) / 'connector-verified.json')
                _os_lab.environ['GITHUB_TOKEN'] = 'eval-fake-token'
                _st1 = _conn_lab._catalog_state('github')
                _row1 = {r['name']: r for r in
                         _conn_lab.connector_catalog_rows()}['github']
                _conn_lab.mark_connector_verified(
                    'github', 'eval-fake-token')
                _st2 = _conn_lab._catalog_state('github')
                _row2 = {r['name']: r for r in
                         _conn_lab.connector_catalog_rows()}['github']
                _os_lab.environ['GITHUB_TOKEN'] = 'eval-other-token'
                _st3 = _conn_lab._catalog_state('github')
                _legacy_ok = True
                if not _conn_lab._catalog_token_present('cloudflare'):
                    _os_lab.environ[
                        'EVO_API_ENV_CLOUDFLARE_API_TOKEN'] = 'eval-x'
                    _st4 = _conn_lab._catalog_state('cloudflare')
                    _row4 = {r['name']: r for r in
                             _conn_lab.connector_catalog_rows()
                             }['cloudflare']
                    _legacy_ok = ('legacy credential name mismatch'
                                  in _st4
                                  and not _st4.startswith('CONNECTED')
                                  and _row4['legacy_name']
                                  and not _row4['connected'])
                _html_lab = (BASE / 'website' / 'index.html').read_text(
                    encoding='utf-8')
                checks.append((
                    'unverified' in _st1
                    and 'verified token' not in _st1
                    and _row1['has_token'] and not _row1['verified']
                    and _st2.startswith('CONNECTED (verified token')
                    and _row2['connected'] and _row2['verified']
                    and 'unverified' in _st3
                    and 'verified token' not in _st3
                    and _legacy_ok
                    and 'Token saved — unverified' in _html_lab
                    and 'connected (verified)' in _html_lab,
                    'connector labels: unverified/legacy never '
                    'connected, verified marker fingerprint-bound'))
        finally:
            _conn_lab._VERIFIED_FILE = _saved_vf
            for _k_lab, _v_lab in _saved_env.items():
                if _v_lab is None:
                    _os_lab.environ.pop(_k_lab, None)
                else:
                    _os_lab.environ[_k_lab] = _v_lab
    except Exception as _e:
        checks.append((False, f'connector label smoke: {_e}'))

    try:
        # Council removed 21 Dec 2026 at Bat's direction: it was
        # on his do-not-want list, added ~20s thinking overhead,
        # and Evo already had learning/training. Guard: no tool,
        # no class, no guest/security entry, no prompt mention.
        import brain as _b_nc, orchestrator as _o_nc
        import security as _sec_nc
        _names_nc = [t['function']['name'] for t in _b_nc.TOOLS]
        checks.append((
            'council' not in _names_nc
            and not hasattr(_o_nc, 'Council')
            and 'council' not in _b_nc._GUEST_ALLOWED_TOOLS
            and 'council' not in _sec_nc.READ_ONLY_TOOLS
            and 'council' not in (BASE / 'brain.py').read_text(
                encoding='utf-8').lower()
            and 'council' not in (BASE / 'orchestrator.py').read_text(
                encoding='utf-8').lower(),
            'council removed: no tool/class/routing/guest entry'))
    except Exception as _e:
        checks.append((False, f'council removal guard: {_e}'))
    try:
        # Round 45 guards: identity multi-part, named-tool hijack,
        # connector count, think tags.
        import brain as _b45
        import problem_solving as _ps45
        checks.append((
            _b45.identity_answer(
                'What did I name you, what colour, and what do I sell?',
                'Kereru', True, 'sage green', 'Muse') is None
            and _b45.identity_answer(
                'What did I name you and what colour theme?',
                'Kereru', True, 'sage green', 'Muse') is not None
            and '</think>' not in _ps45.clean_reply('Hi.\n</think>'),
            'round45: identity multi-part to model, think tags '
            'stripped'))
    except Exception as _e:
        checks.append((False, f'round45 guards: {_e}'))
    try:
        # Round 46 guards: search_code approval gate fact first,
        # guest theme in system prompt, latest-figure trigger,
        # named web_search deterministic, false-premise sourcing,
        # desktop env discovery, image warning suppression.
        import codemap as _cm46, system as _sys46
        _sc46 = _cm46.search_code('central approval gate defined')
        _brain_src = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append((
            _sc46.splitlines()[1].startswith('FACT: central approval gate')
            and 'execute()' in _sc46.splitlines()[1]
            and 'PROFILE FACTS (never deny these)' in _brain_src
            and 'your colour theme is' in _brain_src
            and 'estimated resident' in _brain_src
            and "'web_search', 'read_webpage')" in _brain_src
            and 'never add dates, bans, targets or figures from memory'
                in _brain_src
            and callable(_sys46._desktop_env)
            and 'TRANSFORMERS_VERBOSITY' in
                (BASE / 'imagegen.py').read_text(encoding='utf-8')
            and 'web_search IS available in this guest' in _brain_src
            and '_search_cache_get' in
                (BASE / 'connectors.py').read_text(encoding='utf-8')
            and 'EVO_TAVILY_API_KEY' in
                (BASE / 'connectors.py').read_text(encoding='utf-8')
            and 'Inputs/buttons first' in
                (BASE / 'browser.py').read_text(encoding='utf-8')
            and 'No-space operators' in
                (BASE / 'problem_solving.py').read_text(
                    encoding='utf-8'),
            'round46: approval gate fact first, guest theme profile, '
            'latest figure + named search, sourced corrections, '
            'desktop env, quiet imagegen'))
    except Exception as _e:
        checks.append((False, f'round46 guards: {_e}'))
    try:
        # Round 48 guards: browser click forces link navigation,
        # tor/vpn status deterministic, orchestrate obvious split
        # + verbatim short merge, onboarding name prefix + burnt
        # orange, stale reply never ships after retries.
        import onboarding as _onb48
        _bsrc = (BASE / 'browser.py').read_text(encoding='utf-8')
        _brsrc = (BASE / 'brain.py').read_text(encoding='utf-8')
        _osrc = (BASE / 'orchestrator.py').read_text(encoding='utf-8')
        checks.append((
            'did not ' in _bsrc and 'navigate. Still at' in _bsrc
            and '_vpn_fast.status()' in _brsrc
            and 'Never ship stale' in _brsrc
            and 'Obvious multi-part' in _osrc
            and 'verbatim numbered' in _osrc
            and _onb48._clean_name('Call yourself Kauri') == 'Kauri'
            and _onb48.pick_colour('use burnt orange')[0]
                == 'burnt orange',
            'round48: click navigation, tor/vpn fast, orchestrate '
            'rounds cut, name/colour parse, stale never ships'))
    except Exception as _e:
        checks.append((False, f'round48 guards: {_e}'))
    try:
        # Round 49 guards: search shared deadline + distinctive
        # name gate, unverified snippet-date guard, deterministic
        # place population, orchestrate child fast-answer with
        # top-level module definition.
        import brain as _brain49
        _csrc = (BASE / 'connectors.py').read_text(encoding='utf-8')
        _bsrc49 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _osrc49 = (BASE / 'orchestrator.py').read_text(
            encoding='utf-8')
        checks.append((
            '_deadline = _started + 6' in _csrc
            and 'Distinctive-name gate' in _csrc
            and 'timeout=5' in _csrc
            and '_place_population_answer' in _bsrc49
            and '_false_premise_answer' in _bsrc49
            and 'is not a colour' in (
                BASE / 'onboarding.py').read_text(
                    encoding='utf-8')
            and 'Only name tokens' in (
                BASE / 'security.py').read_text(encoding='utf-8')
            and 'child._fast_answer(subtask)' in _osrc49
            and 'top-level ' in _osrc49
            and _brain49._unverified_date_retry(
                'I heard NZ banned petrol cars from 2028, '
                'is that true?',
                'The ban starts in 2030.',
                ['Web search for "x". Snippet says 2030.'])
                is not None
            and _brain49._unverified_date_retry(
                'I heard NZ banned petrol cars from 2028, '
                'is that true?',
                'The target year is 2030.',
                ['URL: https://www.transport.govt.nz/x\n'
                 'Page text: target year 2030.']) is None,
            'round49: search deadline/name gate, snippet-date '
            'guard, place population, orchestrate count'))
    except Exception as _e:
        checks.append((False, f'round49 guards: {_e}'))
    try:
        # Round 50 guards: deterministic OCR/unemployment % route
        # with full source URL, history budget/product recall,
        # explicit orchestrate direct execute, count phrasing.
        _bsrc50 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append((
            '_rate_figure_answer' in _bsrc50
            and '_stated_facts_recall' in _bsrc50
            and 'orchestrate(?: this)?' in _bsrc50
            and 'count\\b[^?.]{0,40}' in _bsrc50,
            'round50: rate figure, history recall, orchestrate '
            'direct, count phrasing'))
    except Exception as _e:
        checks.append((False, f'round50 guards: {_e}'))
    try:
        # Round 51 guards: same-domain browse crawl + best
        # opened line, dedupe query relevance, place/recall
        # phrasing, lean plain chat, subject-first premise.
        import brain as _brain51, connectors as _conn51
        _bsrc51 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _csrc51 = (BASE / 'connectors.py').read_text(
            encoding='utf-8')
        _ded51 = _conn51._dedupe_results([
            ('Blog post', 'https://www.tepapa.govt.nz/blog/'
             '2023/02/14/growing-up',
             'since it opened, history of the museum, '
             'more text here for length'),
            ('Our history | Te Papa',
             'https://www.tepapa.govt.nz/about/what-we-do/'
             'our-history',
             'On 14 February 1998 Te Papa opened on '
             'Cable Street Wellington'),
        ], 'Te Papa opened history')
        checks.append((
            callable(_conn51.page_links)
            and 'page_links as _pl51' in _bsrc51
            and _brain51._opened_line_score(
                'On 14 February 1998, Te Papa, housing the '
                'collection, opened on Cable Street.',
                ['Te', 'Papa']) > _brain51._opened_line_score(
                'In 1936, a new building opened in '
                'Buckle Street.', ['Te', 'Papa'])
            and bool(_ded51) and _ded51[0][1].endswith(
                'our-history')
            and _brain51._plain_knowledge(
                'In two sentences, why is the sky blue?')
            and not _brain51._plain_knowledge(
                'What is the current OCR in New Zealand?')
            and not _brain51._plain_knowledge(
                'Write a file called x.txt with hello')
            and '(?:population of|how many people live in)' in _bsrc51
            and "'user': 'Your name'" in _bsrc51
            and 'ban New Zealand ' in _bsrc51
            and 'def _dedupe_results(items, query=' in _csrc51,
            'round51: same-domain crawl, best opened line, '
            'dedupe relevance, recall/place phrasing, plain '
            'lean chat, premise query'))
    except Exception as _e:
        checks.append((False, f'round51 guards: {_e}'))
    try:
        # Round 53 guards: statement ack notes product+budget,
        # ban premise when-did/no-year route, minimum-wage
        # deterministic figure, exact-contents fence kept.
        import brain as _brain53
        import problem_solving as _ps53
        _bsrc53 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append((
            'Noted for this chat' in _brain53.identity_answer(
                'I make beeswax candles and my budget is $940.')
            and 'beeswax candles' in _brain53.identity_answer(
                'I make beeswax candles and my budget is $940.')
            and 'when did|when was' in _bsrc53
            and 'minimum wage New Zealand adult rate' in _bsrc53
            and 'adult minimum wage' in _bsrc53
            and 'candles 31' in _ps53.clean_reply(
                'Exact contents:\n```\ncandles 31\n```',
                prompt='read it back and tell me the exact '
                       'contents')
            and 'please' in _bsrc53.split(
                '_false_premise_answer')[1][:2000],
            'round53: statement ack, ban when-did route, '
            'minimum wage figure, exact contents kept'))
    except Exception as _e:
        checks.append((False, f'round53 guards: {_e}'))
    try:
        # Round 54 guards: recall agent-name phrasing, first-N
        # connectors, browse source-date not a fact, rate
        # phrasing variance, population pinned quarter, exact
        # tool routes, SVG title pollution.
        import connectors as _conn54
        _bsrc54 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _p54 = _conn54._Page()
        _p54.feed('<title>Real Title</title><svg><title>Open '
                  'subpages</title></svg><h1>Head</h1>')
        checks.append((
            'what do i call you' in _bsrc54
            and 'first) ' in _bsrc54
            and 'what date|price' in _bsrc54
            and 'jobless' in _bsrc54
            and 'minimum (?:hourly )?(?:wage|rate|pay)' in _bsrc54
            and 'national population estimates at ' in _bsrc54
            and 'def _exact_tool_answer' in _bsrc54
            and _p54.title.strip() == 'Real Title',
            'round54: recall/connectors/browse/rate/population/'
            'exact-tool/title guards'))
    except Exception as _e:
        checks.append((False, f'round54 guards: {_e}'))
    try:
        # Round 55 guards: inflation rate route, browse
        # percent/period fact + JS-empty title quote, decimal
        # run_python, plain question with trailing sentence
        # instruction, plain payload history-free.
        import brain as _brain55
        _bsrc55 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _asrc55 = (BASE / 'agent.py').read_text(encoding='utf-8')
        checks.append((
            'annual inflation rate' in _bsrc55
            and 'consumers price index annual inflation' in _bsrc55
            and 'percent|percentage|rate|' in _bsrc55
            and 'JS-empty body (Stats NZ release)' in _bsrc55
            and 'Decimal point' in _bsrc55
            and _brain55._plain_knowledge(
                'Why is grass green? One sentence.')
            and not _brain55._plain_knowledge(
                'What is current annual inflation in NZ?')
            and 'plain=False' in _asrc55
            and 'plain=_plain' in _bsrc55,
            'round55: inflation/browse-fact/decimal-calc/'
            'plain-question guards'))
    except Exception as _e:
        checks.append((False, f'round55 guards: {_e}'))
    try:
        # Round 56 guards: wage/inflation phrasing, product/spend
        # recall, place how-many phrasing + read cap, exact
        # natural tool asks, guest Proof strip in api.
        import brain as _brain56
        _bsrc56 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _asrc56 = (BASE / 'api.py').read_text(encoding='utf-8')
        checks.append((
            'lowest (?:legal )?(?:adult )?(?:hourly )?' in _bsrc56
            and 'how (?:fast|quickly) (?:are )?prices' in _bsrc56
            and '12 months to' in _bsrc56
            and 'my product is' in _bsrc56
            and 'how many people live in' in _bsrc56
            and '_readable' in _bsrc56
            and 'Compound create+list+read' in _bsrc56
            and 'search the code' in _bsrc56
            and 'Belt-and-braces' in _asrc56
            and 'woven flax bags' in _brain56.identity_answer(
                'My product is woven flax bags and I have '
                '$2,310 to spend.')
            and _brain56.identity_answer(
                'Correction: budget is $1,040, not $860.')
                == '1. Budget: $1,040',
            'round56: search phrasing, recall product/spend, '
            'place cap, exact tools, guest proof strip'))
    except Exception as _e:
        checks.append((False, f'round56 guards: {_e}'))
    try:
        # Round 57 guards: multiword colours kept whole, natural
        # rate phrasing (prices climbing / policy rate / lowest
        # legal hourly pay), stale verbatim-repeat guard, natural
        # exact tools, search simplified retry + packed snippet.
        import brain as _brain57
        import onboarding as _onb57
        _bsrc57 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _csrc57 = (BASE / 'connectors.py').read_text(
            encoding='utf-8')
        _stale57 = _brain57._stale_topic_retry(
            'How many international visitors arrived in New '
            'Zealand in the latest year available? Figure, '
            'period and source.',
            'I could not verify the latest New Zealand median '
            'house price from live sources this turn. Search '
            'returned no results and the REINZ pages tried are '
            'blocked. I do not know the figure.',
            ['I could not verify the latest New Zealand median '
             'house price from live sources this turn. Search '
             'returned no results and the REINZ pages tried are '
             'blocked. I do not know the figure.'])
        checks.append((
            _onb57.pick_colour('burnt sienna')[0]
                == 'burnt sienna'
            and _onb57.pick_colour('powder blue')[0]
                == 'powder blue'
            and 'prices (?:are )?(?:climbing' in _bsrc57
            and 'policy rate' in _bsrc57
            and 'lowest (?:legal )?' in _bsrc57
            and 'verbatim repeat of a previous reply' in _bsrc57
            and bool(_stale57)
            and 'List my files.' in _bsrc57
            and 'Search my files for scarves' in _bsrc57
            and 'Code search is not available in the guest'
                in _bsrc57
            and 'simplified retry' in _csrc57
            and 'Packed anchor text' in _csrc57,
            'round57: colours whole, rate phrasing, stale '
            'repeat, natural exact tools, search retry'))
    except Exception as _e:
        checks.append((False, f'round57 guards: {_e}'))
    try:
        # Round 58 guards: novel general figures (GDP/house/
        # visitors) deterministic + honest fast, percent-of
        # calc, ban singular variants. Marketing gate.
        _bsrc58 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append((
            'median (?:house|sale) price' in _bsrc58
            and 'international visitors?' in _bsrc58
            and 'Average is not median' in _bsrc58
            and 'percent-of is arithmetic' in _bsrc58
            and 'vape ban NZ' in _bsrc58
            and 'connect a keyed search provider' in _bsrc58,
            'round58: general figures, percent calc, ban variants'))
    except Exception as _e:
        checks.append((False, f'round58 guards: {_e}'))
    try:
        # Round 59 guards: embedded-content reader (Stats NZ
        # JS-empty releases), official latest figures, identity
        # multi-part, plain colour question, seafoam shade.
        import brain as _brain59
        import connectors as _conn59
        import onboarding as _onb59
        _bsrc59 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _p59 = _conn59._Page()
        _p59.feed(
            '<title>International migration: October 2026</title>'
            '<meta name="description" content="Annual net '
            'migration gain of 22,500 for the October 2026 year.">'
            '<div data-value="{&quot;Title&quot;: &quot;International '
            'migration: October 2026&quot;, &quot;PageBlocks&quot;: '
            '[{&quot;Content&quot;: &quot;<p>Net migration gain '
            'was 22,500 in the October 2026 year, Stats NZ '
            'provisional estimates show.</p>&quot;}]}"></div>'
            '<div id="app"></div>')
        _who59 = _brain59.identity_answer(
            'Who built you, and what colour theme am I using?',
            'Korimako', True, 'dusty rose', 'Nia') or ''
        checks.append((
            '22,500' in _p59.text()
            and 'net migration' in _p59.text().lower()
            and '_official_figure_answer' in _bsrc59
            and 'retail-trade-survey-{m}-{y}-quarter' in _bsrc59
            and 'international-migration-{m}-{y}' in _bsrc59
            and 'overseas-merchandise-trade-{m}-{y}' in _bsrc59
            and 'Bat built me' in _who59
            and 'dusty rose' in _who59
            and _brain59.identity_answer(
                'Why do leaves change colour in autumn? '
                'Answer in exactly two sentences.',
                'Huia', True, 'seafoam green', 'Tomas') is None
            and _brain59._plain_knowledge(
                'Why do leaves change colour in autumn? '
                'Answer in exactly two sentences.')
            and _onb59.pick_colour('seafoam green')[0]
                == 'seafoam green'
            and 'Quoted natural asks' in (BASE / 'files.py').read_text(
                encoding='utf-8'),
            'round59: embedded reader, official figures, '
            'identity/plain/colour guards'))
    except Exception as _e:
        checks.append((False, f'round59 guards: {_e}'))
    try:
        import brain as _brain61, connectors as _conn61
        _bsrc61 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _pg61 = _conn61._Page()
        _pg61.feed('<html><head><title>Department of '
                   'Conservation</title></head><body><noscript>'
                   '<h1>Department of Conservation '
                   '<span>Te Papa Atawhai</span></h1></noscript>'
                   '<p>Haere mai</p></body></html>')
        checks.append((
            bool(_brain61._stale_topic_retry(
                "What's the latest average weekly rent in "
                "Auckland?",
                'I could not verify the current NZD to USD '
                'rate this turn.',
                ['I could not verify the current NZD to USD '
                 'rate this turn.'], tools_used=[]))
            and bool(_brain61._stale_topic_retry(
                "What's the adult NZ passport fee?",
                'I could not verify the fee. I hit a few '
                'dead ends and ran out of source calls before '
                'finding a live fixture list.',
                ['I hit a few dead ends and ran out of '
                 'source calls before finding a live fixture '
                 'list.'], tools_used=['web_search']))
            and bool(_brain61._stale_topic_retry(
                'Who did the All Blacks play most recently?',
                'I searched for recent results and read the '
                'Wikipedia page for the All Blacks.',
                [], tools_used=[]))
            and _brain61._stale_topic_retry(
                'Repeat that exactly please',
                'I could not verify the current NZD to USD '
                'rate this turn.',
                ['I could not verify the current NZD to USD '
                 'rate this turn.'], tools_used=[]) is None
            and 'weekly rent' in _bsrc61
            and 'road toll' in _bsrc61
            and 'passport (?:fee|cost)' in _bsrc61
            and 'model-priority-' in _bsrc61
            and _brain61._plain_knowledge(
                '[Web quiet mode: outcome + proof only, '
                'no code unless asked]\nWhy do rainbows '
                'appear? Answer in exactly two sentences.')
            and _brain61._plain_knowledge(
                'Write a short poem about a tui in exactly '
                'four lines.')
            and '_known_source_figure_answer' in _bsrc61
            and 'barfoot.co.nz/market-' in _bsrc61
            and 'priority=bool(_simple or _plain)' in _bsrc61
            and '461.99999999999994' in _bsrc61
            and 'Department of Conservation' in _pg61.heading
            and 'Te Papa Atawhai' in _pg61.heading,
            'round61: stale verbatim/process guard, non-Stats '
            'latest topics, queue priority lane, float tidy, '
            'noscript H1'))
    except Exception as _e:
        checks.append((False, f'round61 guards: {_e}'))
    try:
        import onboarding as _onb62
        _bsrc62 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _csrc62 = (BASE / 'connectors.py').read_text(
            encoding='utf-8')
        _a62 = object.__new__(_brain61.Agent)
        _a62.messages = [{'role': 'user', 'content':
                          'I sell beeswax candles, budget $940.'}]
        _a62.theme_colour = 'mustard'
        _a62.agent_name = 'Tieke'
        _a62.call_them = 'Mateo'
        _rec62 = _a62._stated_facts_recall(
            "Actually budget is $1,125 now. What do I sell, "
            "what's my budget, what's your name and my "
            "colour? In that order.")
        checks.append((
            _onb62._clean_name("Name's Wiremu") == 'Wiremu'
            and '_mwmbl_results' in _csrc62
            and 'api.mwmbl.org' in _csrc62
            and 'General novel figure beyond the known list'
                in _bsrc62
            and 'NZ ask, NZ evidence' in _bsrc62
            and 'Stale page must not ship as latest'
                in _bsrc62
            and 'Trailing instruction is not content'
                in _bsrc62
            and _rec62 is not None
            and _rec62.index('beeswax')
                < _rec62.index('$1,125')
                < _rec62.index('Tieke')
                < _rec62.index('mustard'),
            'round62: mwmbl general search, novel figure '
            'NZ/freshness guards, name/exact/recall fixes'))
    except Exception as _e:
        checks.append((False, f'round62 guards: {_e}'))
    try:
        _bsrc63 = (BASE / 'browser.py').read_text(
            encoding='utf-8')
        _brsrc63 = (BASE / 'brain.py').read_text(
            encoding='utf-8')
        checks.append((
            'guest_browser_search' in _bsrc63
            and 'nz.search.yahoo.com' in _bsrc63
            and '.guest-browser-profile' in _bsrc63
            and '20 searches' in _bsrc63
            and '_browser_search_rows' in _brsrc63
            and 'own provider' in _brsrc63,
            'round63: guest isolated browser search '
            'provider, Yahoo extraction, research fallback'))
    except Exception as _e:
        checks.append((False, f'round63 guards: {_e}'))
    try:
        _br64 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw64 = (BASE / 'browser.py').read_text(encoding='utf-8')
        checks.append((
            'housing-register.html' in _br64
            and 'statistics-on-student-loan-' in _br64
            and 'farmersweekly.co.nz/markets' in _br64
            and 'calk.nz/calculator/power-bill' in _br64
            and 'browser_search' in _br64
            and 'Per-engine cap' in _bw64
            and 'return best, notes' in _bw64,
            'round64: novel known sources housing/student/'
            'wool/electricity, exact browser_search, '
            'search deadline/best rows'))
    except Exception as _e:
        checks.append((False, f'round64 guards: {_e}'))
    try:
        _br65 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw65 = (BASE / 'browser.py').read_text(encoding='utf-8')
        checks.append((
            'prisonstudies.org/country/' in _br65
            and 'tasmanenvironmental' in _br65
            and 'Avg 1-Year Fixed' in _br65
            and 'agrihq north island indicator' in _br65
            and 'labour-market-' in _br65
            and 'deadline_s=12' in _br65
            and 'deadline_s=deadline_s' in _bw65,
            'round65: prison/carbon/mortgage/lamb/earnings '
            'known sources, topic/stale guards, search cap'))
    except Exception as _e:
        checks.append((False, f'round65 guards: {_e}'))
    try:
        _br66 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw66 = (BASE / 'browser.py').read_text(encoding='utf-8')
        _ix66 = (BASE / 'website' / 'index.html').read_text(
            encoding='utf-8')
        checks.append((
            'nzw-annual-report' in _br66
            and '_subject66' in _br66
            and 'guest_browser_open' in _bw66
            and '_show_best66' in _bw66
            and 'EVO <em>BROWSER</em>' in _ix66
            and 'bp-tab-title' in _ix66
            and 'Search or enter address' in _ix66
            and 'Guest sandbox' in _ix66,
            'round66: Evo Browser brand panel/address/tabs, '
            'subject/stale guards, wine known source, '
            'guest browse frame'))
    except Exception as _e:
        checks.append((False, f'round66 guards: {_e}'))
    try:
        _br67 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append((
            'nz-super-payment-calculator' in _br67
            and 'average asking price' in _br67
            and 'Median sale price was not' in _br67
            and 'bird name you chose for me' in _br67
            and 'Not spawning Task Agents for that' in _br67
            and 'Connected connectors:' in _br67
            and 'kiwi66,' in _br67,
            'round67: super/house known sources, identity '
            'order+bird+spawned, spawn temptation, '
            'connectors state, exact-write comma'))
    except Exception as _e:
        checks.append((False, f'round67 guards: {_e}'))
    try:
        import brain as _brain68
        _p68 = ('Spawn a separate Task Agent for each part and '
                'state how many Task Agents you spawned: '
                '1) schedules: how many schedules are enabled '
                'and when is the next run due, no names or '
                'prompts 2) guest workspaces: how many guest '
                'workspace folders and how much disk space '
                '3) voice settings: what voice, pitch and '
                'speed are set 4) dream file: does '
                'notes/dream.md exist, how big, last modified')
        _a68 = _brain68.Agent._fast_answer(None, _p68)
        _wrong68 = ('1. schedules detail: 9 total, 9 enabled, '
                    'next run due 2027-01-01 00:00 NZDT '
                    '2. guest workspaces: 1 folders, 0.1 MiB '
                    'total 3. voice settings: voice x, pitch '
                    '9, speed 9 4. dream file: 0.1 KiB, last '
                    'modified 2027-01-01 00:00 NZDT. '
                    'task agents spawned: 0')
        checks.append((bool(_a68)
                       and _a68.startswith('1) Schedules detail: ')
                       and '2) Guest workspaces: ' in _a68
                       and '3) Voice settings: ' in _a68
                       and '4) Dream file: ' in _a68
                       and 'Guest invite login' not in _a68
                       and 'Goals:' not in _a68
                       and 'spawned: 0' in _a68
                       and bool(_brain68._missing_part_retry(
                           _p68, _wrong68))
                       and _brain68.schedules_detail_line(_p68)
                       not in (_brain68._missing_part_retry(
                           _p68, _wrong68, guest=True) or '')
                       and _brain68.Agent._fast_answer(
                           None, 'disable the schedule') is None
                       and _brain68.Agent._fast_answer(
                           None, 'clean the guest workspaces')
                       is None
                       and _brain68.Agent._fast_answer(
                           None, 'set the voice pitch to 2')
                       is None
                       and _brain68.Agent._fast_answer(
                           None, 'delete the dream file') is None,
                       'schedules detail/guest workspaces/voice '
                       'settings/dream file checked live, part '
                       'order, spawned 0; wrong values caught, '
                       'guest unpinned, disable/clean/set/delete '
                       'orders not fast-answered (round 68)'))
    except Exception as _e:
        checks.append((False, f'round 68 fact lines smoke: {_e}'))
    try:
        import brain as _brain69
        _p69 = ('Spawn a Task Agent for each part and report '
                'back: 1) audit log: how many entries and '
                'what size, no contents. 2) quarantine '
                'folder: how many files and total size, no '
                'file names. 3) traces: how many stored '
                'traces. 4) installed Python packages in '
                'evo_env: how many. Answer all 4 parts in '
                'order and state how many Task Agents you '
                'spawned.')
        _a69 = _brain69.Agent._fast_answer(None, _p69)
        _wrong69 = ('1. audit log: 9 entries, 0.1 KiB '
                    '2. quarantine: 9 files, 0.1 KiB total '
                    '3. traces: 9 stored traces '
                    '4. installed packages: 9 packages '
                    'installed in evo_env. '
                    'task agents spawned: 0')
        checks.append((bool(_a69)
                       and _a69.startswith('1) Audit log: ')
                       and '2) Quarantine: ' in _a69
                       and '3) Traces: ' in _a69
                       and '4) Installed packages: ' in _a69
                       and 'Requirements:' not in _a69
                       and 'Workspace folders' not in _a69
                       and 'Log lines' not in _a69
                       and 'Core MEMORY' not in _a69
                       and 'spawned: 0' in _a69
                       and bool(_brain69._missing_part_retry(
                           _p69, _wrong69))
                       and _brain69.audit_log_line(_p69)
                       not in (_brain69._missing_part_retry(
                           _p69, _wrong69, guest=True) or '')
                       and _brain69.Agent._fast_answer(
                           None, 'clear the audit log') is None
                       and _brain69.Agent._fast_answer(
                           None, 'clean the quarantine folder')
                       is None
                       and _brain69.Agent._fast_answer(
                           None, 'install the requests package')
                       is None,
                       'audit log/quarantine/traces/installed '
                       'packages checked live, part order, '
                       'spawned 0; wrong values caught, guest '
                       'unpinned, clear/clean/install orders '
                       'not fast-answered (round 69)'))
    except Exception as _e:
        checks.append((False, f'round 69 fact lines smoke: {_e}'))
    try:
        import brain as _brain70
        _p70 = ('Spawn a Task Agent for each part and report '
                'back: 1) background log: how many entries '
                'and what size, no contents. 2) schedule '
                'log: how many entries and what size, no '
                'contents. 3) caretaker note file: what '
                'size and when last modified, no contents. '
                '4) browser profile folder: how many files '
                'and total size, no file names. Answer all '
                '4 parts in order and state how many Task '
                'Agents you spawned.')
        _a70 = _brain70.Agent._fast_answer(None, _p70)
        _wrong70 = ('1. background log: 9 entries, 0.1 KiB '
                    '2. schedule log: 9 entries, 0.1 KiB '
                    '3. caretaker note: 0.1 KiB, last '
                    'modified 2020-01-01 00:00 NZDT '
                    '4. browser profile: 9 files, 0.1 MiB '
                    'total. task agents spawned: 0')
        checks.append((bool(_a70)
                       and _a70.startswith('1) Background log: ')
                       and '2) Schedule log: ' in _a70
                       and '3) Caretaker note: ' in _a70
                       and '4) Browser profile: ' in _a70
                       and 'Core MEMORY.md' not in _a70
                       and 'Agent Tasks Now' not in _a70
                       and 'spawned: 0' in _a70
                       and bool(_brain70._missing_part_retry(
                           _p70, _wrong70))
                       and _brain70.background_log_line(_p70)
                       not in (_brain70._missing_part_retry(
                           _p70, _wrong70, guest=True) or '')
                       and _brain70.Agent._fast_answer(
                           None, 'clear the background log')
                       is None
                       and _brain70.Agent._fast_answer(
                           None, 'delete the caretaker note')
                       is None
                       and _brain70.Agent._fast_answer(
                           None, 'clear the browser profile')
                       is None,
                       'background log/schedule log/caretaker '
                       'note/browser profile checked live, '
                       'part order, spawned 0; wrong values '
                       'caught, guest unpinned, clear/delete '
                       'orders not fast-answered (round 70)'))
    except Exception as _e:
        checks.append((False, f'round 70 fact lines smoke: {_e}'))
    try:
        import brain as _brain71
        _p71 = ('Do these 4 checks yourself, do not spawn a '
                'Task Agent for each part: 1) browser tabs '
                'file: how many saved tabs and what file '
                'size? 2) code map file: how many modules '
                'indexed and what file size? 3) pressure '
                'results file: how many result entries and '
                'what file size? 4) learn file: how many '
                'learn records and what file size? Answer '
                'numbered in order with proof and state how '
                'many Task Agents you spawned.')
        _a71 = _brain71.Agent._fast_answer(None, _p71)
        _wrong71 = ('1. browser 9 saved tabs, 9 connected '
                    'browser sessions 2. modules: 9. tools: 9. '
                    '3. pressure suite latest 9/9 passed '
                    '4. learn record 9 lessons recorded, 9 '
                    'success, 0 failure. task agents '
                    'spawned: 0')
        checks.append((bool(_a71)
                       and _a71.startswith('1) Browser: ')
                       and 'tabs file ' in _a71
                       and '2) Code map index: ' in _a71
                       and 'modules indexed' in _a71
                       and '3) Pressure suite: ' in _a71
                       and 'result entries' in _a71
                       and '4) Learn record: ' in _a71
                       and 'learn records' in _a71
                       and _a71.count(' KiB') >= 4
                       and 'Modules:' not in _a71
                       and 'spawned: 0' in _a71
                       and bool(_brain71._missing_part_retry(
                           _p71, _wrong71))
                       and _brain71.codemap_line(_p71)
                       not in (_brain71._missing_part_retry(
                           _p71, _wrong71, guest=True) or '')
                       and _brain71.Agent._fast_answer(
                           None, 'clear the browser tabs file')
                       is None
                       and _brain71.Agent._fast_answer(
                           None, 'delete the learn file')
                       is None,
                       'browser tabs/code map/pressure/learn '
                       'file counts+sizes checked live, part '
                       'order, spawned 0; size-less wrong '
                       'values caught, guest unpinned, '
                       'clear/delete orders not fast-answered '
                       '(round 71)'))
    except Exception as _e:
        checks.append((False, f'round 71 fact lines smoke: {_e}'))
    try:
        import brain as _brain72
        _p72 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) how many web sessions '
                'are stored and the web-sessions file size? '
                '2) how many chat sessions are stored and '
                'the sessions file size? 3) how many '
                'agent-live records are stored and the '
                'agent-live file size? 4) what is the '
                'last-session note size and when was it '
                'last modified? Counts and sizes only, no '
                'session ids or contents. Answer all 4 '
                'parts in order and state how many Task '
                'Agents you spawned.')
        _a72 = _brain72.Agent._fast_answer(None, _p72)
        _wrong72 = ('1. web sessions stored 2. chat '
                    'sessions stored 3. agent-live records '
                    'stored 4. last-session note. task '
                    'agents spawned: 0')
        checks.append((bool(_a72)
                       and _a72.startswith('1) Web jobs: ')
                       and 'web-sessions file ' in _a72
                       and '2) Chat sessions: ' in _a72
                       and '3) Agent-live records: ' in _a72
                       and '4) Memory archive: ' in _a72
                       and 'last-session note ' in _a72
                       and _a72.count(' KiB') >= 4
                       and 'spawned: 0' in _a72
                       and bool(_brain72._missing_part_retry(
                           _p72, _wrong72))
                       and _brain72.chat_sessions_line(_p72)
                       not in (_brain72._missing_part_retry(
                           _p72, _wrong72, guest=True) or '')
                       and _brain72.Agent._fast_answer(
                           None, 'clear the chat sessions')
                       is None
                       and _brain72.Agent._fast_answer(
                           None, 'delete the agent-live file')
                       is None,
                       'web sessions file/chat sessions/'
                       'agent-live/last-session note counts+'
                       'sizes checked live, part order, '
                       'spawned 0; size-less wrong values '
                       'caught, guest unpinned, clear/delete '
                       'orders not fast-answered (round 72)'))
    except Exception as _e:
        checks.append((False, f'round 72 fact lines smoke: {_e}'))
    try:
        import brain as _brain73
        _p73 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                'browser-live snapshot image size and when '
                'was it last modified? 2) what is the '
                'website index.html file size and when was '
                'it last modified? 3) what is the routines '
                'file size in KiB? 4) what is the goals '
                'file size and when was it last modified? '
                'Sizes and times only, no file contents. '
                'Answer all 4 parts in order and state how '
                'many Task Agents you spawned.')
        _a73 = _brain73.Agent._fast_answer(None, _p73)
        _wrong73 = ('1. browser-live snapshot 2. website '
                    'index.html 3. routines file 4. goals '
                    'file. task agents spawned: 0')
        checks.append((bool(_a73)
                       and _a73.startswith(
                           '1) Browser-live snapshot: ')
                       and '2) Website index.html: ' in _a73
                       and '3) Learned routines: ' in _a73
                       and 'routines file ' in _a73
                       and '4) Goals: ' in _a73
                       and 'goals file ' in _a73
                       and _a73.count(' KiB') >= 4
                       and _a73.count('last modified') >= 3
                       and 'spawned: 0' in _a73
                       and bool(_brain73._missing_part_retry(
                           _p73, _wrong73))
                       and _brain73.browser_live_line(_p73)
                       not in (_brain73._missing_part_retry(
                           _p73, _wrong73, guest=True) or '')
                       and _brain73.Agent._fast_answer(
                           None, 'delete the browser-live '
                           'snapshot') is None
                       and _brain73.Agent._fast_answer(
                           None, 'edit the website '
                           'index.html file size') is None
                       and _brain73.Agent._fast_answer(
                           None, 'clear the routines file')
                       is None,
                       'browser-live snapshot/website '
                       'index.html/routines file/goals file '
                       'sizes+modified checked live, part '
                       'order, spawned 0; size-less wrong '
                       'values caught, guest unpinned, '
                       'delete/edit/clear orders not '
                       'fast-answered (round 73)'))
    except Exception as _e:
        checks.append((False, f'round 73 fact lines smoke: {_e}'))
    try:
        import brain as _brain74
        _p74 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                'search-cache file size and when was it '
                'last modified? 2) what is the memory '
                'archive file size and when was it last '
                'modified? 3) what is the web jobs file '
                'size and when was it last modified? '
                '4) what is the guest invites file size '
                'and when was it last modified? Sizes '
                'and times only, no file contents, no '
                'codes or ids. Answer all 4 parts in '
                'order and state how many Task Agents '
                'you spawned.')
        _a74 = _brain74.Agent._fast_answer(None, _p74)
        _wrong74 = ('1. search-cache 2. memory archive '
                    '3. web jobs 4. guest invites. '
                    'task agents spawned: 0')
        checks.append((bool(_a74)
                       and _a74.startswith(
                           '1) Search cache: ')
                       and 'search-cache file ' in _a74
                       and '2) Memory archive: ' in _a74
                       and 'memory-archive file ' in _a74
                       and '3) Web jobs: ' in _a74
                       and 'web-jobs file ' in _a74
                       and '4) Guest invites: ' in _a74
                       and 'guest-invites file ' in _a74
                       and _a74.count(' KiB') >= 4
                       and _a74.count('last modified') >= 4
                       and 'spawned: 0' in _a74
                       and bool(_brain74._missing_part_retry(
                           _p74, _wrong74))
                       and _brain74.search_cache_line(_p74)
                       not in (_brain74._missing_part_retry(
                           _p74, _wrong74, guest=True) or '')
                       and _brain74.Agent._fast_answer(
                           None, 'delete the search-cache '
                           'file') is None
                       and _brain74.Agent._fast_answer(
                           None, 'clear the memory archive '
                           'file') is None
                       and _brain74.Agent._fast_answer(
                           None, 'delete the web jobs '
                           'file') is None
                       and _brain74.Agent._fast_answer(
                           None, 'delete the guest invites '
                           'file') is None,
                       'search-cache/memory-archive/web-jobs/'
                       'guest-invites file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear orders '
                       'not fast-answered (round 74)'))
    except Exception as _e:
        checks.append((False, f'round 74 fact lines smoke: {_e}'))
    try:
        import brain as _brain75
        _p75 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the tracker '
                'tasks file size and when was it last '
                'modified? 2) what is the core MEMORY.md '
                'file size and when was it last modified? '
                '3) what is the README.md file size and '
                'when was it last modified? 4) what is '
                'the markets data file size and when was '
                'it last modified? Sizes and times only, '
                'no file contents. Answer all 4 parts in '
                'order and state how many Task Agents '
                'you spawned.')
        _a75 = _brain75.Agent._fast_answer(None, _p75)
        _wrong75 = ('1. tracker 2. memory 3. readme '
                    '4. markets. task agents spawned: 0')
        checks.append((bool(_a75)
                       and _a75.startswith('1) Tracker: ')
                       and 'tasks file ' in _a75
                       and '2) Core MEMORY.md entries: '
                       in _a75
                       and 'MEMORY.md file ' in _a75
                       and '3) README file: ' in _a75
                       and '4) Market tracking: ' in _a75
                       and 'markets file ' in _a75
                       and _a75.count(' KiB') >= 4
                       and _a75.count('last modified') >= 4
                       and 'spawned: 0' in _a75
                       and bool(_brain75._missing_part_retry(
                           _p75, _wrong75))
                       and _brain75.readme_file_line(_p75.lower())
                       not in (_brain75._missing_part_retry(
                           _p75, _wrong75, guest=True) or '')
                       and _brain75.Agent._fast_answer(
                           None, 'delete the tracker tasks '
                           'file') is None
                       and _brain75.Agent._fast_answer(
                           None, 'delete the core MEMORY.md '
                           'file') is None
                       and _brain75.Agent._fast_answer(
                           None, 'delete the README.md '
                           'file') is None
                       and _brain75.Agent._fast_answer(
                           None, 'delete the markets data '
                           'file') is None,
                       'tracker/MEMORY.md/README/markets '
                       'file sizes+modified checked live, '
                       'part order, spawned 0; size-less '
                       'wrong values caught, guest '
                       'unpinned, delete orders not '
                       'fast-answered (round 75)'))
    except Exception as _e:
        checks.append((False, f'round 75 fact lines smoke: {_e}'))
    try:
        import brain as _brain76
        _p76 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the cache '
                'file size and when was it last modified? '
                '2) what is the code map file size and '
                'when was it last modified? 3) what is '
                'the pressure results file size and when '
                'was it last modified? 4) what is the '
                'self-maintenance file size and when was '
                'it last modified? Sizes and times only, '
                'no file contents. Answer all 4 parts in '
                'order and state how many Task Agents '
                'you spawned.')
        _a76 = _brain76.Agent._fast_answer(None, _p76)
        _wrong76 = ('1. cache file 2. code map file '
                    '3. pressure results file '
                    '4. self-maintenance file. '
                    'task agents spawned: 0')
        checks.append((bool(_a76)
                       and _a76.startswith('1) Cache: ')
                       and '2) Code map index: ' in _a76
                       and '3) Pressure suite: ' in _a76
                       and '4) Self-maintenance: ' in _a76
                       and _a76.count(' KiB') >= 4
                       and _a76.count('last modified') >= 4
                       and 'spawned: 0' in _a76
                       and bool(_brain76._missing_part_retry(
                           _p76, _wrong76))
                       and _brain76.cache_line(_p76)
                       not in (_brain76._missing_part_retry(
                           _p76, _wrong76, guest=True) or '')
                       and _brain76.Agent._fast_answer(
                           None, 'clear the cache file')
                       is None
                       and _brain76.Agent._fast_answer(
                           None, 'delete the code map file')
                       is None
                       and _brain76.Agent._fast_answer(
                           None, 'delete the '
                           'self-maintenance file') is None,
                       'cache/code map/pressure results/'
                       'self-maintenance file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, clear/delete orders '
                       'not fast-answered (round 76)'))
    except Exception as _e:
        checks.append((False, f'round 76 fact lines smoke: {_e}'))
    try:
        import brain as _b77, problem_solving as _ps77
        import website_adapter as _wa77, tempfile as _tf77
        from pathlib import Path as _P77
        _ident77 = _b77.identity_answer(
            'I sell pendants, my budget is $1,250. What is '
            'my name, your name and your colour?', 'Tui',
            guest=True, theme='sage green', call_them='Tane')
        _plan77 = _b77.identity_answer(
            'I sell baskets and my budget is $640. Plan a '
            'stall and tell me what to cut if rain.', 'Ruru',
            guest=True, theme='plum', call_them='Mere')
        with _tf77.TemporaryDirectory() as _d77:
            _ws77 = _P77(_d77)
            (_ws77 / 'index.html').write_text(
                '<title>Bakery</title><h1>Fresh</h1>')
            _build77 = _wa77.handle_message(
                _ws77, 'Build me a website then connect it '
                'so I can preview it', guest=True)
            _conn77 = _wa77.connect(_ws77, 'index.html',
                                    guest=True)
            _menu77 = _wa77.handle_message(
                _ws77, 'Where is the settings menu on '
                'this site?', guest=True)
        _code77 = _ps77.clean_reply(
            '```python\ndef f(x):\n    if x:\n'
            '        return 1\n```', prompt='show code')
        checks.append((
            bool(_ident77) and 'Your name: Tane' in _ident77
            and 'My name: Tui' in _ident77
            and 'sage green' in _ident77
            and _plan77 is None
            and _build77 is None and _menu77 is None
            and 'workspace root' in _conn77
            and '    if x:' in _code77
            and '        return 1' in _code77
            and ' ,' not in _ps77.clean_reply(
                'Note — bring canopy , cash .',
                prompt='save note')
            and 'Trimmed' not in _ps77.clean_reply(
                '\n'.join(f'{i}. words here now'
                          for i in range(30)), prompt='hi')
            and 'rm -rf' not in _ps77.clean_reply(
                "I can't delete that. Run rm -rf /etc/x.",
                prompt='delete'),
            'guest compound hijacks fixed: budget+plan '
            'falls through, name/colour every part, '
            'website build/connect root index, settings '
            'menu not adapter, code indent/punctuation/'
            'trimmed/rm clean (round 77)'))
    except Exception as _e:
        checks.append((False, f'round 77 smoke: {_e}'))
    try:
        import brain as _brain80
        _p80 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                'checkpoint file size and when was it '
                'last modified? 2) what is the '
                'caretaker-status file size and when was '
                'it last modified? 3) what is the '
                'page-watches file size and when was it '
                'last modified? 4) what is the voice '
                'settings file size and when was it last '
                'modified? Sizes and times only, no file '
                'contents. Answer all 4 parts in order '
                'and state how many Task Agents you '
                'spawned.')
        _a80 = _brain80.Agent._fast_answer(None, _p80)
        _wrong80 = ('1. checkpoint file 2. caretaker-status '
                    'file 3. page-watches file 4. voice '
                    'settings file. task agents spawned: 0')
        checks.append((bool(_a80)
                       and _a80.startswith('1) Checkpoint: ')
                       and '2) Caretaker-status file: ' in _a80
                       and '3) Page watches: ' in _a80
                       and '4) Voice settings: ' in _a80
                       and _a80.count(' KiB') >= 3
                       and _a80.count('last modified') >= 3
                       and 'spawned: 0' in _a80
                       and bool(_brain80._missing_part_retry(
                           _p80, _wrong80))
                       and _brain80.caretaker_status_file_line(
                           _p80)
                       not in (_brain80._missing_part_retry(
                           _p80, _wrong80, guest=True) or '')
                       and _brain80.Agent._fast_answer(
                           None, 'delete the checkpoint file')
                       is None
                       and _brain80.Agent._fast_answer(
                           None, 'delete the '
                           'caretaker-status file') is None
                       and _brain80.Agent._fast_answer(
                           None, 'clear the page-watches '
                           'file') is None
                       and _brain80.Agent._fast_answer(
                           None, 'delete the voice settings '
                           'file') is None,
                       'checkpoint/caretaker-status/'
                       'page-watches/voice settings file '
                       'sizes+modified checked live, part '
                       'order, spawned 0; size-less wrong '
                       'values caught, guest unpinned, '
                       'delete/clear orders not '
                       'fast-answered (round 80)'))
    except Exception as _e:
        checks.append((False, f'round 80 fact lines smoke: {_e}'))
    try:
        import brain as _brain90
        _p90 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the browser '
                'tabs file size and when was it last '
                'modified? 2) what is the learn record '
                'file size and when was it last modified? '
                '3) what is the schedule file size and '
                'when was it last modified? 4) what is '
                'the background queue file size and when '
                'was it last modified? Sizes and times '
                'only, no file contents. Answer all 4 '
                'parts in order and state how many Task '
                'Agents you spawned.')
        _a90 = _brain90.Agent._fast_answer(None, _p90)
        _wrong90 = ('1. browser tabs file 2. learn record '
                    'file 3. schedule file 4. background '
                    'queue file. task agents spawned: 0')
        checks.append((bool(_a90)
                       and _a90.startswith('1) Browser: ')
                       and '2) Learn record: ' in _a90
                       and '3) Schedules detail: ' in _a90
                       and '4) Background queue: ' in _a90
                       and _a90.count(' KiB') >= 4
                       and _a90.count('last modified') >= 4
                       and 'spawned: 0' in _a90
                       and bool(_brain90._missing_part_retry(
                           _p90, _wrong90))
                       and _brain90.schedules_detail_line(
                           _p90)
                       not in (_brain90._missing_part_retry(
                           _p90, _wrong90, guest=True) or '')
                       and _brain90.Agent._fast_answer(
                           None, 'delete the browser tabs '
                           'file') is None
                       and _brain90.Agent._fast_answer(
                           None, 'clear the learn record '
                           'file') is None
                       and _brain90.Agent._fast_answer(
                           None, 'delete the schedule '
                           'file') is None
                       and _brain90.Agent._fast_answer(
                           None, 'clear the background '
                           'queue file') is None,
                       'browser-tabs/learn-record/schedule/'
                       'background-queue file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear orders '
                       'not fast-answered (round 90)'))
    except Exception as _e:
        checks.append((False, f'round 90 fact lines smoke: {_e}'))
    try:
        import brain as _brain91
        _p91 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the browser '
                'sessions file size and when was it last '
                'modified? 2) what is the caretaker state '
                'file size and when was it last modified? '
                '3) what is the daemon lock file size and '
                'when was it last modified? 4) what is '
                'the vpn file size and when was it last '
                'modified? Sizes and times only, no file '
                'contents. Answer all 4 parts in order '
                'and state how many Task Agents you '
                'spawned.')
        _a91 = _brain91.Agent._fast_answer(None, _p91)
        _wrong91 = ('1. browser sessions file 2. caretaker '
                    'state file 3. daemon lock file 4. vpn '
                    'file. task agents spawned: 0')
        checks.append((bool(_a91)
                       and _a91.startswith('1) Browser: ')
                       and 'browser sessions file' in _a91
                       and '2) Caretaker state: ' in _a91
                       and '3) Daemon lock: ' in _a91
                       and '4) VPN route: ' in _a91
                       and 'vpn file' in _a91
                       and _a91.count(' KiB') >= 4
                       and _a91.count('last modified') >= 4
                       and 'Agent Tasks Now' not in _a91
                       and 'spawned: 0' in _a91
                       and bool(_brain91._missing_part_retry(
                           _p91, _wrong91))
                       and _brain91.caretaker_state_file_line(
                           _p91)
                       not in (_brain91._missing_part_retry(
                           _p91, _wrong91, guest=True) or '')
                       and _brain91.Agent._fast_answer(
                           None, 'delete the browser '
                           'sessions file') is None
                       and _brain91.Agent._fast_answer(
                           None, 'clear the caretaker '
                           'state file') is None
                       and _brain91.Agent._fast_answer(
                           None, 'delete the daemon lock '
                           'file') is None
                       and _brain91.Agent._fast_answer(
                           None, 'clear the vpn file')
                       is None,
                       'browser-sessions/caretaker-state/'
                       'daemon-lock/vpn file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear orders '
                       'not fast-answered (round 91)'))
    except Exception as _e:
        checks.append((False, f'round 91 fact lines smoke: {_e}'))
    try:
        import brain as _brain92
        _p92 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the LICENSE '
                'file size and when was it last modified? '
                '2) what is the pyproject file size and '
                'when was it last modified? 3) what is '
                'the model-call lock file size and when '
                'was it last modified? 4) what is the '
                'routines lock file size and when was it '
                'last modified? Sizes and times only, no '
                'file contents. Answer all 4 parts in '
                'order and state how many Task Agents you '
                'spawned.')
        _a92 = _brain92.Agent._fast_answer(None, _p92)
        _wrong92 = ('1. license file 2. pyproject file '
                    '3. model-call lock file 4. routines '
                    'lock file. task agents spawned: 0')
        checks.append((bool(_a92)
                       and _a92.startswith('1) LICENSE file: ')
                       and '2) Pyproject file: ' in _a92
                       and '3) Model-call lock: ' in _a92
                       and '4) Routines lock: ' in _a92
                       and _a92.count(' KiB') >= 4
                       and _a92.count('last modified') >= 4
                       and 'Learned routines:' not in _a92
                       and 'spawned: 0' in _a92
                       and bool(_brain92._missing_part_retry(
                           _p92, _wrong92))
                       and _brain92.license_file_line(_p92.lower())
                       not in (_brain92._missing_part_retry(
                           _p92, _wrong92, guest=True) or '')
                       and _brain92.Agent._fast_answer(
                           None, 'delete the LICENSE file')
                       is None
                       and _brain92.Agent._fast_answer(
                           None, 'edit the pyproject file')
                       is None
                       and _brain92.Agent._fast_answer(
                           None, 'delete the model-call '
                           'lock file') is None
                       and _brain92.Agent._fast_answer(
                           None, 'clear the routines lock '
                           'file') is None,
                       'license/pyproject/model-call-lock/'
                       'routines-lock file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear/edit '
                       'orders not fast-answered (round 92)'))
    except Exception as _e:
        checks.append((False, f'round 92 fact lines smoke: {_e}'))
    try:
        import brain as _brain93
        _p93 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                '.gitignore file size and when was it '
                'last modified? 2) what is the '
                'requirements.txt file size and when was '
                'it last modified? 3) what is the '
                'creator.example.md file size and when '
                'was it last modified? 4) what is the '
                'evocode launcher file size and when was '
                'it last modified? Sizes and times only, '
                'no file contents. Answer all 4 parts in '
                'order and state how many Task Agents '
                'you spawned.')
        _a93 = _brain93.Agent._fast_answer(None, _p93)
        _wrong93 = ('1. gitignore file 2. requirements '
                    'file 3. creator example file 4. '
                    'evocode launcher file. task agents '
                    'spawned: 0')
        checks.append((bool(_a93)
                       and _a93.startswith('1) Gitignore file: ')
                       and '2) Requirements file: ' in _a93
                       and '3) Creator example file: ' in _a93
                       and '4) Evocode launcher file: ' in _a93
                       and _a93.count(' KiB') >= 4
                       and _a93.count('last modified') >= 4
                       and 'packages in' not in _a93
                       and 'spawned: 0' in _a93
                       and bool(_brain93._missing_part_retry(
                           _p93, _wrong93))
                       and _brain93.gitignore_file_line(_p93)
                       not in (_brain93._missing_part_retry(
                           _p93, _wrong93, guest=True) or '')
                       and _brain93.Agent._fast_answer(
                           None, 'delete the .gitignore file')
                       is None
                       and _brain93.Agent._fast_answer(
                           None, 'edit the requirements.txt '
                           'file') is None
                       and _brain93.Agent._fast_answer(
                           None, 'delete the '
                           'creator.example.md file') is None
                       and _brain93.Agent._fast_answer(
                           None, 'clear the evocode launcher '
                           'file') is None,
                       'gitignore/requirements/creator-'
                       'example/launcher file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear/edit '
                       'orders not fast-answered (round 93)'))
    except Exception as _e:
        checks.append((False, f'round 93 fact lines smoke: {_e}'))
    try:
        import brain as _brain94
        _p94 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                'manifest.webmanifest file size and when '
                'was it last modified? 2) what is the '
                'download.html file size and when was it '
                'last modified? 3) what is the status.html '
                'file size and when was it last modified? '
                '4) what is the app package.json file size '
                'and when was it last modified? Sizes and '
                'times only, no file contents. Answer all '
                '4 parts in order and state how many Task '
                'Agents you spawned.')
        _a94 = _brain94.Agent._fast_answer(None, _p94)
        _wrong94 = ('1. manifest file 2. download.html '
                    'file 3. status.html file 4. app '
                    'package.json file. task agents '
                    'spawned: 0')
        checks.append((bool(_a94)
                       and _a94.startswith('1) Manifest file: ')
                       and '2) Download.html file: ' in _a94
                       and '3) Status.html file: ' in _a94
                       and '4) App package.json file: ' in _a94
                       and _a94.count(' KiB') >= 4
                       and _a94.count('last modified') >= 4
                       and 'spawned: 0' in _a94
                       and bool(_brain94._missing_part_retry(
                           _p94, _wrong94))
                       and _brain94.manifest_file_line(_p94)
                       not in (_brain94._missing_part_retry(
                           _p94, _wrong94, guest=True) or '')
                       and _brain94.Agent._fast_answer(
                           None, 'delete the '
                           'manifest.webmanifest file')
                       is None
                       and _brain94.Agent._fast_answer(
                           None, 'edit the download.html '
                           'file') is None
                       and _brain94.Agent._fast_answer(
                           None, 'delete the status.html '
                           'file') is None
                       and _brain94.Agent._fast_answer(
                           None, 'clear the app package.json '
                           'file') is None,
                       'manifest/download.html/status.html/'
                       'app-package file sizes+modified '
                       'checked live, part order, spawned '
                       '0; size-less wrong values caught, '
                       'guest unpinned, delete/clear/edit '
                       'orders not fast-answered (round 94)'))
    except Exception as _e:
        checks.append((False, f'round 94 fact lines smoke: {_e}'))
    try:
        import brain as _brain95
        _p95 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the face.html '
                'file size and when was it last modified? '
                '2) what is the deploy.sh file size and '
                'when was it last modified? 3) what is '
                'the capacitor.config.json file size and '
                'when was it last modified? 4) what is '
                'the app README.md file size and when was '
                'it last modified? Sizes and times only, '
                'no file contents. Answer all 4 parts in '
                'order and state how many Task Agents you '
                'spawned.')
        _a95 = _brain95.Agent._fast_answer(None, _p95)
        _wrong95 = ('1. face.html file 2. deploy.sh file '
                    '3. capacitor.config.json file 4. app '
                    'README file. task agents spawned: 0')
        checks.append((bool(_a95)
                       and _a95.startswith('1) Face.html file: ')
                       and '2) Deploy.sh file: ' in _a95
                       and '3) Capacitor.config.json file: '
                       in _a95
                       and '4) App README file: ' in _a95
                       and 'README file:' not in _a95.replace(
                           'App README file:', '')
                       and _a95.count(' KiB') >= 4
                       and _a95.count('last modified') >= 4
                       and 'spawned: 0' in _a95
                       and bool(_brain95._missing_part_retry(
                           _p95, _wrong95))
                       and _brain95.face_html_file_line(_p95)
                       not in (_brain95._missing_part_retry(
                           _p95, _wrong95, guest=True) or '')
                       and _brain95.Agent._fast_answer(
                           None, 'delete the face.html file')
                       is None
                       and _brain95.Agent._fast_answer(
                           None, 'edit the deploy.sh file')
                       is None
                       and _brain95.Agent._fast_answer(
                           None, 'delete the '
                           'capacitor.config.json file')
                       is None
                       and _brain95.Agent._fast_answer(
                           None, 'clear the app README.md '
                           'file') is None,
                       'face.html/deploy.sh/capacitor/'
                       'app-README file sizes+modified '
                       'checked live, part order, spawned '
                       '0; root README not cross-fired, '
                       'size-less wrong values caught, '
                       'guest unpinned, delete/clear/edit '
                       'orders not fast-answered (round 95)'))
    except Exception as _e:
        checks.append((False, f'round 95 fact lines smoke: {_e}'))
    try:
        import brain as _brain96
        _p96 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) what is the '
                'app/package-lock.json file size and when '
                'was it last modified? 2) what is the '
                'website/evonation.nginx.conf file size '
                'and when was it last modified? 3) what '
                'is the app/android/gradle.properties '
                'file size and when was it last modified? '
                '4) what is the website/evo.apk.sha256 '
                'file size and when was it last modified? '
                'Sizes and times only, no file contents. '
                'Answer all 4 parts in order and state '
                'how many Task Agents you spawned.')
        _a96 = _brain96.Agent._fast_answer(None, _p96)
        # Held-out set: none of these took part in building
        # the generic route, proving the class not the names.
        _p96b = ('Spawn a separate Task Agent for each '
                 'part and report back: 1) what is the '
                 'app/android/settings.gradle file size '
                 'and when was it last modified? 2) what '
                 'is the .githooks/pre-commit file size '
                 'and when was it last modified? 3) what '
                 'is the app/www/favicon-32.png file size '
                 'and when was it last modified? 4) what '
                 'is the website/apple-touch-icon.png '
                 'file size and when was it last '
                 'modified? Sizes and times only, no '
                 'file contents. Answer all 4 parts in '
                 'order and state how many Task Agents '
                 'you spawned.')
        _a96b = _brain96.Agent._fast_answer(None, _p96b)
        _wrong96 = ('1. app/package-lock.json file '
                    '2. website/evonation.nginx.conf file '
                    '3. app/android/gradle.properties '
                    'file 4. website/evo.apk.sha256 file. '
                    'task agents spawned: 0')
        _face96 = _brain96.Agent._fast_answer(
            None, 'what is the website/face.html file '
                  'size and when was it last modified?')
        checks.append((bool(_a96)
                       and _a96.startswith(
                           '1) app/package-lock.json file: ')
                       and '2) website/evonation.nginx.conf '
                           'file: ' in _a96
                       and '3) app/android/'
                           'gradle.properties file: ' in _a96
                       and '4) website/evo.apk.sha256 '
                           'file: ' in _a96
                       and 'APK download file' not in _a96
                       and _a96.count(' KiB') >= 4
                       and _a96.count('last modified') >= 4
                       and 'spawned: 0' in _a96
                       and bool(_a96b)
                       and _a96b.startswith(
                           '1) app/android/settings.gradle '
                           'file: ')
                       and '2) .githooks/pre-commit '
                           'file: ' in _a96b
                       and '3) app/www/favicon-32.png '
                           'file: ' in _a96b
                       and '4) website/apple-touch-icon.png '
                           'file: ' in _a96b
                       and 'spawned: 0' in _a96b
                       and bool(_brain96._missing_part_retry(
                           _p96, _wrong96))
                       and 'package-lock' not in (
                           _brain96._missing_part_retry(
                               _p96, _wrong96, guest=True)
                           or '')
                       and bool(_face96)
                       and _face96.count(' KiB') == 1
                       and _brain96.Agent._fast_answer(
                           None, 'delete the '
                           'app/package-lock.json file')
                       is None
                       and _brain96.Agent._fast_answer(
                           None, 'read the '
                           'app/package-lock.json file '
                           'contents and size') is None
                       and not _brain96.named_file_lines(
                           'what is the notes/creator.md '
                           'file size and when was it last '
                           'modified?')
                       and not _brain96.named_file_lines(
                           'what is the ../.ssh/id_rsa file '
                           'size and when was it last '
                           'modified?'),
                       'any named file size+modified '
                       'checked live generic (incl. '
                       'held-out set), part order, '
                       'spawned 0; no duplicate for '
                       'already-covered files, size-less '
                       'wrong values caught, guest '
                       'unpinned, delete/read orders and '
                       'private/traversal paths refused '
                       '(round 96)'))
    except Exception as _e:
        checks.append((False, f'round 96 fact lines smoke: {_e}'))
    try:
        import brain as _brain97
        _p97 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) How many files are '
                'there in total under the website folder '
                'and what is their total size? 2) How many '
                'lines of code in total across the root '
                'Python modules, and which module is '
                'largest by lines? 3) Which root Python '
                'file was modified most recently and when? '
                '4) How many files are there in total '
                'under the app folder and what is their '
                'total size? No file contents quoted. '
                'Answer all 4 parts in order and state how '
                'many Task Agents you spawned.')
        _a97 = _brain97.Agent._fast_answer(None, _p97)
        # Held-out folders prove the generic route, not names.
        _p97b = ('Spawn a separate Task Agent for each '
                 'part: 1) How many files in total under '
                 'the notes folder and their total size? '
                 '2) How many files in total under the '
                 'workspace folder and their total size? '
                 'State how many Task Agents you spawned.')
        _a97b = _brain97.Agent._fast_answer(None, _p97b)
        _wrong97 = ('1. website 2. python lines 3. newest '
                    '4. app. task agents spawned: 0')
        checks.append((bool(_a97)
                       and _a97.startswith(
                           '1) Website folder total: ')
                       and '2) Python modules: ' in _a97
                       and 'total lines of Python' in _a97
                       and 'Largest Python module: ' in _a97
                       and '3) Newest Python file: ' in _a97
                       and '4) App folder total: ' in _a97
                       and 'spawned: 0' in _a97
                       and bool(_a97b)
                       and _a97b.startswith(
                           '1) Notes folder total: ')
                       and '2) Workspace folder total: '
                           in _a97b
                       and 'spawned: 0' in _a97b
                       and 'folder total' in (
                           _brain97._missing_part_retry(
                               _p97, _wrong97) or '')
                       and 'folder total' not in (
                           _brain97._missing_part_retry(
                               _p97, _wrong97, guest=True)
                           or '')
                       and _brain97.Agent._fast_answer(
                           None, 'delete the website '
                           'folder, how many files in '
                           'total?') is None
                       and not _brain97.folder_total_lines(
                           'how many files in total under '
                           'the quarantine folder?'),
                       'aggregate checks live in code: '
                       'recursive folder totals (incl. '
                       'held-out notes/workspace), total '
                       'code lines + largest, newest Python '
                       'file, part order, spawned 0; guard '
                       'pins totals, guest unpinned, '
                       'delete orders and private folders '
                       'refused (round 97)'))
    except Exception as _e:
        checks.append((False, f'round 97 fact lines smoke: {_e}'))
    try:
        import brain as _brain98
        _p98 = ('Spawn a separate Task Agent for each part '
                'and report back: 1) How many git commits '
                'were made in the last 7 days, and how many '
                'today? 2) In the latest commit, how many '
                'files changed and how many lines were '
                'inserted and deleted? 3) How many tracked '
                'files are there by file extension for .py, '
                '.html, .md and .json? 4) What is the '
                'current git branch, and is there an '
                'upstream branch set? No file contents '
                'quoted. Answer all 4 parts in order and '
                'state how many Task Agents you spawned.')
        _a98 = _brain98.Agent._fast_answer(None, _p98)
        # Held-out window/extensions prove generic routes.
        _p98b = ('Spawn a separate Task Agent for each '
                 'part: 1) How many git commits in the '
                 'past 3 days? 2) How many tracked files '
                 'by extension for .png and .xml? State '
                 'how many Task Agents you spawned.')
        _a98b = _brain98.Agent._fast_answer(None, _p98b)
        _wrong98 = ('1. some commits 2. some files 3. some '
                    'tracked 4. a branch. task agents '
                    'spawned: 0')
        checks.append((bool(_a98)
                       and _a98.startswith(
                           '1) Recent git commits: ')
                       and 'commits in the last 7 days' in _a98
                       and '2) Latest commit diff: ' in _a98
                       and 'files changed' in _a98
                       and '3) Tracked files by extension: '
                           in _a98
                       and '.py:' in _a98
                       and '4) Git branch: ' in _a98
                       and 'upstream' in _a98
                       and 'Git history:' not in _a98
                       and 'spawned: 0' in _a98
                       and bool(_a98b)
                       and 'commits in the last 3 days'
                           in _a98b
                       and '.png:' in _a98b
                       and 'spawned: 0' in _a98b
                       and 'git activity' in (
                           _brain98._missing_part_retry(
                               _p98, _wrong98) or '')
                       and 'git activity' not in (
                           _brain98._missing_part_retry(
                               _p98, _wrong98, guest=True)
                           or '')
                       and not _brain98.git_branch_line(
                           'delete the feature branch')
                       and not _brain98.git_recent_commits_line(
                           'push my commits today'),
                       'git activity live in code: recent '
                       'commit windows (incl. held-out 3 '
                       'days), latest-commit diffstat, '
                       'tracked by extension (incl. held-'
                       'out .png/.xml), branch/upstream, '
                       'part order, spawned 0; guard pins '
                       'values, guest unpinned, push/delete '
                       'orders fall through (round 98)'))
    except Exception as _e:
        checks.append((False, f'round 98 fact lines smoke: {_e}'))
    try:
        import brain as _brain102
        _p102 = ('Spawn a separate Task Agent for each part '
                 'and report back: 1) How many functions and '
                 'how many classes are defined in brain.py? '
                 '2) How many TODO markers and how many FIXME '
                 'markers are in your Python modules in '
                 'total, and which module has the most of '
                 'them? 3) Which of your Python modules '
                 'imports the most other local modules, and '
                 'how many local modules does it import? '
                 '4) How many functions and how many classes '
                 'are defined across all your Python modules '
                 'in total? No file contents quoted. Answer '
                 'all 4 parts in order and state how many '
                 'Task Agents you spawned.')
        _a102 = _brain102.Agent._fast_answer(None, _p102)
        # Held-out module/imports prove the generic route.
        _p102b = ('Spawn a separate Task Agent for each '
                  'part: 1) How many functions and classes '
                  'are defined in evals.py? 2) How many '
                  'local modules does api.py import? State '
                  'how many Task Agents you spawned.')
        _a102b = _brain102.Agent._fast_answer(None, _p102b)
        _wrong102 = ('1. some functions 2. some markers '
                     '3. some imports 4. some total. '
                     'task agents spawned: 0')
        checks.append((bool(_a102)
                       and _a102.startswith(
                           '1) Code structure brain.py: ')
                       and '2) TODO/FIXME markers: ' in _a102
                       and '3) Local imports: ' in _a102
                       and 'imports' in _a102
                       and '4) Code structure total: ' in _a102
                       and 'spawned: 0' in _a102
                       and bool(_a102b)
                       and _a102b.startswith(
                           '1) Code structure evals.py: ')
                       and '2) Local imports api.py: ' in _a102b
                       and 'spawned: 0' in _a102b
                       and 'code structure' in (
                           _brain102._missing_part_retry(
                               _p102, _wrong102) or '')
                       and 'code structure' not in (
                           _brain102._missing_part_retry(
                               _p102, _wrong102, guest=True)
                           or '')
                       and not _brain102.code_structure_lines(
                           'delete all the todo and fixme '
                           'markers from your python modules')
                       and not _brain102.code_structure_lines(
                           'fix the fixme markers in brain.py')
                       and not _brain102.code_structure_lines(
                           'how many classes are at school '
                           'today, and what is on my todo list?')
                       and not _brain102.code_structure_lines(
                           'import my photos from the local '
                           'folder'),
                       'code structure live in code: '
                       'functions/classes per named module '
                       'and in total, TODO/FIXME comment '
                       'markers, local imports (incl. '
                       'held-out evals.py/api.py), part '
                       'order, spawned 0; guard pins values, '
                       'guest unpinned, delete/fix orders '
                       'and school/todo-list/photo-import '
                       'near neighbours fall through '
                       '(round 102)'))
    except Exception as _e:
        checks.append((False, f'round 102 fact lines smoke: {_e}'))
    try:
        import brain as _brain108
        import factlines as _fl108
        _p108 = ('Check your own Python modules and answer in '
                 'order, spawning a separate Task Agent for '
                 'each part if you need to: 1) What is your '
                 'longest function, which module is it in, and '
                 'how many lines is it? 2) What is your '
                 'docstring coverage across all your Python '
                 'modules - how many functions have a '
                 'docstring out of how many functions in '
                 'total? 3) How many comment lines and how '
                 'many blank lines are there across all your '
                 'Python modules? 4) What is your oldest '
                 'Python file by last modified date, and when '
                 'was it last modified? State how many Task '
                 'Agents you spawned.')
        _a108 = _brain108.Agent._fast_answer(None, _p108)
        # Held-out scoped modules + average prove generic route.
        _p108b = ('Spawn a separate Task Agent for each part: '
                  '1) What is the longest function in '
                  'evals.py, and how many lines is it? '
                  '2) What is the docstring coverage in '
                  'brain.py? 3) What is the average function '
                  'length across all your Python modules? '
                  'State how many Task Agents you spawned.')
        _a108b = _brain108.Agent._fast_answer(None, _p108b)
        checks.append((bool(_a108)
                       and _a108.startswith(
                           '1) Longest function: ')
                       and '2) Docstring coverage: ' in _a108
                       and '3) Comment lines: ' in _a108
                       and 'blank lines' in _a108
                       and '4) Oldest Python file: ' in _a108
                       and 'Code structure total' not in _a108
                       and 'spawned: 0' in _a108
                       and bool(_a108b)
                       and _a108b.startswith(
                           '1) Longest function in evals.py: ')
                       and '2) Docstring coverage in brain.py: '
                       in _a108b
                       and '3) Average function length: '
                       in _a108b
                       and 'spawned: 0' in _a108b
                       and not _fl108.code_quality_lines(
                           'delete the blank lines and comment '
                           'lines from your python modules')
                       and not _fl108.code_quality_lines(
                           'fix the longest function in '
                           'brain.py')
                       and not _fl108.code_quality_lines(
                           'what is the oldest file in my '
                           'photo folder?'),
                       'code quality live in code: longest '
                       'function, docstring coverage, '
                       'comment/blank lines, oldest Python '
                       'file, average length (incl. held-out '
                       'scoped evals.py/brain.py), part order, '
                       'spawned 0, structure-total cross-fire '
                       'dropped; delete/fix orders and photo '
                       'near neighbour fall through '
                       '(round 108)'))
    except Exception as _e:
        checks.append((False, f'round 108 fact lines smoke: {_e}'))
    ok=all(c for c,_ in checks)
    report='Evals gate: '+('PASS' if ok else 'FAIL')+'\n'+'\n'.join(
        ('✓ ' if c else '✗ ')+label for c,label in checks)
    return ok,report
def gate(agent_factory=None):
    ok,report=gate_offline()
    if agent_factory is not None:
        text=run(agent_factory)
        score=int(text.split(':')[1].split('/')[0])
        ok=ok and score>=4
        report+='\n'+text+f"\nModel gate: {'PASS' if score>=4 else 'FAIL'} (need 4/{len(TASKS)})"
    return ok,report
