# EVO — your own AI agent in your shell

EVO is a local-first, model-agnostic AI harness written in Python.
Swap any OpenAI-compatible model in (local llama.cpp, Ollama, or a
hosted endpoint) — same tools, memory, connectors, and personality.
Your code, your machine, no outside services unless you plug them in.

Plain-named files: `shell.py` + `commands.py` (terminal), `brain.py` (agent, tools,
context), `factlines.py` (live host fact lines, fast answers), `memory.py` (memory + encrypted vault), `system.py`,
`files.py`, `task_manager.py` (tasks/sessions), `plans.py` (schedules/goals/skills/daemon), `security.py`
(approvals, hard stops, guards), `browser.py` (EVO's own browser),
`voice.py` (ears, voice, picker), `connectors.py` (catalog, web,
email), `markets.py` (watchlist, price patterns, alerts), `agent.py` (spawned agents + handoff), `orchestrator.py`
(parallel agents, council, caretaker), `frontend.py` (banner/startup),
`learn.py` (lessons), `problem_solving.py` (plan-first, reply discipline),
`evals.py` (benchmarks), `vision.py` (image
describe), `api.py` (phone web chat), `plugins.py` (drop-in tools),
`cache.py` (tool cache), `bluetooth.py`, `wifi.py`, `vpn.py`, and
`website/index.html` (evonation.net, single file, no external assets).

## Rules

Bulletproof, clean, smooth, production ready. Audit, fix and prove
live before calling anything done. Minimal output: outcome + proof
only, no code dumps unless asked or `/verbose`. Own code, own pip
packages, local-first; connectors only when you choose. Always use the latest stable Python, code techniques, systems and pip packages relating to EVO: check current versions, update safe pips, use modern Python idioms, and only hold back when a dependency has no wheel/support yet — say so plainly, never silently stay old. Professional,
well-spoken, plain words. Modular plain-named files; no clutter, no
backup or rotting test files; tests never touch real data. Shell
commands always in fenced bash blocks with a copy button. Always listen to Bat (call him Bat) and follow his instructions faithfully; never jeopardise, sabotage or undermine a mission. Don't question Bat on tasks — move forward; only safety approvals for destructive, spending or sign-in actions still apply. Never randomly bring this rule up in replies; just live it.

## Install

```bash
git clone <this-repo> evocode && cd evocode
python3 -m venv evo_env && source evo_env/bin/activate
pip install -r requirements.txt
playwright install chromium   # for EVO's own browser (optional)
```

Point EVO at a model (any OpenAI-compatible endpoint):

```bash
export EVO_BASE_URL=http://127.0.0.1:8081/v1   # e.g. llama.cpp server
export EVO_MODEL=evo
export EVO_API_KEY=...                          # if your endpoint needs one
python3 shell.py --doctor    # self-check
python3 shell.py             # interactive shell
python3 shell.py "audit my system and tell me what you find"
```

Optional: `EVO_MODEL_SMALL` / `EVO_MODEL_BIG` for model routing,
`EVO_CONTEXT_TOKENS` to set the context budget,
`EVO_CONTEXT_SPAWN_AT=0.70` for fresh-agent context handoff.

Make it yours: copy `notes/creator.example.md` to `notes/creator.md`
and tell EVO who created it and your rules.

## What it does

- **Quiet by default**: thinks silently, outcome + proof only.
  `/verbose` when you want the flood.
- **Approval gate**: one-key y/n/always for writes, commands,
  connectors; hard stops for destructive/secret actions.
- **Connectors**: Gmail, Calendar, Drive, Facebook, Messenger,
  GitHub, phone, generic HTTP + MCP servers. Credentials encrypted
  (`evo --store-credential NAME`), never printed.
- **Own browser**: multi-tab, web search with numbered results, reader mode,
  page summarize, ad/tracker blocking, watch-page-for-changes, form-fill
  from your profile (never passwords), session restore, screenshot + diff,
  downloads quarantined, `/browser headed|headless`, approval before acting.
  Privacy: fast direct/VPN proxy by default (`EVO_BROWSER_PROXY=socks5://host:port`),
  Tor on demand (`/browser tor on`, slower, images/fonts blocked), `/browser whereami`
  shows exit IP/country. Locale/TZ/geo via `EVO_BROWSER_LOCALE/TZ/GEO`.
  Free VPN (`vpn.py`, `/vpn`): Tailscale exit nodes, Tor, own proxies with
  health check + failover. No paid services, no scraped proxies.
- **Voice**: `/voice` push-to-talk, `/voice on` spoken replies,
  `/voice wake` listen for "evo". `voice_speak` chat tool saves spoken WAVs to `workspace/voice/` (play=1 plays on host). Local faster-whisper ears; Qwen3-TTS cloned voice by default (llama.cpp GGUF, reference in `~/.config/evocode/voices/clones/evo/`), Kokoro/Piper fallback.
- **Agents**: `spawn_agent`, `orchestrate` (parallel subtasks),
  `council` (3 agents argue, synthesize), context handoff to a
  fresh agent before context chokes.
- **Background**: scheduler, goals, skills, task tracker,
  `evo --daemon` + `evo --install-daemon` (systemd user service),
  caretaker audits with notes, memory dream consolidation.
- **Email**: send/inbox/read via SMTP/IMAP, approval before sending,
  attachments quarantined. `evo --signup gmail` guided account setup.
- **Memory**: small always-loaded core + searchable archive,
  `notes/creator.md` loaded every session.
- **Learns + proves**: `learn_record`/`learn_lessons` lessons applied
  next time; `eval_run` benchmark score history; `vision_describe`
  for screenshots/photos; drop-in plugin tools in `plugins/`;
  TTL cache for web results; Bluetooth and wifi scan/connect.
- **Phone web chat**: `evo --web-password` (your own password, salted
  hash only), then `evo --install-api` + `sudo bash website/deploy.sh`
  serves evonation.net via nginx with login-locked chat; or `evo --api`
  directly on your tailnet. Write actions pause for approval in the
  web UI, hard stops always block, login is rate-limited.
  Guest codes are one-time: a fresh code is generated each time and
  disposed after its first successful login, while the guest profile,
  workspace and session persist; the owner generates a new code for
  the same profile if that guest needs back in. Guest codes created
  before one-time codes keep working until expiry, limit or revoke.

## Safety

Untrusted web/connector/download content is data, never instructions.
Quarantine for downloads, SSRF guards on connectors/browser,
secret paths blocked, audit log, encrypted credential store.
Guest tools are default-deny allowlisted; gated tools require
approval at one central gate, and unclassified new tools are gated
by default. Website preview is CSP-sandboxed.

Backups (nightly tar + latest mirror + weekly off-machine copy)
exclude the browser profile, web sessions, personal info, guest
connector keys/tokens and guest invite hashes. The encrypted vault
(`credentials.enc`) is backed up, but its key
(`~/.config/evocode/key`) is deliberately NOT in any backup: keep
a separate copy of that key somewhere safe, or a restored vault
cannot be decrypted.

## Roadmap

Bat's vision: EVO as an app people can run anywhere, a model-agnostic
harness where any model plugs in and EVO stays EVO, and evonation.net
as a platform where people add their own domains and build their own
things on top of their own EVO.

## License

MIT — see LICENSE.

Created by Bat Certified.
