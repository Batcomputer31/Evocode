"""EVO system tools: processes, HTTP, clipboard, screenshot, notify, doctor."""
import atexit, collections, ipaddress, json, os, re, signal, subprocess, threading, time
import urllib.error, urllib.parse, urllib.request
import shutil as _shutil
from pathlib import Path

from connectors import _connector_status
from security import redact
from memory import _EVO_BASE, _json_load, _sched_file, _goals_file, _skills_dir


_procs, _plock, _pcount = {}, threading.Lock(), [0]

def _pump(proc, buf):
    try:
        for line in proc.stdout:
            buf.append(line.rstrip('\n')[:500])
    except Exception:
        pass

def _pstatus(e):
    rc = e['proc'].poll()
    return 'running' if rc is None else 'exited with code %s' % rc

def _ptail(e, n):
    return '\n'.join(list(e['buf'])[-n:]) or '(no output yet)'

def _pget(pid):
    if pid not in _procs:
        raise ValueError('No such process id: %s. Known: %s' % (pid, ', '.join(_procs) or 'none'))
    return _procs[pid]

def process_run(name, args, cwd):
    if name == 'start_process':
        with _plock:
            if sum(1 for e in _procs.values() if e['proc'].poll() is None) >= 5:
                raise ValueError('Too many running processes (5). Stop one first.')
            _pcount[0] += 1; pid = 'p%d' % _pcount[0]
        proc = subprocess.Popen(['/bin/bash', '-c', args['command']], cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace', start_new_session=True)
        e = {'proc': proc, 'buf': collections.deque(maxlen=500)}
        threading.Thread(target=_pump, args=(proc, e['buf']), daemon=True).start()
        _procs[pid] = e
        time.sleep(1.0)
        return 'Started process %s (pid %d), %s.\nFirst output:\n%s' % (pid, proc.pid, _pstatus(e), _ptail(e, 20))
    if name == 'process_output':
        try:
            n = max(1, min(200, int(args.get('lines') or 40)))
        except ValueError:
            raise ValueError('lines must be a number.')
        e = _pget(args['id'])
        return 'Status: %s\n%s' % (_pstatus(e), _ptail(e, n))
    if name == 'stop_process':
        e = _pget(args['id']); p = e['proc']
        if p.poll() is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try: os.killpg(p.pid, sig)
                except ProcessLookupError: break
                try: p.wait(3); break
                except subprocess.TimeoutExpired: continue
        return 'Stopped %s (exit code %s). Last output:\n%s' % (args['id'], p.poll(), _ptail(e, 10))
    raise ValueError('Unknown tool: ' + name)

def stop_all_processes():
    for e in list(_procs.values()):
        if e['proc'].poll() is None:
            try: os.killpg(e['proc'].pid, signal.SIGKILL)
            except Exception: pass

atexit.register(stop_all_processes)

def _loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

def is_safe_read(args):
    host = (urllib.parse.urlparse(args.get('url', '')).hostname or '').lower()
    return (args.get('method') or 'GET').upper() in ('GET', 'HEAD') and _loopback(host)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def http_request(args):
    url = args['url'].strip()
    from security import _guard_url
    try:
        _guard_url(url)
    except ValueError as e:
        return 'ERROR: ' + str(e)
    if not re.match(r'^https?://', url, re.I):
        raise ValueError('Only http and https URLs are allowed.')
    method = (args.get('method') or 'GET').upper()
    if method not in ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE'):
        raise ValueError('Unsupported method: ' + method)
    headers = {}
    if args.get('headers'):
        try:
            headers = json.loads(args['headers'])
        except ValueError:
            raise ValueError('headers must be a JSON object string.')
        if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
            raise ValueError('headers must be a JSON object of strings.')
    body = args.get('body')
    req = urllib.request.Request(url, data=body.encode() if body else None, method=method, headers={'User-Agent': 'evocode/1.0', **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=20) as r:
            status, hdrs, raw = r.status, r.headers, r.read(20001)
    except urllib.error.HTTPError as e:
        status, hdrs, raw = e.code, e.headers, e.read(20001)
    except Exception as e:
        return 'ERROR: %s: %s' % (type(e).__name__, str(e)[:300])
    keep = ['%s: %s' % (k, hdrs[k]) for k in ('Content-Type', 'Location') if hdrs.get(k)]
    more = '\n[body truncated at 20000 bytes]' if len(raw) > 20000 else ''
    return 'HTTP %s\n%s\n\n%s%s' % (status, '\n'.join(keep), raw[:20000].decode('utf-8', 'replace'), more)

def _desktop_env():
    """Desktop session env for notify/clipboard/screenshot:
    the api/CLI process often lacks DISPLAY/DBUS even when
    Bat's desktop session is up (round 46)."""
    env = dict(os.environ)
    rt = env.get('XDG_RUNTIME_DIR') or f"/run/user/{os.getuid()}"
    if 'DBUS_SESSION_BUS_ADDRESS' not in env and \
            os.path.exists(os.path.join(rt, 'bus')):
        env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=' + \
            os.path.join(rt, 'bus')
    if 'WAYLAND_DISPLAY' not in env:
        for cand in ('wayland-0', 'wayland-1'):
            if os.path.exists(os.path.join(rt, cand)):
                env['WAYLAND_DISPLAY'] = cand
                break
    if 'DISPLAY' not in env:
        try:
            socks = sorted(os.listdir('/tmp/.X11-unix'))
        except OSError:
            socks = []
        real = [s for s in socks if s.startswith('X')
                and s[1:].isdigit() and int(s[1:]) < 100]
        if real:
            env['DISPLAY'] = ':' + real[0][1:]
    env.setdefault('XDG_RUNTIME_DIR', rt)
    return env


def notify(args):
    title = str(args.get('title') or 'EVO')[:120]
    body = str(args.get('body') or '')[:300]
    exe = _shutil.which('notify-send')
    if not exe:
        return 'Desktop notifications unavailable (notify-send not installed).'
    try:
        r = subprocess.run([exe, title, body], capture_output=True, text=True, timeout=5, env=_desktop_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        return f'Notification failed: {e}'
    return 'Notification sent.' if r.returncode == 0 else f'Notification failed (exit {r.returncode}): {(r.stderr or "").strip()[:160]}'

_CLIP_GET = [('wl-paste', ['--no-newline']), ('xclip', ['-selection', 'clipboard', '-o']),
             ('xsel', ['--clipboard', '--output']), ('pbpaste', [])]
_CLIP_SET = [('wl-copy', []), ('xclip', ['-selection', 'clipboard']),
             ('xsel', ['--clipboard', '--input']), ('pbcopy', [])]

def clipboard_get():
    for exe, argv in _CLIP_GET:
        path = _shutil.which(exe)
        if path:
            try:
                r = subprocess.run([path, *argv], capture_output=True, text=True, timeout=5, env=_desktop_env())
                return r.stdout[:20000] if r.returncode == 0 else f'Clipboard read failed (exit {r.returncode}).'
            except (OSError, subprocess.TimeoutExpired) as e:
                return f'Clipboard read failed: {e}'
    return 'Clipboard unavailable (install wl-clipboard, xclip or xsel).'

def clipboard_set(text):
    for exe, argv in _CLIP_SET:
        path = _shutil.which(exe)
        if path:
            try:
                r = subprocess.run([path, *argv], input=text, capture_output=True, text=True, timeout=5, env=_desktop_env())
                return f'Copied {len(text)} chars to clipboard.' if r.returncode == 0 else f'Clipboard write failed (exit {r.returncode}).'
            except (OSError, subprocess.TimeoutExpired) as e:
                return f'Clipboard write failed: {e}'
    return 'Clipboard unavailable (install wl-clipboard, xclip or xsel).'

def desktop_screenshot(args, workspace):
    rel = (args.get('path') or 'screenshot.png').strip() or 'screenshot.png'
    target = Path(rel).expanduser()
    if not target.is_absolute():
        target = Path(workspace) / target
    target.parent.mkdir(parents=True, exist_ok=True)
    attempts = [('grim', [str(target)]), ('gnome-screenshot', ['-f', str(target)]),
                ('scrot', [str(target)]), ('spectacle', ['-b', '-n', '-o', str(target)]),
                ('flameshot', ['full', '-p', str(target)]), ('import', ['-window', 'root', str(target)])]
    tried = []
    for exe, argv in attempts:
        path = _shutil.which(exe)
        if not path:
            continue
        tried.append(exe)
        try:
            r = subprocess.run([path, *argv], capture_output=True, text=True, timeout=15, env=_desktop_env())
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            return f'Desktop screenshot saved: {target} ({target.stat().st_size} bytes, via {exe})'
    if not tried:
        return 'Desktop screenshot unavailable (install grim, gnome-screenshot or scrot).'
    return 'Desktop screenshot failed via ' + ', '.join(tried) + ' (no display session?).'

def doctor(agent=None):
    import importlib.util, platform as _pf, sys as _sys
    lines = ['EVO doctor']
    try:
        import brain
        base, model, _key = brain.model_config()
        try:
            from frontend import connection
            ok, status = connection(model)
        except Exception as e:
            ok, status = False, str(e)[:120]
        lines.append(f"{'✓' if ok else '✗'} model {model} @ {base} — {status}")
    except Exception as e:
        lines.append(f'✗ model config error: {e}')
    mem = (agent.memory_path if agent else _EVO_BASE / 'MEMORY.md')
    lines.append(f"✓ memory {mem.stat().st_size if Path(mem).exists() else 0} bytes core"
                 f" + {len(list((_EVO_BASE / 'notes').glob('*.md'))) if (_EVO_BASE / 'notes').is_dir() else 0} notes")
    import brain as _brain
    _reg = _brain.registry_audit()
    _drift = (_reg['duplicates'] + _reg['stale_read_only']
              + _reg['stale_core'] + _reg['stale_routes'])
    lines.append(f"{'✓' if not _drift else '✗'} tools {_reg['total']} registered "
                 f"({_reg['read_only']} read-only, {_reg['gated']} gated, "
                 f"{_reg['core']} core), registry drift: "
                 f"{', '.join(_drift) if _drift else 'none'}")
    try:
        conn = _connector_status({}).splitlines()
        lines.append('✓ ' + conn[0][:140])
        from connectors import connector_health as _ch
        _h = _ch()
        lines.append(f"{'✓' if not _h['load_errors'] else '✗'} connector health: "
                     f"{_h.get('connected', 0)} connected, "
                     + (f"{_h['unverified']} token saved unverified, "
                        if _h.get('unverified') else '')
                     + f"{_h.get('not_connected', 0)} not connected, "
                     f"{len(_h['load_errors'])} load errors "
                     f"(catalog {_h['catalog_total']})")
        if len(conn) > 1:
            lines.append('  ' + conn[1][:140])
    except Exception as e:
        lines.append(f'✗ connectors error: {str(e)[:120]}')
    try:
        _surf, _hist = _brain.stale_marker_scan_all()
        lines.append(f"{'✓' if not _surf else '✗'} stale-data scan "
                     f"(whole tree, dynamic): {len(_surf)} surface, "
                     f"{len(_hist)} history-flagged"
                     + ('' if not _surf else ' ' + '; '.join(_surf[:3])))
    except Exception as e:
        lines.append(f'✗ stale-data scan error: {str(e)[:120]}')
    try:
        import pressure as _pressure
        _latest = _pressure.latest()
        if _latest:
            _fail = [c['name'] for c in _latest['checks'] if not c['ok']]
            lines.append(
                f"{'✓' if not _fail else '✗'} pressure suite "
                f"{_latest['passed']}/{_latest['total']} PASS "
                f"at {_latest['at']}"
                + (f" FAILURES: {', '.join(_fail)}" if _fail else ''))
        else:
            lines.append('– pressure suite: no run recorded yet')
    except Exception as e:
        lines.append(f'✗ pressure suite error: {str(e)[:120]}')
    try:
        import selfmaintain as _sm
        _latest_sm = _sm.latest()
        if _latest_sm:
            lines.append(
                f"{'✓' if _latest_sm['ok'] else '✗'} self-maintenance "
                f"{'healthy' if _latest_sm['ok'] else 'FAILURES: ' + '; '.join(_latest_sm['failures'][:2])} "
                f"at {_latest_sm['at']}")
        else:
            lines.append('– self-maintenance: no pass recorded yet')
    except Exception as e:
        lines.append(f'✗ self-maintenance error: {str(e)[:120]}')
    disk = _shutil.disk_usage(str(Path.home()))
    lines.append(f'✓ disk {disk.free // 2**30} GiB free / {disk.total // 2**30} GiB')
    gpu = 'not detected'
    exe = _shutil.which('nvidia-smi')
    if exe:
        try:
            r = subprocess.run([exe, '--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total',
                                '--format=csv,noheader'], capture_output=True, text=True, timeout=5)
            gpu = (r.stdout.strip().splitlines() or ['unknown'])[0] if r.returncode == 0 else 'nvidia-smi error'
        except (OSError, subprocess.TimeoutExpired):
            gpu = 'nvidia-smi timeout'
    lines.append(f'{"✓" if gpu != "not detected" else "–"} GPU {gpu}')
    voice = [n for n, mods in (('whisper', ('faster_whisper',)), ('kokoro', ('kokoro_onnx',)), ('piper', ('piper_tts', 'piper')))
             if any(importlib.util.find_spec(m) for m in mods)]
    try:
        import voice as _v
        if _v._voice_ready('qwen'):
            voice.insert(0, 'qwen-tts clone')
    except Exception:
        pass
    lines.append(f"{'✓' if voice else '–'} voice {', '.join(voice) or 'not installed'}"
                 f", mic {'arecord' if _shutil.which('arecord') else 'missing'}")
    browser = bool(importlib.util.find_spec('playwright'))
    profile = _EVO_BASE / 'data' / 'browser-profile'
    lines.append(f"{'✓' if browser else '–'} browser playwright {'ready' if browser else 'missing'}"
                 f", profile {'exists' if profile.is_dir() else 'new'}")
    sched = [i for i in _json_load(_sched_file()) if i.get('enabled')]
    goals = [i for i in _json_load(_goals_file()) if i.get('status') == 'active']
    lines.append(f'✓ schedules {len(sched)} active, goals {len(goals)} active, skills '
                 f"{len(list(_skills_dir().glob('*.md'))) if _skills_dir().is_dir() else 0}")
    try:
        import plugins as _pl, cache as _cache
        _bt = ('bluetoothctl ready' if _shutil.which('bluetoothctl') else 'no bluetoothctl') + ', ' + ('nmcli wifi ready' if _shutil.which('nmcli') else 'no nmcli')
        _ocr = 'tesseract OCR' if _shutil.which('tesseract') else 'no OCR'
        _tok = bool(os.environ.get('EVO_API_TOKEN'))
        if not _tok:
            try:
                from memory import get_credential as _gc
                _tok = bool(_gc('EVO_API_TOKEN'))
            except Exception:
                _tok = False
        lines.append(f"✓ learn/evals-gate/traces/resume/sandbox/semantic-memory/vision/cache ready, {_pl.listing().splitlines()[0]}, "
                     f"{_cache.stats()} {_bt}, {_ocr}, web login {'ready' if (_tok or (_EVO_BASE / 'data' / 'web-auth.json').is_file()) else 'not set (evo --web-password)'}")
    except Exception as e:
        lines.append(f'– learn/evals/vision/cache/plugins: {str(e)[:100]}')
    try:
        from importlib.metadata import version as _ver
        _pip = _ver('pip')
    except Exception:
        _pip = 'unknown'
    lines.append(f'✓ python {_sys.version.split()[0]} pip {_pip} on {_pf.system()} {_pf.machine()}'
                 ' — latest stable Python/pips rule: check + update safe pips, hold only for missing wheels')
    return redact('\n'.join(lines))
