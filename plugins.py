"""EVO plugins: drop-in tool modules.

Drop a .py file in plugins/ with:
    TOOLS = [{'name': 'my_tool', 'description': '...',
              'properties': {'x': 'what x is'}, 'required': ['x']}]
    def run(name, args): return 'result text'
It registers at startup. Plugin code is Bat's own code on his machine;
only load plugins he put there.
"""
import importlib.util
from pathlib import Path

BASE = Path(__file__).resolve().parent
DIR = BASE / 'plugins'
_loaded = {}
_errors = []


def load():
    global _loaded, _errors
    _loaded, _errors = {}, []
    if not DIR.is_dir():
        return _loaded
    for path in sorted(DIR.glob('*.py')):
        if path.name.startswith('_'):
            continue
        try:
            spec = importlib.util.spec_from_file_location('evo_plugin_' + path.stem, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for spec_tool in getattr(mod, 'TOOLS', []):
                _loaded[spec_tool['name']] = (mod, spec_tool)
        except Exception as e:
            _errors.append(f'{path.name}: {type(e).__name__}: {e}')
    return _loaded


def schemas(tool_fn):
    return [tool_fn(t['name'], t.get('description', 'plugin tool'),
                    t.get('properties', {}), t.get('required', []))
            for _mod, t in load().values()]


def names():
    return sorted(load())


def run(name, args):
    entry = load().get(name)
    if entry is None:
        return None
    mod, _t = entry
    return str(mod.run(name, args))[:20000]


def listing():
    found = names()
    lines = [f'Plugins: {len(found)} tool(s)' + (': ' + ', '.join(found) if found else
             ' — drop a .py module in plugins/ (TOOLS list + run(name, args)).')]
    lines += ['Plugin error: ' + e for e in _errors]
    return '\n'.join(lines)
