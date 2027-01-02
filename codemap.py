"""Maintained code map: Evo starts oriented instead of re-reading itself.

AST-indexes every root module (symbols, imports, entry points, tools),
derives key facts from evidence lines, stamps the index with the git
hash + per-file SHA-256, and regenerates automatically when any file
changes. search_code returns cited chunks, never whole files.
Generated index lives in data/code-map.json (gitignored runtime data).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
INDEX = BASE / 'data' / 'code-map.json'
_SECRET_LINE = re.compile(
    r'(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*[\'"][^\'"]{12,}[\'"]')
_WORD = re.compile(r'[a-z0-9_]+')


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_hash(root: Path) -> str:
    try:
        out = subprocess.run(['git', '-C', str(root), 'rev-parse', '--short', 'HEAD'],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or 'unknown'
    except Exception:
        return 'unknown'


def _module_info(path: Path) -> dict:
    src = path.read_text(errors='replace')
    lines = src.splitlines()
    info: dict = {'file': path.name, 'lines': len(lines), 'sha256': _sha(path),
                  'doc': '', 'imports': [], 'symbols': [], 'tools': []}
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        info['parse_error'] = str(e)
        return info
    info['doc'] = (ast.get_docstring(tree) or '').split('\n')[0][:160]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = 'class' if isinstance(node, ast.ClassDef) else 'def'
            args = ''
            if kind == 'def':
                args = '(' + ', '.join(a.arg for a in node.args.args) + ')'
            info['symbols'].append({'name': node.name, 'kind': kind,
                                    'line': node.lineno,
                                    'end': getattr(node, 'end_lineno', node.lineno),
                                    'sig': f'{kind} {node.name}{args}'})
        elif isinstance(node, ast.Import):
            info['imports'] += [a.name.split('.')[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            info['imports'].append(node.module.split('.')[0])
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == 'tool' and node.args
              and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)):
            info['tools'].append({'name': node.args[0].value, 'line': node.lineno})
    info['imports'] = sorted(set(info['imports']))
    info['symbols'].sort(key=lambda s: s['line'])
    return info


def _facts(root: Path, modules: dict) -> list[dict]:
    """Key facts computed from evidence, each with its citation."""
    facts: list[dict] = []

    def lines_of(name: str) -> list[str]:
        p = root / name
        return p.read_text(errors='replace').splitlines() if p.exists() else []

    api = lines_of('api.py')
    api_imports = modules.get('api.py', {}).get('imports', [])
    for i, line in enumerate(api, 1):
        if 'BaseHTTPRequestHandler' in line and 'class Handler' in line:
            facts.append({'fact': 'api.py framework: Python stdlib '
                                  'http.server BaseHTTPRequestHandler '
                                  '(no Flask/FastAPI)',
                          'cite': f'api.py:{i}'})
            break
    if any(x in api_imports for x in ('flask', 'fastapi')):
        facts.append({'fact': 'api.py imports a web framework — recheck',
                      'cite': 'api.py imports'})
    rl = [i for i, line in enumerate(api, 1) if '_send(429' in line]
    if rl:
        facts.append({'fact': 'api.py HAS rate limiting: login attempts '
                              'return HTTP 429 (too many tries, wait 5 '
                              'minutes); guest messages also rate-limited',
                      'cite': 'api.py:' + ','.join(str(i) for i in rl)})
    brain = lines_of('brain.py')
    for i, line in enumerate(brain, 1):
        if 'EVO_BASE_URL' in line and '8081' in line:
            facts.append({'fact': 'model endpoint from EVO_BASE_URL/'
                                  'EVOCODE_BASE_URL env, llama.cpp '
                                  'OpenAI-compatible on port 8081',
                          'cite': f'brain.py:{i}'})
            break
    for i, line in enumerate(api, 1):
        if 'needs_onboarding(_ws)' in line and 'if' in line:
            facts.append({'fact': 'guest onboarding intercepts in '
                                  'api.py /chat for role==guest only: '
                                  'needs_onboarding/handle_message run '
                                  'before the model and before message '
                                  'allowance is consumed; owner shell '
                                  'never gets the guest intro',
                          'cite': f'api.py:{i}'})
            break
    # Central approval gate: computed from the actual definitions,
    # so "where is the approval gate" never lands on eval gate.
    _exec_lines = lines_of('execution.py')
    _exec = next((i for i, line in enumerate(_exec_lines, 1)
                  if line.strip().startswith('def execute(')), None)
    _sec = lines_of('security.py')
    _na = next((i for i, line in enumerate(_sec, 1)
                if line.startswith('def needs_approval(')), None)
    if _exec and _na:
        facts.append({'fact': 'central approval gate: execution.py '
                              f'execute() at execution.py:{_exec} blocks '
                              'gated tools until approval; '
                              'classification in security.py '
                              f'needs_approval() at security.py:{_na} '
                              '(read-only/action-safe run, everything '
                              'else gated by default)',
                      'cite': f'execution.py:{_exec}, security.py:{_na}'})
    _ga_lines = lines_of('tools_registry.py')
    _ga = next((i for i, line in enumerate(_ga_lines, 1)
                if line.startswith('_GUEST_ALLOWED_TOOLS')), None)
    if _ga:
        _block = '\n'.join(_ga_lines[_ga - 1:_ga + 12])
        _count = len(re.findall(r"'[a-z][a-z0-9_]+'",
                                _block.split('}')[0]))
        facts.append({'fact': 'guest tool allowlist: tools_registry.py '
                              f'_GUEST_ALLOWED_TOOLS at tools_registry.py:{_ga}, '
                              f'{_count} allowlisted tools, default-deny '
                              'for everything else',
                      'cite': f'tools_registry.py:{_ga}'})
    tools = sum(len(m.get('tools', [])) for m in modules.values())
    facts.append({'fact': f'{len(modules)} root Python modules, '
                          f'{tools} tool() schemas declared in code',
                  'cite': 'code-map index'})
    return facts


def build_index(root: Path = BASE) -> dict:
    modules = {p.name: _module_info(p) for p in sorted(root.glob('*.py'))}
    index = {'git': _git_hash(root), 'modules': modules,
             'facts': _facts(root, modules),
             'entry_points': [n for n in ('shell.py', 'api.py', 'evocode')
                              if (root / n).exists()]}
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=INDEX.parent, suffix='.tmp')
    with os.fdopen(fd, 'w') as f:
        json.dump(index, f)
    os.replace(tmp, INDEX)
    return index


def load_index(root: Path = BASE) -> dict:
    """Return the index, regenerating it if any module changed."""
    try:
        index = json.loads(INDEX.read_text())
        stale = any(not (root / name).exists()
                    or _sha(root / name) != info.get('sha256')
                    for name, info in index['modules'].items())
        fresh_files = {p.name for p in root.glob('*.py')}
        if stale or fresh_files != set(index['modules']):
            raise ValueError('stale')
        return index
    except Exception:
        return build_index(root)


def _chunk(root: Path, name: str, line: int, span: int = 3) -> str:
    lines = (root / name).read_text(errors='replace').splitlines()
    lo, hi = max(1, line - span), min(len(lines), line + span)
    body = '\n'.join(
        f'{n}: ' + ('[redacted secret line]' if _SECRET_LINE.search(lines[n - 1])
                    else lines[n - 1][:200])
        for n in range(lo, hi + 1))
    return f'[{name} lines {lo}-{hi}]\n{body}'


def search_code(query: str, root: Path = BASE, limit: int = 6) -> str:
    """Relevant facts/symbols/chunks for a query, with citations."""
    index = load_index(root)
    terms = [t for t in _WORD.findall(query.lower()) if len(t) > 2]
    scored: list[tuple[int, str]] = []
    for fact in index['facts']:
        score = sum(t in fact['fact'].lower() for t in terms)
        if score:
            _fb = 6 if ('approval' in terms
                        and 'approval gate' in fact['fact']) else 0
            if 'allowlist' in terms and 'allowlist' in fact['fact']:
                _fb += 8
            scored.append((score + 6 + _fb,
                           f"FACT: {fact['fact']} [{fact['cite']}]"))
    for name, info in index['modules'].items():
        hay = f"{name} {info['doc']}".lower()
        score = sum(t in hay for t in terms)
        if score:
            scored.append((score, f"{name} ({info['lines']} lines) — {info['doc']}"))
        for sym in info['symbols']:
            s = sum(t in sym['name'].lower() for t in terms)
            if s:
                boost = 5 if ('onboarding' in terms and name in
                              ('api.py', 'onboarding.py') and
                              sym['name'] in ('needs_onboarding',
                                              'handle_message')) else 0
                if 'approval' in terms and sym['name'] in (
                        'execute', 'needs_approval', '_approval_args'):
                    boost += 8
                if 'approval' in terms and sym['name'] in (
                        'gate', 'gate_offline'):
                    boost -= 6
                scored.append((s + 1 + boost,
                               _chunk(root, name, sym['line'])))
        for t_ in info['tools']:
            exact = t_['name'].lower() in query.lower()
            if exact or any(t in t_['name'].lower() for t in terms):
                scored.append(((12 if exact else 2),
                               _chunk(root, name, t_['line'], span=1)))
    # Direct evidence lines for behaviour questions (rate limit, auth…)
    behaviour = [t for t in terms if t in (
        'rate', 'limit', '429', 'auth', 'login', 'framework', 'flask',
        'fastapi', 'header', 'security', 'guest', 'onboarding', 'face',
        'approval', 'gate')]
    if behaviour:
        for name in index['modules']:
            for i, line in enumerate(
                    (root / name).read_text(errors='replace').splitlines(), 1):
                low = line.lower()
                hits = sum(t in low for t in behaviour)
                if hits >= min(2, len(behaviour)):
                    score = 3 + hits
                    if 'onboarding' in terms:
                        if 'needs_onboarding' in low or \
                                'handle_message' in low:
                            score += 6
                        elif name not in ('api.py', 'onboarding.py'):
                            score -= 2
                    if 'approval' in behaviour and (
                            'central gate' in low
                            or 'needs_approval' in low):
                        score += 6
                    if 'approval' in behaviour and name == 'evals.py':
                        score -= 4
                    scored.append((score, _chunk(root, name, i, span=1)))
    scored.sort(key=lambda x: -x[0])
    seen, out = set(), []
    for _, text in scored:
        m = re.match(r'\[([a-z0-9_]+\.py) lines (\d+)-', text)
        key = (f"{m.group(1)}:{int(m.group(2)) // 4}"
               if m else text[:80])
        if key not in seen:
            seen.add(key)
            out.append(text)
        if len(out) >= limit:
            break
    header = (f"Code map (git {index['git']}, {len(index['modules'])} modules, "
              f"auto-regenerated on change) — query: {query}")
    return header + '\n' + ('\n\n'.join(out) if out else 'No matches in code map.')


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == '--build':
        idx = build_index()
        print(f"code map built: git {idx['git']}, {len(idx['modules'])} modules")
    else:
        print(search_code(' '.join(sys.argv[1:]) or 'api rate limiting framework'))
