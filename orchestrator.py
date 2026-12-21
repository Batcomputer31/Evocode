"""EVO: plan -> split -> parallel Task Agents -> synthesize.

Separate file by Bat's call — important enough to stand alone.
Imports Agent from brain; brain imports this lazily (no circular breakage).
"""
import datetime
import json
import re
import subprocess
import threading
from pathlib import Path

from brain import Agent, Cancelled
from agent import live_agent_start, live_agent_update, live_emit, summarize_messages, board_claim, board_release, board_post, board_read

class Orchestrator:
    """Plan -> split -> parallel task-named agents (max 4) -> synthesize.
    Retry each subtask once."""
    def __init__(self, agent):
        self.agent = agent

    def plan(self, task: str) -> list[str]:
        # Obvious multi-part tasks split deterministically: the
        # plan model round + synthesis round were most of the
        # 184s orchestrate outlier (round 47).
        _parts = [x.strip() for x in re.split(
            r'(?:;|\band then\b|\n|(?<=\.)\s+(?=[A-Z]))', task)
            if len(x.strip()) > 8]
        _parts = list(dict.fromkeys(
            ' '.join(x.lower().split()) for x in _parts))
        if 2 <= len(_parts) <= 4:
            return _parts
        try:
            msg = self.agent.chat([
                {'role': 'system', 'content': 'You split a task into 2-4 independent subtasks that can run in parallel. Reply ONLY a JSON list of short subtask strings.'},
                {'role': 'user', 'content': task}], use_tools=False)
            text = msg.get('content', '')
            start, end = text.find('['), text.rfind(']')
            parts = json.loads(text[start:end + 1]) if start >= 0 and end > start else []
            parts = list(dict.fromkeys(
                ' '.join(str(x).lower().split()) for x in parts
                if str(x).strip()))[:4]
            if len(parts) >= 2:
                return parts
        except Exception:
            pass
        parts = [s.strip() for s in re.split(r'(?:;|\band then\b|\n)', task) if len(s.strip()) > 8]
        parts = list(dict.fromkeys(' '.join(s.lower().split()) for s in parts))
        return (parts or [task])[:4]

    def _run_one(self, idx: int, subtask: str, context: str) -> str:
        name = '-'.join(re.findall(r'[A-Za-z0-9]+', subtask.lower())[:4]) or f'agent-{idx}'
        _guest = getattr(self.agent, 'guest', False)
        live_id = None if _guest else live_agent_start(name, subtask, source='evo', memory_path=self.agent.memory_path)
        if not _guest:
            board_claim(name, subtask); board_post(name, 'Starting: ' + subtask[:160])
        for attempt in (1, 2):
            try:
                from security import child_approve
                child = Agent(self.agent.workspace, child_approve(self.agent.approve),
                              (lambda k, v: None) if _guest else live_emit(live_id),
                              model=self.agent.model,
                              memory_path=self.agent.memory_path,
                              base_url=self.agent.base_url, api_key=self.agent.api_key,
                              depth=self.agent.depth + 1, guest=_guest)
                child.cancel = self.agent.cancel
                child.handoff_count = self.agent.handoff_count
                # Deterministic subtask (count/largest/status):
                # answer from live code on the subtask alone. The
                # wrapped child prompt defeated fast answers, so
                # children model-searched and counted a workspace
                # backup .py as a 34th module (round 48/49).
                if not _guest and not re.search(
                        r'\b(build|fix|write|edit|delete|send|'
                        r'create|install|publish)\b',
                        subtask, re.I):
                    try:
                        _fast = child._fast_answer(subtask)
                    except Exception:
                        _fast = None
                    if _fast:
                        if live_id:
                            live_agent_update(
                                live_id, status='done',
                                activity='Done.', result=_fast)
                        if not _guest:
                            board_post(name, 'Done: ' + _fast[:200])
                            board_release(name)
                        self.agent.emit('notice',
                                        f'✓ [{name}] done')
                        return f'[{name}] {_fast}'
                child.run(f'You are Task Agent [{name}]. One specific task, highest standard.\n'
                          f'Context handoff:\n{context}\n\n'
                          'Module count definition: top-level '
                          'evocode/*.py only, counted live as '
                          + str(len(list(Path(__file__).resolve()
                                         .parent.glob('*.py'))))
                          + '; files under workspace/, backups '
                          'and caches are not modules.\n'
                          f'Your subtask only:\n{subtask}\n' +
                          ('Guest sandbox: same guest workspace/memory only, no owner access. Outcome only, with proof.'
                           if _guest else
                           'You share EVO memory (same MEMORY.md); result/lessons save there, EVO synthesizes. '
                           'Coordinate via agent_board: read claims/messages, post findings for teammates, no overlap unless needed. '
                           'Teammates so far:\n' + board_read(name) + '\nOutcome only, with proof. Do not do other subtasks. '
                           'Your result goes back to EVO.'))
                final = [m.get('content', '') for m in child.messages
                         if m.get('role') == 'assistant' and m.get('content')]
                if final:
                    if live_id: live_agent_update(live_id, status='done', activity='Done.',
                                      result=final[-1])
                    if not _guest: board_post(name, 'Done: ' + final[-1][:200]); board_release(name)
                    self.agent.emit('notice', f'✓ [{name}] done')
                    return f'[{name}] {final[-1]}'
                raise RuntimeError('empty result')
            except Cancelled:
                if live_id: live_agent_update(live_id, status='stopped', activity='Stopped.',
                                  result='(agent stopped)')
                raise
            except Exception as e:
                if attempt == 2:
                    if live_id: live_agent_update(live_id, status='error',
                                      activity=f'Failed after retry: {e}',
                                      result=f'FAILED after retry: {e}')
                    return f'[{name}] FAILED after retry: {e}'
                if live_id: live_agent_update(live_id, activity='Retrying…')
                self.agent.emit('notice', f'↻ [{name}] retrying…')
        if live_id: live_agent_update(live_id, status='error', activity='Failed.', result='FAILED')
        return f'[{name}] FAILED'

    def run(self, task: str) -> str:
        task = str(task).strip()
        if not task:
            raise ValueError('orchestrate task must not be empty')
        if self.agent.depth >= 2:
            return 'Denied: Task Agent depth limit (2) reached.'
        subtasks = self.plan(task)
        context = summarize_messages(self.agent.messages, limit_chars=3000)
        self.agent.emit('notice', f'EVO: {len(subtasks)} Task Agents working…')
        results: dict[int, str] = {}
        slots = threading.BoundedSemaphore(4)
        def work(i, sub):
            with slots:
                results[i] = self._run_one(i, sub, context)
        threads = [threading.Thread(target=work, args=(i, s), daemon=True)
                   for i, s in enumerate(subtasks)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=900)
        merged = '\n\n'.join(results.get(i, f'[subtask {i}] still running/timed out')
                              for i in range(len(subtasks)))
        # Short clean results ship verbatim numbered: a synthesis
        # model round adds ~20s and can only distort exact facts.
        if len(merged) <= 4000 and 'FAILED' not in merged \
                and 'timed out' not in merged:
            return '\n'.join(
                f'{i + 1}. {results[i]}' for i in range(len(subtasks)))
        try:
            msg = self.agent.chat([
                {'role': 'system', 'content': 'You are EVO. Overview/synthesis of Task Agent results for Bat: one short outcome, every concrete fact/proof, flag failures, no code dumps, no extra labels.'},
                {'role': 'user', 'content': f'Task: {task}\n\nAgent results:\n{merged[:12000]}'}],
                use_tools=False)
            if msg.get('content'):
                return msg['content']
        except Exception:
            pass
        return merged


class Caretaker:
    """Background caretaker: audit evocode, fix safe issues only, verify,
    commit, leave a note. Dry-run reports without editing."""
    FILES = ["shell.py", "commands.py", "brain.py", "memory.py", "system.py", "files.py", "plans.py", "security.py", "browser.py", "voice.py", "connectors.py", "markets.py", "agent.py", "orchestrator.py", "frontend.py"]
    def __init__(self, agent, base=None):
        self.agent = agent
        self.base = Path(base) if base else Path(__file__).resolve().parent

    def audit(self) -> list[str]:
        findings = []
        for name in self.FILES:
            f = self.base / name
            if not f.is_file():
                findings.append(f'{name}: MISSING'); continue
            text = f.read_text(encoding='utf-8', errors='replace')
            try:
                compile(text, name, 'exec')
            except SyntaxError as e:
                findings.append(f'{name}:{e.lineno} syntax error {e.msg}')
            if '\t' in text:
                findings.append(f'{name}: tab characters present')
            trailing = sum(1 for l in text.splitlines() if l.rstrip() != l)
            if trailing:
                findings.append(f'{name}: {trailing} lines trailing whitespace')
            if len(text.splitlines()) > 2000:
                findings.append(f'{name}: {len(text.splitlines())} lines (large)')
        if self.base != Path(__file__).resolve().parent:
            return findings  # duplicate-tool check only valid for real evocode
        try:
            import brain
            names = [t['function']['name'] for t in brain.TOOLS]
            dupes = sorted({n for n in names if names.count(n) > 1})
            if dupes:
                findings.append('duplicate tools: ' + ', '.join(dupes))
        except Exception as e:
            findings.append(f'brain import error: {e}')
        return findings

    @staticmethod
    def _safe_fix(text: str) -> str:
        """Deterministic safe repairs only. A syntax repair is accepted
        only if the whole file then compiles; otherwise text is returned
        unchanged apart from whitespace cleanup on compiling files."""
        lines = []
        for line in text.splitlines():
            stripped = line.lstrip('\t')
            lines.append('    ' * (len(line) - len(stripped)) + stripped.rstrip())
        cleaned = '\n'.join(lines) + '\n'
        try:
            compile(cleaned, 'x', 'exec'); return cleaned
        except SyntaxError:
            pass
        candidate = cleaned.translate(str.maketrans(
            {'\u201c': '"', '\u201d': '"', '\u2018': "'", '\u2019': "'"}))
        for _ in range(8):  # add missing ':' to block headers, one at a time
            try:
                compile(candidate, 'x', 'exec'); return candidate
            except SyntaxError as e:
                ls = candidate.splitlines()
                if not e.lineno or e.lineno > len(ls):
                    break
                line = ls[e.lineno - 1]
                if (re.match(r'\s*(def|class|if|elif|else|for|while|try|except|finally|with)\b', line)
                        and not line.rstrip().endswith((':', '\\', ',', '('))):
                    ls[e.lineno - 1] = line.rstrip() + ':'
                    candidate = '\n'.join(ls) + '\n'
                else:
                    break
        try:
            compile(candidate, 'x', 'exec'); return candidate
        except SyntaxError:
            return text  # cannot safely fix: leave the file untouched

    def run(self, dry_run: bool = True) -> str:
        findings = self.audit()
        stamp = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        fixed = []
        if not dry_run and findings:
            for name in self.FILES:
                f = self.base / name
                if not f.is_file():
                    continue
                text = f.read_text(encoding='utf-8', errors='replace')
                cleaned = self._safe_fix(text)
                if cleaned != text:
                    f.write_text(cleaned, encoding='utf-8'); fixed.append(name)
            # verify everything compiles before committing anything
            ok = True
            for name in self.FILES:
                f = self.base / name
                if not f.is_file():
                    continue
                try:
                    compile(f.read_text(encoding='utf-8'), name, 'exec')
                except Exception:
                    ok = False
            if ok and fixed and (self.base / '.git').exists():
                try:
                    subprocess.run(['git', 'add', '--', *fixed], cwd=self.base, timeout=30, check=True)
                    subprocess.run(['git', 'commit', '-m', 'Caretaker: safe fixes', '--', *fixed],
                                   cwd=self.base, timeout=30, check=True,
                                   capture_output=True, text=True)
                except Exception:
                    fixed.append('(commit failed — left in working tree)')
        note = (f'\n## Caretaker {stamp} ({"dry-run" if dry_run else "fix-safe"})\n'
                + ('\n'.join('- ' + f for f in findings) if findings else '- clean: no findings')
                + (f'\n- fixed: {", ".join(fixed)}' if fixed else '') + '\n')
        try:
            notes = self.base / 'notes'; notes.mkdir(exist_ok=True)
            with (notes / 'caretaker.md').open('a', encoding='utf-8') as f:
                f.write(note)
        except OSError:
            pass
        try:
            import system
            system.notify({'title': 'EVO caretaker',
                          'body': f'{len(findings)} finding(s), fixed {len(fixed)}. Note in notes/caretaker.md'})
        except Exception:
            pass
        return (f'Caretaker {"dry-run" if dry_run else "pass"}: '
                f'{len(findings)} finding(s)' + (': ' + '; '.join(findings[:8]) if findings else ' — clean')
                + (f'; fixed {", ".join(fixed)}' if fixed else '')
                + '. Note left in notes/caretaker.md.')
