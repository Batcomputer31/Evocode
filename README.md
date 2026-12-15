# EVO — your own AI agent in your shell

EVO is a local-first, model-agnostic AI harness written in Python.
Swap any OpenAI-compatible model in (local llama.cpp, Ollama, or a
hosted endpoint) — same tools, memory, connectors, and personality.
Your code, your machine, no outside services unless you plug them in.

Five files: `cli.py` (shell), `core.py` (brain + encrypted vault),
`tools.py` (68 tools), `display.py` (banner/startup), `orchestrator.py`
(parallel agents, council, caretaker).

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
python3 cli.py --doctor    # self-check
python3 cli.py             # interactive shell
python3 cli.py "audit my system and tell me what you find"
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
- **Own browser**: persistent profile/logins, click/type/screenshot,
  downloads quarantined, approval before acting.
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
