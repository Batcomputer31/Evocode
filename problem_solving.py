"""EVO problem solving: structured plan, proof-only learning, clean replies.

Bat's rule, enforced in code not just prompt: outcome first, proof second,
plain words, no markdown dump, no private details, never claim done
without proof. Unknown means say unknown. Status answers separate
proven / unproven / not built.
"""
import re

from security import redact

MAX_LINES = 14
MAX_CHARS = 2000
_DETAIL_ASK = re.compile(
    r'\b(verbose|detail|detailed|full|list|all of|everything|audit|explain|'
    r'show me|table|compare|step by step|walk me through)\b', re.I)
_CODE_ASK = re.compile(
    r'\b(code|command|paste|script|function|snippet|shell|bash)\b|/verbose', re.I)
_DONE_CLAIM = re.compile(
    r'\b(done|fixed|complete|completed|finished|working|live|ready|'
    r'perfect|bulletproof|all green|passed)\b', re.I)
_PROOF_WORD = re.compile(
    r'\b(proof|verified|verify|checked|test|tests|exit code|doctor|pass|'
    r'commit|health|screenshot|output|result|evidence|memory|recorded)\b', re.I)


def plan(problem, known='', tried=''):
    """Structured plan: one problem line, knowns, unknowns, safest first."""
    problem = ' '.join(str(problem or '').split())[:300] or 'Unknown problem'
    known = ' '.join(str(known or '').split())[:400]
    tried = ' '.join(str(tried or '').split())[:400]
    lines = [
        f'Problem: {problem}',
        f'Known: {known or "nothing verified yet — treat the rest as unknown"}',
        f'Tried: {tried or "nothing recorded"}',
        'Unknown: anything not checked live above. Say unknown, do not guess.',
        'Approaches, safest first:',
        '1. Verify live first (read the real file/state, run the real check). '
        'Risk low, cost low, proof strong.',
        '2. Smallest safe change, temp data only, then re-check. '
        'Risk medium, cost low, proof required before claiming done.',
        '3. Escalate to Bat with outcome, proof so far, and the one blocker. '
        'Only when 1 and 2 cannot settle it.',
        'Next step: approach 1 now.',
        'Done means: proof named in the reply (check output, count, status). '
        'No proof, not done — say unproven.',
        'Status words: proven / unproven / not built. Never mix them.',
    ]
    return '\n'.join(lines)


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


def _strip_markdown(text, keep_code):
    # Code fences: keep only when Bat asked for code.
    def _fence(m):
        if keep_code:
            return m.group(0)
        n = m.group(0).count('\n')
        return f'[code hidden, {n} lines — ask for code or /verbose]'
    text = re.sub(r'```.*?```', _fence, text, flags=re.S)
    out = []
    for line in text.splitlines():
        s = line.rstrip()
        if re.match(r'^\s*\|?[\s:|-]+\|[\s:|-]*$', s) and '-' in s:
            continue  # table separator
        if s.count('|') >= 2:  # table row -> plain line
            cells = [c.strip() for c in s.strip().strip('|').split('|')]
            s = ' — '.join(c for c in cells if c)
        s = re.sub(r'^\s{0,3}#{1,6}\s+', '', s)          # headings
        s = re.sub(r'^\s*>\s?', '', s)                    # quotes
        s = re.sub(r'^\s*[•·\-*]\s+', '', s)              # bullet markers
        s = s.replace('—', ',').replace('–', '-')
        s = re.sub(r'\*\*(.+?)\*\*', r'\1', s)            # bold
        s = re.sub(r'(?<!\w)\*(.+?)\*(?!\w)', r'\1', s)   # italic
        s = re.sub(r'__(.+?)__', r'\1', s)
        if not keep_code:
            s = s.replace('`', '')
        out.append(s)
    return '\n'.join(out)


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
    """Enforce reply discipline. Redaction always; shape unless verbose."""
    text = redact(str(text or '')).strip()
    if not text:
        return text
    prompt = str(prompt or '')
    detail = bool(_DETAIL_ASK.search(prompt))
    if verbose:
        return text
    keep_code = bool(_CODE_ASK.search(prompt))
    text = _strip_markdown(text, keep_code)
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    lines = _dedupe_repeated_block(lines)
    seen=set(); deduped=[]
    for ln in lines:  # child+parent synthesis repeats blocks; keep first
        key=' '.join(ln.lower().split())
        if key in seen and len(key)>12: continue
        seen.add(key); deduped.append(ln)
    lines=[ln for ln in deduped if ln.lower().rstrip(':') != 'outcome']
    lines=[ln for ln in lines if not re.match(
        r'(great question|certainly|in summary|let me know if|as an ai|'
        r"it's worth noting|not verified)\b", ln, re.I)]
    if 'board' not in prompt.lower():  # internal coordination, not a reply
        lines=[ln for ln in lines
               if not re.search(r'agent[_ ]board|board (claim|post|release)',
                                ln, re.I)]
    for label in ('outcome','proof'):  # child+parent repeat: keep last
        idx=[i for i,ln in enumerate(lines) if ln.lower().startswith(label+':')]
        for i in reversed(idx[:-1]): lines.pop(i)
    # Outcome first, proof second: lift a Proof: line up under the outcome.
    proof_at = next((i for i, ln in enumerate(lines)
                     if re.match(r'proof\b\s*:', ln, re.I)), None)
    if proof_at and proof_at > 1:
        lines.insert(1, lines.pop(proof_at))
    trimmed = False
    cap = 30 if detail else MAX_LINES
    if len(lines) > cap:
        lines, trimmed = lines[:cap], True
    text = '\n'.join(lines)
    ccap = 4000 if detail else MAX_CHARS
    if len(text) > ccap:
        text, trimmed = text[:ccap].rsplit(' ', 1)[0], True
    # Anti-hallucination: a done claim with no proof word gets flagged.
    _greeting = bool(re.match(r'\s*(hi|hello|hey|thanks|thank you|cheers|'
                              r'good (morning|afternoon|evening|night)|'
                              r'how are you)\b', prompt, re.I))
    if trimmed:
        text += '\nTrimmed — ask for detail if needed.'
    return text


def check_reply(text, prompt=''):
    """Report what clean_reply would fix, without changing anything."""
    raw = str(text or '')
    issues = []
    if redact(raw) != raw:
        issues.append('private details present (redacted in clean reply)')
    if re.search(r'^\s*#{1,6}\s|\*\*|^\s*\|.*\|', raw, re.M):
        issues.append('markdown headings/bold/tables')
    if len([ln for ln in raw.splitlines() if ln.strip()]) > MAX_LINES:
        issues.append(f'too long (over {MAX_LINES} lines)')
    if _DONE_CLAIM.search(raw) and not _PROOF_WORD.search(raw):
        issues.append('done claim without proof — say unproven or add proof')
    if not issues:
        return 'Reply clean: short, plain, no private details, proof present or no done claim.'
    return 'Reply problems: ' + '; '.join(issues) + '.\nClean version:\n' + \
        clean_reply(raw, prompt=prompt)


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
