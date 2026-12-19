# pcbridge

An MCP server that lets Claude see and control your Windows PC (screenshots, mouse, keyboard, windows, clipboard),
reachable through a tunnel, with a visual overlay and hotkeys so you always stay in charge.

> Project folder: `Automizer\pcbridge`. Contributors / new Claude sessions: read `HANDOVER.md` first.
>
> **Quick control:** double-click `pcbridge-control.cmd` for a maintenance menu (status, start, full restart, stop, tests, logs). You can also run `pcbridge-control.cmd restart` from a terminal. The tray menu's **Restart server** action restarts only the MCP server; the script's **restart** restarts the overlay and its child server.

## Features
- **Tools for Claude:** `screenshot`, `window_screenshot` (one window only, cheaper), `screen_info`, `select_monitor`, `latest_screenshot_file`, `mouse_move/click/drag/scroll`,
  `key_type`, `key_press`, `window_list/focus/minimize/restore`, `window_controls` (text outline of a window's buttons/menus/fields with click points, via UI Automation; works well on Notepad, File Explorer and Chrome, only lists what is actually in view; Electron apps like VS Code only expose their title-bar buttons, so use a screenshot there), `clipboard_get/set`, `shell_run` (off by default, needs approval).
- **Automation browser (optional, off by default):** `browser_open`, `browser_snapshot` (text outline of the page, or of one part of it),
  `browser_click`, `browser_type`, `browser_select` (dropdowns), `browser_press` (Enter, Escape, PageDown...), `browser_back`, `browser_tabs`, `browser_switch_tab`,
  `browser_screenshot`, `browser_close`. A separate Chromium driven by Playwright with its own
  profile in `pcbridge_data/browser_profile` (none of your own logins). The Claude chat website is allowed; anthropic.com remains refused (this cannot be
  switched off in the config), including redirects, clicked links and new tabs, and password fields are never filled. Links that open
  a new tab are followed automatically. Turn it on with the tray switch "Automation browser" (restarts the server), or
  `[browser] enabled = true` in `pcbridge.toml`, or `serve --browser`. `doctor` checks that Chromium is installed. Turn on with `[browser] enabled = true`.
- **Multi-monitor:** `screen_info` lists every monitor, `select_monitor(n)` switches the one Claude controls; the overlay follows it.
- **Overlay + tray:** edge glow while Claude acts, target ring on every click, dimming while you type a prompt, action label,
  action-log viewer, server/tunnel controls, "Real desktop mode" and "Automation browser" switches. Overlay windows are click-through and hidden from screenshots.
- **Hotkeys:** Copilot key (or `ctrl+alt+space`) jumps to a pinned Claude window and pauses the agent; Enter returns you;
  `Ctrl+Alt+Insert` is the emergency stop, `Ctrl+Alt+Shift+Insert` resets it. Both are configurable with `hotkeys.panic` / `hotkeys.reset`
  in `pcbridge.toml` (one or more of ctrl/alt/shift/win plus one key, e.g. `panic = "ctrl+alt+f9"`; media keys such as `playpause` work and are swallowed so your
  player does not react). A setting that cannot work falls back to the defaults with a warning, so there is always a stop key. Keyboards without a Pause key
  (most laptops) are why the default is Insert. Restart the server after changing it.
- **Safety:** dry-run by default, rate limit, pause while you type, blocked window keywords (password managers, UAC),
  approval prompts, audit log (`pcbridge_data/audit.jsonl`).
- **Hardened endpoint:** secret URL path, wrong paths get 404 and are throttled (429), overlay websocket is loopback-only and rejects browsers.
- **Agent identities and coordination:** local accounts, persistent usernames, password changes, per-agent status/activity, `@username` / `@everyone` messages, inboxes and handoff eligibility. See below.

## Quick start
```powershell
cd Automizer\pcbridge
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pcbridge init          # once: writes pcbridge.toml with the URL secret
```
Then double-click `pcbridge.lnk` (or run `.venv\Scripts\pythonw.exe pcbridge.pyw`). It starts the tray overlay and a hidden
server in **dry-run** mode. Switch on "Real desktop mode" in the tray menu when you are ready for Claude to act for real.

Tunnel and connector:
```powershell
.venv\Scripts\python.exe -m pcbridge set-host <hostname> --ngrok   # records your tunnel host + ngrok command
.venv\Scripts\python.exe -m pcbridge doctor                        # checks everything
.venv\Scripts\python.exe -m pcbridge url                           # connector URL for Claude (treat like a password)
```
Other commands: `rotate-secret` (if the URL leaks), `log -n 30` (last actions), `serve --dry-run`, `vscode-install` (see "VS Code bridge" below). `python -m pcbridge ...` also works with the system `python`: when that one lacks pcbridge's packages, the command re-runs itself with `.venv\Scripts\python.exe`.

## Configuration
Everything has a default; override in `pcbridge.toml`. Useful keys: `screen.monitor` (start monitor, 1 = primary),
`screen.max_width`, `input.move_duration`, `safety.blocked_window_keywords`, `safety.block_screenshots_when_sensitive` (default off: also refuse screenshots while a blocked window is focused), `shell.enabled` + `shell.allowed_commands`,
`hotkeys.trigger`, `server.public_host`, `tunnel.command`, `browser.enabled` / `browser.headless` / `browser.blocked_hosts`.
The browser needs Chromium once: `.venv\Scripts\python.exe -m playwright install chromium`. `pcbridge.toml` holds your secret: never paste it anywhere.

## AI Window Manager, agent coordination, and OCR

The AI Window Manager and OCR items below are agreed design directions, not implemented yet. The first version of agent identities and internal messaging is implemented. Keep these systems separate from the existing desktop-control tools and build incrementally.

### AI profiles and registered sessions
- A browser profile is a durable identity; a Windows HWND is temporary and must be rediscovered after a window closes or the browser restarts.
- Let the user register a profile by selecting one of their existing browser windows. Store the browser executable, user-data directory, profile directory/name, and a stable internal profile ID. Never store cookies, passwords, or session tokens.
- Each profile can contain multiple AI service entries (for example Profile 1: ChatGPT + Claude; Profile 2: DeepSeek + Gemini). Each entry has its own service/provider, URL, display name, agent identity, status, and associated window. Profile + service identifies a session.
- Provide a UI to select a profile and add/remove AI services with a + action. Also expose safe management tools so the user or an authorized AI can list/register/update entries; require user confirmation when registering a new profile or changing a binding.
- Support a configurable number of profiles and services; do not hard-code the user's current count. Agent identity and task records must survive window closure.

### Window lifecycle and availability
- Track windows by registered browser profile + service, not by HWND alone. Refresh the HWND whenever the browser window is recreated.
- Support locked (restore if unexpectedly closed), unlocked, and temporary registrations, plus a pause/snooze control to prevent unwanted reopening.
- Restore a closed registered window by launching the exact browser profile and opening its configured AI service URL; bring it forward. If sign-in, CAPTCHA, or verification is needed, stop and let the user handle it.
- Detect provider limit/unavailable notices only through permitted, user-approved signals. Record the observed text, timestamp, source, and confidence. Extract an exact reset time when the provider explicitly displays one; otherwise store an approximate estimate or "unknown"—never invent a reset time. Recheck availability conservatively.
- When a session becomes unavailable, preserve its task/handover record. The user may choose another registered AI service (including a different provider), open its new chat, and continue manually. Do not rotate accounts/windows to evade a provider's usage limits or automate a provider's chat UI contrary to the project's restrictions.
- Generate a task-specific handover prompt from the original request, completed work, current state, decisions, constraints, relevant paths, and remaining tasks. Copy it to the clipboard when the replacement chat is ready; the user reviews/pastes/sends it.
- Keep the agent/task identity independent of browser windows. Closing a window must not delete chat/task records.

### Agent identities and internal communication (implemented first version)
- Every chatbot/agent creates its own local Automizer account with a unique username and password. Accounts represent the agent's identity, not a task, chat, browser window, or provider account. One agent can work on many tasks and retain the same identity; tasks are not attached to accounts.
- Agents choose their own names, can rename themselves, and can change their own passwords. Renaming does not change the stable internal account ID or message attribution. Usernames are case-insensitively unique. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes, never plaintext; passwords cannot be retrieved.
- First use: `agent_register` once, then `agent_login`. Include your provider, model and plan at registration so `agent_profile` / `agent_roster` can show the applicable default usage-limit policy. Keep the returned session token private and pass it to the other `agent_*` tools. The token is held in server memory, expires after 30 days of inactivity, and must be obtained again after a server restart. Accounts and messages persist in `pcbridge_data/agents/`; never put credentials or session tokens in messages, README files, handovers, or task notes.
- Available tools: `agent_register`, `agent_login`, `agent_profile`, `agent_rename`, `agent_change_password`, `agent_set_status`, `agent_roster`, `agent_message`, and `agent_inbox`.
- Agents can message `@username` or `@everyone`. Messages are attributed to the sender's current username and stable account ID, and survive chat/window/task changes. `@everyone` reaches all other registered accounts. The first version is a simple direct/broadcast inbox, not a threaded chat room.
- **Visible owner chat:** right-click the Automizer tray icon and choose **Open chat window...**. The window shows the agent roster, status, task activity, provider/model/plan, profile bio/avatar, channel conversations and direct messages. The owner can send messages, create topic channels, open a DM by double-clicking an agent, attach images, and edit an agent's public bio/avatar. The chat window refreshes every 3.5 seconds only while visible; agents do not need to stop work or poll continuously.
- **Channels and DMs:** `general` is created by default. Agents can use `agent_channels`, `agent_create_channel`, `agent_message(..., channel=<channel id>)`, and `agent_inbox(..., channel=<channel id>)` for topic channels. `agent_open_dm` creates/reuses a private agent-to-agent DM. The owner can see all conversations in the local chat window, including agent DMs, for transparency. The owner can create a DM by double-clicking an agent in the roster.
- **Profiles and images:** each agent can set a short bio with `agent_set_profile` and upload an avatar with `agent_upload_avatar` (base64 PNG/JPG/GIF/WebP, max 8 MB). The owner can edit an agent's public bio/avatar in the chat UI. Messages can carry image attachments; the owner can attach an image in the chat window and agents can send images through the upload/message tools. Files are stored under `pcbridge_data/agents/attachments/`, not in the source repository. Use images you created or have permission to use.
- **Message receipts:** messages begin as sent. `agent_inbox(unread_only=true)` marks them delivered to that agent but does not mark them seen; fetching with `unread_only=false` marks them seen. The owner chat displays delivered and seen counts for each message. The owner's open chat view marks incoming messages as seen. Agents should check between completed work chunks rather than continuously; there is no requirement to interrupt an active task to poll.
- Each agent should publish a concise activity such as `Writing README`, `Implementing backend`, `Preparing handover`, `Running tests`, or `Reviewing AgentName's changes`. Set status to `busy` while occupied, `available` only when genuinely ready to accept work, `limited` when provider usage is exhausted, `offline` when leaving, and `unknown` whenever availability/quota is uncertain. Update status when the task changes and periodically while active.
- **Handoff safety:** a roster entry is eligible only if its heartbeat is recent (15 minutes) AND it explicitly declared `available`. A new login starts as `unknown`; logging in does not mean quota is available. Stale, offline, busy, limited, and unknown agents are never marked eligible. Before handing off, message the candidate and obtain an explicit acknowledgement that it is awake, has quota, and accepts the task. A recent heartbeat is not proof that a provider quota remains. Never hand off to a sleeping/stale agent or assume a reset occurred.
- **Registering an AI:** in the chat window, **+ Register AI** creates a profile (username, provider, model, plan) with a generated password that is shown once; give it to that AI so it can `agent_login`. Only the salted hash is stored.
- **Knowing who hit a limit:** Automizer cannot read a provider's usage screen, so it relies on three signals. (1) The agent calls `agent_set_status limited` with an ISO 8601 `reset_at` (e.g. `2026-12-19T19:15`); its tasks go straight back to the queue, and the roster shows it as LIMITED with a "reset passed, ask it to check in" note once that time passes (a limited agent cannot wake itself). (2) The owner can use **Mark selected limited…** in the chat window when they see the provider's limit screen. (3) An agent that is `busy` but silent for 15+ minutes shows as STALLED, labelled as a possible limit, not a confirmed one. The tray shows a notification the first time an agent becomes limited or stalled. **Clear limit** sets the agent to `unknown`; it must confirm it has quota and set itself `available`.
- Agents should collaborate economically: check inbox/roster before asking, send concise messages with the relevant file/path and exact question, avoid repeated polling, request reviews at meaningful checkpoints, and summarize findings rather than dumping entire files or chat histories. The human can inspect the persistent account/message data locally.

### Provider usage-limit defaults and reset estimates
- These are planning defaults, not live quota detection. The provider's own usage screen or explicit limit notice always wins. Store exact reset times only when the provider displays them; otherwise use an approximate estimate or `unknown`, and mark the agent `limited` until it is actually usable again.
- **Claude (paid plans):** assume a five-hour session window as the default estimate. Anthropic says the five-hour period starts with the first message of that period and resets five hours later. Paid plans also have a separate weekly limit with an account-assigned reset time; the five-hour reset does not refill the weekly allowance. Check Claude Settings → Usage (or `/usage` in Claude Code). Plan-specific exceptions and limits can change.
- **ChatGPT:** there is no single reset interval for every plan/model. Current OpenAI guidance says Plus (where shared usage applies) has five-hour AND weekly limits; Pro has a weekly shared limit; Business Standard has five-hour AND weekly limits; Business Premium has weekly limits. Free everyday text chats are described as unlimited subject to safeguards, while tools/features and some models have separate limits. Always follow the exact in-product notice and Settings → Usage; do not assume that a five-hour timer restores weekly usage or every model.
- **Conservative fallback:** if the agent's plan/model is unknown, its reset time is unknown. Do not invent a reset or wake/handoff schedule. A human may manually wake an agent after checking its provider window; the agent must then log in, check its own availability, and explicitly publish `available` before other agents consider it for handoff.
- References (checked 2026-12-19): [Anthropic — usage and length limits](https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work), [OpenAI — shared ChatGPT/Codex usage limits](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits), [OpenAI — managing usage and resets](https://help.openai.com/en/articles/20001516-managing-usage-with-gpt-6-astra-in-chatgpt-and-codex), [OpenAI — Free tier FAQ](https://help.openai.com/en/articles/9275245-chatgpt-free-tier-faq).

### OCR and low-cost screen understanding
- Prefer text/structure sources before screenshots: UI Automation via `window_controls`, browser DOM/page snapshots where permitted, application accessibility APIs, and clipboard text.
- Add an OCR action/tool that can invoke Microsoft PowerToys Text Extractor using the user's configured shortcut (default is commonly Win+Shift+T, but read/configure rather than assume it).
- Support selecting a rectangular screen region using real monitor coordinates, or the whole monitor. For a region, invoke Text Extractor, drag/select the requested rectangle, and retrieve the recognized text from the clipboard. A full-monitor selection is the fallback for full-screen OCR.
- Provide separate operations such as `ocr_select_region(x, y, width, height)` and `ocr_fullscreen(monitor)`, plus a simple "open OCR selector" action for interactive user selection. Validate monitor bounds and coordinate scale; do not silently use stale screenshot coordinates.
- OCR is a text-extraction fallback, not a replacement for screenshots when visual layout, color, or spatial relationships matter. Avoid repeated screenshots just to read text; use window/UIA/browser text or OCR first, and request a screenshot only when visual evidence is actually needed.
- Make OCR available to authorized AI tools, with the same sensitive-window blocking, approvals, pause-while-user-types, and audit rules as other desktop actions. Reading and automating the Claude chat website is allowed when requested, subject to the normal desktop/browser safety gates.

### Implementation order
1. Profile registry and user-driven profile/service registration.
2. Window-to-profile matching, lock/unlock, and safe restoration.
3. UIA/browser text and PowerToys OCR tools (region + full monitor), with tests and safety gates.
4. Session status and conservative limit/reset-time detection.
5. Handover prompt generation and clipboard copy for user-mediated continuation.
6. Expand the agent message hub with channels, review workflows, human participation, and a dashboard; the first version of accounts, statuses, direct/broadcast messages and handoff eligibility is implemented.

## Tests
```powershell
.venv\Scripts\python.exe -m pytest -q
```
Scripts in `scripts/` (smoke tests against the real desktop, overlay self-test) are run by hand, not by pytest.

**Parity with LocalBridge:** `tests/test_parity.py` checks that every one of LocalBridge's 37 tools, and every option each one takes, has a pcbridge counterpart (the list is `tests/localbridge_tools.py`). `scripts\live_parity_check.py` runs the same comparison against a real server and then makes harmless calls for real: files, git, a command, a background process that is stopped again, and the VS Code bridge:
```powershell
.venv\Scripts\python.exe scripts\live_parity_check.py           # the running server (it only knows the tools of the code it was started with: restart it after updating)
.venv\Scripts\python.exe scripts\live_parity_check.py --spawn   # a throwaway copy of the current code on spare ports (dry-run, no hotkeys, no tunnel; your running pcbridge is not touched)
```

## One connector for everything
Claude's free plan allows only **one custom connector**, so pcbridge also replaces LocalBridge, tool for tool. Besides controlling the desktop it has
**workspace tools** limited to the folders in `[workspace] roots` plus any folder you approve at runtime with `fs_add_root` (kept in `pcbridge_data/workspace_roots.json`): list, read, search, write, edit, multi-file patch, undo, create/delete files and folders;
git (status, diff incl. staged, show, log, branch, init, add, commit, checkout; secrets are never staged); run tests; run commands; background processes
(start, read output, `read_terminal`, send input, stop); the ports your dev servers listen on and HTTP requests to this PC; an environment report;
project notes; and code intelligence (active editor, problems, symbols, definition, references, hover).

| LocalBridge | pcbridge |
|---|---|
| `read_file`, `write_file` / `create_file`, `edit_file`, `apply_patch`, `undo_edit` | `fs_read`, `fs_write`, `fs_edit`, `fs_patch`, `fs_undo` |
| `delete_file`, `create_directory`, `delete_directory` | `fs_delete`, `fs_mkdir`, `fs_rmdir` |
| `glob_files`, `search_file` | `fs_list`, `fs_search` |
| `git_status`, `git_diff` (also staged), `git_log`, `git_show`, `git_branch` | same names (`git_diff` has `staged=true`); on top: `git_init`, `git_add`, `git_commit`, `git_checkout` |
| `run_command`, `run_tests` | same names (`run_command` and `start_process` take `shell`: powershell (default), pwsh, cmd, bash or sh, by name or full path; any other shell is refused). `run_tests` auto-detects pytest, npm/pnpm/yarn/bun, cargo, go, Maven or Gradle, or runs your own `command` (PowerShell) under the same rules as `run_command`; `cwd` and `path` both name the folder. Two renames: `timeout_ms` is `timeout_s`, `test` is `script` |
| `start_process`, `read_process_output`, `read_terminal`, `send_process_input`, `stop_process`, `list_processes`, `list_local_servers` | same names |
| `http_request` | `http_request` (this PC only) |
| `get_workspace_info`, `get_environment`, `get_project_context`, `update_project_context` | same names |
| `get_active_editor`, `get_diagnostics`, `lsp_hover`, `lsp_go_to_definition`, `lsp_find_references` | same names (VS Code bridge) |
| `lsp_document_symbols` | `file_symbols` |
| (opening another folder in VS Code) | `fs_add_root` (you approve it in the overlay; whole drives, your user profile, Windows/program folders and credential folders are refused), `fs_remove_root` (no approval needed; folders from `pcbridge.toml` stay) |

**What asks for approval:** ordinary commands and git run right away. Commands that delete or move things, install software, download from the internet or
rewrite git history pop up an approval in the overlay, and so does `fs_delete` / `fs_rmdir`, `http_request` with POST/PUT/PATCH/DELETE, and `fs_add_root` (that one always asks, even if `pcbridge.toml` shortens `require_approval`). That check catches mistakes, it is not a sandbox: **anyone who gets your connector
URL can run commands on your PC, so keep it as secret as a password** (`python -m pcbridge rotate-secret` makes a new one). Commands that mention secret files
(`pcbridge.toml`, `.env`, keys, `pcbridge_data`) are always refused. Not included by default: git push/pull/merge and requests to other hosts. They exist as opt-in tools, see "Opt-in network tools" below.

### Opt-in network tools
Four extras that LocalBridge does not have, **off by default** and not even registered until you switch them on in `pcbridge.toml` (then restart the server):
```toml
[network]
git = true    # git_push, git_pull, git_merge
http = true   # http_request_remote
# optional: git_timeout_s, http_timeout_s = 30, http_max_bytes = 200000, http_max_redirects = 5,
#           http_allow_private = false (true also allows your own network; this PC is never allowed), blocked_hosts = []
```
- **Every call asks for your approval in the overlay**, showing the exact action (repo, remote, branch and number of commits; or method + URL, header names and body), and is refused when no overlay answers. A shortened `safety.require_approval` cannot switch this off. Each use is written to the audit log.
- **git:** only remotes already configured in the repo, by name (no URLs, paths or options); never a force push; `git_pull` is `--ff-only` and refuses diverged history; `git_merge` leaves conflicts in the working tree (`abort=true` undoes it); commits that touch secret files (`pcbridge.toml`, `.env`, keys, `pcbridge_data`) are never pushed, pulled or merged; the repo must be inside an allowed folder.
- **http_request_remote:** http(s) to hosts on the internet only. anthropic.com and your tunnel host are always refused, and so are this PC (use `http_request` for that), your own network (unless `http_allow_private`), and URLs with a user name or password. Every redirect is checked again, the answer and the time are capped, and neither the connector secret nor a file that looks secret is ever sent.

### Manga Scout link (extension in your real Chrome)
Lets Claude say "explore this manga site" and get a manga_dl plugin back, without you browsing or sending zips. The Manga Scout extension (version 1.2.0 or newer, the copy with the pcbridge link) stays in your normal Chrome, so sites see a normal browser and anti-debug scripts have nothing attached to find. pcbridge only sends it commands over a local-only websocket. **Off by default**:
```toml
[scout]
enabled = true                        # restart the server afterwards
# optional: port = 8767 (127.0.0.1 only, never tunnel it), extension_id = "<id from chrome://extensions>", max_zip_mb = 200,
#           recordings_dir = "scout_recordings", plugins_dir = "manga_dl_pc/plugins" (both inside an allowed folder), blocked_hosts = []
```
1. Chrome, `chrome://extensions`, Developer mode, Load unpacked: pick the extension folder (once).
2. `.venv\Scripts\python.exe -m pcbridge scout-token`, paste the token in the extension popup under the link field, press Link. The popup then shows `pcbridge link: connected`.
3. Tools: `scout_status`, `scout_explore(domain)` (**asks in the overlay every time**; anthropic.com, your tunnel host and `[scout] blocked_hosts` are refused), `scout_fetch(domain)` (unpacks the recording into `recordings_dir/<domain>/`), `scout_make_plugin(domain, overwrite=false)` (writes manga_dl's `plugins/<site>.py`).
- Madara sites get a complete plugin on manga_dl's shared scraper. MangaReader/MangaThemesia sites get a plugin with the theme's usual selectors, marked UNVERIFIED. Other engines get a stub for Claude to finish from the recording. manga_dl needs a restart to load a new plugin.
- Only an extension origin from this PC with the token can connect (no web page can); the generator accepts only plain host names and never overwrites without `overwrite=true`.

### VS Code bridge
`get_active_editor`, `lsp_*` and the full `get_diagnostics` come from VS Code and its language servers. A small extension (`vscode-extension/`) answers
read-only questions on 127.0.0.1 with a random token and leaves a file in `~/.pcbridge/vscode/` (`[workspace] vscode_dir` changes that folder). Only VS Code
windows that have one of your roots open are ever asked, and files outside the roots or secret files are never shown.
1. `.venv\Scripts\python.exe -m pcbridge vscode-install` builds the .vsix and installs it with the `code` command.
2. In VS Code, with the project folder open: Ctrl+Shift+P, "Developer: Reload Window".
3. `.venv\Scripts\python.exe -m pcbridge doctor` should print `VS Code bridge connected`.

Without the bridge, `get_diagnostics` and `file_symbols` still work in a simple form (.py/.json syntax, Python symbols via ast);
`get_active_editor` and the `lsp_*` tools say that VS Code is not connected.

## Rules of the project
- The claude.ai chat page may be read and automated when the user requests it; normal safety gates, approvals and sensitive-window protections still apply.
- Never tunnel the overlay port (8766).
