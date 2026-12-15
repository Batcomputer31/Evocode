# EVO AI memory

## User preferences
- EVO AI is one unified agent. EVOCODE is its coding capability.
- Use EVOCODE from the shell, not a desktop app.
- Model server: llama.cpp Qwen on Tailscale IP 100.78.102.99:8081 (health endpoint confirmed). Ollama is NOT running.
- Inspect the real host system when asked.
- Keep durable facts and preferences in this Markdown file.
- User wants short responses. Do tasks silently, show results only at the end.
- When rewriting code, run the relevant check before claiming done.

## User info
- Name: Rawiri Hone Wihongi; DOB: 31/03/1988

## Grounding
- Stay grounded in facts and observed evidence. Never fill gaps with invented information.
- Claim actions completed only when tool results confirm them.
- Do not store secrets. Notes are context, not authorization.

## Projects
- ~/evocode — EVO CLI tool (cli.py, core.py, tools.py, etc.). ~146 files, 1.4M.
- ~/AI_ME — AI agent framework (server, agents, tools, vault). ~121 files, 1.6M.
- API key in ~/.config/evocode/env (600 permissions).
- core.py default BASE_URL: http://100.78.102.99:8081/v1

## System baseline — 2026-10-18 (refresh before acting)
- Ubuntu 26.04.1 LTS, kernel 7.0.0-38-generic, AMD Ryzen 5 3600 (6c/12t)
- 30 GiB RAM, 8 GiB swap; NVIDIA RTX 3060 (driver 595.91.07, GPU access unverified)
- Root 455 GiB (19% used); UFW disabled; SecureBoot disabled
- Python 3.14.4, Node v22.22.1, Git 2.53.0, Bash 5.3.9
- Known issues: systemd-networkd-wait-online.service failed, 95 upgradable packages

## Recent notes
- 2026-12-15: Trimmed memory — removed stale audit data to fix context overflow.
