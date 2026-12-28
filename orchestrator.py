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
from agent import live_agent_start, live_agent_update, live_emit, board_claim, board_release, board_post

class Orchestrator:
    """Plan -> split -> parallel task-named agents (max 4) -> synthesize.
    Retry each subtask once."""
    def __init__(self, agent):
        self.agent = agent

    def plan(self, task: str) -> list[str]:
        # Obvious multi-part tasks split deterministically: the
        # plan model round + synthesis round were most of the
        # latency. Keep the asker's own words and case (lowercasing
        # mangled names/code), split only on real separators or
        # (1)/(2) markers -- a full stop is not a subtask boundary
        # ("...colour. Keep it short." became a subtask, and the
        # children then answered an older task from context).
        marked = [x.strip(' .;') for x in re.split(
            r'\(\d+\)\s*', task) if len(x.strip(' .;')) > 3]
        if len(marked) >= 3:  # lead-in + at least two marked parts
            lead = marked[0].rstrip(':').strip()
            parts = [((lead + ': ') if lead and len(lead) < 60
                      else '') + x for x in marked[1:]]
            if 2 <= len(parts) <= 4:
                return parts
        parts = [x.strip() for x in re.split(
            r'(?:;|\band then\b|\n)', task)
            if len(x.strip()) > 8]
        seen, uniq = set(), []
        for x in parts:
            k = ' '.join(x.lower().split())
            if k not in seen:
                seen.add(k); uniq.append(x)
        if 2 <= len(uniq) <= 4:
            return uniq
        try:
            msg = self.agent.chat([
                {'role': 'system', 'content': 'You split a task into 2-4 independent subtasks that can run in parallel. Reply ONLY a JSON list of short subtask strings, keeping names and code exactly as written.'},
                {'role': 'user', 'content': task}], use_tools=False)
            text = msg.get('content', '')
            start, end = text.find('['), text.rfind(']')
            parts = json.loads(text[start:end + 1]) if start >= 0 and end > start else []
            seen, uniq = set(), []
            for x in parts:
                x = str(x).strip(); k = ' '.join(x.lower().split())
                if x and k not in seen:
                    seen.add(k); uniq.append(x)
            if len(uniq) >= 2:
                return uniq[:4]
        except Exception:
            pass
        return (uniq or [task])[:4]

    def _run_one(self, idx: int, subtask: str, task: str) -> str:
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
                # tools, never a saved/prompt answer.
                # No parent history, board chatter or memory dump:
                # feeding the conversation summary made children
                # answer an older task verbatim (stale
                # "background-ok" for a maths/colour ask,
                # 2026-12-28). The whole ask for orientation, the
                # subtask as the only job.
                child.run(f'You are Task Agent [{name}]. Do only '
                          f'your subtask below, to a high standard.\n'
                          f'Whole ask (orientation only): {task}\n'
                          f'Your subtask only: {subtask}\n'
                          + ('Guest sandbox: same guest workspace/memory only, no owner access. Plain short result; for work say what the check showed.'
                             if _guest else
                             'Plain short result for EVO to pass on; for work say what you changed and what the check showed. Do not do the other subtasks.'))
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
        self.agent.emit('notice', f'EVO: {len(subtasks)} Task Agents working…')
        results: dict[int, str] = {}
        slots = threading.BoundedSemaphore(4)
        def work(i, sub):
            with slots:
                results[i] = self._run_one(i, sub, task)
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
