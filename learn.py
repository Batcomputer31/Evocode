"""EVO learns: lessons + routines. Repeated proven work becomes a routine.

Routines are shared by every agent (one file, locked writes). A routine is
only *trusted* after 3 successes with proof and no failure since; until
then it is a candidate EVO may try but must still verify. A failure demotes
it. EVO checks routines first (prompt_block) before improvising.
"""
import datetime
import fcntl
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILE = BASE / 'data' / 'learn.json'
ROUTINES_FILE = BASE / 'data' / 'routines.json'
TRUST_AFTER = 3
_STOP = set('the a an and or to of in on for with please can you me my i it '
            'this that do does make get set up'.split())


def _load(path=FILE):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items, path=FILE, keep=500):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(items[-keep:], indent=1), encoding='utf-8')
    tmp.replace(path)


def record(task, outcome, lesson, path=None, trigger='', proof=''):
    items = _load(Path(path) if path else FILE)
    items.append({
        'ts': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'task': str(task)[:300],
        'outcome': 'success' if str(outcome).lower().startswith(('s', 'ok', 'pass')) else 'failure',
        'lesson': str(lesson)[:500],
        'trigger': str(trigger)[:200],
        'proof': str(proof)[:300],
    })
    _save(items, Path(path) if path else FILE)
    return f"Lesson saved ({items[-1]['outcome']}): {items[-1]['lesson'][:160]}"


def lessons(query='', limit=10):
    items = _load()
    if query:
        q = query.lower()
        items = [i for i in items if q in (i['task'] + ' ' + i['lesson']).lower()]
    if not items:
        return '(no lessons yet — learn_record after a task, win or fail)'
    return '\n'.join(f"{i['ts'][:10]} [{i['outcome']}] {i['task'][:80]} — {i['lesson'][:160]}"
                     for i in items[-limit:])


# ---- routines -----------------------------------------------------------

def _tokens(text):
    return [w for w in re.findall(r'[a-z0-9]+', str(text).lower())
            if w not in _STOP and len(w) > 2]


def _key(task, steps):
    return ' '.join(sorted(set(_tokens(task)))) + '|' + '>'.join(steps)


def record_routine(task, steps, proof='', success=True, path=None):
    """Record one guided run. Trusted after TRUST_AFTER proven successes."""
    path = Path(path) if path else ROUTINES_FILE
    steps = [str(s)[:80] for s in (steps or []) if str(s).strip()][:30]
    if not steps:
        return 'Routine not saved: no steps recorded.'
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix('.lock')
    with open(lock, 'a+') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        items = _load(path)
        key = _key(task, steps)
        item = next((i for i in items if i.get('key') == key), None)
        if item is None:  # same job, slightly different words -> same routine
            _t = set(_tokens(task))
            for i in items:
                _o = set(_tokens(i.get('task', '')))
                if i.get('steps') == steps and _t and _o and \
                        len(_t & _o) / len(_t | _o) >= 0.5:
                    item = i; break
        if item is None:
            item = {'key': key, 'task': str(task)[:300], 'steps': steps,
                    'successes': 0, 'failures': 0, 'trusted': False}
            items.append(item)
        item['ts'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        if success and str(proof).strip():
            item['successes'] += 1
            item['proof'] = str(proof)[:300]
        elif success:
            return 'Routine not counted: proof required before trusting it.'
        else:
            item['failures'] += 1
            item['successes'] = 0  # demote: must re-earn trust
        item['trusted'] = item['successes'] >= TRUST_AFTER
        _save(items, path, keep=300)
    state = 'TRUSTED routine' if item['trusted'] else \
        f"candidate routine ({item['successes']}/{TRUST_AFTER} proven)"
    return f"{state}: {item['task'][:80]} via {' > '.join(steps[:8])}"


def find_routines(query='', limit=5, path=None):
    items = _load(Path(path) if path else ROUTINES_FILE)
    q = set(_tokens(query))
    scored = []
    for i in items:
        t = set(_tokens(i.get('task', '')))
        score = len(q & t) / max(1, min(len(q), len(t))) if q and t else 0
        if not q or score >= 0.34:
            scored.append((bool(i.get('trusted')), score, i))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [i for _, _, i in scored[:limit]]


def routines_text(query='', limit=5, path=None):
    found = find_routines(query, limit, path)
    if not found:
        return '(no routines yet — repeated proven work becomes one)'
    lines = []
    for i in found:
        state = 'trusted' if i.get('trusted') else \
            f"candidate {i.get('successes', 0)}/{TRUST_AFTER}"
        lines.append(f"[{state}] {i['task'][:100]} — steps: "
                     f"{' > '.join(i.get('steps', [])[:10])}"
                     + (f" — proof: {i['proof'][:100]}" if i.get('proof') else ''))
    return '\n'.join(lines)


def auto_record(prompt, tool_names, ok, proof):
    """Called after every turn: tool-using success feeds routine learning."""
    if not tool_names or len(str(prompt).strip()) < 8:
        return ''
    try:
        return record_routine(prompt, tool_names, proof, success=bool(ok))
    except Exception:
        return ''


def relevant_lessons(query='', limit=5, path=None):
    """Relevance-filtered lessons: token overlap with query/trigger.
    No query -> newest few. Query with no match -> none (no dumping)."""
    items = _load(Path(path) if path else FILE)
    if not query:
        return items[-limit:]
    q = set(_tokens(query))
    scored = []
    for i in items:
        toks = set(_tokens(i.get('task','') + ' ' + i.get('lesson','') + ' ' + i.get('trigger','')))
        score = len(q & toks)
        if score:
            scored.append((score, i.get('ts',''), i))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [i for _, _, i in scored[:limit]]


_seed_stamp = None


def seed_training_rounds(memory_path, path=None):
    """Seed structured lessons from Training rounds in MEMORY.md
    and the archive blocks on the big drive. Idempotent: existing
    round records are not duplicated; the longest body per round
    wins (blocks copy earlier lines forward).

    Round 110: this was never called anywhere and its regex
    expected '- Training round N (date):' while real lines read
    '- 2026-12-23: Training round 109 (...):', so learn.json sat
    at 11 lessons while 132 training-round lines existed."""
    global _seed_stamp
    path = Path(path) if path else FILE
    sources = [Path(memory_path)]
    arch = Path('/mnt/big/EVOCODE_MEMORY/archive')
    if arch.is_dir():
        sources += sorted((arch / 'blocks').glob('*.md'))
        extra = arch / 'training-rounds-archive.md'
        if extra.exists():
            sources.append(extra)
    try:
        stamp = tuple((str(x), x.stat().st_mtime_ns)
                      for x in sources if x.exists())
    except OSError:
        stamp = ()
    if stamp and stamp == _seed_stamp and path == FILE:
        return 0
    _seed_stamp = stamp
    items = _load(path)
    have = {i.get('round') for i in items}
    best = {}
    for src in sources:
        try:
            text = src.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for m in re.finditer(
                r'(?m)^- (?:(\d{4}-\d{2}-\d{2})'
                r'(?:T[0-9:+]+)?: )?'
                r'(?:\d{4}-\d{2}-\d{2}: )?Training round '
                r'(\d+)(?: [a-z]+)?(?: \([^)]*\))?: (.+)$', text):
            rnd = int(m.group(2))
            if rnd in have:
                continue
            if rnd not in best or len(m.group(3)) > len(
                    best[rnd][1]):
                best[rnd] = (m.group(1) or '2026-12-20',
                             m.group(3))
    added = 0
    for rnd in sorted(best):
        date, body = best[rnd]
        lm = re.search(r'Lesson: (.+?)(?: Evals gate|$)', body)
        lesson = (lm.group(1) if lm else body)[:500]
        items.append({'ts': date + 'T00:00:00+00:00',
                      'round': rnd,
                      'task': f'Training round {rnd}',
                      'outcome': 'success', 'lesson': lesson,
                      'trigger': ' '.join(_tokens(body)[:12]),
                      'proof': 'MEMORY.md training round '
                      + str(rnd)})
        added += 1
    if added:
        _save(items, path)
    return added

def prompt_block(query='', limit=5):
    try:
        seed_training_rounds(BASE / 'MEMORY.md')
    except Exception:
        pass
    parts = []
    items = relevant_lessons(query, limit)
    if items:
        def _whole(text, cap=320):
            text = str(text or '')
            if len(text) <= cap:
                return text
            cut = text.rfind('. ', 0, cap)
            return text[:cut + 1] if cut > 80 else text[:cap].rstrip() + '...'
        parts.append('\nLessons from past work (apply them):\n' + '\n'.join(
            f"- [{i['outcome']}] {_whole(i['lesson'])}" for i in items))
    # Trusted routines only, steps only. Injecting candidate
    # routines with their old proof text made Evo copy a previous
    # run's answer instead of doing the job (2026-12-27).
    found = [r for r in (find_routines(query, 3) if query else [])
             if r.get('trusted')]
    if found:
        parts.append(
            '\nProven routine steps for similar work (follow the '
            'steps, verify live, never copy old results):\n'
            + '\n'.join(' > '.join(r.get('steps', [])[:10])
                        for r in found))
    return ''.join(parts)



def muse_lessons_block(query='', root=None):
    import muse
    return muse.lessons_block(query, root)
