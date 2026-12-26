#!/usr/bin/env python3
"""EVOCODE terminal entry point, no third-party dependencies."""
import argparse
import os
from pathlib import Path
import signal
import sys

from commands import (BASE, load_env, safe, split_pasted, _asked_for_code, _CodeCollapser,
                      _collapse_code, _next_caretaker_file, _summarize_result, _tool_summary)
load_env()

from brain import Agent, Cancelled
from frontend import banner, connection, render_markdown, tint
import voice as _voice
from security import make_approve

def main():
    parser = argparse.ArgumentParser(description='EVOCODE — your local shell agent')
    parser.add_argument('prompt', nargs='*', help='Optional single task; omit for interactive chat')
    parser.add_argument('-C', '--workspace', default=os.getcwd())
    parser.add_argument('--memory', default=str(BASE / 'MEMORY.md'))
    parser.add_argument('--model', default=None, help='Model name at the endpoint (default: $EVO_MODEL or evo)')
    parser.add_argument('--base-url', default=None, help='OpenAI-compatible base URL (default: $EVO_BASE_URL)')
    parser.add_argument('--api-key-env', default=None, help='Env var holding the API key (default: EVO_API_KEY)')
    parser.add_argument('--system', action='store_true', help='Print a live system overview without using the model')
    parser.add_argument('--connect', metavar='SERVICE', help='Guided connect in EVO headed browser (facebook, messenger, gmail, github, ...). You log in yourself; password/2FA never seen or stored.')
    parser.add_argument('--sync-app', action='store_true', help='Sync app/www/index.html from website/index.html (single source) and verify hashes')
    parser.add_argument('--signup', metavar='SERVICE', help='Guided account creation in EVO headed browser (e.g. --signup gmail [--username name]). Pauses for you to enter password/phone.')
    parser.add_argument('--username', default='', help='Username for --signup')
    parser.add_argument('--verbose', action='store_true', help='Show full tool output and code (default: quiet summaries; EVO_VERBOSE=1 also works)')
    parser.add_argument('--yes', action='store_true', help='Auto-approve tool actions (hard stops still block). Needed for non-interactive runs that write.')
    parser.add_argument('--store-credential', metavar='NAME', help='Store a connector credential encrypted (value read hidden, never printed)')
    parser.add_argument('--list-credentials', action='store_true', help='List stored credential names (never values)')
    parser.add_argument('--delete-credential', metavar='NAME', help='Delete a stored credential')
    parser.add_argument('--run-due', action='store_true', help='Run due scheduled tasks once and exit (for cron/systemd)')
    parser.add_argument('--daemon', action='store_true', help='Run background daemon: queued background tasks + due schedules, forever (single instance)')
    parser.add_argument('--daemon-once', action='store_true', help='Run queued background tasks + due schedules once and exit')
    parser.add_argument('--install-daemon', action='store_true', help='Install/enable systemd user service for evo --daemon')
    parser.add_argument('--caretaker', action='store_true', help='Run caretaker audit once (dry-run unless --yes fixes safe issues)')
    parser.add_argument('--voice', nargs='*', metavar='CMD', help='Voice picker: --voice list | pick <name> | sample [name] | pitch <x> | speed <x>')
    parser.add_argument('--doctor', action='store_true', help='Print EVO self-check (model/memory/tools/connectors/disk/GPU/voice/browser) and exit')
    parser.add_argument('--api', nargs='?', const=8765, type=int, metavar='PORT', help='Serve EVO web chat + API for your phone (token auth, tailnet/local only; default port 8765)')
    parser.add_argument('--web-password', action='store_true', help='Set your EVO web login password (prompted hidden, stored only as salted hash)')
    parser.add_argument('--install-api', action='store_true', help='Install systemd user service for evo --api (for nginx/evonation.net)')
    args = parser.parse_args()
    if args.sync_app:
        import hashlib, shutil
        src = BASE / 'website' / 'index.html'
        dst = BASE / 'app' / 'www' / 'index.html'
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        same = (hashlib.sha256(src.read_bytes()).hexdigest()
                == hashlib.sha256(dst.read_bytes()).hexdigest())
        print('app/www synced from website/index.html, hashes '
              + ('match.' if same else 'MISMATCH.'))
        return 0 if same else 1
    if args.voice is not None:
        try:
            out = _voice._voice_command(' '.join(args.voice) or 'list')
            print(out or 'Usage: evo --voice list|pick <name>|sample [name]|pitch <x>|speed <x>')
            return 0 if out else 1
        except Exception as e:
            print('Voice error: ' + str(e)[:300], file=sys.stderr); return 1
    if args.connect:
        service = args.connect.strip().lower()
        import browser as _cb
        if service not in _cb._CONNECT_URLS:
            print('Guided connect: evo --connect '
                  + '|'.join(_cb._CONNECT_URLS)); return 1
        os.environ['EVO_BROWSER_HEADED'] = '1'
        import browser as _tools
        try:
            result = _tools.browser_connect(service, announce=print)
            print(result)
            return 0 if result.startswith('✓') else 1
        except KeyboardInterrupt:
            print('Connect cancelled.'); return 130
        except Exception as e:
            print('Connect error: ' + ' '.join(str(e).split())[:300], file=sys.stderr); return 1
        finally:
            _tools.browser_close()
    if args.signup:
        if args.signup.lower() != 'gmail':
            print('Only gmail signup is guided right now.'); return 1
        os.environ['EVO_BROWSER_HEADED'] = '1'
        import browser as _tools
        try:
            print(_tools.browser_signup_gmail(username=args.username))
            input('Press Enter here when signup is finished (browser stays open until then)… ')
            import getpass
            import memory as encryption
            addr = input('EVO email address created (blank to skip wiring): ').strip()
            if addr:
                encryption.store_credential('EVO_EMAIL', addr)
                pw = getpass.getpass('App password for EVO email (hidden, stored encrypted; blank to skip): ')
                if pw:
                    encryption.store_credential('EVO_EMAIL_PASSWORD', pw)
                print('Email wired: ' + addr + '. Try email_inbox in EVO.')
            _tools.browser_close()
        except Exception as e:
            print('Signup error: ' + ' '.join(str(e).split())[:300], file=sys.stderr); return 1
        return 0
    if args.store_credential or args.list_credentials or args.delete_credential:
        import memory as encryption
        try:
            if args.list_credentials:
                names = encryption.list_credentials()
                print('Stored credentials: ' + (', '.join(names) or 'none'))
            elif args.delete_credential:
                print('Deleted.' if encryption.delete_credential(args.delete_credential) else 'No such credential.')
            else:
                import getpass
                value = getpass.getpass(f'Value for {args.store_credential} (hidden): ')
                encryption.store_credential(args.store_credential, value)
                print(f'Stored {args.store_credential} encrypted.')
        except (ValueError, OSError) as e:
            print('Error: ' + str(e), file=sys.stderr); return 1
        return 0
    if not Path(args.workspace).is_dir():
        parser.error(f'workspace is not a directory: {args.workspace}')
    if args.web_password:
        import getpass
        import api as _api
        first = getpass.getpass('New EVO web password (hidden): ')
        if first != getpass.getpass('Again: '):
            print('Passwords did not match.'); return 1
        print(_api.set_password(first))
        return 0
    if args.install_api:
        import api as _api
        unit_dir = Path.home() / '.config' / 'systemd' / 'user'
        unit_dir.mkdir(parents=True, exist_ok=True)
        unit = unit_dir / 'evo-api.service'
        unit.write_text('[Unit]\nDescription=EVO web chat API\nAfter=network.target\n\n'
                        '[Service]\nWorkingDirectory=' + str(BASE) + '\n'
                        'Environment=EVO_API_BIND=127.0.0.1\n'
                        'ExecStart=' + sys.executable + ' ' + str(BASE / 'shell.py') + ' --api 8765\n'
                        'Restart=on-failure\nRestartSec=30\n\n'
                        '[Install]\nWantedBy=default.target\n', encoding='utf-8')
        import subprocess as _sp
        _sp.run(['systemctl', '--user', 'daemon-reload'], check=False)
        _sp.run(['systemctl', '--user', 'enable', 'evo-api.service'], check=False)
        if _api.has_password() or os.environ.get('EVO_API_TOKEN'):
            _sp.run(['systemctl', '--user', 'restart', 'evo-api.service'], check=False)
            print('EVO API service installed and started.')
        else:
            print('EVO API service installed (not started: set evo --web-password first, then systemctl --user start evo-api).')
        return 0
    if args.api is not None:
        import api as _api
        def _api_factory(approve, emit, role='owner', invite=''):
            if role == 'guest':
                import api as _api2
                ws = _api2.guest_workspace(invite)
                return Agent(ws, approve, emit, model=args.model,
                             memory_path=ws / 'MEMORY.md',
                             base_url=args.base_url, guest=True)
            return Agent(args.workspace, approve, emit, model=args.model,
                         memory_path=args.memory, base_url=args.base_url)
        print(_api.serve(_api_factory, port=args.api, workspace=args.workspace))
        return 0
    MAX_DISPLAY = 60

    def _truncate(text):
        lines = text.splitlines()
        if len(lines) > MAX_DISPLAY:
            return '\n'.join(lines[:MAX_DISPLAY]) + f'\n... ({len(lines)} lines total, showing first {MAX_DISPLAY})'
        return text

    verbose = [bool(args.verbose or os.environ.get('EVO_VERBOSE') == '1')]
    show_code = [False]
    reply_started = [False]
    reply_text: list[str] = []
    last_tool: list = [('', {})]
    collapser = [_CodeCollapser()]
    flushed = [0]
    final_shown = [False]
    _spin = {'stop': None, 'thread': None}
    def _spin_stop():
        if _spin['stop'] is not None:
            _spin['stop'].set()
            _spin['thread'].join(timeout=1)
            _spin['stop'] = _spin['thread'] = None
            print('\r\033[2K', end='', flush=True)
    def _spin_start(label='thinking'):
        if _spin['stop'] is not None or not sys.stdout.isatty():
            return
        import threading
        stop = threading.Event()
        def spin():
            frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
            i = 0
            while not stop.wait(.09):
                print('\r  ' + tint(frames[i % len(frames)], '38;2;201;162;39') + ' ' + label + '…',
                      end='', flush=True)
                i += 1
        _spin['stop'] = stop
        _spin['thread'] = threading.Thread(target=spin, daemon=True)
        _spin['thread'].start()
    def _flush_reply():
        tail = collapser[0].flush()
        if verbose[0]:
            if tail:
                if not reply_started[0]:
                    print(chr(10) + 'EVO › ', end='', flush=True)
                    reply_started[0] = True
                print(safe(tail), end='', flush=True)
            return
        # Round 12: reply_text is every streamed token, including
        # drafts the reply guard rejected and retried - printing it
        # shipped three glued attempts and bypassed clean_reply.
        # Print only the cleaned final assistant message, once.
        if final_shown[0]:
            reply_text.clear(); flushed[0] = 0
            reply_started[0] = False
            return ''
        _final = [str(m.get('content', '')) for m in agent.messages
                  if m.get('role') == 'assistant' and m.get('content')]
        text = _final[-1] if _final else ''.join(reply_text[flushed[0]:])
        flushed[0] = len(reply_text)
        if text.strip():
            print(chr(10) + 'EVO › ' + render_markdown(safe(_collapse_code(text, show_code[0]))), flush=True)
        reply_started[0] = False
        return text
    def emit(kind, value):
        if kind != 'status':
            _spin_stop()
        if kind == 'token':
            reply_text.append(str(value))
            if not verbose[0]:
                return  # quiet: Working spinner only, rendered reply at the end
            text = safe(value)
            if text:
                if not reply_started[0]:
                    print(('\r\033[2K' if sys.stdout.isatty() and not verbose[0] else '')
                          + chr(10) + 'EVO › ', end='', flush=True)
                    reply_started[0] = True
                print(text, end='', flush=True)
        elif kind == 'tool':
            if verbose[0]:
                _flush_reply()
            else:
                reply_text.clear(); flushed[0] = 0  # interim narration: drop
            reply_started[0] = False
            last_tool[0] = (value['name'], value.get('arguments') or {})
            if verbose[0]:
                print('\n→ ' + safe(value['name']) + safe(_tool_summary(*last_tool[0])), flush=True)
            elif sys.stdout.isatty():
                _spin_start('Working')
        elif kind == 'result':
            if verbose[0]:
                print(_truncate(safe(value)), flush=True)
            elif sys.stdout.isatty():
                _spin_start('Working')  # quiet: Working only, outcome at end
        elif kind == 'notice':
            if verbose[0]:
                _flush_reply()
                print('\n' + _truncate(safe(value)), flush=True)
            elif sys.stdout.isatty():
                _spin_start('Working')  # quiet: no narration/handoff lines
        elif kind == 'final':
            if final_shown[0]:
                return  # already printed this turn
            _spin_stop()
            final_shown[0] = True
            reply_text.clear(); flushed[0] = 0
            print('\nEVO › ' + render_markdown(
                safe(_collapse_code(str(value), show_code[0]))), flush=True)
        elif kind == 'status':
            _spin_start('Working')

    _base_approve = make_approve(args.yes)
    def approve(name, values):
        _spin_stop()  # spinner must never garble the approval prompt
        try:
            ok = _base_approve(name, values)
            approve.last_denial_kind = getattr(_base_approve, 'last_denial_kind', '')
            return ok
        finally:
            try:
                busy = _busy[0]
            except Exception:
                busy = False
            if busy and sys.stdout.isatty():
                _spin_start('Working')
    approve.last_denial_kind = ''
    approve.auto_yes = bool(args.yes)
    approve.scope = getattr(_base_approve, 'scope', 'prompt')

    if args.base_url:
        os.environ['EVO_BASE_URL'] = args.base_url
    if args.model:
        os.environ['EVO_MODEL'] = args.model
    if args.api_key_env:
        os.environ['EVO_API_KEY_ENV'] = args.api_key_env
    agent = Agent(args.workspace, approve, emit, model=args.model, memory_path=args.memory,
                  base_url=args.base_url)
    if args.doctor:
        import system as _system
        print(safe(_system.doctor(agent)))
        return 0
    if args.caretaker:
        from orchestrator import Caretaker
        print(safe(Caretaker(agent).run(dry_run=not args.yes)))
        return 0
    def _run_scheduled(prompt):
        # Scheduled work: own agent, writes denied unless --yes/EVO_AUTO_APPROVE.
        child = Agent(args.workspace, make_approve(args.yes), lambda kind, value: None,
                      model=args.model, memory_path=args.memory, base_url=args.base_url)
        child.run(prompt)
        final = [m.get('content', '') for m in child.messages
                 if m.get('role') == 'assistant' and m.get('content')]
        return final[-1] if final else '(no result)'
    if args.run_due:
        import plans as _tools
        lines = _tools.run_due_schedules(_run_scheduled)
        print('\n'.join(lines) if lines else 'No schedules due.')
        return 0
    if args.install_daemon:
        import plans as _plans
        return _plans.install_daemon(BASE)
    if args.daemon or args.daemon_once:
        import plans as _plans
        return _plans.run_daemon(args, agent, _run_scheduled, safe)
    _busy = [False]
    if not args.prompt:
        import threading as _threading
        def _scheduler_loop():
            import plans as _tools
            while True:
                _threading.Event().wait(15)
                if _busy[0]:
                    continue
                try:
                    _tools.run_due_schedules(
                        _run_scheduled,
                        emit=lambda line: print('\n' + safe(line) + '\nBat › ', end='', flush=True))
                except Exception:
                    pass  # scheduler must never crash the shell
        _threading.Thread(target=_scheduler_loop, daemon=True, name='evo-scheduler').start()
    if args.system:
        print(safe(agent.system_info()))
        return 0
    banner()
    connected, status = connection(args.model)
    if not connected:
        print(tint('\n  NOT READY — Check the model endpoint before sending a task.\n', '1;33'))
    agent.messages = []
    try:  # caretaker left a note since last startup?
        _note = BASE / 'notes' / 'caretaker.md'
        _seen = BASE / 'data' / 'caretaker.seen'
        if _note.is_file() and (not _seen.is_file() or _note.stat().st_mtime > _seen.stat().st_mtime):
            _last = [l for l in _note.read_text(encoding='utf-8', errors='replace').splitlines() if l.startswith('## Caretaker')]
            print('  🧹 caretaker ran — note left in notes/caretaker.md' + (f' ({_last[-1][3:]})' if _last else ''))
            _seen.parent.mkdir(parents=True, exist_ok=True); _seen.write_text('seen')
    except OSError:
        pass
    initial = list(agent.messages)
    def interrupt(signum, frame):
        agent.cancel.set()
    # Bracketed paste ON: pasted chat text arrives as one message.
    # split_pasted queues slash-command lines separately; queued
    # inputs run only after EVO finishes answering the current one.
    try:
        import readline
        readline.parse_and_bind('set enable-bracketed-paste on')
    except Exception:
        pass
    pending: list = []
    while True:
        try:
            if args.prompt:
                prompt = ' '.join(args.prompt)
            elif pending:
                prompt = pending.pop(0)
                print('\nBat › ' + prompt.splitlines()[0][:80]
                      + (f'  [{len(pending)} queued]' if pending else ''), flush=True)
            else:
                parts = split_pasted(input('\nBat › '))
                if not parts:
                    continue
                prompt, pending = parts[0], parts[1:] + pending
                if pending:
                    print(f'  [{len(pending)} queued — runs after this answer]', flush=True)
        except (EOFError, KeyboardInterrupt):
            print(); return 0
        if not prompt:
            continue
        if prompt in ('/exit', '/quit'):
            return 0
        if prompt == '/doctor':
            import system as _system
            print(safe(_system.doctor(agent))); continue
        if prompt.startswith('/verify'):
            arg = prompt[len('/verify'):].strip()
            if arg == 'off':
                agent.verify_enabled = False; print('Auto-verify OFF.')
            elif arg == 'on':
                agent.verify_enabled = True; print('Auto-verify ON (syntax' + (f" + `{agent.verify_cmd}`" if agent.verify_cmd else '') + ').')
            elif arg:
                agent.verify_cmd = arg; agent.verify_enabled = True
                print(f'Verify command set: `{arg}` (approval-gated after code edits).')
            else:
                print('Auto-verify ' + ('ON' if agent.verify_enabled else 'OFF') +
                      (f", command `{agent.verify_cmd}`" if agent.verify_cmd else ', syntax only') +
                      '. /verify <cmd> | on | off')
            continue
        if prompt in ('/goals', '/schedules', '/skills'):
            import plans as _tools
            print(safe({'/goals': _tools.goal_list, '/schedules': _tools.schedule_list,
                        '/skills': _tools.skill_list}[prompt]())); continue
        if prompt == '/system':
            print(safe(agent.system_info())); continue
        if prompt == '/memory':
            print(safe(agent.read_memory())); continue
        if prompt == '/clear':
            agent.messages = list(initial); print('Conversation cleared; persistent memory retained.'); continue
        if prompt.startswith('/caretaker'):
            target = prompt[len('/caretaker'):].strip()
            if not target:
                # Rotation mode: pick next file, review, log
                file_path, status = _next_caretaker_file()
                if file_path is None:
                    print('Caretaker: ' + status); continue
                print(f'Caretaker rotation: {status}')
                prompt = (
                    f'Caretaker pass on {file_path}. Read the file first (in slices if big). '
                    'List every real issue you find with line numbers: bugs, dead code, '
                    'structure, spelling, punctuation, simplification with same output. '
                    'Rank worst first. Do NOT edit anything yet. End by proposing the '
                    'single safest fix and asking me to approve it. If the file is clean, '
                    'say so plainly. Never invent issues. '
                    'After completing the review, update the caretaker log entry for this file '
                    'with the actual findings count.')
            else:
                prompt = (
                    f'Caretaker pass on {target}. Read the file first (in slices if big). '
                    'List every real issue you find with line numbers: bugs, dead code, '
                    'structure, spelling, punctuation, simplification with same output. '
                    'Rank worst first. Do NOT edit anything yet. End by proposing the '
                    'single safest fix and asking me to approve it. If the file is clean, '
                    'say so plainly. Never invent issues.')
        if prompt == '/vpn' or prompt.startswith('/vpn '):
            import vpn as _vpn
            try:
                print(_vpn.command(prompt[len('/vpn'):].strip()))
            except Exception as e:
                print('VPN error: ' + str(e)[:300])
            continue
        if prompt == '/browser' or prompt.startswith('/browser '):
            import browser as _browser
            arg = prompt[len('/browser'):].strip().lower() or 'status'
            try:
                if arg.startswith('tor'):
                    print(_browser.browser_privacy(arg))
                elif arg == 'whereami':
                    print(_browser.browser_run('browser_whereami', {}, args.workspace))
                elif arg == 'tabs':
                    print(_browser.browser_run('browser_tabs', {}, args.workspace))
                else:
                    print(_browser.browser_mode(arg))
            except Exception as e:
                print('Browser error: ' + str(e)[:300])
            continue
        if prompt.startswith('/connect'):
            print('Run from shell: evo --connect facebook  (or messenger) — opens EVO headed browser, you log in yourself')
            continue
        if prompt.startswith('/signup'):
            print('Run from shell: evo --signup gmail --username <name>  (opens EVO headed browser, pauses for your password/phone)')
            continue
        if prompt in ('/verbose', '/verbose on', '/verbose off', '/verbose status', '/quiet'):
            if prompt.endswith('status'):
                print('Verbose ' + ('ON — full tool output and code.' if verbose[0] else 'OFF — quiet summaries. /verbose for full output.'))
            else:
                verbose[0] = prompt in ('/verbose', '/verbose on')
                print('Verbose ON — full tool output and code. /quiet to go back.' if verbose[0] else 'Quiet — summaries only. /verbose for full output.')
            continue
        if prompt.startswith('/voice ') and prompt.split()[1] in ('list', 'pick', 'sample', 'pitch', 'speed'):
            try:
                print(_voice._voice_command(prompt[len('/voice '):]))
            except Exception as e:
                print('Voice error: ' + str(e)[:300])
            continue
        if prompt in ('/voice on', '/voice off', '/voice status'):
            if prompt.endswith('status'):
                print('Voice replies ' + ('ON' if _voice._voice_state['speak'] else 'OFF') +
                      '. /voice records; /voice list|pick|sample sets EVO voice.')
            else:
                _voice._voice_state['speak'] = prompt.endswith('on')
                print('Voice replies ' + ('ON — EVO will speak its answers.' if _voice._voice_state['speak'] else 'OFF.'))
            continue
        if prompt == '/voice wake':
            try:
                heard = _voice._voice_wake()
            except KeyboardInterrupt:
                print('Wake mode off.'); continue
            except Exception as e:
                print('Voice error: ' + str(e)[:300]); continue
            if not heard:
                print('Heard nothing — try again.'); continue
            print('Heard: ' + heard); prompt = heard
        if prompt == '/voice':
            try:
                heard = _voice._voice_record()
            except Exception as e:
                print('Voice error: ' + str(e)[:300]); continue
            if not heard:
                print('Heard nothing — try again closer to the mic.'); continue
            print('Heard: ' + heard)
            prompt = heard
        if prompt == '/remember':
            print('Usage: /remember NOTE'); continue
        if not connected and not prompt.startswith('/remember '):
            if args.prompt:
                return 1  # NOT READY already shown above
            print('NOT READY — model is not connected; task not sent.')
            continue
        agent.cancel.clear()
        previous = signal.signal(signal.SIGINT, interrupt)
        failed = False
        try:
            if prompt.startswith('/remember '):
                print(_summarize_result('remember', {}, str(agent.execute('remember', {'note': prompt[len('/remember '):]}))) if not verbose[0] else safe(agent.execute('remember', {'note': prompt[len('/remember '):]})))
            else:
                reply_started[0] = False
                final_shown[0] = False
                reply_text.clear(); flushed[0] = 0
                show_code[0] = _asked_for_code(prompt)
                collapser[0] = _CodeCollapser(show=show_code[0])
                _busy[0] = True
                try:
                    agent.run(prompt)
                finally:
                    _busy[0] = False
                _spin_stop()
                _spoken = _flush_reply()
                if _voice._voice_state['speak'] and _spoken:
                    try:
                        _voice._voice_speak(_spoken)
                    except Exception as e:
                        print('\nVoice error: ' + str(e)[:300])
            print()
        except Cancelled:
            print('\nStopped. Completed actions remain in place.')
            failed = True
        except KeyboardInterrupt:
            print('\nStopped. Completed actions remain in place.')
            failed = True
        except OSError as e:
            print('\nError: model or network unreachable (' + safe(str(e)[:200]) + '). Check the endpoint, then retry.', file=sys.stderr)
            failed = True
        except Exception as e:
            if verbose[0]:
                import traceback; traceback.print_exc()
            print('\nError: ' + safe(' '.join(str(e).split())[:200]), file=sys.stderr)
            failed = True
        finally:
            _spin_stop()
            signal.signal(signal.SIGINT, previous)
        if args.prompt:
            return 1 if failed else 0

if __name__ == '__main__':
    sys.exit(main())
