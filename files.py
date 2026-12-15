"""EVO file tools: ranged read, exact edit, search, quarantine, memory search."""
import datetime
import os
import re
from pathlib import Path

def read_range(agent, args):
    p = agent.path(args['path'])
    if not p.is_file():
        raise ValueError('Not a regular file.')
    try:
        a = max(1, int(args.get('start') or 1)); z = int(args.get('end') or 10**9)
    except ValueError:
        raise ValueError('start and end must be numbers.')
    out = []
    with p.open(encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            if i > z: break
            if i >= a: out.append('%d: %s' % (i, line))
    s = ''.join(out)
    return (s[:48000] + ('\n[truncated]' if len(s) > 48000 else '')) if s else '(no lines in that range)'

def edit_exact(agent, args):
    p = agent.path(args['path'])
    if not p.is_file():
        raise ValueError('File not found: ' + args['path'])
    if not args['old']:
        raise ValueError('old text must not be empty.')
    text = p.read_text(encoding='utf-8'); n = text.count(args['old'])
    if n != 1:
        raise ValueError('old text found %d times; it must appear exactly once. Include more surrounding lines.' % n)
    return agent.execute('write_file', {'path': args['path'], 'content': text.replace(args['old'], args['new'])})

def search_in_files(agent, args):
    root = Path(args['root']).expanduser()
    if not root.is_absolute():
        root = agent.workspace / root
    if not root.is_dir():
        raise ValueError('Root directory does not exist: ' + args['root'])
    q = args['query'].lower()
    if not q.strip():
        raise ValueError('Query must not be empty.')
    skip, hits = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', '.cache'}, []
    for cur, dirs, files in os.walk(root):
        agent.check()
        dirs[:] = [d for d in sorted(dirs) if d not in skip]
        for fname in sorted(files):
            fp = Path(cur) / fname
            try:
                if fp.is_symlink() or fp.stat().st_size > 1000000: continue
                with fp.open(encoding='utf-8') as f:
                    for i, line in enumerate(f, 1):
                        if q in line.lower():
                            hits.append('%s:%d: %s' % (fp, i, line.strip()[:200]))
                            if len(hits) >= 200:
                                return '\n'.join(hits + ['[truncated at 200 matches]'])
            except (UnicodeDecodeError, OSError):
                continue
    return '\n'.join(hits) if hits else '(no matches)'

def search_memory(agent, args):
    agent.check()
    q = args['query'].strip().lower()
    if not q:
        raise ValueError('query must not be empty')
    roots = [agent.memory_path]
    notes = agent.memory_path.parent / 'notes'
    if notes.is_dir():
        roots += sorted(notes.glob('*.md'))
    hits = []
    for fp in roots:
        try:
            lines = fp.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if q in line.lower():
                ctx = ' | '.join(l.strip() for l in lines[max(0, i - 1):i + 2] if l.strip())
                hits.append(f'{fp.name}:{i + 1}: {ctx[:300]}')
                if len(hits) >= 40:
                    return '\n'.join(hits + ['[truncated at 40 matches]'])
    try:
        import memory as _memory
        pats = [x for x in _memory.patterns(agent.memory_path.parent) if q in x.lower()]
    except Exception:
        pats = []
    if pats:
        hits += ['pattern: ' + x for x in pats]
    return '\n'.join(hits) if hits else '(no memory matches)'

def quarantine_save(agent, args, denied):
    if not agent.approve('quarantine_save', {'name': args['name'], 'content': f"({len(args['content'])} chars)"}):
        return denied
    agent.check()
    qdir = (agent.workspace / 'quarantine').resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r'[^A-Za-z0-9_.-]', '-', Path(args['name']).name).strip('.-') or 'item'
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    target = (qdir / f'{stamp}-{safe_name}').resolve()
    if qdir not in target.parents:
        raise ValueError('quarantine path escape blocked')
    target.write_text(args['content'], encoding='utf-8')
    return f'Quarantined (not executed): {target}'
