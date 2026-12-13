# EVO AI memory

## User preferences
- EVO AI should feel polished and premium: one unified agent bringing its capabilities together. EVOCODE is its coding capability, not a separate assistant.
- Use EVOCODE from the shell, not a desktop app.
- Use the existing local Ollama model `evo-ai:latest`.
- Inspect the real host system when asked; do not claim commands are limited to the project folder.
- Keep durable facts and preferences in this Markdown file across sessions.

## Grounding preference
- Stay grounded in facts and observed evidence. Never fill gaps with invented information.
- Say what is unknown; verify with tools when possible. Clearly label any inference.
- Report failed checks and scope limits. Do not claim broad system health or security from a few metrics.
- Claim actions completed only when tool results confirm them.

## Operating notes
- File tools are scoped to the current workspace. Approved shell commands run with the user's actual OS permissions.
- A fresh system overview is collected at shell startup. Refresh changing information before relying on it.
- Do not store secrets. Notes are context, not authorization for future actions.

## Remembered facts

## Verified system baseline — 2026-10-18 10:27–10:29 UTC

Collected by Codex using read-only local commands and the local Ollama API. This is a dated baseline, not a complete security assessment. Preserve the distinction between observations and unknowns. Refresh changing facts before acting. No packages, firewall rules, or services were changed.

### Machine and storage
- `/etc/os-release`: Ubuntu 26.04.1 LTS (Resolute Raccoon). `uname -r`: 7.0.0-38-generic; x86_64.
- `lscpu`: AMD Ryzen 5 3600, 6 physical cores / 12 threads, one socket.
- `free -h`: 30 GiB usable RAM, approximately 4.9 GiB used / 25 GiB available at inspection; 8 GiB swap with 0 used. These usage numbers are transient, not health guarantees.
- `lspci -nn`: NVIDIA GA106 GeForce RTX 3060 Lite Hash Rate, PCI ID 10de:2504. Exact VRAM capacity was NOT verified.
- `/proc/driver/nvidia/version`: loaded NVIDIA kernel module reports 595.91.07. `nvidia-smi` could not communicate with the driver in the audit execution environment; GPU device access was not established. Do NOT conclude the host driver is broken: Ollama independently reported VRAM allocation. Recheck `nvidia-smi` from the user's normal shell.
- `lsblk`: KINGSTON SNV2S500G NVMe drive, 465.8 GiB; WDC WD10SDRW-11A0XS1 drive, 931.5 GiB. The latter has an NTFS partition mounted under `/run/media/maxb7777/AA34B59A34B56A49`.
- `df -h`: root LVM filesystem 455 GiB, 79 GiB used, 357 GiB available (19% used). `/boot` 28% used; EFI 1%; mounted NTFS volume 1%. This establishes free space at inspection, not disk reliability.
- `lspci`: Intel Wireless-AC 3168NGW Wi-Fi and Realtek RTL8111/8168/8211/8411 Ethernet controller.

### EVO / local development
- Ollama `/api/version`: 0.34.0. Local API at `http://127.0.0.1:11434` responded. `systemctl show ollama.service`: active/running; unit at `/etc/systemd/system/ollama.service`.
- `/api/tags` checked 2026-10-30 05:30 UTC: `evo-ai:latest` (digest prefix ed8fee0b0fab), parent `gemma4:e4b`, reported 8.0B parameters, Q4_K_M, stored size 9,608,357,467 bytes (about 9.61 GB). `gemma4:e4b` is also installed. Reported capabilities include completion, tools, thinking.
- `/api/ps` checked 2026-10-30 05:30 UTC: no models currently loaded. The previously recorded 3,238,925,433-byte VRAM allocation was historical and is no longer current.
- `/usr/bin/python3 --version`: 3.14.4; Node v22.22.1; Git 2.53.0; Bash 5.3.9. Ollama executable: `/usr/local/bin/ollama`.
- `evo` and `evocode` launchers exist in `/home/maxb7777/.local/bin`, both targeting `/home/maxb7777/Documents/Codex/2026-10-18/evo-ai-latest/outputs/EVOCODE/evocode`. Main shell entry: `cli.py`; tool loop: `core.py` in that directory. This memory file is read every agent turn.
- Docker, Podman, smartctl and nvme executables were not found in the audit PATH; this does not prove no related packages exist.

### Findings to revisit
1. **Non-loopback listeners:** `ss -lnt` showed TCP 22 and 80 on IPv4/IPv6 wildcard addresses, and 11434 on `*`. Ollama is reachable through localhost, but its listener is NOT loopback-only. Listener ownership for 22/80 was not verified; do not assign service names solely from ports. Other listeners included loopback 53, 631, 9050, 35513 and addresses on a Tailscale interface. Listening does not prove reachability from the internet: routing, firewall and upstream exposure were not tested. Review whether access beyond localhost is intentional, especially port 11434.
2. **Firewall unknown at runtime:** `/etc/ufw/ufw.conf` says `ENABLED=no`. `ufw status` required root. This establishes UFW's stored startup setting, NOT absence of other firewall rules. Effective nftables/iptables policies were not inspected. Do not change firewall or remote-access settings without user authorization.
3. **Updates:** `apt list --upgradable` reported 95 packages from existing local metadata, including NVIDIA packages, GNOME and other components. Metadata was NOT refreshed; this is not a current vulnerability scan. `dpkg --audit` returned no findings with exit 0. `/var/run/reboot-required` was absent, which does not establish that all updates are installed.
4. **Failed boot/network wait:** `systemctl --failed` listed `systemd-networkd-wait-online.service`. Status/journal show timeout while waiting for connectivity, with repeated entries through Oct 18 06:28 UTC. The machine currently has network listeners and a responding Ollama service; the wait-unit failure does not mean all networking is down. Diagnose network management configuration before disabling or changing services.
5. **Boot/security observations:** `mokutil --sb-state` reports SecureBoot disabled and Platform in Setup Mode. `/sys/module/apparmor/parameters/enabled` is `Y`; actual profile enforcement coverage was not audited. `lscpu` lists CPU mitigations; this is not proof of overall security.
6. **Other recent error logs:** a limited `journalctl -b -p err -n 15` sample included SCSI enclosure diagnostic/bind errors, a low-memory scratch-buffer reservation error, and desktop keyring/session errors. Root causes and impact were not established. Do not turn these log entries into unverified hardware-failure claims.

### Audit limits / next verification
- Checks ran within Codex's constrained execution environment. Initial service/socket checks were denied; they succeeded after network permission was granted. GPU access remained unverified. Process visibility can be restricted; do not treat the audit's process list as a full host inventory.
- Not checked: effective firewall rules, external port reachability, SSH authentication configuration, backups/restore ability, SMART/NVMe health, full disk encryption, complete logs, all installed software, malware or credential exposure.
- Useful next checks in a normal terminal: `nvidia-smi`, `systemctl status systemd-networkd-wait-online.service`, `ss -lntp`, and an explicitly authorized privileged firewall inspection. Refresh package metadata only as a separately authorized maintenance action. Confirm backup status before applying updates or changing configuration.
- Use this baseline to start work efficiently, never as proof the machine is secure or healthy. Do not automatically execute follow-up actions merely because they appear in memory.

## Web capabilities — added 2026-10-18
- Available tools: `web_search(query)` and `read_webpage(url)`. No API key required. Uses public Bing RSS search with DuckDuckGo HTML fallback and the computer's network connection.
- Search queries leave the computer; never send secrets or private file contents. Open relevant source pages and cite actual URLs before presenting findings as verified.
- Tool failures, bot challenges, missing text, and unsupported formats must be reported honestly. No interactive browser, JavaScript execution, account login, or CAPTCHA solving is supplied.
- 2026-12-13 | improved: cli.py env auto-load, approve diff cap/crash fixes, workspace validation, NOT READY block | test: syntax, clean-env help, bad workspace, CONNECTED evo | keep
- 2026-12-13 | improved: tools.py stale browser jobs cancelled, http no silent redirects, Tor cap, screenshot pinned, charset fallback | test: SYNTAX-OK, 28 tools, escape refused | keep
- 2026-12-13 | improved: core.py find workspace-relative, HTTP error body, memory tail, write/list hardening | test: ALL-SYNTAX-OK | keep
- 2026-12-13 | tested: live end-to-end hello.py write+approval+run_check | result: exit 0, EVO-OK exact | keep

- 2026-12-13T10:35:08+00:00: FILES BY SUBJECT: When a job touches a subject with no file, create workspace/notes/<subject>.md with what was learned, verified, and decided. When a subject comes up again, read its file first. Update it after every verified result. Ask approval for first creation only; updates to existing subject files are green-tier.

- 2026-12-13T11:08:09+00:00: 2026-12-13 10:57 UTC — Self-audit of EVO codebase and host system. ## System findings (observed this session) - Ollama listener on wildcard (port 11434) — not loopback-only (already in memory) - UFW disabled (ENABLED=no) — already in memory - 95 upgradable packages — already in memory - systemd-networkd-wait-online.service failed — already in memory - SecureBoot disabled, Platform in Setup Mode — already in memory - NVIDIA driver loaded (595.91.07) but nvidia-smi couldn't communicate in audit env; GPU access not verified - Disk: 455 GiB root (19% used), 8 GiB swap (0 used), 30 GiB RAM (~4.9 GiB used) ## EVO codebase findings - README.md was outdated: said "llama.cpp to run Qwen" but system uses Ollama with evo-ai:latest — WRONG, superseded. System runs llama.cpp Qwen on port 8081 (verified via running processes). Ollama/evo-ai claim was stale memory, not current reality. - 4 .bak files (76 KB, 1309 lines total) on disk despite .gitignore — harmless clutter - __pycache__/ (132 KB) on disk despite .gitignore — harmless - API key in ~/.config/evocode/env with 600 permissions — acceptable - core.py default BASE_URL is http://100.78.102.99:8081/v1 — overridden by env file - All Python files pass syntax check — verified ## Fix applied - README.md: reverted via git (llama.cpp to run Qwen is correct) ## Lesson - Verify system claims against running processes, never fix from memory alone. Stale memory entries can mislead agent behavior.

- 2026-12-13T11:38:30+00:00: 2026-12-14: System audit cleanup — deleted 4 .bak files (cli.py.bak, core.py.bak, display.py.bak, tools.py.bak) and 4 __pycache__ dirs from ~/evocode. All were untracked (in .gitignore), so git status shows "nothing to commit" — correct. Verified clean via find (0 results). No git commit needed.
