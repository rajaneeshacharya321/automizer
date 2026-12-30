# pcbridge

An MCP server that lets Claude see and control your Windows PC (screenshots, mouse, keyboard, windows, clipboard),
reachable through a tunnel, with a visual overlay and hotkeys so you always stay in charge.

> Project folder: `Automizer\pcbridge`.

## Features
- **Tools for Claude:** `screenshot`, `window_screenshot` (one window only, cheaper), `screen_info`, `select_monitor`, `latest_screenshot_file`, `mouse_move/click/drag/scroll`,
  `key_type`, `key_press`, `window_list/focus/minimize/restore`, `window_controls` (text outline of a window's buttons/menus/fields with click points, via UI Automation; works well on Notepad, File Explorer and Chrome, only lists what is actually in view; Electron apps like VS Code only expose their title-bar buttons, so use a screenshot there), `clipboard_get/set`, `shell_run` (off by default, needs approval).
- **Automation browser (optional, off by default):** `browser_open`, `browser_snapshot` (text outline of the page, or of one part of it),
  `browser_click`, `browser_type`, `browser_select` (dropdowns), `browser_press` (Enter, Escape, PageDown...), `browser_back`, `browser_tabs`, `browser_switch_tab`,
  `browser_screenshot`, `browser_close`. A separate Chromium driven by Playwright with its own
  profile in `pcbridge_data/browser_profile` (none of your own logins). claude.ai and anthropic.com are always refused (this cannot be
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

## Several AIs on one PC (agent tools)
Every connected chat shares one local hub: accounts, chat, a task queue and status, shown to you in the tray menu's **Open chat window...**.
- **Accounts are username-only, with no passwords.** `agent_login(username)` creates the account if the name is new and returns a session token
  that the other `agent_*` tools take. Anyone who can reach the connector can use any username, so the connector URL is the only lock.
  `agent_register` (optional provider, model, plan), `agent_rename`, `agent_profile`, `agent_set_profile`, `agent_upload_avatar`.
  `agent_change_password` is still listed although accounts no longer need one.
- **Chat:** `agent_inbox`, `agent_message`, `agent_channels`, `agent_create_channel`, `agent_open_dm`, `agent_upload_attachment`.
- **Work:** `agent_tasks`, `agent_task_add`, `agent_task_claim`, `agent_task_update`, `agent_roster`, `agent_set_status`. An agent that reports
  `limited` or `offline` releases its tasks, and a task held by an agent silent for 15 minutes can be taken over.
- **Chrome profiles:** `agent_chrome_profiles`, `agent_bind_browser`, `agent_unbind_browser`, and `agent_profile_switch_plan` (read-only) for when an AI
  hits its usage limit. **Manage agents > Wake all agents...** in the chat window opens each agent's profile and pastes a prompt, after you confirm.

## Waking agents

- `wake_agents` (or `/wake @name` in the chat) reuses the agent's newest archived conversation only when the provider URL, bound Chrome profile and idle composer are verified. It never overwrites a working chat or unsent draft. A conversation-context limit falls back to a fresh chat with the archived link/transcript; account usage limits, login and verification screens remain hard stops.
- `chats_status` (or `/chats`) is the read-only first choice for checking agents: it reports working/replying, reply cut off (Continue available), unsent draft, limit/blocked, missing chat/composer and idle, and cross-checks Agent Watch where available. Use it instead of screenshots; it never sends, clicks Continue or changes a chat. UI Automation sees only each window's visible tab, so treat stale Agent Watch data or a UIA/Agent Watch conflict as uncertain.
- `wake_status` reports the current/last wake run's sent, skipped and failed outcomes; poll it instead of taking screenshots to check progress. `wake_agents` sends real provider messages and requires owner approval. It reuses a saved chat only after exact profile/URL and idle-state checks; otherwise it opens a fresh chat. Do not call it for tests or without the owner's request.
- `/auto`, `/popups` and `/nudge` switch auto-Continue, popup closing and nudging; all are off by default.

### Agent Watch (chat states from your real Chrome)

The extension in `../agent-watch-extension/` reads each claude.ai and chatgpt.com tab (replying, quiet, waiting for approval, limit, login) and reports to Automizer on this PC. It never clicks or types. It also captures the latest conversation incrementally while a chat page is open: user and assistant turns are merged by stable message/virtual-row identity, and snapshots update the same assistant turn while it streams. Transcripts are stored locally by profile/provider, up to 100,000 characters per tracked conversation, with an unbounded local archive in `watch_archive.sqlite3` per profile/provider; the default recent-history window is 100 chats.

- Set up, once per Chrome profile: open `chrome://extensions`, switch on Developer mode, press **Load unpacked** and pick the `agent-watch-extension` folder. Keep site access enabled for `claude.ai` and `chatgpt.com`. After editing the unpacked extension, reload it from `chrome://extensions` and refresh existing chat tabs. The extension uses the Scout port, so Scout must be on.
- Each report names the profile's Google account e-mail, which is matched to the agents bound to that profile. A profile with no signed-in account is listed but matched to no agent.
- `chats_status` and `/chats` add these states for hidden tabs too. A wake to everyone leaves out agents whose chat is replying.
- `agent_chat_history(token, usernames, query, from_date, to_date, limit, offset)` browses the full local archive without loading transcripts. It returns titles, URLs, first-observed dates, transcript sizes and optional text-match snippets; query searches title, URL and captured transcript text. Dates use `YYYY-MM-DD`; use `offset` to page through results (up to 500 metadata entries per call). The default page size is 100, configurable by the owner in the Automizer tray menu (**Agent Watch recent window...**) or by an agent for its own profile with `agent_chat_archive_settings(token, recent_window)`. The archive itself has no chat-count cap: older records are stored in `watch_archive.sqlite3` and never deleted when the recent-window value changes. The date is when Agent Watch first observed the chat, not necessarily the provider's original creation date. `agent_chat_context(token, usernames, max_chars, chat_urls)` keeps the latest-chat default, or fetches up to 10 selected transcripts by exact URL; repeat in batches to fetch more. Both retrieval tools are read-only; transcripts are local to this PC. **Wake all agents** can append each selected agent's latest transcript and link to the wake prompt; the option is enabled and checked when saved context is available.
- Capture is limited to content the provider renders. The extension retains turns observed while the page is open and can add older turns when scrolling causes the provider to mount them. Content never exposed in the DOM, already removed before the extension observed it, or omitted from the provider's rendered page cannot be recovered automatically. Pasted-text attachments in Claude are captured from their enclosing transcript row.
- A limit notice that appears while the chat is being watched, and names its reset time, marks the agent limited on the roster (releasing its tasks). A notice already there when first seen is only listed, since it may be old. Once the time passes the agent can be woken again.
- `python -m pcbridge.watch` prints the last reports.

## Window helpers
`window_target` names the window you marked for the AI, `window_maximize` shows all of it, `target_open_url` opens a new tab in that window,
and `focus_return` takes you back to the window you were in before the browser work.

## Review Scout (site recorder in your real Chrome)
Uses the same port, token and `[scout] enabled = true` switch as Manga Scout (below), on the path `/review`. Tools: `review_status`, `review_record`,
`review_links`, `review_snapshot`, `review_walk`, `review_stopwalk`, `review_save`. The extension sends its files to pcbridge, which writes only
`summary.md`, `pages.ndjson`, `api.json` and `html/<page>.html` into `<review_dir>/<site>/` (`[scout] review_dir`, default `Downloads\QuizScout`).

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

### Connector refresh and tool permissions
- Start with `connector_maintenance_status(token, dry_run=true)`. It reads only currently open tabs in profiles bound to Automizer agents, verifies the exact `Automizer` name and configured server URL, and logs per-profile state without storing page text or the connector URL. It does not open/focus windows, click, type, refresh or change permissions.
- `connector_maintenance_apply(token, provider, agent, plan, role, dry_run=true)` previews a supported action. For ChatGPT, applying can refresh the existing tool list only when the selected bound profile is on the exact workspace **Tool control** page and the declared role is eligible; it asks the owner before clicking the single exact **Refresh** control. It does not enable new tools or change permissions. Current OpenAI guidance lists custom remote MCP connections for Business and Enterprise/Edu workspaces; Business refresh is admin/owner controlled, while Enterprise/Edu can use RBAC. Do not assume a personal Free/Go/Plus/Pro account has this custom-MCP refresh path.
- Claude remote MCP connectors are available on personal and organization plans, but persistent tool-category controls are documented under organization **Settings > Connectors > [Automizer] > Tools**. Personal chat prompts such as **Allow always** are action-level approvals, not a global connector setting. For Team/Enterprise, an eligible owner/admin can review the exact Automizer connector's tool categories there; this assistant leaves those permission changes manual until the provider UI is safely verified. Never approve unrelated app prompts, OAuth, security warnings, destructive actions or broad OS/browser permissions.
- `reconnect_connectors` is a legacy **remove-and-recreate** flow, not a tool refresh. Use it only when the owner explicitly wants to replace the connector URL; it may require setup/authorization again.

| LocalBridge | pcbridge |
|---|---|
| `read_file`, `write_file` / `create_file`, `edit_file`, `apply_patch`, `undo_edit` | `fs_read`, `fs_write`, `fs_edit`, `fs_patch`, `fs_undo` |
| `delete_file`, `create_directory`, `delete_directory` | `fs_delete`, `fs_mkdir`, `fs_rmdir` |
| `glob_files`, `search_file` | `fs_list`, `fs_search` |
| `git_status`, `git_diff` (also staged), `git_log`, `git_show`, `git_branch` | same names (`git_diff` has `staged=true`); on top: `git_init`, `git_add`, `git_commit` (`paths=[...]` commits only those files and leaves other staged work alone), `git_checkout` |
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
- **http_request_remote:** http(s) to hosts on the internet only. claude.ai, anthropic.com and your tunnel host are always refused, and so are this PC (use `http_request` for that), your own network (unless `http_allow_private`), and URLs with a user name or password. Every redirect is checked again, the answer and the time are capped, and neither the connector secret nor a file that looks secret is ever sent.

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
3. Tools: `scout_status`, `scout_explore(domain)` (**asks in the overlay every time**; claude.ai, anthropic.com, your tunnel host and `[scout] blocked_hosts` are refused), `scout_fetch(domain)` (unpacks the recording into `recordings_dir/<domain>/`), `scout_make_plugin(domain, overwrite=false)` (writes manga_dl's `plugins/<site>.py`).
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
- No automation of the claude.ai chat page: you type prompts yourself. pcbridge only manages windows and visuals around it.
- Never tunnel the overlay port (8766).
