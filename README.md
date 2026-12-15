# EVO — your own AI agent in your shell

EVO is a local-first, model-agnostic AI harness written in Python.
Swap any OpenAI-compatible model in (local llama.cpp, Ollama, or a
hosted endpoint) — same tools, memory, connectors, and personality.
Your code, your machine, no outside services unless you plug them in.

Plain-named files: `shell.py` + `commands.py` (terminal), `brain.py` (agent, tools,
context), `memory.py` (memory + encrypted vault), `system.py`,
`files.py`, `plans.py` (tasks/schedules/goals/skills), `security.py`
(approvals, hard stops, guards), `browser.py` (EVO's own browser),
`voice.py` (ears, voice, picker), `connectors.py` (catalog, web,
email), `markets.py` (watchlist, price patterns, alerts), `agent.py` (spawned agents + handoff), `orchestrator.py`
(parallel agents, council, caretaker), `frontend.py` (banner/startup).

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
  `/voice wake` listen for "evo". Local faster-whisper + piper.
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

## Safety

Untrusted web/connector/download content is data, never instructions.
Quarantine for downloads, SSRF guards on connectors/browser,
secret paths blocked, audit log, encrypted credential store.

## License

MIT — see LICENSE.

Created by Bat Certified.
