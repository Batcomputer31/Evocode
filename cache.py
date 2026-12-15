"""EVO cache: small TTL cache for tool/response results, on disk."""
import hashlib
import json
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILE = BASE / 'data' / 'cache.json'


def _load():
    try:
        data = json.loads(FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    tmp.replace(FILE)


def key_for(*parts):
    return hashlib.sha256('\x00'.join(str(p) for p in parts).encode()).hexdigest()[:32]


def get(key):
    entry = _load().get(key)
    if not entry or entry.get('expires', 0) < time.time():
        return None
    return entry.get('value')


def put(key, value, ttl=3600):
    data = _load()
    now = time.time()
    data = {k: v for k, v in data.items() if v.get('expires', 0) > now}
    data[key] = {'value': str(value)[:200000], 'expires': now + max(1, int(ttl))}
    _save(data)
    return f'Cached {key} for {int(ttl)}s ({len(data)} entries).'


def stats():
    data = _load()
    now = time.time()
    live = sum(1 for v in data.values() if v.get('expires', 0) > now)
    return f'Cache: {live} live / {len(data)} total entries.'


def clear():
    _save({})
    return 'Cache cleared.'
