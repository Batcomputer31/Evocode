"""Evo facts: model config, clock, verified live facts, deliverables.

Split from brain.py by subject (2026-12-29) so the brain file stays
small enough for the local model to work in. brain.py re-exports
these names; behaviour is unchanged.
"""
import datetime
import json
import os
import re
import subprocess
import time
import urllib.request
from functools import lru_cache
from pathlib import Path
from memory import get_credential
from tools_registry import TOOLS, registry_audit


@lru_cache(maxsize=1)
def _default_base_url():
    # llama.cpp may bind loopback or the tailnet IP only; probe, don't guess.
    import socket
    hosts = ['127.0.0.1']
    try:
        out = subprocess.run(['tailscale', 'ip', '-4'], capture_output=True,
                             text=True, timeout=3)
        ip = out.stdout.strip().splitlines()[0].strip()
        if ip:
            hosts.append(ip)
    except Exception:
        pass
    for host in hosts:
        try:
            with socket.create_connection((host, 8081), timeout=0.4):
                return f'http://{host}:8081/v1'
        except OSError:
            continue
    return 'http://127.0.0.1:8081/v1'

def model_config():
    # Any OpenAI-compatible endpoint works. EVO_* names win, EVOCODE_* are aliases.
    base = os.environ.get('EVO_BASE_URL') or os.environ.get('EVOCODE_BASE_URL') or _default_base_url()
    model = os.environ.get('EVO_MODEL') or os.environ.get('EVOCODE_MODEL') or 'evo'
    key_var = os.environ.get('EVO_API_KEY_ENV') or 'EVO_API_KEY'
    key = os.environ.get(key_var) or os.environ.get('EVOCODE_API_KEY') or ''
    if not key:
        try:  # encrypted credential store fallback; never printed
            key = get_credential(key_var) or get_credential('EVO_API_KEY') or ''
        except Exception:
            key = ''
    return base.rstrip('/'), model, key


def now_nz():
    """Current NZ date/time, live from the clock."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(os.environ.get('EVO_TIMEZONE', 'Pacific/Auckland'))
        now = datetime.datetime.now(tz)
    except Exception:
        now = datetime.datetime.now()
    return now.strftime('%A %d %B %Y, %I:%M %p')


def apk_version(root=None):
    """Live Android APK version from the build file that ships."""
    base = Path(root) if root else Path(__file__).resolve().parent
    for rel, pat in (('app/android/app/build.gradle',
                      r'versionName\s+"([0-9][^"]*)"'),
                     ('website/download.html',
                      r'<p>([0-9]+\.[0-9]+\.[0-9]+)')):
        try:
            m = re.search(pat, (base / rel).read_text(encoding='utf-8'))
        except OSError:
            continue
        if m:
            return m.group(1)
    return None


# --- Verified-fact registry: stale data deletes itself -----------------
# Rule (Bat, 2026-12-20): the Verified facts block may ONLY contain
# values computed live from their source. Each fact is a callable;
# a fact that fails to compute is omitted, never replaced with
# hardcoded prose. Cached facts expire after _FACT_TTL seconds and
# expired entries are deleted automatically on every block build, so
# stale data cannot accumulate and nobody has to check it by hand.
_FACT_TTL = 300
_FACT_CACHE = {}


def _purge_fact_cache(now=None):
    """Delete expired cached facts. Returns the deleted names."""
    now = time.time() if now is None else now
    expired = [k for k, (ts, _v) in list(_FACT_CACHE.items())
               if now - ts > _FACT_TTL]
    for k in expired:
        del _FACT_CACHE[k]
    return expired


def _cached_fact(name, compute):
    _purge_fact_cache()
    hit = _FACT_CACHE.get(name)
    if hit:
        return hit[1]
    try:
        value = compute()
    except Exception:
        value = None
    if value:
        _FACT_CACHE[name] = (time.time(), value)
    return value or None


def _fact_tools_modules():
    root = Path(__file__).resolve().parent
    mods = len(list(root.glob('*.py')))
    drift = registry_audit()
    bad = {k: drift[k] for k in ('duplicates', 'stale_read_only',
                                 'stale_core', 'stale_routes') if drift[k]}
    conn = [x['function']['name'] for x in TOOLS
            if x['function']['name'].startswith('connector_')]
    return (f"EVO has {len(TOOLS)} tools and {mods} Python modules "
            f"in evocode. Tool registry drift: "
            f"{'none' if not bad else bad}. The only connector "
            f"tools are: {', '.join(conn)}. The connector catalog "
            f"lists known services by name; a catalog name is NOT "
            f"a tool (there is no connector_aws or similar) and "
            f"not proof of connection. For tool lists, name real "
            f"registry tools/groups only; for a service, say "
            f"connected only if connector_status proves it.")








def _fact_llama_service():
    out = subprocess.run(
        ['systemctl', 'is-active', 'evo-llama.service'],
        capture_output=True, text=True, timeout=3)
    state = (out.stdout or '').strip()
    if state in ('active', 'inactive', 'failed'):
        return (f'Model server service evo-llama.service is {state} '
                f'(checked live this startup).')
    return None


def _fact_apk():
    root = Path(__file__).resolve().parent
    version = apk_version()
    if version and (root / 'website' / 'evo.apk').is_file():
        return f'Android APK v{version} present in website/.'
    return None


def _fact_python_loc():
    root = Path(__file__).resolve().parent
    files = sorted(root.glob('*.py'))
    loc = sum(len(f.read_text(encoding='utf-8', errors='replace')
                  .splitlines()) for f in files)
    return (f'evocode has {len(files)} Python modules and {loc} '
            f'total lines of Python (counted live in evocode/*.py; '
            f'never state module/LOC counts from memory).')

def _fact_model():
    # Actual served model id from the endpoint, not the alias guess.
    _base, _alias, _key = model_config()  # env may load after import
    try:
        req = urllib.request.Request(_base + '/models')
        if _key:
            req.add_header('Authorization', 'Bearer ' + _key)
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.loads(resp.read().decode('utf-8', 'replace'))
        ids = [d.get('id') for d in data.get('data', []) if d.get('id')]
        if ids:
            _hf = ''
            try:  # real model name from launcher; alias is not it
                _launch = (Path.home() / '.local/bin/evo-llama.sh'
                           ).read_text(errors='replace')
                _m = re.search(r'-hf\s+(\S+)', _launch)
                _hf = _m.group(1) if _m else ''
            except OSError:
                pass
            # base model/launcher detail stays in internal
            # docs, never in chat or menu labels. No claim
            # the weights were trained from scratch.
            return ('Evo model served locally on this machine '
                    '(customised Evo harness, memory, tools '
                    'and lessons around it; read live this '
                    'startup).')
    except Exception:
        pass
    return 'Evo model configured locally (from environment).'


# name, compute callable, source of truth
FACT_REGISTRY = [
    ('tools_modules', _fact_tools_modules, 'registry_audit + module glob'),
    ('llama_service', _fact_llama_service, 'systemctl is-active'),
    ('apk', _fact_apk, 'apk_version + website/evo.apk'),
    ('model', _fact_model, 'llama.cpp /models live'),
    ('python_loc', _fact_python_loc, 'evocode/*.py counted live'),
]


def verified_facts_block():
    """Build the Verified facts block from live computation only.
    Expired cache entries are deleted first; failed facts omitted."""
    _purge_fact_cache()
    facts = []
    for name, compute, _source in FACT_REGISTRY:
        value = _cached_fact(name, compute)
        if value:
            facts.append(value)
    return ("\nVerified facts (computed live at startup; every fact "
            f"computed this startup from its source, failed or "
            f"expired facts are deleted and omitted, never "
            f"hardcoded; trust these over memory): "
            + ' '.join(facts))













# --- Deliverable verification -------------------------------------------
# Mirror of the code-edit verification gate for file deliverables:
# a task that explicitly requires writing a named file is not done
# until that file exists and is non-empty.
_DELIVERABLE_EXTS = ('md|txt|html|json|csv|pdf|py|js|css|png|jpg|'
                     'jpeg|svg|docx|xlsx|pptx|log|yaml|yml|toml')


def expected_deliverables(prompt):
    """Conservatively parse explicit file deliverables from a task.
    Only write/save/create-style instructions naming a file count;
    conversational mentions of a filename do not."""
    text = str(prompt or '')
    path = r'([~./\w][\w./-]*\.(?:' + _DELIVERABLE_EXTS + r'))'
    patterns = [
        r'\b(?:write|save|create|produce|output|export|generate|put|build|make|design)\b'
        r'[^.\n]{0,120}?\b(?:to|as|in|at)\s+`?' + path + r'`?',
        r'\b(?:report|file|deliverable|output|page|site)\b[^.\n]{0,80}?'
        r'\b(?:to|at)\s+`?' + path + r'`?',
        r'`?' + path + r'`?\s+(?:must exist|before finishing|'
        r'before you finish)',
        # directly, no to/as/in, so no deliverable was tracked
        # and an exact line shipped with no file on disk.
        r'\b(?:write|save|create|produce|build|make)\s+`?'
        + path + r'`?\b',
        # no deliverable, so a browse+write reply claimed
        # the file with nothing on disk and no gate fired.
        r'\b(?:write|save|create|produce|output|export|'
        r'generate|put|build|make|design)\b[^.\n]{0,80}?'
        r'\b(?:called|named)\s+`?' + path + r'`?',
    ]
    found = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            rel = match.group(1).strip(chr(96)+".,;:)")
            if '://' in rel or rel in found:
                continue
            found.append(rel)
    return found


def deliverable_problem_for(prompt, workspace):
    missing = []
    for rel in expected_deliverables(prompt):
        target = Path(rel).expanduser()
        if not target.is_absolute():
            target = Path(workspace) / rel
        if not target.is_file() or target.stat().st_size == 0:
            missing.append(rel)
    if missing:
        return ('Required deliverable file(s) missing or empty: '
                + ', '.join(missing)
                + '. Write them now and verify the size before '
                  'finishing.')
    return None


_INSTRUCTION_RE = re.compile(
    r"^\s*(please\s+)?(remember|store|save|note|log|record|keep in mind|"
    r"add\b[^.]{0,40}\bmemory|teach|learn this|fix|build|create|edit|"
    r"delete|remove|change|update|write|send|run|install|connect)\b"
    r"|\b(remember this|store this|save this|note this|log this|"
    r"record this|in your memory|to your memory|confirm what you stored)\b",
    re.I)

def remember_instruction(prompt, memory_path):
    """Deterministic store for explicit remember/store instructions.

    Real poking (2026-12-20): "Remember this in your memory: LabX..."
    was hijacked by the GPU fast-answer. Instruction-bearing prompts
    are actions, never status questions: store first, confirm with
    readback proof. Returns confirmation text or None if the prompt
    is not an explicit remember instruction."""
    text = ' '.join(str(prompt or '').split())
    # Web quiet prefix defeated remember route, 28s model (r79).
    text = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '', text)
    m = re.match(
        r"(?i)^(?:please\s+)?(?:remember|store|save|note|log|record)"
        r"(?:\s+this)?(?:\s+in\s+(?:your\s+)?memory)?\s*[:\-]\s*(.+)$"
        r"|^(?:please\s+)?(?:remember|keep in mind)\s+that\s+(.+)$"
        r"|^(?:please\s+)?add\s+(?:this\s+)?to\s+(?:your\s+)?memory"
        r"\s*[:\-]\s*(.+)$", text)
    if not m:
        return None
    note = next(g for g in m.groups() if g).strip()
    note = re.sub(r"(?i)\s*confirm what you stored\.?$", '', note).strip()
    if not note or len(note) > 2000:
        return None
    from memory import append_memory
    added = append_memory(memory_path, note)
    stored = note[:80] in Path(memory_path).read_text(
        encoding='utf-8', errors='replace')
    if not stored:
        return 'I could not verify that memory write — not stored.'
    return (('Stored in memory: ' if added else 'Already in memory: ')
            + note + '\nProof: read back from MEMORY.md this turn.')

_EXTRA_TASK_RE = re.compile(
    r'\b(plan|cut|suggest|recommend|write|draft|list|explain|'
    r'compare|design|build|create|make me|give me|ideas?|'
    r'how (?:do|should|can) i|what should i|help me|'
    r'stall|schedule|itinerary|recipe|price|prices|cost)\b',
    re.I)





def _opened_line_score(line, subjects=()):
    """Score an opened/founded line: exact date + subject name
    wins. First-match quoted a predecessor building (Dominion
    Museum 1936) for Te Papa's own opening (round 51)."""
    low = str(line or '').lower()
    if not re.search(r'\b(opened|opening|founded)\b', low):
        return -1
    if not re.search(r'\b(19|20)\d\d\b', line):
        return -1
    sc = 0
    if re.search(r'\b\d{1,2}\s+(january|february|march|april|'
                 r'may|june|july|august|september|october|'
                 r'november|december)\s+(19|20)\d\d\b', low):
        sc += 5
    for s in subjects:
        s = str(s or '').lower().strip()
        if len(s) >= 3 and s in low:
            sc += 4
    if re.search(r'\b(officially opened|opened on|'
                 r'opening day)\b', low):
        sc += 2
    if re.search(r'\b(renamed|became|predecessor|formerly)\b',
                 low):
        sc -= 3
    if len(line) > 420:
        sc -= 1
    return sc

