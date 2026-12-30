"""Self-maintenance within safe bounds (Bat: look after itself).

Heals only reversible operational things: restart failed user
services (cooldown, verified), regenerate code map, rotate/demote
memory, verify backup, open-item
hygiene, and delete revoked/expired guest workspaces after a
7-day grace (active guests untouched, never under 7 days).
NEVER edits its own code: code changes stay eval-gated
with rollback by a human/agent. Failures escalate to Open items
and doctor, never hidden. Timer: evocode-selfmaintain.timer.
"""
import datetime
import hashlib
import json
import py_compile
import re
import shutil
import subprocess
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
STATE = BASE / 'data' / 'selfmaintain.json'
SERVICES = ('evo.service', 'evo-api.service')
RESTART_COOLDOWN = 1800
KEEPER_STATE = BASE / 'data' / 'keeper.json'
KEEPER_LOG = BASE / 'data' / 'keeper.log'
KEEPER_COOLDOWN = 300
GUEST_RETENTION_DAYS = 7


def _svc_state(unit):
    r = subprocess.run(['systemctl', '--user', 'is-active', unit],
                       capture_output=True, text=True, timeout=5)
    return (r.stdout or '').strip() or 'unknown'


def run(write=True, restart=True):
    import codemap
    import memory as mem
    now = datetime.datetime.now().astimezone()
    actions, failures = [], []
    try:
        state = json.loads(STATE.read_text()) if STATE.is_file() else {}
    except Exception:
        state = {}

    # 1. Failed user services: restart with cooldown, verify after.
    for unit in SERVICES:
        try:
            st = _svc_state(unit)
            if st != 'active':
                last = float(state.get('restart_' + unit, 0))
                if restart and time.time() - last >= RESTART_COOLDOWN:
                    subprocess.run(['systemctl', '--user', 'restart',
                                    unit], timeout=30,
                                   capture_output=True)
                    state['restart_' + unit] = time.time()
                    time.sleep(2)
                    st2 = _svc_state(unit)
                    actions.append(f'restarted {unit}: {st}->{st2}')
                    if st2 != 'active':
                        failures.append(f'{unit} still {st2} after '
                                        'restart')
                else:
                    failures.append(f'{unit} is {st} (restart '
                                    'cooldown/dry-run)')
        except Exception as e:
            failures.append(f'{unit} check error: {e}')

    # 2. Code map fresh.
    try:
        idx = codemap.load_index()
        actions.append(f"code map fresh: {len(idx['modules'])} "
                       f"modules git {idx['git']}")
    except Exception as e:
        failures.append(f'code map regen failed: {e}')

    # 3. Memory cap / rotation.
    try:
        if write:
            r = mem.demote_memory(BASE / 'MEMORY.md')
            if r.get('demoted') or r.get('rotated'):
                actions.append(f"memory demoted/rotated: {r}")
        size = len((BASE / 'MEMORY.md').read_text(errors='replace'))
        if size > mem.HOT_CAP + 500:
            failures.append(f'MEMORY.md {size} chars over hot cap')
    except Exception as e:
        failures.append(f'memory maintenance failed: {e}')

    # 5. Backup verification: newest snapshot fresh + readable.
    try:
        snaps = sorted(Path('/mnt/big/EVOCODE_MEMORY/snapshots')
                       .glob('*'), key=lambda p: p.stat().st_mtime,
                       reverse=True)
        if not snaps:
            failures.append('no backup snapshots on terabyte drive')
        else:
            age_h = (time.time() - snaps[0].stat().st_mtime) / 3600
            tar = snaps[0] / 'evocode-memory.tar.gz'
            sums = snaps[0] / 'SHA256SUMS'
            ok = tar.is_file() and tar.stat().st_size > 0
            if ok and sums.is_file():
                want = sums.read_text(errors='replace').split()[0]
                got = hashlib.sha256(tar.read_bytes()).hexdigest()
                ok = (want == got)
            actions.append(f'backup snapshot {snaps[0].name} '
                           f'{age_h:.1f}h old readable={ok}')
            if age_h > 48 or not ok:
                failures.append(f'backup stale/unreadable: '
                                f'{snaps[0].name} {age_h:.1f}h')
    except Exception as e:
        failures.append(f'backup verification failed: {e}')

    # 6. Syntax of every module (latest Python, compile proof).
    try:
        bad = []
        for f in sorted(BASE.glob('*.py')):
            try:
                py_compile.compile(str(f), doraise=True)
            except Exception as e:
                bad.append(f'{f.name}: {e}')
        if bad:
            failures.append('syntax errors: ' + '; '.join(bad[:3]))
        actions.append(f'modules compile: '
                       f'{len(list(BASE.glob("*.py")))} files')
    except Exception as e:
        failures.append(f'compile check failed: {e}')

    # 8. Guest workspace retention, prune invites/jobs, quota, sync.
    try:
        ret = guest_workspace_retention(dry_run=not write)
        actions.append(
            f"guest workspace retention ({GUEST_RETENTION_DAYS}d "
            f"grace{' dry-run' if not write else ''}): "
            f"{ret['deleted']} deleted, {ret['eligible']} eligible, "
            f"{ret['kept_grace']} in grace, {ret['active']} active, "
            f"{ret['legacy_revoked']} legacy revoked clock started, "
            f"{ret['orphans']} orphan kept")
        if ret['errors']:
            failures.append('guest workspace retention errors: '
                            f"{ret['errors']}")
        if write:
            pi, pj = prune_expired()
            if pi or pj:
                actions.append(f'pruned {pi} expired invite(s), '
                               f'{pj} old job(s)')
        over = guest_quota_report()
        if over:
            failures.append(
                'guest workspace(s) over 200 MB quota: '
                + ', '.join(f'{n} {b // 1048576} MB' for n, b in over[:3]))
        in_sync, detail = app_sync_state()
        actions.append(detail)
        if not in_sync:
            failures.append(detail)
    except Exception as e:
        failures.append(f'prune/quota/app-sync check failed: {e}')

    # 9. Open-item hygiene: completed known work closes itself.
    try:
        if write:
            closed = mem.close_open_items(
                BASE / 'MEMORY.md',
                'code map index built, commit onboarding face '
                'grounding memory changes done',
                'Done, built, committed, pushed, proven PASS')
            if closed:
                actions.append(f'closed stale open items: {closed}')
    except Exception as e:
        failures.append(f'open-item hygiene failed: {e}')

    result = {'at': now.isoformat(timespec='seconds'),
              'actions': actions, 'failures': failures,
              'ok': not failures}
    if write:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        state['latest'] = result
        STATE.write_text(json.dumps(state, indent=1))
        try:
            if failures:
                for f in failures:
                    mem.append_memory(
                        BASE / 'MEMORY.md',
                        f'Self-maintenance failure: {f} '
                        f'({result["at"]})', section='Open items')
                mem.write_recent_activity(
                    BASE / 'MEMORY.md', 'self-maintenance pass',
                    'Failures escalated: ' + '; '.join(failures),
                    ['selfmaintain'])
            elif any('restarted' in a or 'demoted' in a
                     or 'closed stale' in a for a in actions):
                mem.write_recent_activity(
                    BASE / 'MEMORY.md', 'self-maintenance pass',
                    'Healed: ' + '; '.join(actions),
                    ['selfmaintain'])
        except Exception:
            pass
    return result


def guest_workspace_retention(base=None, now=None, dry_run=False):
    """Delete revoked/expired guest workspaces after 7-day grace.

    Active guests are never touched; nothing is deleted under 7
    days from revocation (revoked_at) or expiry (expires). Legacy
    revoked invites with no revoked_at cannot prove their age, so
    the grace clock starts at first sight (stamped, kept) rather
    than guessing. Orphan workspaces (no invite record) and
    anything unexpected are kept and counted, never deleted.
    dry_run reports counts only: no deletion, no stamping.
    Returns a counts dict (no labels, no contents)."""
    base = Path(base) if base else BASE
    now = float(now or time.time())
    grace = GUEST_RETENTION_DAYS * 86400
    counts = {'scanned': 0, 'active': 0, 'eligible': 0, 'deleted': 0,
              'kept_grace': 0, 'legacy_revoked': 0, 'orphans': 0,
              'errors': 0, 'dry_run': bool(dry_run)}
    guest_file = base / 'data' / 'guest-invites.json'
    root = base / 'data' / 'guest-workspaces'
    try:
        invites = json.loads(guest_file.read_text(encoding='utf-8'))
        if not isinstance(invites, dict):
            raise ValueError('invites not a dict')
    except FileNotFoundError:
        invites = {}
    except (OSError, ValueError):
        counts['errors'] += 1
        return counts          # unreadable invites: delete nothing
    if not root.is_dir():
        return counts
    stamped = False
    for ws in sorted(root.iterdir()):
        if ws.is_symlink() or not ws.is_dir() or \
                not re.fullmatch(r'[0-9a-f]{8}', ws.name):
            counts['orphans'] += 1
            continue
        counts['scanned'] += 1
        inv = invites.get(ws.name)
        if not isinstance(inv, dict):
            counts['orphans'] += 1
            continue
        try:
            expires = float(inv.get('expires') or 0)
        except (TypeError, ValueError):
            expires = 0
        if not inv.get('revoked') and expires > now:
            counts['active'] += 1
            continue
        if inv.get('revoked'):
            try:
                since = float(inv.get('revoked_at') or 0)
            except (TypeError, ValueError):
                since = 0
            if not since:
                # Age unprovable: start the clock now, keep it.
                counts['legacy_revoked'] += 1
                counts['kept_grace'] += 1
                if not dry_run:
                    inv['revoked_at'] = now
                    stamped = True
                continue
        else:
            since = expires
            if not since:
                counts['kept_grace'] += 1
                continue
        if now - since < grace:
            counts['kept_grace'] += 1
            continue
        counts['eligible'] += 1
        if dry_run:
            continue
        try:
            # Belt and braces: only a real dir directly under root.
            if ws.resolve().parent != root.resolve():
                counts['errors'] += 1
                continue
            shutil.rmtree(ws)
            if ws.exists():
                counts['errors'] += 1
            else:
                counts['deleted'] += 1
        except OSError:
            counts['errors'] += 1
    if stamped and not dry_run:
        try:
            tmp = guest_file.with_suffix('.tmp')
            tmp.write_text(json.dumps(invites, indent=2) + '\n',
                           encoding='utf-8')
            tmp.chmod(0o600); tmp.replace(guest_file)
            guest_file.chmod(0o600)
        except OSError:
            counts['errors'] += 1
    return counts


def prune_expired(base=None, now=None):
    """Prune long-expired guest invites and old web jobs.

    Invite records only (workspaces: guest_workspace_retention
    above, 7-day grace); expired more than 30 days ago, so the
    workspace is always gone before its record is. Jobs >7 days.
    Returns (invites_pruned, jobs_pruned)."""
    base = Path(base) if base else BASE
    now = now or time.time()
    invites_pruned = jobs_pruned = 0
    guest_file = base / 'data' / 'guest-invites.json'
    try:
        invites = json.loads(guest_file.read_text(encoding='utf-8'))
        if isinstance(invites, dict):
            keep = {}
            for key, inv in invites.items():
                exp = float((inv or {}).get('expires') or 0)
                if exp and exp < now - 30 * 86400:
                    invites_pruned += 1
                else:
                    keep[key] = inv
            if invites_pruned:
                tmp = guest_file.with_suffix('.tmp')
                tmp.write_text(json.dumps(keep, indent=2) + '\n',
                               encoding='utf-8')
                tmp.chmod(0o600); tmp.replace(guest_file)
                guest_file.chmod(0o600)
    except (OSError, ValueError):
        pass
    jobs_file = base / 'data' / 'web-jobs.json'
    try:
        jobs = json.loads(jobs_file.read_text(encoding='utf-8'))
        if isinstance(jobs, dict):
            keep = {k: v for k, v in jobs.items()
                    if float((v or {}).get('ts') or now) > now - 7 * 86400}
            jobs_pruned = len(jobs) - len(keep)
            if jobs_pruned:
                tmp = jobs_file.with_suffix('.tmp')
                tmp.write_text(json.dumps(keep), encoding='utf-8')
                tmp.chmod(0o600); tmp.replace(jobs_file)
                jobs_file.chmod(0o600)
    except (OSError, ValueError):
        pass
    return invites_pruned, jobs_pruned


def guest_quota_report(base=None, quota=200 * 1024 * 1024):
    """Guest workspaces over quota: [(invite_id, bytes)]."""
    root = (Path(base) if base else BASE) / 'data' / 'guest-workspaces'
    over = []
    if root.is_dir():
        for ws in sorted(root.iterdir()):
            if not ws.is_dir():
                continue
            total = 0
            for dirpath, _dirs, files in __import__('os').walk(ws):
                for name in files:
                    try:
                        total += (Path(dirpath) / name).stat().st_size
                    except OSError:
                        pass
            if total > quota:
                over.append((ws.name, total))
    return over


def app_sync_state(base=None):
    """(in_sync, detail): app/www is a copy of website/index.html."""
    base = Path(base) if base else BASE
    src = base / 'website' / 'index.html'
    dst = base / 'app' / 'www' / 'index.html'
    try:
        same = hashlib.sha256(src.read_bytes()).digest() == \
            hashlib.sha256(dst.read_bytes()).digest()
    except OSError as e:
        return False, f'app sync unreadable: {e}'
    return same, ('app/www in sync with website/index.html' if same
                  else 'app/www STALE vs website/index.html '
                       '(run: evo --sync-app)')



def _http_status(url, timeout=5):
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(200).decode(errors='replace')
    except urllib.error.HTTPError as e:
        return e.code, ''
    except Exception as e:
        return 0, str(e)


def keeper(write=True, restart=True, services=SERVICES,
           site_url='http://127.0.0.1:80/',
           model_url='http://100.78.102.99:8081/health',
           check_email=True):
    """Fast self-look-after pass (timer: every 5 min).

    Checks the things that must stay alive -- Evo services, the
    website, the model, email -- restarts a dead user service
    (5-min cooldown, verified), and stays silent when green:
    no memory writes, no log spam. Fixes/failures are logged to
    data/keeper.log; a NEW failure signature escalates once to
    MEMORY.md Open items, repeats do not spam. Never edits code,
    never sends email, never needs sudo (system units evo-llama/
    cloudflared are checked via site/model health and only
    reported, since restarting them needs sudo = Ra's call).
    """
    now = datetime.datetime.now().astimezone()
    checks, actions, failures = {}, [], []
    try:
        state = json.loads(KEEPER_STATE.read_text()) \
            if KEEPER_STATE.is_file() else {}
    except Exception:
        state = {}

    for unit in services:
        try:
            st = _svc_state(unit)
            checks[unit] = st
            if st != 'active':
                last = float(state.get('restart_' + unit, 0))
                if restart and time.time() - last >= KEEPER_COOLDOWN:
                    subprocess.run(['systemctl', '--user', 'restart',
                                    unit], timeout=30,
                                   capture_output=True)
                    state['restart_' + unit] = time.time()
                    time.sleep(2)
                    st2 = _svc_state(unit)
                    checks[unit] = st2
                    actions.append(f'restarted {unit}: {st}->{st2}')
                    if st2 != 'active':
                        failures.append(f'{unit} still {st2} '
                                        'after keeper restart')
                else:
                    failures.append(f'{unit} is {st} '
                                    '(keeper cooldown/dry-run)')
        except Exception as e:
            failures.append(f'{unit} keeper check error: {e}')

    code, _ = _http_status(site_url)
    checks['site'] = code
    if code != 200:
        failures.append(f'website {site_url} HTTP {code}')

    code, body = _http_status(model_url)
    checks['model'] = code
    if code != 200 or '"ok"' not in body:
        failures.append(f'model health HTTP {code} '
                        '(evo-llama needs Ra/sudo if down)')

    if check_email:
        try:
            import emails
            st = emails.status()
            checks['email_sending'] = bool(st.get('sending_configured'))
            checks['email_receiving'] = st.get('receiving')
            if not st.get('sending_configured'):
                failures.append('email sending not configured')
            if 'ready' not in str(st.get('receiving', '')):
                failures.append(f"email receiving: {st.get('receiving')}")
        except Exception as e:
            failures.append(f'email status check error: {e}')

    for mount in ('/', '/mnt/big'):
        try:
            if Path(mount).exists():
                u = shutil.disk_usage(mount)
                free_pct = round(100 * u.free / u.total, 1)
                checks[f'disk{mount}_free_pct'] = free_pct
                if free_pct < 5:
                    failures.append(f'disk {mount} only '
                                    f'{free_pct}% free')
        except Exception as e:
            failures.append(f'disk {mount} check error: {e}')

    result = {'at': now.isoformat(timespec='seconds'),
              'checks': checks, 'actions': actions,
              'failures': failures, 'ok': not failures}
    if write:
        KEEPER_STATE.parent.mkdir(parents=True, exist_ok=True)
        sig = '; '.join(sorted(failures))
        if actions or failures:
            with open(KEEPER_LOG, 'a') as f:
                f.write(json.dumps(result) + '\n')
        if failures and sig != state.get('failure_sig'):
            try:
                import memory as mem
                for f in failures:
                    mem.append_memory(
                        BASE / 'MEMORY.md',
                        f'Keeper failure: {f} ({result["at"]})',
                        section='Open items')
            except Exception:
                pass
        state['failure_sig'] = sig
        state['latest'] = result
        KEEPER_STATE.write_text(json.dumps(state, indent=1))
    return result


def latest():
    try:
        return json.loads(STATE.read_text()).get('latest')
    except Exception:
        return None


if __name__ == '__main__':
    import sys
    from commands import load_env
    load_env()
    if 'keeper' in sys.argv or '--keeper' in sys.argv:
        r = keeper(write='--no-write' not in sys.argv,
                   restart='--no-restart' not in sys.argv)
        for a in r['actions']:
            print('FIX  ' + a)
        for f in r['failures']:
            print('FAIL ' + f)
        print('Keeper: ' + ('HEALTHY ' + str(r['checks'])
                             if r['ok'] else 'FAILURES ESCALATED'))
        sys.exit(0 if r['ok'] else 1)
    r = run(write='--no-write' not in sys.argv,
            restart='--no-restart' not in sys.argv)
    for a in r['actions']:
        print('OK   ' + a)
    for f in r['failures']:
        print('FAIL ' + f)
    print('Self-maintenance: ' + ('HEALTHY' if r['ok']
                                   else 'FAILURES ESCALATED'))
    sys.exit(0 if r['ok'] else 1)
