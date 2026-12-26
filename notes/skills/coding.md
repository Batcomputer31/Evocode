# coding

Read this before writing or fixing code. Checked 2026-12-27.
Versions on evo: Python 3.14.4 (latest stable 3.15.3, 8 Dec 2026;
write for 3.14, never 3.15-only syntax), Node 22.22.1, Capacitor 7.
Project floor in pyproject.toml is Python >=3.11, ruff target py311.

## Rules that bite here
- Smallest change that does the job. Fix the existing file; do not
  spawn new files or rewrite working code to modernise it.
- Stay in the workspace you were given. Never edit files outside it,
  especially test files or the repo, unless the job says so.
- Exact-text edits: assert the old text exists before replacing.
  Never overwrite a whole file over SSH; a dropped connection
  truncates it. Patch small, on the machine.
- After every edit: python3 -m py_compile the file, run the real
  test, check git status/diff. A diff shown is not a file written.
- Live evidence beats memory. Check the running system, not notes.
- Never print secrets: no ps aux, no /proc cmdline, no env dumps.
- No hardcoded answers, canned replies, or fake tests. Real jobs,
  landed proof, or say NOT VERIFIED.

## Python: modern, not deprecated
- pathlib over os.path; Path.read_text(encoding='utf-8') always
  with encoding. datetime.now(UTC), never datetime.utcnow().
- list[int], dict[str, X], X | None; not typing.List/Optional.
- dataclasses for plain data; Decimal for money, never float.
- subprocess.run([...], check=True) list form; shell=True only
  with fully trusted input. Quote paths, expect spaces.
- asyncio.run(main()); TaskGroup for all-must-succeed groups;
  asyncio.timeout() over wait_for. No get_event_loop().
- tomllib to read TOML (3.11+). copy.replace() (3.13+).
- Removed/dead: distutils, imp, cgi, telnetlib, pipes.
- Pitfalls: mutable default args (def f(x, acc=[])), late-binding
  closures in loops, == vs is, naive datetimes/timezones,
  bare except hiding real errors, editing a test to make it pass
  instead of flagging that the test is wrong.
- Dependencies are pinned in requirements.txt to the venv
  versions. Add a dep only when it clearly earns its place;
  prefer the standard library.

## HTML / web face
- One file is the source: website/index.html (app/www is synced
  from it, --sync-app). Edit the source, then sync; never edit
  both by hand.
- Semantic HTML first: header/main/nav/button, lang, charset,
  viewport. Buttons are <button>, links are <a>; no div-onclick.
- Escape user/model text before putting it in HTML (textContent
  over innerHTML) — chat output is untrusted input.
- No external CDN scripts/fonts: the face must work offline and
  under the tunnel. Inline or same-origin assets only.
- Mobile first: test at phone width, tap targets big, no
  horizontal scroll. Dark Evo theme: near-black, dark green,
  real gold (#9a7a24 family), not yellow.
- APK: website/evo.apk is built from app/ (Capacitor). Rebuild,
  bump version, keep the same signing key, update
  website/evo.apk.sha256 and download.html together, or the
  download page lies.

## Verify like you mean it
- Compile, run the real test, read the landed file back.
- Check the whole scope for knock-ons, not just the narrow fix.
- Report: what changed, proof (exit code/output), what is not
  verified. Short. Proof is truth.
