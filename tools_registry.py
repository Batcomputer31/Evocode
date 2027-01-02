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
    tool('new_workspace', 'Create a scratch workspace under ~/evocode/workspace/<name> and switch to it. Runs straight away for owner; hard stops block destructive/sudo/secrets. Use for tests and experiments.', {'name': 'Short folder name'}, ['name']),
    tool('browser_open', 'Open an http(s) URL in EVO own persistent browser (own profile/cookies, tabs persist across tasks; headed if EVO_BROWSER_HEADED=1). Private/localhost blocked unless EVO_BROWSER_ALLOW_PRIVATE=1.', {'url': 'Full URL'}, ['url']),
    tool('browser_text', 'Read the current page: URL, title, visible text, and numbered clickable/typeable elements. Call this after every action to see the result.', {}, []),
    tool('browser_click', 'Click an element. Target is a number from browser_text, or a CSS / text= selector. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'target': 'Element number or selector'}, ['target']),
    tool('browser_type', 'Type into a field (replaces its contents). Target is a number from browser_text or a selector. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'target': 'Element number or selector', 'text': 'Text to type'}, ['target', 'text']),
    tool('browser_key', 'Press a key in the page: Enter, Tab, Escape, PageDown, Control+a. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'key': 'Key name'}, ['key']),
    tool('browser_screenshot', 'Save a PNG screenshot of the active tab inside the workspace; returns the saved path. Path optional (default screenshots/shot-<time>.png).', {'path': 'Optional file path, e.g. shot.png'}, []),
    tool('browser_search', 'Search the web in EVO browser. Returns numbered results; open one with browser_tab_open <number>.', {'query': 'Search terms; never include secrets'}, ['query']),
    tool('browser_tabs', 'List open browser tabs, numbered, * = active.', {}, []),
    tool('browser_tab_open', 'Open a URL, or a browser_search result number, in a NEW tab and make it active.', {'url': 'Full URL or search result number'}, ['url']),
    tool('browser_tab_switch', 'Make tab number active (see browser_tabs).', {'tab': 'Tab number'}, ['tab']),
    tool('browser_tab_close', 'Close a tab by number (default: active tab). Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'tab': 'Optional tab number'}, []),
    tool('browser_download', 'Download a URL into workspace/quarantine (never executed). Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'url': 'Full URL or search result number'}, ['url']),
    tool('browser_block_ads', 'Ad/tracker blocking in EVO browser: mode on|off|status (default on, known ad domains blocked).', {'mode': 'on, off or status'}, []),
    tool('browser_reader', 'Reader mode: clean article text of active tab, no nav/ads/clutter.', {}, []),
    tool('browser_summarize', 'Summarize active tab in a few plain bullet points (extractive, own code).', {}, []),
    tool('browser_watch', 'Watch a page for changes on a schedule (diff + notify). action add|list, url, every e.g. 1h. Add runs straight away for owner.', {'action': 'add or list', 'url': 'Page URL', 'every': 'Optional interval, default 1h'}, []),
    tool('browser_watch_check', 'Check a watched page now: baseline, no change, or CHANGED + notify.', {'url': 'Page URL'}, ['url']),
    tool('vpn_status', 'Free VPN routes: Tailscale exit nodes, Tor, user proxies, current route. Read-only.', {}, []),
    tool('vpn_command', 'Free VPN control: tor on|tor off|exit <name>|exit off|proxy (health+failover)|off|whereami. Own tailnet/Tor/user proxies only. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'command': 'e.g. exit batcomputer'}, ['command']),
    tool('browser_close', 'Close EVO browser (profile/cookies/logins persist for next time).', {}, []),
    tool('edit_file', 'Replace one exact piece of text in an existing file. Safer than write_file for small changes. Fails if the old text is missing or appears more than once, so include enough surrounding lines to be unique. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'path': 'File path', 'old': 'Exact existing text to replace', 'new': 'Replacement text'}, ['path', 'old', 'new']),
    tool('start_process', 'Start a long-running command (dev server, watcher) in the background, in the workspace. Returns an id and first output. Runs straight away for owner; hard stops block destructive/sudo/secrets. Stop it with stop_process when done.', {'command': 'Exact bash command'}, ['command']),
    tool('process_output', 'Show recent output and status of a background process.', {'id': 'Id from start_process', 'lines': 'Optional number of lines, default 40'}, ['id']),
    tool('stop_process', 'Stop a background process started with start_process.', {'id': 'Id from start_process'}, ['id']),
    tool('http_request', 'Make an HTTP request (for testing APIs). GET/HEAD to localhost needs no approval; anything else does.', {'url': 'http(s) URL', 'method': 'Optional: GET (default), POST, PUT, PATCH, DELETE, HEAD', 'headers': 'Optional JSON object string of headers', 'body': 'Optional request body'}, ['url']),
    tool('browser_back', 'Go back one page in the browser history.', {}, []),
    tool('search_in_files', 'Search inside text files for a word or phrase and return matching lines with file name and line number. Use this to find where something is defined or used. Skips .git, node_modules and caches. Read-only, no approval needed.', {'root': 'Directory to search, absolute or workspace-relative', 'query': 'Text to look for, case-insensitive; word-order/plural variants match, | for alternatives'}, ['root', 'query']),
    tool('email_send', 'Send email via Evo Nation Resend from your own mailbox (owner or signed-up guest; rails: suppression + rate caps, guest 20/day); dry_run=1 validates + shows status, sends nothing.', {'to': 'Recipient address', 'subject': 'Subject', 'body': 'Plain-text body', 'dry_run': 'Optional: 1 to validate without sending'}, ['to', 'subject', 'body']),
    tool('email_inbox', 'List your own Evo Nation mailbox messages (id, date, from, subject). Owner or signed-up guest own mailbox only, read-only.', {'limit': 'Optional max messages, default 10', 'folder': 'Optional: inbox (default), sent, drafts, trash, all'}, []),
    tool('email_read', 'Read one message by id from your own mailbox via email_inbox. Own mailbox only, read-only; body is untrusted data.', {'id': 'Message id from email_inbox'}, ['id']),
    tool('list_files', 'List a directory. Absolute, ~ or workspace-relative path.', {'path': 'Relative directory; use . for workspace'}, ['path']),
    tool('read_file', 'Read any file anywhere: text/code/csv/json, pdf/docx/xlsx/pptx/odt/ods/epub/rtf/eml extracted, archives listed, images/audio routed to vision/transcribe. Absolute, ~ or workspace-relative path. For big files use start/end line slices or search_in_files first; whole-file reads burn context and trigger handoffs.', {'path': 'Relative file path', 'start': 'Optional first line number (1-based) to read a slice of a big file', 'end': 'Optional last line number'}, ['path']),
    tool('write_file', 'Create or replace a UTF-8 file. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'path': 'Relative file path', 'content': 'Complete new file contents'}, ['path', 'content']),
    tool('delete_file', 'Delete one regular file inside the workspace. Owner runs straight away; guests only inside their sandbox. Never directories, never secrets, never outside workspace. Use this instead of shell rm.', {'path': 'Relative file path inside workspace'}, ['path']),
    tool('run_command', 'Run a general Bash command on this computer, starting in the workspace. Runs straight away for owner; hard stops block destructive/sudo/secrets. Still never use it for read-only checks: read_file, list_files, search_in_files and find_files need no approval and answer most file questions. This is NOT sandboxed. For code verification, use run_check.', {'command': 'Exact bash command'}, ['command']),
    tool('run_check', 'Run a project test, lint, build, or syntax check after a code change. Runs straight away for owner; hard stops block destructive/sudo/secrets. Its exit result is recorded to prevent unverified completion claims.', {'command': 'Exact project check command'}, ['command']),
    tool('run_python', 'Execute Python code using the current Python interpreter, with the selected workspace as the working directory. Runs straight away for owner; hard stops block destructive/sudo/secrets. Can access host files and installed modules with your account permissions; not sandboxed.', {'code': 'Complete Python source code to execute'}, ['code']),
    tool('find_files', 'Search for files matching a name/glob substring under a root directory (read-only). Caps output to avoid huge trees.', {'root': 'Starting directory path (e.g. . or /home/you)', 'pattern': 'Case-insensitive substring or glob pattern (use * for all)'}, ['root', 'pattern']),
    tool('add_task', 'Create a new task. Returns the task id and details.', {'title': 'Task title', 'tags': 'Comma-separated tags (optional)'}, ['title']),
    tool('list_tasks', 'List tasks, optionally filtered by status (open, in-progress, done).', {'status': 'Filter by status: open, in-progress, or done (optional)'}, []),
    tool('update_task', 'Update a task status or title. Returns the updated task.', {'task_id': 'Task id to update', 'status': 'New status: open, in-progress, or done', 'title': 'New title (optional)'}, ['task_id', 'status']),
    tool('spawn_agent', 'Spawn a named Task Agent (copy of EVO, same tools/memory) to do a focused task and return its result. Depth limit 2, max 4 concurrent. Safe/read-only child work needs no re-approval; child writes inherit parent approval scope (--yes, terminal prompt, or web approval).', {'task': 'Complete task for the child agent', 'name': 'Optional agent name; default derived from task'}, ['task']),
    tool('quarantine_save', 'Save untrusted content (downloads, fetched payloads) into workspace/quarantine for inspection. Never executed automatically. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'name': 'File name', 'content': 'Content to quarantine'}, ['name', 'content']),
    tool('schedule_task', 'Schedule a prompt to run later/repeatedly while EVO is open, or via evo --run-due (cron/systemd). Give every (30s, 15m, 2h, 1d) and/or at (HH:MM daily, or ISO datetime once). Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'prompt': 'Prompt EVO runs when due', 'every': 'Optional interval: 30s, 15m, 2h, 1d (plain number = minutes)', 'at': 'Optional HH:MM daily or ISO datetime once', 'name': 'Optional short name', 'watch': 'Optional file path: run when it changes'}, ['prompt']),
    tool('list_schedules', 'List scheduled tasks with next run times. Read-only.', {}, []),
    tool('cancel_schedule', 'Cancel a scheduled task by id (or all). Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'id': 'Schedule id from list_schedules, or all'}, ['id']),
    tool('goal_add', 'Add a persistent goal EVO keeps in context. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'title': 'Goal title', 'detail': 'Optional detail / success criteria'}, ['title']),
    tool('goal_list', 'List goals, optionally by status (active, done, paused). Read-only.', {'status': 'Optional status filter'}, []),
    tool('goal_update', 'Update a goal status/detail. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'id': 'Goal id', 'status': 'active, done or paused', 'detail': 'Optional new detail'}, ['id', 'status']),
    tool('goal_done', 'Mark a goal done. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'id': 'Goal id'}, ['id']),
    tool('skill_save', 'Save a named playbook/skill (instruction set) in notes/skills for reuse. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'name': 'Skill name', 'instructions': 'Step-by-step instructions EVO follows when run'}, ['name', 'instructions']),
    tool('skill_list', 'List saved skills/playbooks. Read-only.', {}, []),
    tool('skill_run', 'Load a saved skill on demand and follow it for the task. Returns the playbook; subsequent tool actions still need approval.', {'name': 'Skill name', 'task': 'Optional task to apply it to'}, ['name']),
    tool('voice_speak', 'Speak text in EVO voice and save the WAV under workspace/voice. Runs straight away for owner; play=1 also plays it on the host speaker, voice overrides the profile voice.', {'text': 'Text to speak (max 600 chars)', 'voice': 'Optional voice name, e.g. qwen or george', 'play': 'Optional: 1 to play on host speaker'}, ['text']),
    tool('doctor', 'Self-check: model, memory, tools, connectors, disk, GPU, voice, browser, schedules, goals. One screen, read-only.', {}, []),
    tool('caretaker_run', 'Caretaker audit of evocode files: syntax, duplicates, clutter. dry_run=1 (default) reports only; dry_run=0 applies safe fixes, verifies, commits, leaves notes/caretaker.md. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'dry_run': 'Optional: 1 report only (default), 0 fix safe issues'}, []),
    tool('background_task', 'Queue a task to run in the background until proof-checked finished (daemon auto-starts, tracker task + Agent Tasks thread created, retry then escalate). yes=1 pre-approves writes/commands; without it writes are denied. Returns background + task id.', {'prompt': 'Task for daemon EVO to run', 'yes': 'Optional: 1 to pre-approve writes for this task', 'name': 'Optional short name'}, ['prompt']),
    tool('background_list', 'List background daemon tasks and statuses. Read-only.', {}, []),
    tool('background_status', 'Status/result of one background task by id. Read-only.', {'id': 'Background task id'}, ['id']),
    tool('background_cancel', 'Cancel a queued background task by id (or all queued). Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'id': 'Background task id, or all'}, ['id']),
    tool('learn_record', 'Record a lesson from a task, success or failure, so EVO applies it next time. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'task': 'What the task was', 'outcome': 'success or failure', 'lesson': 'The lesson to apply next time'}, ['task', 'outcome', 'lesson']),
    tool('learn_lessons', 'Recall lessons from past work, optionally filtered by a word. Read-only.', {'query': 'Optional filter word'}, []),
    tool('routine', 'Saved routines: check first before improvising. action=find|list (read-only) or record (needs task, steps comma-separated tool names, proof, outcome success/failure). Trusted after 3 proven successes; shared by all agents.', {'action':'find, list or record','query':'Task words for find','task':'Task for record','steps':'Comma-separated steps for record','proof':'Proof it worked','outcome':'success or failure'}, ['action']),
    tool('problem_solve', 'Self-fix and system scan. action=self_fix (code + check) spots a fault in a Python snippet, tries targeted repairs in the sandbox on temp data only, returns fault, fix and passing proof or exact blocker; action=system_scan checks the whole system (modules, registry, doctor, health, memory, guest, evals, git, caretaker), reports faults, applies nothing; action=check_reply (text) reports private details/model markup; action=record ONLY after work finished with outcome+proof+lesson.', {'action':'check_reply, self_fix, system_scan or record','text':'Reply text for check_reply','code':'Faulty Python snippet for self_fix','check':'Python assert/check that must pass for self_fix','outcome':'success or failure for record','proof':'Proof it worked','lesson':'Lesson to save'}, ['action']),
    tool('sign_pdf', 'Place a signature photo on a PDF: signature extracted clean with transparent background, placed at position preset, exact x/y/width points, or above anchor text (e.g. anchor=Signature:), flattened and verified. Inputs inside workspace (uploads in workspace/quarantine); signed copy in workspace/signed/, original untouched. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'pdf': 'PDF path, absolute or workspace-relative', 'signature': 'Signature image path (png/jpg)', 'page': 'Optional page number or last (default last)', 'position': 'Optional: bottom-left (default), bottom-right, top-left, top-right', 'x': 'Optional exact x in PDF points from left', 'y': 'Optional exact y in PDF points from bottom', 'width': 'Optional signature width in points', 'anchor': 'Optional text to sign above, e.g. Signature:', 'date': 'Optional date text (default today)', 'name': 'Optional printed name beside the date'}, ['pdf', 'signature']),
    tool('vision_describe', 'Describe a screenshot/photo image file (multimodal model if plugged in, else OCR, else honest facts). Read-only.', {'path': 'Image file path', 'question': 'Optional question about the image'}, ['path']),
    tool('edit_document', 'Replace exact text in any document: txt/md/code/csv/json/yaml/html, docx/xlsx/pptx/odt/ods/odp/epub (zip-XML), pdf (annotated corrected copy, original untouched). Original backed up to workspace/backups, read-back verified. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'path': 'File path', 'old': 'Exact existing text', 'new': 'Replacement text'}, ['path', 'old', 'new']),
    tool('image_edit', 'Edit an image: action resize|crop|rotate|convert, format png/jpg/webp. New file in workspace/images, original untouched. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'path': 'Image path', 'action': 'resize, crop, rotate or convert', 'width': 'Optional width', 'height': 'Optional height', 'box': 'Crop box left,top,right,bottom', 'degrees': 'Rotate degrees', 'format': 'Output format'}, ['path']),
    tool('archive_extract', 'Safely extract a zip/tar archive into workspace/extracted, path traversal blocked. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'path': 'Archive path'}, ['path']),
    tool('audio_transcribe', 'Transcribe an audio file (wav/mp3/m4a/ogg/flac) to text with local whisper. Action-safe (reads the file, local CPU), no approval.', {'path': 'Audio file path'}, ['path']),
    tool('image_generate', 'Generate an image locally with Stable Diffusion Turbo (CPU while the brain owns the GPU, CUDA only with free VRAM). Saves PNG to workspace/images. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'prompt': 'What to draw', 'steps': 'Optional steps 1-8, default 4', 'size': 'Optional square size 256-768, default 512', 'seed': 'Optional seed for reproducibility'}, ['prompt']),
    tool('credential_window', 'Open a private credential window in the browser panel for Bat to type a login himself. Values go to the encrypted vault/browser only; you never see them, only success/failure. Owner only. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'service':'Service name e.g. ird','label':'Optional display label','url':'Optional login page URL'}, ['service']),
    tool('website', 'Website adapter: connect a real website (local folder, uploaded folder/zip, git repo or clone URL) and adapt it by conversation. action connect (source, optional name/deploy), status, adapt (instruction: colour, headline, title, menu item, hours, phone, email, replace text), edit (path/old/new exact), verify, publish (deploy copy or git commit/push), rollback. Every change snapshots first and is verified; preview at /site-preview/. Guests are boxed in their sandbox.', {'action':'connect, status, adapt, edit, verify, publish or rollback','source':'Website folder, uploaded zip, or git URL for connect','name':'Optional site name','deploy':'Optional deploy folder for publish','instruction':'Conversational change for adapt','path':'Site file for edit','old':'Exact existing text for edit','new':'Replacement text for edit','message':'Optional publish commit message'}, ['action']),
    tool('bluetooth_status', 'Bluetooth adapter status and connected devices. Read-only.', {}, []),
    tool('wifi_status', 'Wifi connection status and signal. Read-only.', {}, []),
    tool('task_agent', 'EVO runs Task Agents: action run gives each unfinished task to a Task Agent to finish to the highest standard with proof check; action status tracks Now/Next. Run runs straight away for owner.', {'action': 'run or status'}, []),
    tool('caretaker_status', 'Internal Agent Tasks + caretaker Now/Next status (queued/running/unfinished/failed, idle-ready next step). Read-only, no approval. Use this, never browser/http to own API, for own status.', {}, []),
    tool('agent_board', 'Agent coordination: action claim|post|read|release (read is action-safe; claim/post/release run straight away for owner). Agents talk, claim scope, no overlap unless force with reason.', {'action':'claim/post/read/release','agent':'Your agent name','scope':'Scope to claim','text':'Message','to':'Recipient or all','force':'true only if overlap needed'}, []),
    tool('sandbox_run', 'Run untrusted Python boxed: temp dir, no network/subprocess, secrets stripped, limits. Runs straight away for owner; hard stops block destructive/sudo/secrets.', {'code': 'Python code to run in sandbox'}, ['code']),
    tool('video_watch', 'Watch a YouTube video fast: captions/transcript skim with timestamps, cached, notes saved workspace/videos. No browser popup, no login. Answer from transcript; browser visual only if asked to see/open.', {'url': 'YouTube URL or video id', 'question': 'Optional question to focus the skim'}, ['url']),
    tool('video_produce', 'Produce a video locally: script -> voice -> Evo dark green/gold slides -> MP4 + SRT captions + thumbnail in workspace/videos. Runs straight away for owner; hard stops block destructive/sudo/secrets. Never uploads; name MP4 path in reply for preview card.', {'title': 'Video title', 'script': 'Spoken script, sentences; 90-150 words = 30-60s', 'voice': 'Optional voice name, default george (fast)'}, ['title', 'script']),
    tool('facebook_page', 'Facebook through Evo own browser, no API/OAuth needed. action=connect logs Evo itself into the Evo Ai account (evo@evonation.net) via forgot-password + code from its own inbox, generated password in vault only, then proves /me; action=check opens facebook.com/me and proves/records the logged-in profile name/URL; status|open|signup opens facebook.com/pages/create (or /reg) with long patience, detects logged_in/login/signup/checkpoint/page_create, screenshot proof in workspace/facebook, exact next step. action=create: only in a logged-in session, fills Page name/bio and clicks Create, verified by URL. Never decline a Facebook page ask as no API access; use this tool. Evo logs itself in via connect; only captcha/checkpoint/2FA actually shown is Ra step. Codes/passwords never reported. Owner only.', {'action':'connect, status, open, create, signup or check','name':'Optional Page name, default Evo Nation AI','bio':'Optional Page bio'}, ['action']),
    tool('eval_gate', 'Evals gate: compile, tools, hard-stop, sandbox, semantic memory checks. PASS/FAIL. Read-only.', {}, []),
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
# Core = search/files/shell/memory/system, always routed (15).
# browser_open/browser_text/delete_file ride only when routed/named:
# browser + delete routes below, exact-name auto-inject, web lane.
_CORE_TOOLS = {
 'web_search', 'read_webpage',
 'read_memory', 'search_memory', 'remember', 'list_files', 'read_file',
 'search_in_files', 'find_files', 'edit_file', 'write_file',
 'run_command', 'run_check', 'run_python',
 'system_info'}
_TOOL_GROUPS = {
 'browser': ('browser_', 'vpn_', 'http_request',
             'quarantine_save', 'credential_window'),
 'email': ('email_', 'credential_window'),
 'voice': ('voice_speak',),
 'video': ('video_watch', 'video_produce'),
 'facebook': ('facebook_page', 'browser_open', 'browser_text',
              'browser_click', 'browser_type',
              'browser_screenshot', 'credential_window'),
 'image': ('image_generate', 'image_edit', 'vision_describe'),
 'network': ('wifi_status', 'bluetooth_status', 'vpn_'),
 'tasks': ('add_task', 'list_tasks', 'update_task', 'task_agent',
           'agent_board', 'caretaker_'),
 'background': ('background_', 'spawn_agent', 'task_agent',
                'agent_board'),
 'schedule': ('schedule_', 'list_schedules', 'cancel_schedule',
              'goal_', 'skill_', 'routine'),
 'website': ('website', 'http_request'),
 'files': ('start_process', 'process_output', 'stop_process',
           'sign_pdf', 'sandbox_run', 'edit_document',
           'archive_extract', 'audio_transcribe', 'new_workspace',
           'learn_record', 'search_code', 'routine', 'learn_lessons'),
 'connectors': ('connector_', 'credential_window'),
 'system': ('eval_gate', 'doctor', 'problem_solve',
            'caretaker_status', 'search_code', 'caretaker_run'),
}
_TOOL_ROUTES = [
 (('search', 'web', 'news', 'weather', 'current', 'latest', 'online'),
  ('web_search', 'read_webpage')),
 (('browser', 'webpage', 'url', 'facebook', 'messenger', 'instagram',
   'youtube', 'spotify', 'whatsapp', 'github', 'internet',
   'search online', 'study online', 'open site', 'screenshot'),
  _TOOL_GROUPS['browser']),
 (('log in', 'login', 'credential', 'connect my', 'sign in',
   'connector', 'connectors', 'catalog', 'catalogue'),
  _TOOL_GROUPS['connectors'] + ('browser_open', 'browser_text')),
 (('email', 'inbox', 'mail', 'gmail'), _TOOL_GROUPS['email']),
 (('voice', 'speak', 'talk', 'face', 'mic', 'listen'),
  _TOOL_GROUPS['voice']),
 (('youtube', 'video', 'transcript'), _TOOL_GROUPS['video']),
 (('image', 'photo', 'picture', 'draw', 'vision'),
  _TOOL_GROUPS['image']),
 (('wifi', 'bluetooth', 'network', 'vpn', 'tor', 'privacy',
   'whereami'), _TOOL_GROUPS['network']),
 (('delete', 'remove file', 'trash file', 'unlink'),
  ('delete_file',)),
 (('schedule', 'remind', 'goal', 'skill', 'routine'),
  _TOOL_GROUPS['schedule']),
 (('eval', 'doctor', 'audit', 'registry',
   'evocode', 'codebase', 'module'),
  _TOOL_GROUPS['system']),
 (('website', 'web site', 'publish', 'deploy', 'headline', 'menu item',
   'opening hours', 'roll back', 'rollback', 'preview my site'),
  _TOOL_GROUPS['website']),
 (('background', 'queue', 'task agent',
   'agent tasks', 'spawn', 'parallel', 'delegate'),
  _TOOL_GROUPS['background']),
 (('task', 'todo', 'to-do', 'caretaker', 'board'),
  _TOOL_GROUPS['tasks']),
 (('process', 'sign', 'pdf', 'sandbox', 'document', 'docx', 'xlsx',
   'pptx', 'odt', 'audio', 'zip', 'archive', 'upload',
   'new workspace', 'lesson', 'learn', 'search code', 'code map'),
  _TOOL_GROUPS['files']),
]
TOOL_GROUP_INDEX = (
    'Tool groups beyond the core set load on demand: browser '
    '(browser_*, vpn_status/vpn_command for Tor/VPN/whereami, '
    'credential_window), email (email_send/inbox/read, owner '
    'Resend inbox), voice, image (image_generate, image_edit, '
    'vision_describe), network (wifi_status/bluetooth_status/vpn), '
    'tasks, background (background_task, spawn_agent), '
    'schedule/goals/skills, website, facebook '
    '(facebook_page browser route, no API needed), video (video_watch '
    'transcript skim, video_produce MP4), files (sign_pdf, '
    'edit_document, archive_extract, audio_transcribe, '
    'sandbox_run, search_code), delete_file, connectors '
    '(connector_*), system (eval_gate, doctor). '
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
            r'vpn|tor|log in|login|sign in|'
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

_IMAGE_TOOLS = {'image_generate', 'image_edit', 'vision_describe',
                'read_file', 'list_files', 'find_files',
                'write_file', 'delete_file'}

def _image_lane_ask(prompt):
    """Clear image ask: 8 tools, not core+files (~40 before).
    Compound asks (email/browser/code/pdf/...) keep full routing."""
    text = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '',
                  str(prompt or ''))
    if len(text) > 600:
        return False
    if re.search(
            r'\b(email|inbox|browser|website|connector|schedule|'
            r'task|background|spawn|python|csv|pdf|sign|archive|'
            r'audio|publish|deploy|news|weather|code|script)\b',
            text, re.I):
        return False
    return bool(re.search(
        r'\b(image|photo|picture|draw|drawing|vision|'
        r'resize|crop|rotate)\b', text, re.I))

def _video_lane_ask(prompt):
    """YouTube/video ask: lean lane, not 39 browser schemas.

    Measured 2026-12-30: watch-ask routed 39 tools/11k chars and
    took 61s with an invented quote. Transcript skim needs
    video_watch; produce needs video_produce. Explicit browser/
    open/show asks keep the browser route."""
    text = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '',
                  str(prompt or ''))
    if len(text) > 900:
        return False
    low = text.lower()
    produce = bool(re.search(
        r'\b(produce|make|create|render)\b[^.]{0,40}\bvideo\b'
        r'|\bvideo\b[^.]{0,40}\b(produce|make|create|render)\b', low))
    if re.search(r'\b(browser|open|show|visit)\b', low) and not produce:
        return False
    if 'youtube.com/' in low or 'youtu.be/' in low:
        return True
    return bool(re.search(
        r'\b(youtube|video|transcript)\b', low) and re.search(
        r'\b(watch|check|summar|transcript|produce|make|create|'
        r'render|captions?)\b', low))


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
    'quarantine_save', 'video_watch',
    'email_send', 'email_inbox', 'email_read'}


def _facebook_lane_ask(prompt):
    """Facebook ask: lean lane, not 40 browser schemas.

    Measured 2026-12-30: 'create a Facebook page' routed 40
    tools/11,467 chars and Evo declined claiming no API access,
    though its own browser is the route. facebook_page plus the
    few browser actions a form needs is the whole job."""
    text = re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '',
                  str(prompt or ''))
    if len(text) > 900:
        return False
    return bool(re.search(r'\bfacebook\b', text, re.I))


def _routed_tools(messages, guest=False):
    """Send only core + task-relevant tool schemas. Every registered
    schema each round would cost several times the routed core set;
    routing cuts prompt processing per round.
    Tools already used this turn stay available. Unknown intent gets
    core+file/code set, never an empty toolbox."""
    # Latest user message only: old keywords in history kept flipping
    # the tool set and busting the prompt cache every turn.
    # Route on the real ask only. The merged background-context
    # block and quiet-mode prefix are not the ask: their words
    # ('background', 'task', 'files') routed spawn/task tools
    # into a fresh guest riddle and primed 'No task to do.'
    def _ask_only(_t):
        _t = re.sub(r'^\[Background context only[^\n]*\n.*?\n\]\n\n',
                    '', _t, flags=re.S)
        return re.sub(r'^\[Web quiet mode:[^\]]*\]\s*', '', _t)
    _users = [_ask_only(str(m.get('content') or '')) for m in messages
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
    if _facebook_lane_ask(_ask206) and not guest:
        _keep_fb = ({'facebook_page', 'browser_open', 'browser_text',
                     'browser_click', 'browser_type',
                     'browser_screenshot', 'credential_window',
                     'read_file', 'write_file'} | used)
        return [t for t in _wire_tools()
                if t['function']['name'] in _keep_fb]
    if _video_lane_ask(_ask206):
        _keep_vid = ({'video_watch', 'video_produce', 'read_webpage',
                      'write_file', 'read_file'} | used)
        if guest:
            _keep_vid &= _GUEST_ALLOWED_TOOLS
        return [t for t in _wire_tools()
                if t['function']['name'] in _keep_vid]
    if _image_lane_ask(_ask206):
        _keep_img = _IMAGE_TOOLS | used
        if guest:
            _keep_img &= _GUEST_ALLOWED_TOOLS
        return [t for t in _wire_tools()
                if t['function']['name'] in _keep_img]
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
        keep -= {'browser_screenshot'}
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
    if not any(n.startswith('connector_') for n in names):
        # Connector tools register via connectors.init_tools (brain
        # calls it at startup). Audit called standalone (facts.py)
        # must load them first, else it reports live tools stale.
        try:
            import connectors as _conn_audit
            _conn_audit.init_tools(TOOLS)
            global _WIRE_TOOLS
            _WIRE_TOOLS = None
            names = [t['function']['name'] for t in TOOLS]
        except Exception:
            pass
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
