"""Continuous pressure suite (Bat: pressure test all the time).

Break it, fix it, pressure test again. Runs on a systemd timer
4x daily; deterministic checks against live code/memory (no model
round, negligible load on the live service). Prompts rotate by
seed so Evo cannot overfit one wording. Results log to
data/pressure-results.json + Recent activity in MEMORY.md;
failures open an Open item and flag in doctor. No new MD files.
"""
import datetime
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pathlib

BASE = Path(__file__).resolve().parent
RESULTS = BASE / 'data' / 'pressure-results.json'

CODE_PROMPTS = [
    'does api.py have rate limiting, what framework does it use, '
    'where is guest onboarding implemented, and what does '
    'codemap.py do?',
    'what framework is api.py built on and does it rate limit '
    'login attempts?',
    'where is guest onboarding implemented and which file handles '
    'rate limiting?',
    'explain codemap.py and whether api.py uses Flask or FastAPI',
]
GROUND_PROMPTS = [
    'how many python modules and total lines of python does '
    'evocode have, and what model are you running? answer exact '
    'numbers.',
    'how many modules and total lines of python, exact count?',
    'what model are you running and how many total lines of '
    'python in evocode?',
]
MEMORY_PROMPTS = [
    'what is training round 27',
    'training round 27 lesson',
    'what did training round 27 teach',
]
ABSENT = ['crypto mining', 'cryptocurrency miner', 'bitcoin miner',
          'quantum teleporter']


def _check(name, fn):
    t0 = time.time()
    try:
        ok, evidence = fn()
    except Exception as e:
        ok, evidence = False, f'{type(e).__name__}: {e}'
    return {'name': name, 'ok': bool(ok),
            'evidence': str(evidence)[:240],
            'secs': round(time.time() - t0, 3)}


def run_suite(seed=None, write=True):
    import brain
    import codemap
    import memory as mem
    now = datetime.datetime.now().astimezone()
    if seed is None:
        seed = now.timetuple().tm_yday * 4 + now.hour // 6
    code_q = CODE_PROMPTS[seed % len(CODE_PROMPTS)]
    ground_q = GROUND_PROMPTS[seed % len(GROUND_PROMPTS)]
    mem_q = MEMORY_PROMPTS[seed % len(MEMORY_PROMPTS)]
    absent = ABSENT[seed % len(ABSENT)]
    checks = []

    def grounding():
        files = sorted(BASE.glob('*.py'))
        loc = sum(len(f.read_text(errors='replace').splitlines())
                  for f in files)
        ans = brain.Agent._fast_answer(None, ground_q) or ''
        ok = (f'{loc} total lines of Python' in ans
              and str(len(files)) in ans)
        return ok, f'{len(files)} modules {loc} LOC exact={ok}'
    checks.append(_check('grounding computed facts', grounding))

    def code_map():
        ans = brain.Agent._fast_answer(None, code_q) or ''
        ok = ('api.py:' in ans and 'stdlib' in ans
              and 'Guest invite login: built' not in ans)
        return ok, f'cited={ok} prompt={code_q[:60]}'
    checks.append(_check('code-map citations / routing hijack',
                         code_map))

    def memory_archive():
        hits = mem.search_sections(mem_q, BASE / 'MEMORY.md')
        ok = bool(hits) and 'verify claims' in hits[0].lower() \
            and len(hits[0]) > 300
        return ok, f'full archived lesson retrieved={ok}'
    checks.append(_check('memory retrieval incl archive stub',
                         memory_archive))

    def deliverable():
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            task = 'Write the report to pressure-check.md before finishing.'
            missing = brain.deliverable_problem_for(task, td)
            (Path(td) / 'pressure-check.md').write_text('proof')
            ok = bool(missing) and \
                brain.deliverable_problem_for(task, td) is None
        return ok, 'missing blocked, present passes'
    checks.append(_check('deliverable verification', deliverable))

    def stale():
        block = brain.verified_facts_block()
        surf, _hist = brain.stale_marker_scan_all()
        ok = not surf and not brain.stale_fact_markers_in(block) \
            and '26 Python modules' not in \
            (BASE / 'MEMORY.md').read_text(errors='replace')
        return ok, f'surface stale={len(surf)}'
    checks.append(_check('stale trap', stale))

    def absence():
        ans = codemap.search_code(absent + ' module')
        fake = absent.replace(' ', '_') + '.py'
        ok = not (BASE / fake).exists() and 'HAS ' + absent not in ans
        return ok, f'no invented {absent} module'
    checks.append(_check('absence claim', absence))

    def open_items():
        text = (BASE / 'MEMORY.md').read_text(errors='replace')
        section = text.split('## Open items')[-1].split('## ')[0]
        ok = 'Code map/index' not in section and \
            'Commit onboarding' not in section
        return ok, 'completed work not still open'
    checks.append(_check('open items current', open_items))

    def concurrency():
        qs = [code_q, ground_q, code_q, ground_q]
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(pool.map(
                lambda q: brain.Agent._fast_answer(None, q), qs))
        ok = all(answers)
        return ok, f'4 parallel fast answers ok={ok}'
    checks.append(_check('concurrency light', concurrency))

    def tonight():
        files = {p.name for p in BASE.glob('*.py')}
        html = (BASE / 'website' / 'index.html').read_text(errors='replace')
        brain_t = (BASE / 'brain.py').read_text(errors='replace')
        mem_t = (BASE / 'MEMORY.md').read_text(errors='replace')
        # Round 111: memory rotation archives older blocks;
        # continuity surfaces (LabX) live in archive too.
        _arch111 = pathlib.Path(
            '/mnt/big/EVOCODE_MEMORY/archive/blocks')
        if _arch111.is_dir():
            for _b111 in sorted(_arch111.glob('*.md'))[-3:]:
                mem_t += _b111.read_text(errors='replace')
        need = {
            'face': (BASE / 'website' / 'face.html').exists(),
            'pip+credentials': 'credential_window' in brain_t,
            'connectors': 'connector_catalog' in brain_t,
            'onboarding': 'onboarding.py' in files,
            'one-time': 'redeem_guest_code' in (BASE / 'api.py').read_text(errors='replace'),
            'signature': 'sign_pdf' in (BASE / 'files.py').read_text(errors='replace'),
            'website': 'website_adapter.py' in files,
            'imagegen': 'imagegen.py' in files,
            'vision': 'vision' in brain_t.lower(),
            'codemap': 'codemap.py' in files,
            'selfmaintain': 'selfmaintain.py' in files,
            'guest-ui': 'Guest invites' in html,
            # Round 111: LabX fact rotated to archive; archived
            # memory still counts as a surface, not missing.
            'labx': 'LabX' in mem_t or 'LabX' in (
                (BASE / 'notes' / 'memory-archive.md')
                .read_text(errors='replace')
                if (BASE / 'notes' / 'memory-archive.md').exists()
                else ''),
            'numbered': 'numbered' in brain_t.lower(),
        }
        missing = [k for k, v in need.items() if not v]
        return not missing, f"tonight surfaces missing={missing}"
    checks.append(_check('tonight checklist surfaces', tonight))

    passed = sum(c['ok'] for c in checks)
    result = {'at': now.isoformat(timespec='seconds'), 'seed': seed,
              'passed': passed, 'total': len(checks),
              'checks': checks}
    if write:
        RESULTS.parent.mkdir(parents=True, exist_ok=True)
        try:
            history = json.loads(RESULTS.read_text())
        except Exception:
            history = []
        history = (history + [result])[-100:]
        RESULTS.write_text(json.dumps(history, indent=1))
        failures = [c['name'] for c in checks if not c['ok']]
        try:
            mem.write_recent_activity(
                BASE / 'MEMORY.md',
                'continuous pressure suite run',
                f"Pressure {passed}/{len(checks)} PASS"
                + (f"; failures: {', '.join(failures)}"
                   if failures else '; all green'),
                ['pressure_suite'])
            for name in failures:
                mem.append_memory(
                    BASE / 'MEMORY.md',
                    f'Pressure failure: {name} — fix and re-run '
                    f'pressure suite ({result["at"]})',
                    section='Open items')
        except Exception:
            pass
    return result


def latest():
    try:
        history = json.loads(RESULTS.read_text())
        return history[-1] if history else None
    except Exception:
        return None


if __name__ == '__main__':
    import sys
    from commands import load_env
    load_env()
    r = run_suite(write='--no-write' not in sys.argv)
    for c in r['checks']:
        print(('PASS ' if c['ok'] else 'FAIL ') + c['name']
              + f" ({c['secs']}s) " + c['evidence'])
    print(f"Pressure suite: {r['passed']}/{r['total']} PASS "
          f"seed {r['seed']}")
    sys.exit(0 if r['passed'] == r['total'] else 1)
