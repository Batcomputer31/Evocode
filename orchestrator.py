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
                child.run(f'You are Task Agent [{name}]. One specific task, highest standard.\n'
                          f'Context handoff:\n{context}\n\nYour subtask only:\n{subtask}\n' +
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


class Council:
    """Lean multi-agent council that actually finishes.

    Audit fix: members are NOT full tool agents. Full children queued
    behind the one-model lock with 13k-token prompts and a 900s join,
    so a council could stall for a quarter hour and guests were
    denied outright. Now: three lean no-tool model members
    (advocate / skeptic / pragmatist, capped output) run in parallel
    threads, one deterministic evidence clerk (no model) extracts the
    facts/citations actually supplied, then one synthesis call keeps
    disagreement visible. No member can call tools, read files, or
    escape a guest sandbox; the only inputs are the question and a
    short conversation summary. Hard deadline with partial-result
    synthesis; deterministic fallback if synthesis fails.
    """
    ANGLES = [
        ('Advocate', 'Argue FOR the proposition, or the first named option '
         'in an either/or question, as strongly as honestly '
         'possible. Give the best reasons and conditions where '
         'it wins. Do not agree with the other side.'),
        ('Skeptic', 'Argue AGAINST the proposition, or for the second named '
         'option. Find risks, failure modes, hidden '
         'costs, and what would prove the idea wrong.'),
        ('Pragmatist', 'Argue the simplest practical path that works '
         'today with what is already available.'),
    ]
    DEADLINE_S = 240

    def __init__(self, agent):
        self.agent = agent

    @staticmethod
    def _evidence(question: str, context: str) -> str:
        """Deterministic clerk: only facts/citations actually supplied."""
        blob = question + '\n' + context
        urls = sorted(set(re.findall(r'https?://[^\s)\]]+', blob)))[:8]
        numbers = sorted({n.strip().rstrip(',')
                          for n in re.findall(
            r'\$\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s*'
            r'(?:%|GB|MB|hours?|days?|minutes?|seconds?|NZD|USD)\b',
            blob)})[:12]
        lines = ['Evidence clerk (deterministic, no model):']
        lines.append('Citations supplied: ' + (', '.join(urls) if urls
                     else 'none — treat factual claims as unverified, '
                          'do not invent sources'))
        lines.append('Numbers supplied: ' + (', '.join(numbers)
                     if numbers else 'none'))
        return '\n'.join(lines)

    def _member(self, name: str, angle: str, question: str,
                context: str) -> str:
        who = getattr(self.agent, 'call_them', 'Bat') or 'Bat'
        guest = getattr(self.agent, 'guest', False)
        scope = ('You are advising a guest in their own sandbox; '
                 'never claim owner access or owner data.'
                 if guest else f'You are advising {who}, the owner.')
        msg = self.agent.chat([
            {'role': 'system', 'content':
             f'You are the {name} on a council. {angle} {scope} '
             'No tools. Never invent citations, URLs, prices or facts; '
             'label assumptions. Reply in at most 5 short numbered '
             'points: position, strongest reason, biggest risk or '
             'condition, what evidence would change your mind.'},
            {'role': 'user', 'content':
             f'Question: {question}\n\nContext supplied:\n{context}'}],
            use_tools=False, max_tokens_cap=260)
        text = str(msg.get('content') or '').strip()
        if not text:
            raise RuntimeError('empty member reply')
        return text[:2400]

    def run(self, question: str) -> str:
        import time
        question = ' '.join(str(question or '').split())[:2000]
        if not question:
            raise ValueError('council question must not be empty')
        if getattr(self.agent, 'depth', 0) >= 2:
            return 'Denied: council depth limit (2) reached.'
        context = summarize_messages(self.agent.messages,
                                     limit_chars=1500)
        # Evidence clerk: question only. Chat history polluted it
        # with stale numbers/URLs from earlier turns (21 Dec).
        evidence = self._evidence(question, '')
        self.agent.emit('notice', '⚖ council: advocate, skeptic, '
                                  'pragmatist, evidence clerk…')
        results: dict[str, str] = {}
        errors: dict[str, str] = {}
        def work(name, angle):
            try:
                results[name] = self._member(name, angle, question,
                                             context)
            except Exception as e:  # member failure never kills council
                errors[name] = f'{type(e).__name__}: {e}'[:160]
        threads = [threading.Thread(target=work, args=a, daemon=True)
                   for a in self.ANGLES]
        started = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=max(1, self.DEADLINE_S
                               - (time.monotonic() - started)))
        sections = []
        for name, _ in self.ANGLES:
            body = results.get(name) or (
                f'(no reply — {errors.get(name, "deadline reached")})')
            sections.append(f'{name}:\n{body}')
        merged = ('Member views:\n' + '\n\n'.join(sections)
                  + '\n\n' + evidence)
        elapsed = round(time.monotonic() - started)
        verdict = ''
        if results:
            try:
                msg = self.agent.chat([
                    {'role': 'system', 'content':
                     'You synthesize a council. Tidy numbered format '
                     'exactly: 1. Verdict. 2. Why. 3. Disagreement '
                     '(name who disagrees and on what; if none, say '
                     'so). 4. Risks. 5. Next step. 6. Confidence '
                     '(low/medium/high and why). Never invent '
                     'citations or facts; only use the council text. '
                     'Short, plain, witty if natural.'},
                    {'role': 'user', 'content':
                     f'Question: {question}\n\n{merged[:9000]}'}],
                    use_tools=False, max_tokens_cap=420)
                verdict = str(msg.get('content') or '').strip()
            except Exception:
                verdict = ''
        header = (f'Council ({len(results)}/3 members replied, '
                  f'{elapsed}s):')
        if verdict:
            return header + '\n' + verdict + '\n\n' + merged
        # Deterministic fallback: members + evidence, no fake verdict.
        return (header + '\nSynthesis unavailable — member views '
                'below, disagreement preserved.\n\n' + merged)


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
