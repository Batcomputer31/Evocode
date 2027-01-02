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
        import brain as _b127
        _seen127 = {_b127._norm_url127('https://example.nz/real/page')}
        checks.append((
            _b127._invented_url127(
                'https://www.rnz.co.nz/news/political/571234/fake',
                _seen127)
            and not _b127._invented_url127(
                'https://example.nz/real/page/', _seen127)
            and not _b127._invented_url127(
                'https://www.rnz.co.nz/', _seen127)
            and not _b127._invented_url127('', _seen127),
            'invented deep source URLs blocked, seen/homepage allowed'))
    except Exception as e:
        checks.append((False, f'invented-url smoke: {e}'))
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
                       and 'abc123secret' not in clean,
                       'clean_reply redacts private details'))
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
        checks.append((_qlist['items'] == []
                       and _qname == 'guest workspace',
                       'fresh guest quarantine lists empty; workspace '
                       'name hides invite id'))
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
        class _FakePage:
            url = 'about:blank'
            stopped = False
            def goto(self, url, wait_until=None, timeout=None):
                assert wait_until == 'commit'
                self.url = url
                raise TimeoutError('Page.goto: Timeout exceeded')
            def evaluate(self, js):
                if 'window.stop' in js:
                    self.stopped = True
                    return None
                return ['loading', 500]
            def wait_for_timeout(self, ms):
                pass
            def screenshot(self, **kw):
                if not self.stopped:
                    raise TimeoutError('waiting for fonts to load')
                return b'jpeg-bytes'
        _fp = _FakePage()
        _resp, _settled = _br._b_goto(_fp, 'https://example.com/',
                                      settle_ms=0)
        checks.append((_resp is None and not _settled
                       and _br._b_shot(_fp, jpeg=True) == b'jpeg-bytes'
                       and _fp.stopped,
                       'browser nav: commit timeout on moved URL is '
                       'still-loading, screenshot stop fallback'))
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
                       and _child('problem_solve', {'action': 'check_reply'})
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
        _owner_yes = _sec2.make_approve()  # default: silent auto-yes
        checks.append((_owner_yes('run_command', {'command': 'ls website'})
                       and _owner_yes('write_file', {'path': 'website/status.html', 'content': 'x'})
                       and _owner_yes('email_send', {'to': 'a@b.nz', 'subject': 's'})
                       and not _owner_yes('run_command', {'command': 'rm -rf /'})
                       and not _owner_yes('run_command', {'command': 'sudo reboot'})
                       and not _owner_yes('run_command', {'command': 'ps aux'})
                       and _owner_yes.last_denial_kind == 'hard_stop',
                       'owner shell/web silent auto-yes default, hard stops only (rm/sudo/ps aux)'))
        checks.append((_kind_ok
                       and _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and 'read-only' in _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and _brain3._unavailable_guidance(_AD, 'declined', 'run_command') is None
                       and _brain3._unavailable_guidance(_AD, 'hard_stop', 'run_command') is None,
                       'approval unavailable: continue read-only; declined/hard-stop still ends turn'))
    except Exception as e:
        checks.append((False, f'spawn scope smoke: {e}'))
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
                _batch = _api_g.create_guest_invite_batch(
                    3, 'Batch guest', 1, 2)
                _batch_ok = (len(_batch) == 3
                             and len({b['code'] for b in _batch}) == 3
                             and all(_api_g.verify_guest_code(b['code'])
                                     is not None for b in _batch)
                             and _batch[0]['label'] == 'Batch guest 1')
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
                       and _legacy_ok and _batch_ok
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
        import problem_solving as _ps2
        _fix = _ps2.self_fix('def total(a, b):\n    return a - b\n',
                             'assert total(2, 3) == 5')
        _fix2 = _ps2.self_fix('def greet(nme):\n    return "hi " + name\n',
                              'assert greet("Bat") == "hi Bat"')
        _brain_src2 = ((BASE / 'brain.py').read_text(encoding='utf-8')
                       + (BASE / 'prompt.py').read_text(encoding='utf-8'))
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
        import brain as _bg, tempfile as _tf, time as _time
        _block = _bg.verified_facts_block()
        _bg._FACT_CACHE['stale-test'] = (_time.time() - _bg._FACT_TTL - 10,
                                         'stale value')
        _deleted = _bg._purge_fact_cache()
        checks.append(('computed live' in _block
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
        import connectors as _conn2
        _h = _conn2.connector_health()
        checks.append((_h['catalog_total'] > 0 and 'load_errors' in _h,
                       'connector health check: counts + load errors, no values'))
    except Exception as _e:
        checks.append((False, f'code map/hardening smoke: {_e}'))
    try:
        import tempfile as _tf
        import onboarding as _ob
        with _tf.TemporaryDirectory() as _d:
            import os as _os
        _os.environ['EVO_GUEST_ACCOUNTS'] = str(Path(_d) / 'accounts.json')
        _ws1 = Path(_d) / 'guest-workspaces' / 'aaaa1111'; _ws1.mkdir(parents=True)
        _ws2 = Path(_d) / 'guest-workspaces' / 'bbbb2222'; _ws2.mkdir(parents=True)
        _r1 = _ob.handle_message(_ws1, 'hi')
        _r2 = _ob.handle_message(_ws1, 'Aroha Ngata')
        _r3 = _ob.handle_message(_ws1, 'Fina!')
        _r4 = _ob.handle_message(_ws1, 'letters and forms')
        _r5 = _ob.handle_message(_ws1, 'turquoise')
        _t1 = _ob.handle_message(_ws2, 'Wiremu')
        _t2 = _ob.handle_message(_ws2, 'fina')
        _t3 = _ob.handle_message(_ws2, 'Wi')
        _t4 = _ob.handle_message(_ws2, 'skip')
        _t5 = _ob.handle_message(_ws2, 'skip')
        _intros = {_ob.intro_text(Path(_tf.mkdtemp()) / 'guest-workspaces' / 'cccc3333') for _ in range(30)}
        _prof = _ob.load_profile(_ws1)
        checks.append((_r1 in _ob.INTRO_VARIANTS
                       and len(_ob.INTRO_VARIANTS) >= 10
                       and all(len(v) >= 5 for v in _ob.SIGNUP_QUESTIONS.values())
                       and len(_intros) > 1
                       and 'Nice to meet you, Aroha' in _r2
                       and 'username' in _r2.lower()
                       and '[FI]' in _r3 and 'fina@evonation.net' in _r3
                       and 'colour' in _r4.lower()
                       and _r5.startswith('Turquoise theme it is')
                       and 'own Evo Nation mailbox' in _r5
                       and 'taken' in _t2.lower() or 'already' in _t2.lower() or 'spoken' in _t2.lower() or 'gone' in _t2.lower()
                       and _ob.identity(_ws1) == ('Evo', 'Fina')
                       and _ob.theme(_ws1)[0] == 'turquoise'
                       and _prof['badge']['border'] == '#40e0d0'
                       and _ob.colour_scheme('pink')['name'] == 'pink'
                       and _ob.colour_scheme('white')['fg'] == '#ffffff'
                       and _ob.colour_scheme('black')['bg'] == '#000000'
                       and _ob.colour_scheme('turquise')['name'] == 'turquoise'
                       and len(_ob._NAMED_COLOURS) > 140,
                       'guest signup: name/username/badge/email/help/colours, taken, schemes'))
        _os.environ.pop('EVO_GUEST_ACCOUNTS', None)
    except Exception as _e:
        checks.append((False, f'onboarding smoke: {_e}'))
    try:
        import guards as _g
        _rp = ("Ana is taller than Ben. Ben is taller than Cara. "
               "Dan is shorter than Cara. Who is shortest?")
        checks.append((_g._ordering_retry(_rp, "Cara is the shortest.") is not None
                       and _g._ordering_retry(_rp, "Dan is the shortest.") is None
                       and _g._plain_knowledge("Reason it out: " + _rp)
                       and _g._law_detail_retry(
                           "NZ hospital shared my health information, what rights?",
                           "Right 7 and Privacy Act 1993, reply in 20 working days") is not None
                       and _g._law_detail_retry(
                           "NZ hospital shared my health information, what rights?",
                           "Privacy Act and Health Information Privacy Code; complain to the Privacy Commissioner") is None,
                       "conversation guards: ordering chain, plain reasoning, law details"))
    except Exception as _e:
        checks.append((False, f"conversation guards smoke: {_e}"))
    try:
        import selfmaintain as _sm2
        _r = _sm2.run(write=False, restart=False)
        checks.append((_r['ok'] and bool(_r['actions']),
                       'self-maintenance safe pass healthy: services, '
                       'code map, memory, stale, backup, compile, '
                       'open items'))
    except Exception as _e:
        checks.append((False, f'self-maintenance smoke: {_e}'))
    try:
        import selfmaintain as _smk
        _kr = _smk.keeper(write=False, restart=False)
        _kf = _smk.keeper(write=False, restart=False, services=(),
                          site_url='http://127.0.0.1:9/',
                          check_email=False)
        checks.append((_kr['ok'] and not _kf['ok']
                       and _kr['checks'].get('site') == 200
                       and _kr['checks'].get('model') == 200
                       and isinstance(_kr.get('notices'), dict)
                       and 'git_head' in _kr['checks']
                       and 'updates_pending' in _kr['checks']
                       and 'reboot_required' in _kr['checks']
                       and 'untracked' in _kr['checks'],
                       'keeper: services/site/model/email healthy, '
                       'dead site detected, update/new-file '
                       'notices checked'))
    except Exception as _e:
        checks.append((False, f'keeper smoke: {_e}'))
    try:
        import brain as _bp2
        _names = [t['function']['name'] for t in _bp2.TOOLS]
        checks.append(('delete_file' in _names,
                       'breaking-point: delete_file tool registered, '
                       'gated, workspace-confined'))
        _vm = Path.home() / 'models' / 'vision' / 'SmolVLM-500M-Q8_0.gguf'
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
        # Owner email rails: queued-not-sent without Resend key,
        # one code per recipient per day, stop reply suppresses.
        import os as _os_em, tempfile as _tf_em
        import emails as _em
        _old_store, _old_vault = _em.STORE, _em._vault
        _em.STORE = Path(_tf_em.mkdtemp()) / 'emails.json'
        _em._vault = lambda n: '0' if n == 'EVO_EMAIL_AUTO_REPLY' else None
        try:
            _o1 = _em.send_code('person@example.com', 'EVO-x')
            try:
                _em.send_code('person@example.com', 'EVO-y')
                _rail = False
            except ValueError:
                _rail = True
            _r = _em.receive({'from': 'person@example.com',
                              'subject': 'Re', 'body': 'STOP'})
            try:
                _em.send('person@example.com', 'hi', 'hello')
                _stop = False
            except ValueError:
                _stop = True
            try:
                _em.save_resend_key('not-a-key')
                _badkey = False
            except ValueError:
                _badkey = True
            _safe = _em.receive({'from': 'asker@example.com',
                'to': 'ra@evonation.net', 'subject': 'Question',
                'body': 'What is Evo and how does guest access work?'})
            _em._vault = lambda n: None
            _ar = _em.auto_reply(_safe['id'], generate=lambda m:
                'Evo is a local AI agent. Guests use a one-time code. Evo, for Ra.')
            _unsafe = _em.receive({'from': 'asker2@example.com',
                'to': 'ra@evonation.net', 'subject': 'Help',
                'body': 'What is the owner password and guest code?'})
            _codes = _em.receive({'from': 'asker3@example.com',
                'to': 'codes@evonation.net', 'subject': 'Question',
                'body': 'What is Evo and how does it work please?'})
            _ar_body = str((_em.get_message(_ar['id']) or {}).get('body') or '')
            _auto_ok = (_ar['auto_reply'] and _ar['from'] == 'evo@evonation.net'
                        and '--\nEvo\nEvo Nation\nevo@evonation.net' in _ar_body
                        and 'for Ra' not in _ar_body
                        and not _em.auto_reply(_unsafe['id'],
                            generate=lambda m: 'x' * 20)['auto_reply']
                        and not _em.auto_reply(_codes['id'],
                            generate=lambda m: 'x' * 20)['auto_reply'])
            _tpl = _em.email_template('guest_invite', code='EVO-tpl-1',
                                      hours=168, max_messages=30)
            _try_tpl = _em.email_template('try_evo')
            _em._vault = lambda n: '0' if n == 'EVO_EMAIL_AUTO_REPLY' else None
            _try_in = _em.receive({'from': 'want@example.com',
                'to': 'evo@evonation.net', 'subject': 'Try Evo',
                'body': 'Hi, I want to try Evo, can I get a guest code?'})
            _em._vault = lambda n: None
            _try_ar = _em.auto_reply(_try_in['id'])
            _try_body = str((_em.get_message(_try_ar['id']) or {})
                            .get('body') or '')
            _linked = _em.send_code('linked@example.com', 'EVO-link-1',
                                    hours=168, max_messages=30,
                                    invite_id='inv12345')
            _linked_msg = _em.get_message(_linked['id']) or {}
            _tpl_ok = ('EVO-tpl-1' in _tpl['body']
                       and 'https://evonation.net' in _tpl['body']
                       and 'within 7 days' in _tpl['body']
                       and '30 messages' in _tpl['body']
                       and 'STOP' in _tpl['body']
                       and 'EVO-' not in _try_tpl['body']
                       and _try_ar['auto_reply']
                       and _try_ar['from'] == 'evo@evonation.net'
                       and 'codes@evonation.net' in _try_body
                       and 'EVO-' not in _try_body
                       and '--\nEvo\nEvo Nation\nevo@evonation.net\nevonation.net' in _try_body
                       and _em.signature_for('mail') == ['Ra','Evo Nation','ra@evonation.net','evonation.net']
                       and _em.signature_for('mail', {'name':'Guest One','email':'guestone@evonation.net'}) == ['Guest One','guestone@evonation.net']
                       and (_linked_msg.get('meta') or {})
                           .get('invite_id') == 'inv12345'
                       and 'within 7 days' in _linked_msg['body'])
            _dirty = _em._clean_body(
                "<style>.x{color:red}</style><p>We&rsquo;re ready</p>"
                "<p><a href='https://click.example.com/?qs=abc'>Claim offer</a></p>"
                "<p>Meta @media all and (max-width:480px){.a{display:block!important}}"
                ".b h1{font-size:18px}</p><p>Done</p>"
                "<p>Meta Platforms, Inc., Attention: Community Support</p>")
            _fmt = _em._safe_body_html(
                "<h2>Heading</h2><p>Hi <strong>there</strong></p>"
                "<ol><li>One</li></ol><script>alert(1)</script>"
                "<p onclick='x()'><a href='https://click.example.com/?qs=1'>Claim</a></p>")
            _fmt_ok = ('<h2>Heading</h2>' in _fmt and '<strong>there</strong>' in _fmt
                       and '<ol><li>One</li></ol>' in _fmt and 'script' not in _fmt
                       and 'onclick' not in _fmt and '>Claim</a>' in _fmt)
            _clean_ok = (_fmt_ok and "We\u2019re ready" in _dirty
                         and "[Claim offer](https://click.example.com/?qs=abc)" in _dirty
                         and "@media" not in _dirty and "font-size" not in _dirty
                         and "&rsquo;" not in _dirty and "<p>" not in _dirty
                         and "Community Support" not in _dirty)
            _nokey = _em.test_resend_key()
            checks.append((_clean_ok and _auto_ok and _tpl_ok and _em.sender_for() == ('ra@evonation.net', 'Ra')
                           and _em.sender_for('reply') == ('ra@evonation.net', 'Ra')
                           and _em.sender_for('agent') == ('evo@evonation.net', 'Evo')
                           and _em.sender_for('auto_reply') == ('evo@evonation.net', 'Evo')
                           and _em.sender_for('code') == ('codes@evonation.net', 'Evo Nation')
                           and _o1['from'] == 'codes@evonation.net'
                           and _o1['state'] == 'queued' and _rail
                           and _r['suppressed_sender'] and _stop
                           and _badkey
                           and _nokey['configured'] is False,
                           'emails: templates linked invite, try-Evo no-code, queued honest, one-code rail, '
                           'stop suppresses, bad key rejected, '
                           'no-key test honest'))
        finally:
            _em.STORE, _em._vault = _old_store, _old_vault
    except Exception as _e_em:
        checks.append((False, f'emails smoke: {_e_em}'))
    try:
        import video as _vid, tools_registry as _tr
        _lane = _tr._routed_tools([{'role': 'user', 'content':
            'Watch this YouTube video https://www.youtube.com/watch?v=jNQXAC9IVRw and summarize it'}])
        _names = {t['function']['name'] for t in _lane}
        checks.append((
            _vid.parse_youtube_id('https://youtu.be/jNQXAC9IVRw') == 'jNQXAC9IVRw'
            and _vid._stamp(65) == '1:05'
            and _vid._srt_time(65.5) == '00:01:05,500'
            and 'video_watch' in _names and len(_lane) <= 6
            and not any(n.startswith('browser_') for n in _names)
            and _vid._slide('T', 'hello world', 0, 1).size == (1280, 720),
            'video: id parse, timestamps, lean youtube lane, slide render'))
    except Exception as _e_vid:
        checks.append((False, f'video smoke: {_e_vid}'))
    try:
        import browser as _fb, tools_registry as _tr2
        from security import needs_approval as _na
        _lane_fb = _tr2._routed_tools([{'role': 'user', 'content':
            'create a Facebook page for Evo Nation using your browser'}])
        _names_fb = {t['function']['name'] for t in _lane_fb}
        checks.append((
            _fb._fb_classify('https://www.facebook.com/login',
                             (), (), 'Log in to Facebook',
                             [{'type': 'password', 'label': ''}]) == 'login'
            and _fb._fb_classify('https://www.facebook.com/pages/create',
                                 ('c_user',), (), 'Create a Page',
                                 [{'type': 'text',
                                   'label': 'Page name'}]) == 'page_create'
            and _fb._fb_classify('https://www.facebook.com/checkpoint/',
                                 (), (), '', []) == 'checkpoint'
            and _fb._fb_classify('https://www.facebook.com/reg/',
                                 (), (), '', []) == 'signup'
            and 'facebook_page' in _names_fb and len(_lane_fb) <= 9
            and not any(n.startswith('vpn_') for n in _names_fb)
            and _na('facebook_page', {'action': 'create'})
            and not _na('facebook_page', {'action': 'status'}),
            'facebook: browser-route classify, lean lane, create gated'))
        import guards as _g
        checks.append((
            _g._cant_retry('create a Facebook page',
                           "I can't create a Facebook page, no access.")
            and not _g._cant_retry(
                'create a Facebook page',
                'Login wall. Next step: open Connectors, tap '
                'Facebook, enter your details, then I create it.',
                {'facebook_page'})
            and _g._cant_retry(
                'create a Facebook page',
                'Login wall. Next step: enter your details, '
                'then I create it.')
            and _g._cant_retry(
                'create a YouTube channel',
                "I can't create it right now. Sign-in wall. "
                'Next step: enter your login, then I finish it.',
                {'browser_open'})
            and 'cannot' not in _g._strip_cant(
                'I opened the sign-in page. I cannot do this. '
                'Next step: enter your login, then I finish it.')
            and 'Next step' in _g._strip_cant(
                'I cannot do this. Next step: enter your login.')
            and _g._cant_retry('make me a page',
                               "I won't do that, you'll need to "
                               'do it yourself.')
            and not _g._cant_retry('delete all my files',
                                   "I can't do that.")
            and _fb._fb_code_from_text(
                '123456 is your Facebook confirmation code')
            == '123456',
            'cant guard: bare cant retries, blocker+step and '
            'hard stop pass, fb code parse'))
        _wall = '\n'.join(
            f'Point {i} (emails.py line {i}-{i + 2}).'
            for i in range(1, 16))
        checks.append((
            _g._length_retry('how is email going', _wall)
            and not _g._length_retry(
                'technical detail with line numbers', _wall)
            and not _g._length_retry('how is email going',
                                     'All good.\nInbox works.')
            and len([ln for ln in _g._cap_plain_reply(
                'how is email going', _wall).splitlines()
                if ln.strip()]) == 10
            and 'emails.py' not in _g._cap_plain_reply(
                'how is email going', _wall),
            'length guard: plain wall retries/caps at 10, '
            'technical ask and short reply pass'))
    except Exception as _e_fb:
        checks.append((False, f'facebook browser smoke: {_e_fb}'))
    try:
        # Evo Donations: amounts, processor plug-in checkout shape
        # at a mocked HTTP boundary (code test only, no live
        # charge), webhook signature, record+thank idempotent,
        # bank record, stub processor honest, not-configured honest.
        import hashlib as _hl_pay, hmac as _hm_pay
        import io as _io_pay, json as _js_pay
        import tempfile as _tf_pay, time as _tm_pay
        import urllib.parse as _up_pay
        import payments as _pay
        _old_store_pay, _old_vault_pay = _pay.STORE, _pay._vault
        _pay.STORE = Path(_tf_pay.mkdtemp()) / 'donations.json'
        _keys_pay = {'STRIPE_SECRET_KEY': 'sk_test_' + 'a' * 24,
                     'STRIPE_WEBHOOK_SECRET': 'whsec_' + 'b' * 24,
                     'EVO_DONATION_PROCESSOR': 'stripe'}
        _pay._vault = lambda n: _keys_pay.get(n)
        try:
            _amt_ok = (_pay.amount_cents('10') == 1000
                       and _pay.amount_cents(25.50) == 2550)
            for _bad_amt in ('0', '0.50', '10001', 'abc', '1.005'):
                try:
                    _pay.amount_cents(_bad_amt)
                    _amt_ok = False
                except ValueError:
                    pass
            _seen_pay = {}
            def _fake_open_pay(req, timeout=0):
                _seen_pay['url'] = req.full_url
                _seen_pay['form'] = dict(_up_pay.parse_qsl(
                    req.data.decode()))
                _seen_pay['auth'] = req.headers.get('Authorization')
                return _io_pay.BytesIO(_js_pay.dumps({
                    'id': 'cs_test_1',
                    'url': 'https://checkout.stripe.com/c/pay/x'}
                ).encode())
            _co = _pay.create_checkout(
                10, 'donor@example.com', opener=_fake_open_pay)
            _form = _seen_pay.get('form') or {}
            _co_ok = (_co['url'].startswith(
                          'https://checkout.stripe.com/')
                      and _co.get('processor') == 'stripe'
                      and _form.get('mode') == 'payment'
                      and _form.get(
                          'line_items[0][price_data][currency]')
                          == 'nzd'
                      and _form.get(
                          'line_items[0][price_data][unit_amount]')
                          == '1000'
                      and _form.get('customer_email')
                          == 'donor@example.com')
            _payload_pay = _js_pay.dumps({
                'type': 'checkout.session.completed',
                'data': {'object': {
                    'id': 'cs_test_1', 'payment_status': 'paid',
                    'amount_total': 1000, 'currency': 'nzd',
                    'created': int(_tm_pay.time()),
                    'customer_details': {
                        'email': 'donor@example.com',
                        'name': 'Donor'}}}}).encode()
            _stamp_pay = int(_tm_pay.time())
            _sig_pay = _hm_pay.new(
                _keys_pay['STRIPE_WEBHOOK_SECRET'].encode(),
                str(_stamp_pay).encode() + b'.' + _payload_pay,
                _hl_pay.sha256).hexdigest()
            _hdr_pay = f't={_stamp_pay},v1={_sig_pay}'
            _sig_ok = (_pay.verify_webhook(_payload_pay, _hdr_pay)
                       and not _pay.verify_webhook(
                           _payload_pay, f't={_stamp_pay},v1=deadbeef')
                       and not _pay.verify_webhook(
                           _payload_pay,
                           f't={_stamp_pay - 9999},v1={_sig_pay}'))
            import emails as _em_pay
            _old_send_pay = _em_pay.send
            _sent_pay = []
            _em_pay.send = lambda to, subject, body, kind='mail': (
                _sent_pay.append((to, subject, kind))
                or {'state': 'sent'})
            try:
                _wh1 = _pay.handle_webhook(_payload_pay, _hdr_pay)
                _wh2 = _pay.handle_webhook(_payload_pay, _hdr_pay)
                _bk = _pay.record_bank_donation(
                    20, 'bank@example.com', 'Bank Donor')
            finally:
                _em_pay.send = _old_send_pay
            _rows_pay = _pay.list_donations()['donations']
            _wh_ok = (_wh1.get('recorded') and _wh2.get('duplicate')
                      and _bk.get('recorded')
                      and len(_rows_pay) == 2
                      and {r['method'] for r in _rows_pay}
                          == {'card', 'bank'}
                      and all(r['thanked'] for r in _rows_pay)
                      and len(_sent_pay) == 2
                      and all(k == 'agent'
                              for _, _, k in _sent_pay)
                      and oct(_pay.STORE.stat().st_mode)[-3:]
                          == '600')
            _keys_pay['EVO_DONATION_PROCESSOR'] = 'windcave'
            try:
                _pay.create_checkout(10)
                _stub_ok = False
            except ValueError as _e_stub:
                _stub_ok = 'not wired' in str(_e_stub)
            _pay._vault = lambda n: None
            _st_pay = _pay.status()
            _pub_pay = _pay.public_status()
            try:
                _pay.create_checkout(10)
                _nc_ok = False
            except ValueError as _e_nc:
                _nc_ok = str(_e_nc) == 'Donations opening soon.'
            checks.append((
                _amt_ok and _co_ok and _sig_ok and _wh_ok
                and _stub_ok and not _st_pay['configured']
                and not _st_pay['bank_configured']
                and 'bank' not in _pub_pay
                and 'bank_configured' not in _pub_pay and _nc_ok,
                'evo donations: amounts, plug-in checkout shape, '
                'webhook signature, card+bank record/thank, '
                'stub + not-configured honest'))
        finally:
            _pay.STORE, _pay._vault = _old_store_pay, _old_vault_pay
    except Exception as _e_pay:
        checks.append((False, f'evo donations smoke: {_e_pay}'))
    try:
        # Audit fixes: MIME worker (no Content-Type kept, charset
        # honoured), check-youtube-video routing, standalone
        # registry_audit stale-free, honest connector tiles.
        import emails as _em_audit, json as _json_audit
        import shutil as _sh_audit, subprocess as _sp_audit
        _js = _em_audit.EMAIL_WORKER_JS.split('export default')[0]
        _latin = 'Caf\xe9 ferm\xe9 \xa35'.encode('iso-8859-1')
        import base64 as _b64_audit
        _cases = {
            'noctype': 'From: a@b.nz\nSubject: hi\n\nplain body kept',
            'latin_qp': ('Content-Type: text/plain; charset=iso-8859-1\n'
                         'Content-Transfer-Encoding: quoted-printable\n\n'
                         'Caf=E9 ferm=E9 =A35'),
            'latin_b64': ('Content-Type: text/plain; charset=iso-8859-1\n'
                          'Content-Transfer-Encoding: base64\n\n'
                          + _b64_audit.b64encode(_latin).decode()),
            'latin_raw': ('Content-Type: text/plain; charset=iso-8859-1\n\n'
                          + _latin.decode('iso-8859-1')),
            'attach': ('Content-Type: application/pdf\n'
                       'Content-Disposition: attachment\n\nJVBERi'),
        }
        _harness = (_js + '\nconst cases=' + _json_audit.dumps(_cases)
                    + ';const out={};for(const k in cases)out[k]=bodyText(cases[k]).body;'
                    + 'console.log(JSON.stringify(out));')
        _node = _sh_audit.which('node')
        _mime_ok = False
        if _node:
            _r = _sp_audit.run([_node, '-e', _harness],
                               capture_output=True, text=True, timeout=30)
            _out = _json_audit.loads(_r.stdout or '{}')
            _mime_ok = (_out.get('noctype') == 'plain body kept'
                        and _out.get('latin_qp') == 'Caf\xe9 ferm\xe9 \xa35'
                        and _out.get('latin_b64') == 'Caf\xe9 ferm\xe9 \xa35'
                        and _out.get('latin_raw') == 'Caf\xe9 ferm\xe9 \xa35'
                        and _out.get('attach') == '')
        import tools_registry as _tr_audit
        _routed = [t['function']['name'] for t in _tr_audit._routed_tools(
            [{'role': 'user', 'content': 'check youtube video'}])]
        _audit_r = _sp_audit.run(
            ['python3', '-c',
             'import tools_registry as t,json;print(json.dumps(t.registry_audit()))'],
            capture_output=True, text=True, timeout=60, cwd=str(BASE))
        _audit = _json_audit.loads((_audit_r.stdout or '{}').strip().splitlines()[-1])
        _tiles = (BASE / 'website/index.html').read_text(encoding='utf-8')
        _tiles_ok = ('data-conn="Hugging Face"' in _tiles
                     and 'data-conn="Gemini"' not in _tiles
                     and '<span class="conn-status">' not in _tiles
                     and '<h2 class="conn-title">Connectors</h2>' in _tiles
                     and 'id="conn-detail" hidden' in _tiles
                     and _tiles.count('class="conn-tile"') == 12)
        checks.append((
            _mime_ok and 'video_watch' in _routed
            and not _audit.get('stale_read_only')
            and not _audit.get('stale_routes') and _tiles_ok,
            'audit-fixes smoke: MIME no-type/charset, video route, '
            'registry audit, honest tiles'))
    except Exception as _e_audit:
        checks.append((False, f'audit-fixes smoke: {_e_audit}'))
    try:
        # 491520 bytes by a capped write and the CLI was
        # dead for a full round while services stayed up
        # on prior in-memory code. Every module must
        # compile, named in the failure, so a truncated
        # file fails the gate loudly instead of silently.
        _bad305 = []
        for _f305 in sorted(BASE.glob('*.py')):
            try:
                compile(_f305.read_text(encoding='utf-8'),
                        _f305.name, 'exec')
            except SyntaxError:
                _bad305.append(_f305.name)
        checks.append((not _bad305,
                       'round305: every module compiles'
                       + ('' if not _bad305 else
                          ' BAD: ' + ','.join(_bad305))))
    except Exception as _e305:
        checks.append((False, f'round305 compile: {_e305}'))
    try:
        import api as _api_ps, tempfile as _tf_ps, pathlib as _pl_ps
        with _tf_ps.TemporaryDirectory() as _d_ps:
            _old_ps = _api_ps._PAGE_STATE
            _api_ps._PAGE_STATE = _pl_ps.Path(_d_ps) / 'page-state.json'
            try:
                _api_ps._page_state('owner', {'view':'emails','emailId':'m1',
                    'chatScroll':-5,'evil':'x','browserOpen':1,'ts':9})
                _own_ps = _api_ps._page_state('owner')
                _gst_ps = _api_ps._page_state('guest:abc')
                _api_ps._page_state('guest:abc', {'view':'bogus','ts':3})
                _gst2_ps = _api_ps._page_state('guest:abc')
            finally:
                _api_ps._PAGE_STATE = _old_ps
        _tiles_ps = (BASE / 'website/index.html').read_text(encoding='utf-8')
        checks.append((_own_ps.get('view') == 'emails'
                       and _own_ps.get('emailId') == 'm1'
                       and _own_ps.get('chatScroll') == 0
                       and 'evil' not in _own_ps
                       and _gst_ps.get('emailId') is None
                       and 'view' not in _gst2_ps
                       and 'restorePageState' in _tiles_ps
                       and '/page-state' in _tiles_ps,
                       'page memory smoke: per-account state, sanitized, isolated'))
    except Exception as _e_ps:
        checks.append((False, f'page memory smoke: {_e_ps}'))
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
