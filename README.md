# EVO AI — one agent in your shell

EVO AI is the unified assistant; EVOCODE supplies its coding and computer tools. Uses local llama.cpp to run Qwen. No desktop UI or Python dependencies are required.

## Run

Type `EVOCODE` (uppercase) in your terminal. The startup display checks the local model, reads memory and collects system context before showing READY. The launcher is installed in `~/.npm-global/bin`, already on your PATH.

Run `~/.local/bin/evo` in your terminal. Your current folder becomes the workspace.

For a short command in the current shell, run `export PATH="$HOME/.local/bin:$PATH"` once, then `evo`. Your existing `.profile` adds this directory automatically on future login sessions. `evocode` is an alias launcher for the same agent.

- `evo` — interactive conversation
- `evo "audit my system and tell me what you find"` — single task
- `evo -C /path/to/project` — select a workspace
- `evo --system` — system overview without model inference

Inside a conversation: `/system`, `/memory`, `/remember NOTE`, `/clear`, `/exit`. Ctrl+C stops a task. Ctrl+D exits at the prompt.

## System awareness and memory

A fresh read-only system overview is collected at startup: Linux version, CPU count, memory, storage, load, failed services, listening ports, and process usage. `system_info` refreshes it. Inaccessible checks are unknown, never proof of a healthy system. This is a baseline overview, not a complete security audit.

`MEMORY.md` beside the agent is read on every turn, across workspaces and sessions. Edit it directly, use `/remember NOTE`, or ask EVO to remember something. Tool updates show the proposed note and require approval. This stores explicit notes, not model training or automatic full conversation history. Conversations stay in memory until exit. Long memory files include the beginning/end with an omission notice; periodically curate the file.

## Available tools

28 tools are registered with the model and implemented by the agent:

| Tool | What it actually does |
| --- | --- |
| `list_files`, `read_file` | Read workspace directories and UTF-8 files. |
| `write_file` | Replace/create a workspace file after showing a diff and getting approval. |
| `edit_file` | Replace one exact piece of text in an existing file. |
| `run_python` | Run code with the current Python interpreter from the workspace; requires approval and has host-user access. |
| `run_command` | Run Bash from the workspace for approved system and shell tasks; has host-user access. |
| `run_check` | Run project tests, lint, builds, or syntax checks after code changes. Requires approval; EVOCODE records the exit status before claiming completion. |
| `system_info` | Collect a read-only host overview using local system commands. |
| `read_memory`, `remember` | Read saved notes; append a note after approval. |
| `web_search`, `read_webpage` | Search public web results and retrieve public HTML/text pages; no login or browser automation. |
| `browser_open`, `browser_text`, `browser_click`, `browser_type`, `browser_key`, `browser_screenshot`, `browser_back`, `browser_close` | Headless browser automation for live web pages. |
| `tor_mode` | Route web search and browser through Tor for anonymous browsing. |
| `find_files`, `search_in_files` | Search for files or text inside text files across directories. |
| `start_process`, `process_output`, `stop_process` | Start, monitor, and stop long-running background commands. |
| `http_request` | Make HTTP requests for testing APIs. |
| `new_workspace` | Create a scratch workspace for tests and experiments. |

The launcher uses the terminal interface. The desktop entry opens a terminal because approvals and interactive chat need a terminal.

## How EVO works

EVO can take useful next steps with its available tools, not only describe them. For project questions it starts with a quick, targeted scan of the workspace and relevant files, then goes deeper only when needed. For a general or unclear request, it can make a small relevant inspection and report what it found before asking what to do next. It explains its practical abilities and limits when asked. File changes, memory updates, and shell commands still require approval; read-only workspace inspection does not.

For code changes, EVO reads applicable project instructions, checks available tests before editing, then runs the relevant test or check after editing using `run_check`. The host blocks a completion claim if a source file changed without a successful check on the latest version. For Python changes without a test suite, EVO should check syntax. If verification cannot be run or is declined, EVO explains what remains unverified.

EVO checks the selected workspace before asking the user to provide files. It keeps edits focused, prefers direct standard-library solutions, avoids unneeded files and duplicate code, preserves unrelated work, and removes code only when there is evidence it is obsolete and cleanup is in scope. If approval is declined or unavailable, the agent stops without retrying. After a successful check, EVO should not repeat it unless code or the environment changed, or the user asks.

File tools are scoped to the workspace. Shell commands and the Python tool run with your OS account permissions and can operate outside it, with approval for each execution. Python uses the current interpreter, starts in the selected workspace, and shares the shell tool's timeout, cancellation, and output limits; it is not sandboxed. File edits and memory changes also require approval. No terminal means changes are denied. Model and tool output is stripped of terminal control characters before display.

Commands time out after 120 seconds. Tools retain up to 48,000 output bytes. Each task allows 16 tool rounds. Empty model replies are retried once; if still empty, actual completed tool results are displayed instead of lost. Cancelling does not undo completed work. An in-flight model response may finish in the background but is discarded after cancellation.

EVOCODE has no screen clicking, external account connectors, or background scheduling.

## Development

## API-free web tools

`web_search(query)` searches Bing's public RSS results with DuckDuckGo HTML fallback. `read_webpage(url)` retrieves public HTML/plain text, strips scripts/styles, and returns source URLs with retrieval timestamps. No paid API, key, browser account, or new package is needed. Queries go to the search provider; fetched sites see a normal web request. Never include secrets in queries.

Ask: "Search the web for Python's official documentation, open the result, and cite it." Restart an existing EVO session to load new tools.

Public search endpoints can change, rate-limit, or return bot challenges. The tool reports failures rather than making up results. Pages requiring JavaScript, login, or CAPTCHA, and PDFs, are not supported by this text reader. Local/private addresses and nonstandard ports are rejected; this is not a general browser sandbox. Use approved shell tools for local services.
