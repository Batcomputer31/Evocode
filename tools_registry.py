"""Tool registry: schemas, routing groups, guest allowlist, audit.

Split out of brain.py (job-sized module for a smaller model).
brain.py re-exports these names, so brain.TOOLS etc. still work.
"""
import re
from security import ACTION_SAFE, READ_ONLY_TOOLS, needs_approval


"""The tool shed: every tool the agent can grab. Add new tools here."""

def tool(name, description, properties, required):
    return {'type': 'function', 'function': {'name': name, 'description': description,
        'parameters': {'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in properties.items()},
                       'required': required, 'additionalProperties': False}}}

TOOLS = [
    tool("web_search", "Search the public web without an API key. Returns titles, URLs and snippets; read sources to verify claims. Queries are sent to a public search provider.", {"query": "Public search terms; never include secrets or private file contents"}, ["query"]),
    tool("read_webpage", "Fetch a public webpage and extract text without an API key. Does not execute JavaScript or access logged-in accounts.", {"url": "Public http(s) URL"}, ["url"]),
    tool("system_info", "Inspect the actual host: OS, CPU, memory, disks, failed services and listening ports. Read-only; no workspace restriction.", {}, []),
    tool("read_memory", "Read persistent MEMORY.md core notes (always-loaded small core).", {}, []),
    tool("search_memory", "Indexed memory search: returns only relevant MEMORY.md/archive sections by topic/keyword with section+line citations. Use instead of reading the whole memory file.", {"query": "Words to search for"}, ["query"]),
    tool("search_code", "Code map search: Evo's own codebase index (modules, symbols, key facts) with file:line citations. Use FIRST for questions about evocode itself instead of re-reading files.", {"query": "What to find in evocode, e.g. api rate limiting framework"}, ["query"]),
    tool("remember", "Append a durable fact or user preference to MEMORY.md. Never store secrets or unverified claims.", {"note": "Fact to remember"}, ["note"]),
    tool('new_workspace', 'Create a scratch workspace under ~/evocode/workspace/<name> and switch to it. Approval required. Use for tests and experiments.', {'name': 'Short folder name'}, ['name']),
    tool('browser_open', 'Open an http(s) URL in EVO own persistent browser (own profile/cookies, tabs persist across tasks; headed if EVO_BROWSER_HEADED=1). Private/localhost blocked unless EVO_BROWSER_ALLOW_PRIVATE=1.', {'url': 'Full URL'}, ['url']),
    tool('browser_text', 'Read the current page: URL, title, visible text, and numbered clickable/typeable elements. Call this after every action to see the result.', {}, []),
    tool('browser_click', 'Click an element. Target is a number from browser_text, or a CSS / text= selector. User approval required.', {'target': 'Element number or selector'}, ['target']),
    tool('browser_type', 'Type into a field (replaces its contents). Target is a number from browser_text or a selector. User approval required.', {'target': 'Element number or selector', 'text': 'Text to type'}, ['target', 'text']),
    tool('browser_key', 'Press a key in the page: Enter, Tab, Escape, PageDown, Control+a. User approval required.', {'key': 'Key name'}, ['key']),
    tool('browser_screenshot', 'Save a PNG screenshot of the active tab inside the workspace; returns the saved path. Path optional (default screenshots/shot-<time>.png).', {'path': 'Optional file path, e.g. shot.png'}, []),
    tool('browser_search', 'Search the web in EVO browser. Returns numbered results; open one with browser_tab_open <number>.', {'query': 'Search terms; never include secrets'}, ['query']),
    tool('browser_tabs', 'List open browser tabs, numbered, * = active.', {}, []),
    tool('browser_tab_open', 'Open a URL, or a browser_search result number, in a NEW tab and make it active.', {'url': 'Full URL or search result number'}, ['url']),
    tool('browser_tab_switch', 'Make tab number active (see browser_tabs).', {'tab': 'Tab number'}, ['tab']),
    tool('browser_tab_close', 'Close a tab by number (default: active tab). User approval required.', {'tab': 'Optional tab number'}, []),
    tool('browser_download', 'Download a URL into workspace/quarantine (never executed). User approval required.', {'url': 'Full URL or search result number'}, ['url']),
    tool('browser_block_ads', 'Ad/tracker blocking in EVO browser: mode on|off|status (default on, known ad domains blocked).', {'mode': 'on, off or status'}, []),
    tool('browser_reader', 'Reader mode: clean article text of active tab, no nav/ads/clutter.', {}, []),
    tool('browser_summarize', 'Summarize active tab in a few plain bullet points (extractive, own code).', {}, []),
    tool('browser_watch', 'Watch a page for changes on a schedule (diff + notify). action add|list, url, every e.g. 1h. Approval required for add.', {'action': 'add or list', 'url': 'Page URL', 'every': 'Optional interval, default 1h'}, []),
    tool('browser_watch_check', 'Check a watched page now: baseline, no change, or CHANGED + notify.', {'url': 'Page URL'}, ['url']),
    tool('browser_fill_profile', 'Fill name/email form fields from creator profile. Never passwords. Approval required; review before submit.', {}, []),
    tool('browser_screenshot_diff', 'Screenshot active tab and diff vs previous: % pixels changed.', {}, []),
    tool('browser_whereami', 'Check browser exit IP + country/city and load time. Shows if Tor/VPN route is working.', {}, []),
    tool('browser_privacy', 'Browser privacy route: mode tor on|tor off|status. Fast direct/VPN proxy (EVO_BROWSER_PROXY) by default; Tor on demand, slower. Regular web only.', {'mode': 'tor on, tor off or status'}, []),
    tool('vpn_status', 'Free VPN routes: Tailscale exit nodes, Tor, user proxies, current route. Read-only.', {}, []),
    tool('vpn_command', 'Free VPN control: tor on|tor off|exit <name>|exit off|proxy (health+failover)|off|whereami. Own tailnet/Tor/user proxies only. Approval required.', {'command': 'e.g. exit batcomputer'}, ['command']),
    tool('browser_close', 'Close EVO browser (profile/cookies/logins persist for next time).', {}, []),
    tool('edit_file', 'Replace one exact piece of text in an existing file. Safer than write_file for small changes. Fails if the old text is missing or appears more than once, so include enough surrounding lines to be unique. User approval required.', {'path': 'File path', 'old': 'Exact existing text to replace', 'new': 'Replacement text'}, ['path', 'old', 'new']),
    tool('start_process', 'Start a long-running command (dev server, watcher) in the background, in the workspace. Returns an id and first output. Approval required. Stop it with stop_process when done.', {'command': 'Exact bash command'}, ['command']),
    tool('process_output', 'Show recent output and status of a background process.', {'id': 'Id from start_process', 'lines': 'Optional number of lines, default 40'}, ['id']),
    tool('stop_process', 'Stop a background process started with start_process.', {'id': 'Id from start_process'}, ['id']),
    tool('http_request', 'Make an HTTP request (for testing APIs). GET/HEAD to localhost needs no approval; anything else does.', {'url': 'http(s) URL', 'method': 'Optional: GET (default), POST, PUT, PATCH, DELETE, HEAD', 'headers': 'Optional JSON object string of headers', 'body': 'Optional request body'}, ['url']),
    tool('browser_back', 'Go back one page in the browser history.', {}, []),
    tool('search_in_files', 'Search inside text files for a word or phrase and return matching lines with file name and line number. Use this to find where something is defined or used. Skips .git, node_modules and caches. Read-only, no approval needed.', {'root': 'Directory to search, absolute or workspace-relative', 'query': 'Text to look for, case-insensitive; word-order/plural variants match, | for alternatives'}, ['root', 'query']),
    tool('tor_mode', 'Route web_search, read_webpage and the browser through Tor for anonymous browsing. Modes: on, off, status. While on, localhost pages bypass Tor. Tor is slower and some sites block it.', {'mode': 'on, off or status'}, ['mode']),
    tool('email_send', 'Send email from EVO mailbox via SMTP. User approval required before sending. Credentials: encrypted store EVO_EMAIL + EVO_EMAIL_PASSWORD (app password).', {'to': 'Recipient address', 'subject': 'Subject', 'body': 'Plain-text body', 'dry_run': 'Optional: 1 to validate without sending'}, ['to', 'subject', 'body']),
    tool('email_inbox', 'List recent inbox messages (id, from, subject, date) via IMAP. Read-only.', {'limit': 'Optional max messages, default 10'}, []),
    tool('email_read', 'Read one inbox message by id from email_inbox. Attachments are quarantined, never executed. Read-only.', {'id': 'Message id from email_inbox'}, ['id']),
    tool('list_files', 'List a directory. Absolute, ~ or workspace-relative path.', {'path': 'Relative directory; use . for workspace'}, ['path']),
    tool('read_file', 'Read any file anywhere: text/code/csv/json, pdf/docx/xlsx/pptx/odt/ods/epub/rtf/eml extracted, archives listed, images/audio routed to vision/transcribe. Absolute, ~ or workspace-relative path. For big files use start/end line slices or search_in_files first; whole-file reads burn context and trigger handoffs.', {'path': 'Relative file path', 'start': 'Optional first line number (1-based) to read a slice of a big file', 'end': 'Optional last line number'}, ['path']),
    tool('write_file', 'Create or replace a UTF-8 file. User approval required; show complete intended contents.', {'path': 'Relative file path', 'content': 'Complete new file contents'}, ['path', 'content']),
    tool('delete_file', 'Delete one regular file inside the workspace. User approval required (owner --yes approves; guests only inside their sandbox). Never directories, never secrets, never outside workspace. Use this instead of shell rm.', {'path': 'Relative file path inside workspace'}, ['path']),
    tool('run_command', 'Run a general Bash command on this computer, starting in the workspace. User approval required, so never use it for read-only checks: read_file, list_files, search_in_files and find_files need no approval and answer most file questions. This is NOT sandboxed. For code verification, use run_check.', {'command': 'Exact bash command'}, ['command']),
    tool('run_check', 'Run a project test, lint, build, or syntax check after a code change. User approval required. Its exit result is recorded to prevent unverified completion claims.', {'command': 'Exact project check command'}, ['command']),
    tool('run_python', 'Execute Python code using the current Python interpreter, with the selected workspace as the working directory. User approval required. Can access host files and installed modules with your account permissions; not sandboxed.', {'code': 'Complete Python source code to execute'}, ['code']),
    tool('find_files', 'Search for files matching a name/glob substring under a root directory (read-only). Caps output to avoid huge trees.', {'root': 'Starting directory path (e.g. . or /home/you)', 'pattern': 'Case-insensitive substring or glob pattern (use * for all)'}, ['root', 'pattern']),
    tool('add_task', 'Create a new task. Returns the task id and details.', {'title': 'Task title', 'tags': 'Comma-separated tags (optional)'}, ['title']),
    tool('list_tasks', 'List tasks, optionally filtered by status (open, in-progress, done).', {'status': 'Filter by status: open, in-progress, or done (optional)'}, []),
    tool('update_task', 'Update a task status or title. Returns the updated task.', {'task_id': 'Task id to update', 'status': 'New status: open, in-progress, or done', 'title': 'New title (optional)'}, ['task_id', 'status']),
    tool('spawn_agent', 'Spawn a named Task Agent (copy of EVO, same tools/memory) to do a focused task and return its result. Depth limit 2, max 4 concurrent. Safe/read-only child work needs no re-approval; child writes inherit parent approval scope (--yes, terminal prompt, or web approval).', {'task': 'Complete task for the child agent', 'name': 'Optional agent name; default derived from task'}, ['task']),
    tool('quarantine_save', 'Save untrusted content (downloads, fetched payloads) into workspace/quarantine for inspection. Never executed automatically. Approval required.', {'name': 'File name', 'content': 'Content to quarantine'}, ['name', 'content']),
    tool('schedule_task', 'Schedule a prompt to run later/repeatedly while EVO is open, or via evo --run-due (cron/systemd). Give every (30s, 15m, 2h, 1d) and/or at (HH:MM daily, or ISO datetime once). Approval required.', {'prompt': 'Prompt EVO runs when due', 'every': 'Optional interval: 30s, 15m, 2h, 1d (plain number = minutes)', 'at': 'Optional HH:MM daily or ISO datetime once', 'name': 'Optional short name', 'watch': 'Optional file path: run when it changes'}, ['prompt']),
    tool('list_schedules', 'List scheduled tasks with next run times. Read-only.', {}, []),
    tool('cancel_schedule', 'Cancel a scheduled task by id (or all). Approval required.', {'id': 'Schedule id from list_schedules, or all'}, ['id']),
    tool('goal_add', 'Add a persistent goal EVO keeps in context. Approval required.', {'title': 'Goal title', 'detail': 'Optional detail / success criteria'}, ['title']),
    tool('goal_list', 'List goals, optionally by status (active, done, paused). Read-only.', {'status': 'Optional status filter'}, []),
    tool('goal_update', 'Update a goal status/detail. Approval required.', {'id': 'Goal id', 'status': 'active, done or paused', 'detail': 'Optional new detail'}, ['id', 'status']),
    tool('goal_done', 'Mark a goal done. Approval required.', {'id': 'Goal id'}, ['id']),
    tool('skill_save', 'Save a named playbook/skill (instruction set) in notes/skills for reuse. Approval required.', {'name': 'Skill name', 'instructions': 'Step-by-step instructions EVO follows when run'}, ['name', 'instructions']),
    tool('skill_list', 'List saved skills/playbooks. Read-only.', {}, []),
    tool('skill_run', 'Load a saved skill on demand and follow it for the task. Returns the playbook; subsequent tool actions still need approval.', {'name': 'Skill name', 'task': 'Optional task to apply it to'}, ['name']),
    tool('notify', 'Show a desktop notification to Bat (notify-send). Action-safe, no approval. Graceful if unavailable.', {'title': 'Notification title', 'body': 'Optional body text'}, ['title']),
    tool('voice_speak', 'Speak text in EVO voice and save the WAV under workspace/voice. Approval required; play=1 also plays it on the host speaker, voice overrides the profile voice.', {'text': 'Text to speak (max 600 chars)', 'voice': 'Optional voice name, e.g. qwen or george', 'play': 'Optional: 1 to play on host speaker'}, ['text']),
    tool('clipboard_get', 'Read the desktop clipboard text. Approval required.', {}, []),
    tool('clipboard_set', 'Set the desktop clipboard text. Approval required.', {'text': 'Text to copy'}, ['text']),
    tool('desktop_screenshot', 'Screenshot the whole desktop to a PNG in the workspace. Approval required. Graceful if no screenshot tool.', {'path': 'Optional file path, default screenshot.png'}, []),
    tool('doctor', 'Self-check: model, memory, tools, connectors, disk, GPU, voice, browser, schedules, goals. One screen, read-only.', {}, []),
    tool('orchestrate', 'Plan a multi-part task, split into subtasks, spawn task-named agents in parallel (max 4), collect and synthesize results. Approval required.', {'task': 'Complete multi-part task to orchestrate'}, ['task']),
    tool('caretaker_run', 'Caretaker audit of evocode files: syntax, duplicates, clutter. dry_run=1 (default) reports only; dry_run=0 applies safe fixes, verifies, commits, leaves notes/caretaker.md. Approval required.', {'dry_run': 'Optional: 1 report only (default), 0 fix safe issues'}, []),
    tool('memory_dream', 'Dream consolidation: dedupe memory lines, summarize archive into notes/dream.md, nothing lost (archive kept). Approval required.', {}, []),
    tool('background_task', 'Queue a task to run in the background until proof-checked finished (daemon auto-starts, tracker task + Agent Tasks thread created, retry then escalate). Approval required. yes=1 pre-approves writes/commands; without it writes are denied. Returns background + task id.', {'prompt': 'Task for daemon EVO to run', 'yes': 'Optional: 1 to pre-approve writes for this task', 'name': 'Optional short name'}, ['prompt']),
    tool('background_list', 'List background daemon tasks and statuses. Read-only.', {}, []),
    tool('background_status', 'Status/result of one background task by id. Read-only.', {'id': 'Background task id'}, ['id']),
    tool('background_cancel', 'Cancel a queued background task by id (or all queued). Approval required.', {'id': 'Background task id, or all'}, ['id']),
    tool('task_dispatch', 'Give each unfinished task to a Task Agent to finish it to the highest standard (retry then escalate, result saved to shared MEMORY.md). Approval required.', {'max_concurrent': 'Optional max agents at once, 1-4'}, []),
    tool('log_session', 'Log a session summary with optional follow-up tasks.', {'summary': 'Session summary text', 'follow_ups': 'Comma-separated task ids to link (optional)'}, ['summary']),
    tool('market_watch', 'Market watchlist: add/remove/list symbols (BTC, ETH, AAPL, EURUSD). add/remove approval required, list read-only. Tracking only, no trading.', {'action': 'add, remove or list', 'symbol': 'Symbol, e.g. BTC'}, []),
    tool('market_check', 'Fetch current prices for watchlist (public APIs, no key), store history, alert on big moves. Action-safe, no approval. Schedule-able.', {'symbol': 'Optional single symbol', 'alert_pct': 'Optional alert threshold percent, default 3'}, []),
    tool('market_patterns', 'Pattern reading on stored price history: trend, breakout, repeated highs/lows, % moves.', {'symbol': 'Optional single symbol'}, []),
    tool('learn_record', 'Record a lesson from a task, success or failure, so EVO applies it next time. Approval required.', {'task': 'What the task was', 'outcome': 'success or failure', 'lesson': 'The lesson to apply next time'}, ['task', 'outcome', 'lesson']),
    tool('learn_lessons', 'Recall lessons from past work, optionally filtered by a word. Read-only.', {'query': 'Optional filter word'}, []),
    tool('routine', 'Saved routines: check first before improvising. action=find|list (read-only) or record (needs task, steps comma-separated tool names, proof, outcome success/failure). Trusted after 3 proven successes; shared by all agents.', {'action':'find, list or record','query':'Task words for find','task':'Task for record','steps':'Comma-separated steps for record','proof':'Proof it worked','outcome':'success or failure'}, ['action']),
    tool('problem_solve', 'Self-fix and system scan. action=self_fix (code + check) spots a fault in a Python snippet, tries targeted repairs in the sandbox on temp data only, returns fault, fix and passing proof or exact blocker; action=system_scan checks the whole system (modules, registry, doctor, health, memory, guest, evals, git, caretaker), reports faults, applies nothing; action=check_reply (text) reports private details/model markup; action=record ONLY after work finished with outcome+proof+lesson.', {'action':'check_reply, self_fix, system_scan or record','text':'Reply text for check_reply','code':'Faulty Python snippet for self_fix','check':'Python assert/check that must pass for self_fix','outcome':'success or failure for record','proof':'Proof it worked','lesson':'Lesson to save'}, ['action']),
    tool('eval_run', 'Run benchmark eval tasks (maths, identity, creator, code, plain words) and save the score. Approval required; uses the model.', {}, []),
    tool('eval_history', 'Show past eval scores. Read-only.', {}, []),
    tool('sign_pdf', 'Place a signature photo on a PDF: signature extracted clean with transparent background, placed at position preset, exact x/y/width points, or above anchor text (e.g. anchor=Signature:), flattened and verified. Inputs inside workspace (uploads in workspace/quarantine); signed copy in workspace/signed/, original untouched. Approval required.', {'pdf': 'PDF path, absolute or workspace-relative', 'signature': 'Signature image path (png/jpg)', 'page': 'Optional page number or last (default last)', 'position': 'Optional: bottom-left (default), bottom-right, top-left, top-right', 'x': 'Optional exact x in PDF points from left', 'y': 'Optional exact y in PDF points from bottom', 'width': 'Optional signature width in points', 'anchor': 'Optional text to sign above, e.g. Signature:', 'date': 'Optional date text (default today)', 'name': 'Optional printed name beside the date'}, ['pdf', 'signature']),
    tool('vision_describe', 'Describe a screenshot/photo image file (multimodal model if plugged in, else OCR, else honest facts). Read-only.', {'path': 'Image file path', 'question': 'Optional question about the image'}, ['path']),
    tool('edit_document', 'Replace exact text in any document: txt/md/code/csv/json/yaml/html, docx/xlsx/pptx/odt/ods/odp/epub (zip-XML), pdf (annotated corrected copy, original untouched). Original backed up to workspace/backups, read-back verified. Approval required.', {'path': 'File path', 'old': 'Exact existing text', 'new': 'Replacement text'}, ['path', 'old', 'new']),
    tool('image_edit', 'Edit an image: action resize|crop|rotate|convert, format png/jpg/webp. New file in workspace/images, original untouched. Approval required.', {'path': 'Image path', 'action': 'resize, crop, rotate or convert', 'width': 'Optional width', 'height': 'Optional height', 'box': 'Crop box left,top,right,bottom', 'degrees': 'Rotate degrees', 'format': 'Output format'}, ['path']),
    tool('archive_extract', 'Safely extract a zip/tar archive into workspace/extracted, path traversal blocked. Approval required.', {'path': 'Archive path'}, ['path']),
    tool('audio_transcribe', 'Transcribe an audio file (wav/mp3/m4a/ogg/flac) to text with local whisper. Action-safe (reads the file, local CPU), no approval.', {'path': 'Audio file path'}, ['path']),
    tool('image_generate', 'Generate an image locally with Stable Diffusion Turbo (CPU while the brain owns the GPU, CUDA only with free VRAM). Saves PNG to workspace/images. Approval required.', {'prompt': 'What to draw', 'steps': 'Optional steps 1-8, default 4', 'size': 'Optional square size 256-768, default 512', 'seed': 'Optional seed for reproducibility'}, ['prompt']),
    tool('credential_window', 'Open a private credential window in the browser panel for Bat to type a login himself. Values go to the encrypted vault/browser only; you never see them, only success/failure. Owner only. Approval required.', {'service':'Service name e.g. ird','label':'Optional display label','url':'Optional login page URL'}, ['service']),
    tool('website', 'Website adapter: connect a real website (local folder, uploaded folder/zip, git repo or clone URL) and adapt it by conversation. action connect (source, optional name/deploy), status, adapt (instruction: colour, headline, title, menu item, hours, phone, email, replace text), edit (path/old/new exact), verify, publish (deploy copy or git commit/push, approval required), rollback. Every change snapshots first and is verified; preview at /site-preview/. Guests are boxed in their sandbox.', {'action':'connect, status, adapt, edit, verify, publish or rollback','source':'Website folder, uploaded zip, or git URL for connect','name':'Optional site name','deploy':'Optional deploy folder for publish','instruction':'Conversational change for adapt','path':'Site file for edit','old':'Exact existing text for edit','new':'Replacement text for edit','message':'Optional publish commit message'}, ['action']),
    tool('plugin_list', 'List drop-in plugin tools from plugins/ and any plugin errors. Read-only.', {}, []),
    tool('cache_stats', 'Show response/tool cache size. Read-only.', {}, []),
    tool('cache_clear', 'Clear the response/tool cache. Approval required.', {}, []),
    tool('bluetooth_status', 'Bluetooth adapter status and connected devices. Read-only.', {}, []),
    tool('bluetooth_scan', 'Scan for nearby Bluetooth devices. Approval required.', {'seconds': 'Optional scan seconds, 2-30'}, []),
    tool('bluetooth_connect', 'Connect a Bluetooth device by MAC from bluetooth_scan. Approval required.', {'mac': 'MAC like AA:BB:CC:DD:EE:FF'}, ['mac']),
    tool('wifi_status', 'Wifi connection status and signal. Read-only.', {}, []),
    tool('wifi_scan', 'Scan nearby wifi networks with signal/security. Approval required.', {}, []),
    tool('task_agent', 'EVO runs Task Agents: action run gives each unfinished task to a Task Agent to finish to the highest standard with proof check; action status tracks Now/Next. Approval required for run.', {'action': 'run or status'}, []),
    tool('caretaker_status', 'Internal Agent Tasks + caretaker Now/Next status (queued/running/unfinished/failed, idle-ready next step). Read-only, no approval. Use this, never browser/http to own API, for own status.', {}, []),
    tool('agent_board', 'Agent coordination: action claim|post|read|release (read is action-safe; claim/post/release approval required). Agents talk, claim scope, no overlap unless force with reason.', {'action':'claim/post/read/release','agent':'Your agent name','scope':'Scope to claim','text':'Message','to':'Recipient or all','force':'true only if overlap needed'}, []),
    tool('trace_search', 'Search run traces (what happened, which tool, why it failed). Read-only.', {'query': 'Optional filter word'}, []),
    tool('checkpoint_resume', 'Resume the last interrupted run from its checkpoint (exact messages). Approval required.', {}, []),
    tool('sandbox_run', 'Run untrusted Python boxed: temp dir, no network/subprocess, secrets stripped, limits. Approval required.', {'code': 'Python code to run in sandbox'}, ['code']),
    tool('eval_gate', 'Evals gate: compile, tools, hard-stop, sandbox, semantic memory checks. PASS/FAIL. Read-only.', {}, []),
    tool('wifi_connect', 'Connect to a wifi network by SSID. Password used for connection only, never stored by EVO. Approval required.', {'ssid': 'Network name from wifi_scan', 'password': 'Optional wifi password'}, ['ssid']),
]



CODE_SUFFIXES = {'.py', '.pyi', '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.c', '.h', '.cc', '.cpp', '.hpp', '.go', '.rs', '.java', '.kt', '.sh', '.sql'}














_WIRE_TOOLS = None
def _wire_tools():
    """Schemas sent to model: first-sentence descriptions, no param blurbs.
    Full descriptions cost far more prompt tokens cold on CPU-MoE.
    Counts here rot fast: read the live registry, never a docstring."""
    global _WIRE_TOOLS
    if _WIRE_TOOLS is None:
        wire = []
        for t in TOOLS:
            f = t['function']
            wire.append({'type': 'function', 'function': {
                'name': f['name'],
                'description': f['description'].split('. ')[0].rstrip('.') + '.',
                'parameters': {'type': 'object',
                               'properties': {k: {'type': 'string'} for k in f['parameters']['properties']},
                               'required': f['parameters']['required'],
                               'additionalProperties': False}}})
        _WIRE_TOOLS = wire
    return _WIRE_TOOLS

# Tier-0 core: the fixed common set every prompt carries (~20 tools).
# Changing the set invalidates llama.cpp prompt cache, so common work
# (chat/code/files/memory/web/spawn) stays in this one warmed set;
# specialised groups route in by keyword, exact tool name mentioned
# by user/model, or tools already used this turn. A compact group
# index rides in the static prompt so the model can name a tool it
# needs and the server injects that schema next round.
# Core = browser/search/files/shell/memory/system, always routed.
# Spawn/doctor/problem/caretaker schemas ride only when routed/named.
_CORE_TOOLS = {
 'web_search', 'read_webpage', 'browser_open', 'browser_text',
 'read_memory', 'search_memory', 'remember', 'list_files', 'read_file',
 'search_in_files', 'find_files', 'edit_file', 'write_file',
 'delete_file', 'run_command', 'run_check', 'run_python',
 'system_info'}
_TOOL_GROUPS = {
 'browser': ('browser_', 'tor_mode', 'vpn_', 'http_request',
             'quarantine_save', 'credential_window'),
 'email': ('email_', 'credential_window'),
 'voice': ('voice_speak',),
 'markets': ('market_',),
 'network': ('wifi_', 'bluetooth_', 'vpn_'),
 'tasks': ('add_task', 'list_tasks', 'update_task', 'task_agent',
           'task_dispatch', 'agent_board', 'checkpoint_resume',
           'caretaker_', 'log_session'),
 'background': ('background_', 'orchestrate', 'spawn_agent', 'task_agent',
                'task_dispatch', 'agent_board'),
 'schedule': ('schedule_', 'list_schedules', 'cancel_schedule',
              'goal_', 'skill_', 'routine'),
 'website': ('website', 'http_request'),
 'files': ('start_process', 'process_output', 'stop_process',
           'desktop_screenshot', 'sign_pdf', 'vision_describe',
           'sandbox_run', 'edit_document', 'image_edit',
           'image_generate', 'archive_extract', 'audio_transcribe',
           'clipboard_', 'notify', 'memory_dream', 'log_session',
           'new_workspace', 'learn_record', 'search_code',
           'routine', 'learn_lessons'),
 'connectors': ('connector_', 'credential_window'),
 'system': ('eval_', 'trace_search', 'plugin_list', 'cache_', 'doctor', 'problem_solve', 'caretaker_status',
            'search_code', 'caretaker_run', 'memory_dream'),
}
_TOOL_ROUTES = [
 (('search', 'web', 'news', 'weather', 'current', 'latest', 'online'),
  ('web_search', 'read_webpage')),
 (('browser', 'webpage', 'url', 'facebook', 'messenger', 'instagram',
   'youtube', 'spotify', 'whatsapp', 'github', 'internet',
   'search online', 'study online', 'open site'),
  _TOOL_GROUPS['browser']),
 (('log in', 'login', 'credential', 'connect my', 'sign in',
   'connector', 'connectors', 'catalog', 'catalogue'),
  _TOOL_GROUPS['connectors'] + ('browser_open', 'browser_text')),
 (('email', 'inbox', 'mail', 'gmail'), _TOOL_GROUPS['email']),
 (('voice', 'speak', 'talk', 'face', 'mic', 'listen'),
  _TOOL_GROUPS['voice']),
 (('market', 'price', 'btc', 'eth', 'stock', 'crypto'),
  _TOOL_GROUPS['markets']),
 (('wifi', 'bluetooth', 'network'), _TOOL_GROUPS['network']),
 (('schedule', 'remind', 'goal', 'skill', 'routine'),
  _TOOL_GROUPS['schedule']),
 (('plugin', 'cache', 'eval', 'trace', 'doctor', 'audit', 'registry',
   'evocode', 'codebase', 'module'),
  _TOOL_GROUPS['system']),
 (('website', 'web site', 'publish', 'deploy', 'headline', 'menu item',
   'opening hours', 'roll back', 'rollback', 'preview my site'),
  _TOOL_GROUPS['website']),
 (('background', 'queue', 'orchestrate', 'task agent',
   'agent tasks', 'spawn', 'parallel', 'delegate'),
  _TOOL_GROUPS['background']),
 (('task', 'todo', 'to-do', 'caretaker', 'checkpoint', 'board'),
  _TOOL_GROUPS['tasks']),
 (('process', 'screenshot', 'sign', 'pdf', 'image', 'photo', 'vision',
   'sandbox', 'document', 'docx', 'xlsx', 'pptx', 'odt', 'audio',
   'zip', 'archive', 'upload', 'file', 'clipboard', 'notify',
   'dream', 'new workspace', 'draw', 'generate an image', 'lesson',
   'learn', 'search code', 'code map'),
  _TOOL_GROUPS['files']),
]
TOOL_GROUP_INDEX = (
    'Tool groups beyond the core set load on demand: browser '
    '(browser_*, credential_window), email, voice, markets, network '
    '(wifi/bluetooth/vpn), tasks, background (background_task, '
    'orchestrate), schedule/goals/skills, website, files '
    '(image_generate, vision_describe, sign_pdf, edit_document, '
    'archive_extract, audio_transcribe, sandbox_run, search_code), '
    'connectors (connector_*), system (eval_*, trace_search). '
    'Name the exact tool you need and it is provided next round; '
    'never claim a tool does not exist just because its schema is '
    'not in this round.')


_WEB_TOOLS_GUEST = {'web_search', 'read_webpage'}
_WEB_TOOLS_OWNER = {'web_search', 'read_webpage',
                    'browser_open', 'browser_search',
                    'browser_text', 'browser_reader'}

def _web_lane_ask(prompt):
    """Clear web/current-facts ask with no other tool family.

    Round 206 measured owner roast-chicken search at 104s over
    7 model rounds carrying the 26.5k-char owner system plus
    49 tool schemas, and guest OCR/CPI at 108s over 11 rounds
    carrying the full guest system plus core toolbox. A web
    ask needs search/read tools and evidence discipline, not
    the whole platform prompt every round. Compounds touching
    files, code, connectors or actions keep the full system.
    """
    text = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '',
                  str(prompt or ''))
    if len(text) > 600:
        return False
    if re.search(
            r'\b[\w./-]+\.(?:csv|py|js|html|css|txt|md|json|'
            r'pdf|docx|xlsx|pptx|zip)\b', text, re.I):
        return False
    # Personal/conversation asks are not current-facts asks:
    # "my dog chewed a paling today" / "name my dog" must answer
    # from context, not the web lane (2026-12-28 span test:
    # "today" triggered web search and recall failed).
    # Explicit web verbs still route web.
    if re.search(r'\b(my|earlier|conversation|we talked|summary of|'
                 r'what did i|what did we)\b', text, re.I) and not re.search(
            r'\b(search|browse|look up|research|latest|news|'
            r'weather|price|rates?|hours)\b|https?://', text, re.I):
        return False
    if re.search(
            r'\b(create|write|edit|run|rerun|fix|build|code|'
            r'python|csv|file|connector|connect|email|inbox|'
            r'task|schedule|remind|goal|skill|memory|remember|'
            r'recall|doctor|status|workspace|lessons?|audit|'
            r'spawn|background|image|photo|sign|archive|audio|'
            r'clipboard|notify|vpn|tor|log in|login|sign in|'
            r'click|type into|download|watch|tab|screenshot|'
            r'system_info|ollama|website adapter|publish|'
            r'deploy)\b', text, re.I):
        return False
    return bool(re.search(
        r'\b(search|browse|look up|open|show me|research|'
        r'compare|find out|latest|current|today|weather|'
        r'price|prices|rate|rates|ocr|cpi|population|'
        r'exports?|banned|ban|recipe|cook|roast|opening '
        r'hours|hours|highlight|facebook|instagram|youtube|'
        r'rnz|trademe|stuff)\b|https?://', text, re.I))

_GUEST_ALLOWED_TOOLS = {
    'web_search', 'read_webpage', 'read_memory', 'search_memory',
    'remember', 'list_files', 'read_file', 'write_file',
    'edit_file', 'delete_file', 'search_in_files', 'find_files',
    'run_command', 'run_check', 'run_python', 'start_process',
    'process_output', 'stop_process', 'spawn_agent',
    'problem_solve', 'http_request', 'vision_describe',
    'image_generate', 'image_edit', 'edit_document',
    'archive_extract', 'audio_transcribe', 'sign_pdf', 'website',
    'connector_catalog', 'connector_api', 'doctor', 'system_info',
    'quarantine_save'}


def _routed_tools(messages, guest=False):
    """Send only core + task-relevant tool schemas. Every registered
    schema each round would cost several times the routed core set;
    routing cuts prompt processing per round.
    Tools already used this turn stay available. Unknown intent gets
    core+file/code set, never an empty toolbox."""
    # Latest user message only: old keywords in history kept flipping
    # the tool set and busting the prompt cache every turn.
    _users = [str(m.get('content') or '') for m in messages
              if m.get('role') == 'user']
    text = (_users[-1] if _users else '').lower()
    used = {c.get('function', {}).get('name', '') for m in messages
            for c in (m.get('tool_calls') or [])}
    # because 'file' and 'price' routed in image/sign/archive and
    # market groups. Exact file/code work needs only the file and
    # run tools; fewer schemas is faster prompt processing and
    # fewer wrong-tool choices. Compound web/connector jobs keep
    # the full routed set.
    _recent188 = ' '.join(_users[-4:]).lower()
    # Gate-retry user messages are not the ask; find the last
    # real user ask in the recent window.
    _ask206 = ''
    for _u206 in reversed(_users[-6:]):
        if not _u206.startswith((
                'Missing part:', 'Stop calling tools',
                'Time budget', 'Browse evidence',
                'Browser evidence', 'Facts from this',
                'Your last reply', 'Your last response')):
            _ask206 = _u206
            break
    if _web_lane_ask(_ask206):
        _keep206 = ((_WEB_TOOLS_GUEST if guest
                     else _WEB_TOOLS_OWNER) | used)
        if guest:
            _keep206 &= _GUEST_ALLOWED_TOOLS
        return [t for t in _wire_tools()
                if t['function']['name'] in _keep206]
    if guest and re.search(
            r'\b[\w./-]+\.(?:csv|py|js|html|css|txt|md|json)\b',
            _recent188) and re.search(
            r'\b(create|write|edit|run|rerun|build|make)\b',
            _recent188) and not re.search(
            r'\b(search|browse|open|website|connector|facebook|'
            r'instagram|youtube|image|photo|pdf|sign|archive|'
            # so a gate-retry mentioning search flipped a
            # finished quiet file job back to the full
            # toolbox and the model web-searched its own
            # job after proof. Judge the real ask.
            r'audio|exports?|population|weather|ocr|cpi)\b',
            (_ask206 or text).lower()):
        _keep188 = (({'write_file', 'edit_file', 'read_file',
                      'list_files', 'run_python', 'run_command',
                      'run_check'} | used)
                    - {'web_search', 'read_webpage'}
                    ) & _GUEST_ALLOWED_TOOLS
        return [t for t in _wire_tools()
                if t['function']['name'] in _keep188]
    keep = set(_CORE_TOOLS) | used
    for words, prefixes in _TOOL_ROUTES:
        if any(w in text for w in words):
            keep |= {t['function']['name'] for t in TOOLS
                     if t['function']['name'].startswith(prefixes)}
    # Auto-inject: exact registered tool named by the user, or named
    # in the model's own last reply (group index load-on-demand).
    _named = text + ' ' + ' '.join(
        str(m.get('content') or '') for m in messages[-3:]
        if m.get('role') == 'assistant').lower()
    keep |= {t['function']['name'] for t in TOOLS
             if t['function']['name'] in _named}
    # Bat 2026-12-24: 'Can you show me Facebook' picked
    # browser_screenshot and replied with a saved home path.
    # Show/open a named site means open it in Evo Browser;
    # screenshot tools only when a screenshot is asked for.
    if re.search(r'\b(show|open|browse|visit|look up)\b', text) \
            and not re.search(r'\bscreenshot\b', text):
        keep -= {'browser_screenshot', 'browser_screenshot_diff',
                 'desktop_screenshot'}
        keep |= {'browser_open', 'browser_text', 'read_webpage'}
    # No fallback extras: unknown intent gets the fixed core set, so
    # the cached prefix stays identical across common prompts.
    if guest:
        # Never offer a guest tools the sandbox will deny (owner
        # browser/credential/host tools): the model picked
        # browser_open for a plain browse ask and dead-ended.
        keep &= _GUEST_ALLOWED_TOOLS
    wire = [t for t in _wire_tools() if t['function']['name'] in keep]
    return wire or [t for t in _wire_tools()
                    if not guest
                    or t['function']['name'] in _GUEST_ALLOWED_TOOLS]

def tool_registry():
    """Queryable live registry: name -> permission class + core flag.
    Single source: TOOLS schemas here, READ_ONLY_TOOLS in security.py.
    Anything not read-only is approval-gated by default."""
    return {t['function']['name']: {
        'read_only': t['function']['name'] in READ_ONLY_TOOLS,
        'action_safe': t['function']['name'] in ACTION_SAFE,
        'approval': needs_approval(t['function']['name'], {}),
        'core': t['function']['name'] in _CORE_TOOLS,
        'description': t['function']['description'].split('. ')[0]}
        for t in TOOLS}

def registry_audit(read_only=None, core=None):
    """Drift check: registry vs the hand-listed permission/core/route
    sets. Stale = listed name/prefix matching no registered tool.
    Round 11: EVO named 'no tool registry' as its top gap; the registry
    existed (TOOLS) but nothing checked the hand lists against it."""
    names = [t['function']['name'] for t in TOOLS]
    known = set(names)
    ro = READ_ONLY_TOOLS if read_only is None else set(read_only)
    co = _CORE_TOOLS if core is None else set(core)
    return {'total': len(names),
            'read_only': len(ro & known), 'gated': len(known - ro),
            'core': len(co & known),
            'duplicates': sorted({n for n in names if names.count(n) > 1}),
            'stale_read_only': sorted(ro - known),
            'stale_core': sorted(co - known),
            'stale_routes': sorted({p for _w, ps in _TOOL_ROUTES for p in ps
                                    if not any(n.startswith(p)
                                               for n in known)})}
