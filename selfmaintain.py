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
import platform
import shutil
import subprocess
import sys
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


def _git_state(base):
    """(head, porcelain_lines, untracked) read-only, cheap."""
    try:
        head = subprocess.run(
            ['git', '-C', str(base), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, timeout=10).stdout.strip()
        out = subprocess.run(
            ['git', '-C', str(base), 'status', '--porcelain'],
            capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return '', [], []
    lines = [ln for ln in out.splitlines() if ln.strip()]
    untracked = [ln[3:].strip() for ln in lines
                 if ln.startswith('?? ')]
    return head, lines, untracked


def _system_updates(updates_file, reboot_flag):
    """(pending, security, reboot_required) read-only, no sudo.

    Reads update-notifier's cached count and the reboot flag;
    never runs apt, never installs anything."""
    pending = security = 0
    try:
        text = Path(updates_file).read_text(errors='replace')
        m = re.search(r'(\d+) updates can be applied', text)
        if m:
            pending = int(m.group(1))
        m = re.search(r'(\d+) of these updates are .*security', text)
        if m:
            security = int(m.group(1))
    except OSError:
        pass
    return pending, security, Path(reboot_flag).exists()


def _unit_hash(home):
    """Hash of Evo service/timer unit files (user + system)."""
    h = hashlib.sha256()
    paths = sorted((Path(home) / '.config' / 'systemd' / 'user')
                   .glob('evocode-*'))
    paths += [Path('/etc/systemd/system/evo-llama.service'),
              Path('/etc/systemd/system/cloudflared.service')]
    for f in paths:
        try:
            h.update(f.name.encode())
            h.update(f.read_bytes())
        except OSError:
            continue
    return h.hexdigest()


def _verify_code(base):
    """Compile every module + eval gate, once per changed HEAD.

    Runs the gate in a subprocess (same interpreter) so a broken
    edit cannot take the keeper down with it. The gate's own
    keeper smoke is write=False, so it never recurses into
    verification."""
    bad = []
    for f in sorted(Path(base).glob('*.py')):
        try:
            py_compile.compile(str(f), doraise=True)
        except Exception as e:
            bad.append(f'{f.name}: {e}')
    if bad:
        return False, 'compile failed: ' + '; '.join(bad[:3])
    if not (Path(base) / 'evals.py').is_file():
        return True, 'compile ok (no evals.py)'
    try:
        r = subprocess.run(
            [sys.executable, '-c',
             'import evals,sys; ok,rep=evals.gate_offline(); '
             'print(rep.splitlines()[0] if rep else ""); '
             'sys.exit(0 if ok else 1)'],
            cwd=str(base), capture_output=True, text=True,
            timeout=900)
    except Exception as e:
        return False, f'eval gate error: {e}'
    tail = (r.stdout or r.stderr or '').strip().splitlines()
    detail = tail[-1] if tail else f'rc={r.returncode}'
    return r.returncode == 0, f'compile ok, eval gate: {detail}'


def keeper(write=True, restart=True, services=SERVICES,
           site_url='http://127.0.0.1:80/',
           model_url='http://100.78.102.99:8081/health',
           check_email=True, base=None, home=None,
           reboot_flag='/var/run/reboot-required',
           updates_file='/var/lib/update-notifier/updates-available'):
    """Continuous self-look-after pass (timer: every 5 min).

    Not a one-at-a-time script: every run cheaply checks the
    things that must stay alive (services, website, model,
    email, disk) AND whether anything changed since last run --
    evocode HEAD/dirty state, pending system updates, reboot
    flag, Python version, service unit files, extra/new files
    (untracked in evocode, summary scraps in home). A code
    change is verified once for that HEAD (compile + eval
    gate), never re-run while unchanged; health is re-verified
    in the same run after any change. Pending updates/reboot/
    new files are notices: logged and escalated to MEMORY Open
    items once per signature, repeats stay silent. Never
    installs updates, never reboots, never deletes new files,
    never sudo -- those stay Ra's call. Silence when green.
    """
    base = Path(base) if base else BASE
    home = Path(home) if home else Path.home()
    state_path = KEEPER_STATE if base == BASE else \
        base / 'data' / 'keeper.json'
    log_path = KEEPER_LOG if base == BASE else \
        base / 'data' / 'keeper.log'
    now = datetime.datetime.now().astimezone()
    checks, actions, failures = {}, [], []
    notices = {}
    try:
        state = json.loads(state_path.read_text()) \
            if state_path.is_file() else {}
    except Exception:
        state = {}

    # --- change signals (cheap, read-only) ---
    head, porcelain, untracked = _git_state(base)
    scraps = sorted(f.name for f in home.glob('summary*.txt')
                    if f.is_file())
    new_files = untracked + [f'~/{n}' for n in scraps]
    pending, security, reboot = _system_updates(updates_file,
                                                reboot_flag)
    pyver = platform.python_version()
    units = _unit_hash(home)
    dirty_sig = hashlib.sha256(
        '\n'.join(porcelain).encode()).hexdigest()[:12]
    verify_sig = f'{head}|{dirty_sig}|{pyver}'
    code_changed = bool(head) and \
        verify_sig != state.get('verified_sig')
    unit_changed = bool(state.get('units_hash')) and \
        units != state.get('units_hash')
    py_changed = bool(state.get('python')) and \
        pyver != state.get('python')
    checks.update({
        'git_head': head[:7], 'dirty': len(porcelain),
        'untracked': untracked, 'home_scraps': scraps,
        'updates_pending': pending, 'security_updates': security,
        'reboot_required': reboot, 'python': pyver,
        'units_hash': units[:12],
        'code_changed': code_changed})
    if unit_changed:
        actions.append('service unit files changed since last '
                       'keeper run')
    if py_changed:
        actions.append(f"python changed {state.get('python')} "
                       f'-> {pyver}')
    if pending:
        notices['updates'] = (
            f'{pending} system updates pending ({security} '
            'security) - installing is Ra/sudo call, keeper '
            'never installs')
    if reboot:
        notices['reboot'] = ('reboot required after system '
                             'update - Ra call, keeper never '
                             'reboots')
    if new_files:
        shown = ', '.join(new_files[:10])
        if len(new_files) > 10:
            shown += f' (+{len(new_files) - 10} more)'
        notices['new_files'] = (
            'extra/new file(s) present, not deleted (Ra '
            f'say-so): {shown}')

    # --- health (every run; re-verifies after any change) ---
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

    try:
        import payments
        pst = payments.status()
        checks['payments_configured'] = bool(pst.get('configured'))
        checks['payments_card'] = bool(pst.get('card_configured'))
        checks['payments_bank'] = bool(pst.get('bank_configured'))
        _bsrc = payments.bank_sources()
        checks['payments_bank_env'] = _bsrc['env']
        checks['payments_bank_vault'] = _bsrc['vault']
        checks['payments_processor'] = pst.get('processor')
        if not pst.get('configured') and pst.get('bank_configured'):
            notices['payments'] = (
                'Evo Donations: bank details saved privately '
                '(owner only, never public), card processor not '
                'set up yet so public donations are opening soon '
                '- Ra step, keeper never creates accounts or '
                'charges')
        elif not pst.get('configured'):
            notices['payments'] = (
                'Evo Donations not configured: no bank details '
                'and no card processor key (Connectors -> Evo '
                'Donations) - Ra step, keeper never creates '
                'accounts or charges')
        elif pst.get('card_configured') and not (
                pst.get('processor_status') or {}).get(
                'webhook_configured', True):
            notices['payments'] = (
                'Evo Donations card on but webhook secret '
                'missing: card donations will not be '
                'recorded/thanked')
    except Exception as e:
        failures.append(f'payments status check error: {e}')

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

    # --- verify a code change once, then remember that HEAD ---
    if code_changed and write:
        ok, detail = _verify_code(base)
        checks['code_verify'] = detail
        state['verified_sig'] = verify_sig
        state['verified_ok'] = ok
        state['verified_detail'] = detail
        state['verified_at'] = now.isoformat(timespec='seconds')
        if ok:
            actions.append(f'code changed (HEAD {head[:7]}, '
                           f'dirty={len(porcelain)}) verified: '
                           f'{detail}')
        else:
            failures.append(f'code verification failed for '
                            f'HEAD {head[:7]}: {detail}')
    elif code_changed:
        checks['code_verify'] = 'pending (dry-run, not run)'
    else:
        checks['code_verify'] = state.get('verified_detail',
                                         state.get('verified_ok'))
        if head and state.get('verified_ok') is False:
            # Known-bad HEAD stays a failure (gate not re-run,
            # escalation/log stay once-per-signature).
            failures.append(
                f'code verification failed for HEAD {head[:7]}: '
                f"{state.get('verified_detail', 'eval gate FAIL')}")

    changed = code_changed or unit_changed or py_changed
    if changed:
        checks['health_reverified_after_change'] = not failures
        if not failures:
            actions.append('health re-verified after change: '
                           'services/site/model/email/disk green')

    result = {'at': now.isoformat(timespec='seconds'),
              'checks': checks, 'actions': actions,
              'notices': notices, 'failures': failures,
              'ok': not failures}
    if write:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        sig = '; '.join(sorted(failures))
        notice_sig = json.dumps(notices, sort_keys=True)
        prev_notices = state.get('notices') or {}
        new_notices = {k: v for k, v in notices.items()
                       if prev_notices.get(k) != v}
        cleared = [k for k in prev_notices if k not in notices]
        for k in cleared:
            actions.append(f'notice cleared: {k}')
        if actions or sig != state.get('failure_sig') or \
                notice_sig != state.get('notice_sig'):
            with open(log_path, 'a') as f:
                f.write(json.dumps(result) + '\n')
        escalate = []
        if failures and sig != state.get('failure_sig'):
            escalate += [f'Keeper failure: {f}' for f in failures]
        escalate += [f'Keeper notice: {v}'
                     for v in new_notices.values()]
        if escalate:
            try:
                import memory as mem
                for note in escalate:
                    mem.append_memory(
                        base / 'MEMORY.md',
                        f'{note} ({result["at"]})',
                        section='Open items')
            except Exception:
                pass
        state['failure_sig'] = sig
        state['notice_sig'] = notice_sig
        state['notices'] = notices
        state['units_hash'] = units
        state['python'] = pyver
        state['latest'] = result
        state_path.write_text(json.dumps(state, indent=1))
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
        for v in (r.get('notices') or {}).values():
            print('NOTE ' + v)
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
