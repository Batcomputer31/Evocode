"""EVO problem solving: proof-only learning, reply redaction,
sandboxed self-fix, system scan. No canned plans, no reply rewriting."""
import re

from security import redact

    # hiding it dropped the very contents asked for (round 53)




def record_outcome(problem, outcome, proof='', lesson='', learn_path=None):
    """Save the lesson through learn.py. Success counts only with proof."""
    outcome = str(outcome or '').strip().lower()
    success = outcome.startswith(('s', 'ok', 'pass'))
    if success and not str(proof).strip():
        return 'Not recorded: success needs proof. Say unproven until checked.'
    import learn as _learn
    text = lesson or (f'{problem} — proof: {proof}' if success
                      else f'{problem} — failed, do not repeat blindly')
    if learn_path:
        return _learn.record(problem, outcome, text, path=learn_path)
    return _learn.record(problem, outcome, text)




def _dedupe_repeated_block(lines):
    # Round 11 live: model emitted the whole numbered reply twice, the
    # second copy glued onto the last line of the first ("...it.1) ..."),
    # so per-line dedupe missed it. Keep the later copy (usually the
    # complete one, e.g. carries the spawned count), drop the first.
    # Round 12: retry after a wrong-task reply shipped BOTH blocks
    # glued (wrong first, corrected second, different text, so the
    # identical-copy check below missed it). Two numbered blocks
    # each reaching 3) = keep the later, corrected one only.
    for i, ln in enumerate(lines):
        if not re.match(r'1[).]\s', ln):
            continue
        for j in range(i + 1, len(lines)):
            m = re.search(r'(?<![0-9])1[).]\s', lines[j])
            if not m:
                continue
            # Round 89: compound multi-part answers carry
            # distinct headings (Blueberry/Cherry/Pear
            # exports:) before each numbered group; those
            # are parts, not repeated blocks. Keeping the
            # later tail shipped pear figure under the
            # blueberry heading.
            _prev_i = (lines[i - 1].strip().lower()
                       if i > 0 and not re.match(
                           r'\d+[).]\s', lines[i - 1])
                       else '')
            _prev_j = (lines[j - 1].strip().lower()
                       if j > 0 and not re.match(
                           r'\d+[).]\s', lines[j - 1])
                       else '')
            if _prev_i and _prev_j and _prev_i != _prev_j:
                continue
            tail = [lines[j][m.start():]] + lines[j + 1:]
            def _has(block, n):
                return any(re.match(rf'{n}[).]\s', b) for b in block)
            if _has(lines[i:j], 2) and _has(lines[i:j], 3) \
                    and _has(tail, 2) and _has(tail, 3):
                return _dedupe_repeated_block(lines[:i] + tail)
    for i, ln in enumerate(lines):
        if not re.match(r'1[).]\s', ln) or i + 1 >= len(lines):
            continue
        for j in range(i + 1, len(lines)):
            pos = lines[j].find(ln)
            if pos < 0 or j + 1 >= len(lines):
                continue
            tail = [lines[j][pos:]] + lines[j + 1:]
            if ' '.join(tail[1].lower().split()) == \
                    ' '.join(lines[i + 1].lower().split()):
                return _dedupe_repeated_block(lines[:i] + tail)
    return lines



def clean_reply(text, verbose=False, prompt=''):
    """Real safety only: redact private details, strip model markup
    (think/tool/function blocks), drop a repeated numbered block.
    No markdown rewriting, no round pins, no canned phrasing."""
    text = redact(str(text or '')).strip()
    text = re.sub(r'</?think>', '', text)
    text = re.sub(r'<tool_call>.*?</tool_call>', '', text, flags=re.S)
    text = re.sub(r'<tool_code>.*?</tool_code>', '', text, flags=re.S)
    text = re.sub(r'<function=[^>]*>.*?(?:</function>|$)', '',
                  text, flags=re.S)
    text = re.sub(r'<parameter=[^>]*>.*?(?:</parameter>|$)', '',
                  text, flags=re.S)
    text = re.sub(r'</?(?:function|parameter|invoke)[^>]*>', '', text)
    lines = _dedupe_repeated_block(text.strip().splitlines())
    text = '\n'.join(lines)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def check_reply(text, prompt=''):
    """Report private details / model markup in a reply."""
    raw = str(text or '')
    issues = []
    if redact(raw) != raw:
        issues.append('private details present (redacted in clean reply)')
    if re.search(r'</?think>|<tool_call>|<function=', raw):
        issues.append('model markup present (stripped in clean reply)')
    if not issues:
        return 'Reply clean: no private details, no model markup.'
    return ('Reply problems: ' + '; '.join(issues)
            + '.\nClean version:\n' + clean_reply(raw, prompt=prompt))


# --- Self-fix loop -------------------------------------------------------
# Spot the fault from the exact error, reproduce on temp data in the
# sandbox, try targeted repairs, rerun the same check, claim fixed only
# with passing proof. Never touches real data; never edits real files.
import ast as _ast
import difflib as _difflib

_STDLIB = {'math', 're', 'json', 'os', 'sys', 'time', 'random',
           'statistics', 'itertools', 'collections', 'datetime'}


def _sandbox_check(code, check):
    from security import sandbox_run
    out = sandbox_run(str(code) + '\n' + str(check) + "\nprint('SELF-FIX-CHECK-PASS')")
    return 'SELF-FIX-CHECK-PASS' in out and 'exit code: 0' in out, out


def _defined_names(code):
    names = set()
    try:
        tree = _ast.parse(code)
    except SyntaxError:
        return names
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef,
                             _ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, _ast.arg):
            names.add(node.arg)
        elif isinstance(node, _ast.Name) and isinstance(node.ctx, _ast.Store):
            names.add(node.id)
        elif isinstance(node, (_ast.Import, _ast.ImportFrom)):
            for a in node.names:
                names.add((a.asname or a.name).split('.')[0])
    return names


def _repair_candidates(code, err):
    """Targeted candidate patches, most likely first. Each is tested;
    only a candidate whose check passes is ever accepted."""
    cands, seen = [], {code}
    def add(c, why):
        if c and c not in seen and len(cands) < 80:
            seen.add(c); cands.append((c, why))
    m = re.search(r"NameError: name '([A-Za-z_]\w*)'", err)
    if m:
        name = m.group(1)
        if name in _STDLIB:
            add(f'import {name}\n' + code, f'missing import {name}')
        for close in _difflib.get_close_matches(name, _defined_names(code),
                                                n=3, cutoff=0.6):
            add(re.sub(rf'\b{re.escape(name)}\b', close, code),
                f'typo {name} -> {close}')
    m = re.search(r"AttributeError: .* has no attribute '([A-Za-z_]\w*)'", err)
    if m:
        attrs = set(re.findall(r'\.([A-Za-z_]\w*)', code))
        for close in _difflib.get_close_matches(m.group(1), attrs, n=3,
                                                cutoff=0.6):
            add(code.replace('.' + m.group(1), '.' + close),
                f'attribute typo {m.group(1)} -> {close}')
    if 'SyntaxError' in err or 'IndentationError' in err:
        lines = code.splitlines()
        for i, ln in enumerate(lines):
            s = ln.rstrip()
            if re.match(r'\s*(def |if |elif |else|for |while |try|except|'
                        r'finally|class |with )', s) and not s.endswith(':'):
                fixed = lines[:]; fixed[i] = s + ':'
                add('\n'.join(fixed) + '\n', f'missing colon line {i + 1}')
        if '\t' in code:
            add(code.expandtabs(4), 'tabs expanded')
    # Wrong-result faults: single operator / constant mutations, each
    # proven or rejected by the same check. Smallest change wins.
    for a, b in ((' - ', ' + '), (' + ', ' - '), (' * ', ' + '),
                 (' < ', ' > '), (' > ', ' < '), (' <= ', ' < '),
                 (' >= ', ' > '), (' == ', ' != ')):
        for mm in re.finditer(re.escape(a), code):
            add(code[:mm.start()] + b + code[mm.end():],
                f'operator {a.strip()} -> {b.strip()}')
    # No-space operators (return a-b) missed the spaced patterns
    # above and self_fix failed its proof loop (round 46).
    for a, b in (('-', '+'), ('+', '-'), ('+', '*'), ('*', '+'), ('/', '*'), ('*', '/')):
        for mm in re.finditer(r'(?<=[\w\)])' + re.escape(a) +
                              r'(?=[\w\(])', code):
            add(code[:mm.start()] + b + code[mm.end():],
                f'operator {a} -> {b}')
    for mm in re.finditer(r'(?<![\w.])(\d+)(?![\w.])', code):
        n = int(mm.group(1))
        for d in (1, -1):
            if n + d >= 0:
                add(code[:mm.start()] + str(n + d) + code[mm.end():],
                    f'off-by-one {n} -> {n + d}')
    return cands


def self_fix(code, check, max_rounds=3):
    """EVO self-fix: fault -> sandbox repro -> patch -> same check proof."""
    code, check = str(code or ''), str(check or '')
    if not code.strip() or not check.strip():
        return ('Self-fix needs code and a check that must pass. '
                'No check, no proof, nothing claimed.')
    ok, out = _sandbox_check(code, check)
    if ok:
        return ('No fault found: the check already passes in the sandbox. '
                'Proof: sandbox exit code 0, temp data only.')
    fault = [ln for ln in out.splitlines()
             if re.search(r'(Error|error|assert)', ln)]
    fault = fault[-1].strip()[:200] if fault else 'check failed, no error line'
    current, tried = code, 0
    for _round in range(max(1, min(5, int(max_rounds)))):
        ok, out = _sandbox_check(current, check)
        if ok:
            break
        progressed = False
        for cand, why in _repair_candidates(current, out):
            tried += 1
            ok2, _out2 = _sandbox_check(cand, check)
            if ok2:
                diff = '\n'.join(_difflib.unified_diff(
                    code.splitlines(), cand.splitlines(),
                    'faulty', 'fixed', lineterm=''))
                return ('Fault spotted: ' + fault + '\n'
                        'Fix: ' + why + f' (tried {tried} candidate(s) '
                        'in the sandbox, temp data only)\n' + diff + '\n'
                        'Proof: same check now passes, sandbox exit code 0. '
                        'Fixed code:\n' + cand.rstrip() + '\n'
                        'Lesson: record this fault and fix with '
                        'problem_solve action=record so it does not repeat.')
        if not progressed:
            break
    return ('Not fixed, unproven. Fault: ' + fault + f'. Tried {tried} '
            'targeted repair(s) in the sandbox, none passed the check. '
            'Blocker: needs a human/model patch, then rerun the same check. '
            'Task left open, nothing claimed done.')


# --- Whole-system self-check ---------------------------------------------
# Bat, 2026-12-19: the code is open, check whenever, not just a certain
# thing — scan the whole system, whatever it needs. Read-only: reports
# faults and the smallest safe fix for each, but applies nothing. Every
# fix stays approval-gated; checks use temp data / live read-only state.
import json as _json
import subprocess as _subprocess
import urllib.request as _urlreq
from pathlib import Path as _Path

_BASE = _Path(__file__).resolve().parent


def system_scan(include_evals=True, include_health=True, check_git=True):
    """Whole-system scan: modules, registry, doctor, health, memory,
    composer, guest, evals, git, services. Faults + safe fixes, no edits."""
    areas = []   # (name, status PASS/FAIL/UNPROVEN, detail)
    faults = []  # (area, fault, smallest safe fix, approval needed)

    def area(name, ok, detail, fix=''):
        status = 'PASS' if ok is True else 'FAIL' if ok is False else 'UNPROVEN'
        areas.append((name, status, detail))
        if ok is False:
            faults.append((name, detail, fix or 'smallest safe patch, '
                           'temp-data check, rerun this scan'))

    # 1. Every module parses (open code, whole system, not one file).
    mods = sorted(_BASE.glob('*.py'))
    bad = []
    for m in mods:
        try:
            _ast.parse(m.read_text(encoding='utf-8'))
        except Exception as e:
            bad.append(f'{m.name}: {type(e).__name__}')
    area('modules', not bad,
         f'{len(mods)} modules parse' if not bad else 'parse faults: '
         + ', '.join(bad),
         'fix syntax in named module, rerun scan + evals')

    # 2. Tool registry drift.
    try:
        import brain as _brain
        reg = _brain.registry_audit()
        drift = (reg['duplicates'] + reg['stale_read_only']
                 + reg['stale_core'] + reg['stale_routes'])
        area('registry', not drift,
             f"{reg['total']} tools, {reg['read_only']} read-only, "
             f"{reg['gated']} gated, {reg['core']} core, drift "
             + (', '.join(drift) if drift else 'none'),
             'remove/rename stale registry entries in brain.py')
    except Exception as e:
        area('registry', False, f'registry check error: {type(e).__name__}')

    # 3. Doctor (model, memory, connectors, disk, voice, browser...).
    try:
        import system as _system
        doc = _system.doctor()
        fails = [ln.strip() for ln in doc.splitlines() if ln.startswith('✗')]
        area('doctor', not fails,
             'all green' if not fails else '; '.join(fails)[:300],
             'fix named doctor item, rerun doctor')
    except Exception as e:
        area('doctor', False, f'doctor error: {type(e).__name__}')

    # 4. Live health endpoint.
    if include_health:
        try:
            with _urlreq.urlopen('http://127.0.0.1:8765/health',
                                 timeout=3) as r:
                health = _json.loads(r.read().decode())
            area('health', health.get('ok') is True,
                 f"API health ok={health.get('ok')} name={health.get('name')}",
                 'restart API service, recheck /health')
        except Exception as e:
            area('health', False, f'API unreachable: {type(e).__name__}',
                 'check/restart API service (approval), recheck /health')
    else:
        area('health', None, 'not checked this run (offline scan)')

    # 5. Memory: exists, newest lessons present, no private details.
    try:
        mem_path = _BASE / 'MEMORY.md'
        mem = mem_path.read_text(encoding='utf-8') if mem_path.exists() else ''
        private = bool(mem) and redact(mem) != mem
        area('memory', bool(mem) and not private,
             f'MEMORY.md {len(mem)} chars, private details '
             + ('FOUND (redact before use)' if private else 'none'),
             'scrub private identity from MEMORY.md, keep creator Bat Certified')
    except Exception as e:
        area('memory', False, f'memory check error: {type(e).__name__}')

    # 6. Composer + guest + character markers in live code.
    try:
        html = (_BASE / 'website' / 'index.html').read_text(encoding='utf-8')
        marks = ('id="plus"', 'id="voice-send"', 'id="voice-cancel"',
                 'function startMic()', '.composer .plus-btn{order:1}',
                 '.composer .mic-btn{order:5}')
        missing = [m for m in marks if m not in html]
        area('composer', not missing,
             'plus left, mic right, Send/Cancel on record'
             if not missing else 'missing markers: ' + ', '.join(missing),
             'restore composer markers in website/index.html, screenshot proof')
    except Exception as e:
        area('composer', False, f'composer check error: {type(e).__name__}')
    try:
        api_src = (_BASE / 'api.py').read_text(encoding='utf-8')
        brain_src = (_BASE / 'brain.py').read_text(encoding='utf-8')
        guest_ok = all(x in api_src for x in
                       ('create_guest_invite', 'verify_guest_code',
                        'revoke_guest_invite', 'guest_workspace'))
        area('guest', guest_ok,
             'invite create/verify/revoke + sandbox workspace present'
             if guest_ok else 'guest invite code incomplete in api.py',
             'restore guest invite functions in api.py, temp-data eval')
        soul_ok = ('HOW EVO WORKS (soul' in brain_src
                   and 'pick your battles' in brain_src
                   and 'system_scan' in brain_src)
        area('character', soul_ok,
             'core values, Bat principles, soul, whole-system scan wired'
             if soul_ok else 'character/soul/scan text missing in brain.py',
             'restore character text in brain.py stable prefix')
    except Exception as e:
        area('guest', False, f'guest/character check error: {type(e).__name__}')

    # 7. Evals gate (offline checks, temp data only).
    if include_evals:
        try:
            import evals as _evals
            ok, report = _evals.gate_offline()
            n = report.count('✓') + report.count('✗')
            area('evals', ok,
                 f'gate {"PASS" if ok else "FAIL"} {n} checks',
                 'fix failing eval check, rerun gate')
        except Exception as e:
            area('evals', False, f'evals error: {type(e).__name__}')
    else:
        area('evals', None, 'not run this scan (caller is the eval gate)')

    # 8. Git tree + caretaker service.
    if check_git:
        try:
            r = _subprocess.run(['git', '-C', str(_BASE), 'status',
                                 '--porcelain'], capture_output=True,
                                text=True, timeout=10)
            dirty = [ln for ln in r.stdout.splitlines() if ln.strip()]
            area('git', not dirty,
                 'tree clean' if not dirty
                 else f'{len(dirty)} uncommitted change(s)',
                 'review diff, commit locally (never push without Bat)')
        except Exception as e:
            area('git', None, f'git unproven: {type(e).__name__}')
    try:
        r = _subprocess.run(['systemctl', '--user', 'is-active',
                             'evo.service'], capture_output=True,
                            text=True, timeout=5)
        state = r.stdout.strip() or 'unknown'
        area('caretaker', True if state == 'active' else False,
             f'evo.service {state}',
             'restart evo.service (approval), recheck')
    except Exception as e:
        area('caretaker', None, f'service unproven: {type(e).__name__}')

    passed = sum(1 for _, s, _ in areas if s == 'PASS')
    lines = [f'Whole-system scan: {passed}/{len(areas)} areas PASS, '
             f'{len(faults)} fault(s). Read-only, nothing changed.']
    lines += [f'{s} {name}: {detail}' for name, s, detail in areas]
    if faults:
        lines.append('Faults and smallest safe fixes (approval-gated, '
                     'none applied):')
        lines += [f'- {name}: {fault} -> fix: {fix} (needs approval)'
                  for name, fault, fix in faults]
    else:
        lines.append('No faults found. Proof: every area above checked '
                     'live or on temp data this run.')
    return redact('\n'.join(lines))
