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
