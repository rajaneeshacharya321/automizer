# pcbridge handover

Read this first if you are a new Claude session picking this project up. Project folder: `Downloads\Automizer\pcbridge`
(workspace root is `Automizer`). Python venv: `.venv` (use `.venv\Scripts\python.exe` for pytest and `scripts/`: the system Python has no deps; only `python -m pcbridge ...` hops to the venv by itself).

## Rule for every Claude session on this project (set by the user)
After ANY change to the project (code, config, scripts, decisions, test results), update this file BEFORE ending your reply:
adjust Layout, Run, Tested vs not tested, Next steps and Gotchas so they match reality, and keep it short. A session can end
at any moment because of usage limits, so do not leave the update for later. Never mark something "tested" unless it was
actually run.

## What it is
The user's own replacement for LocalBridge: an MCP server that lets Claude control their Windows PC
(screenshot, mouse, keyboard, windows, clipboard), reachable through a tunnel (ngrok static domain or Cloudflare),
plus a hotkey layer and a visual overlay. Phone (ADB) and Linux are later phases. The user is "vibecoding",
prefers Python, and wants a clean, polished feel (no stray console windows).

## Hard rule: no automation of claude.ai
The user does NOT want to automate or script the claude.ai chat page, and does not want account/window rotation to
dodge limits. The user types prompts into Claude's own chat box by hand. The app only does window management
(focus / return / minimize) and visuals around it. Do not add anything that types into or reads the Claude page.
Legit automation path, if wanted later: Claude API / Claude Code / Agent SDK, with the bridge as an MCP server.

## Layout
- `pcbridge.pyw` one-click entry (run with `pythonw`): tray overlay + hidden server (+ tunnel). `scripts/make_shortcut.ps1` makes `pcbridge.lnk`
  (already created in the project folder). Startup errors: `pcbridge_data/launcher_crash.log`
- `pcbridge/server.py` MCP server (streamable HTTP, secret path `/<secret>/mcp`) wrapped in `guard.py`; `instructions(cfg)` builds the server
  instructions (adds a window_controls hint always, and a browser_* hint only when the browser is enabled), plus the local-only overlay websocket (port 8766)
- `pcbridge/guard.py` `AuthGuard`: outermost ASGI layer. Wrong path -> 404 + audit line; more than `max_bad_requests`/min -> 429 (the real secret is never throttled)
- `pcbridge/admin.py` CLI helpers: init, url, set-host, rotate-secret, doctor (+ small line-based toml editors)
- `pcbridge/launcher.py` `ServerProcess` / `TunnelProcess`: hidden children in a Windows job object (die with the overlay, no orphans); use `python.exe`, not pythonw
- `pcbridge/tools/` screen, input, windows, clipboard, shell (shell is OFF by default)
- `pcbridge/backends/` `windows.py` + `winapi.py` (real), `dry.py` (fake desktop), `base.py`
- `pcbridge/safety.py` panic stop, pause while user types, rate limit, blocked window keywords, approvals, audit log
- `pcbridge/context.py` `Ctx.action()` wrapper: gate -> announce intent -> short delay -> run -> done
- `pcbridge/hotkeys.py` Windows low-level hook (pynput). Physical keys only; injected keys ignored. Emergency keys `hotkeys.panic` (default `ctrl+alt+insert`) and `hotkeys.reset` (default `ctrl+alt+shift+insert`), configurable since 2026-12-06 because the user's laptop keyboard has no Pause key (the pause symbol on F4 is the media key): checked FIRST, before the trigger; a matched media key (e.g. `playpause`) is swallowed so the player does not react; an unusable setting falls back to the defaults and says so (event + console line). `pcbridge/hotkey_spec.py` parses, validates and prettifies the strings, free of pynput so the overlay can use it too (Ctrl+Pause reaches a hook as Break 0x03, so `pause` matches both codes). Overlay texts show the configured keys. The user chose "make it configurable" and never picked between Insert and Ctrl+Alt+Play/Pause: Insert is the default that was set, `panic = "ctrl+alt+playpause"` in the toml switches to F4 (with Fn lock on F4 sends plain F4, so that is the weaker choice)
- `pcbridge/overlay/app.py` PySide6 overlay + tray (effect switches, server/tunnel start/stop/restart, Real desktop mode switch)
- `pcbridge/config.py` defaults + optional `pcbridge.toml`; data dir `pcbridge_data/` (audit.jsonl, overlay.json, server.log, tunnel.log).
  Keys added: `server.public_host` (tunnel hostname, auto-added to allowed hosts/origins), `server.max_bad_requests`, `tunnel.command` (list)
- `scripts/` (run by hand, pytest never collects them): smoke_windows, list_windows, copilot_key_test, overlay_selftest, overlay_demo, launcher_test, overlay_launch_test, ws_live_test (overlay websocket), make_shortcut.ps1, and the LocalBridge-parity checks: `live_parity_check.py` (compares the server's tool names + options with `tests/localbridge_tools.py`, then 25 checks in all: files, git, environment, one `run_command`, a refused secret-file command, a background process started/read/stopped, the http_request refusal, the VS Code bridge; `--spawn` = throwaway dry-run copy of the CURRENT code on spare ports with its own data folder, without it the RUNNING server (restart it first after code changes); `--names-only`; prints no secrets, changes no file) and `vscode_install_test.py` (builds the .vsix, installs it with the real `code` into a THROWAWAY profile, lists extensions; the real profile is untouched)
- `pcbridge/monitors.py` pure helpers (`match_screen`, `relative_rect`) so the overlay can follow the controlled monitor
- `README.md` user-facing overview (keep in sync when features change)
- Workspace tools (LocalBridge replacement, only registered when `[workspace] roots` is non-empty): `pcbridge/workspace.py` (`Workspace`: path jail via resolve()
  incl. `..`/symlinks, `blocked_files` secrets, pcbridge_data off limits, skip_dirs, per-file undo snapshots in `pcbridge_data/undo`, 20 deep) + `pcbridge/tools/files.py`
  (`fs_roots/fs_list/fs_read/fs_search/fs_write/fs_edit/fs_undo/fs_delete`; fs_delete needs overlay approval). `shell_run(command, cwd="")` now accepts a cwd that must
  be inside a root (still OFF by default, allowlist + approval). Config: `[workspace] roots = ['C:\\Users\\alexis\\Downloads\\Automizer']` is set in pcbridge.toml (user did it 2026-12-05; server restart needed to pick it up).
- Dev tools `pcbridge/tools/dev.py` (registered with the fs tools): `git_status/git_diff(staged)/git_log/git_show/git_branch` (read-only, fixed argv, no shell, cwd inside a root, blocked_files excluded from diffs) and `run_tests(path|cwd, args, script, timeout_s, command)` (auto-detects pytest / npm / cargo / go / Maven / Gradle, 300 s limit; WITH `command` it runs that PowerShell command instead, through `ctx.prepare_command` from ops.py, so it gets run_command's secret refusal and risky-approval rules (`run_command_risky`); NO approval for ordinary runs by default since 2026-12-05: user asked for fewer prompts; add `run_tests` to `safety.require_approval` to ask again).
- Ops tools `pcbridge/tools/ops.py` (LocalBridge parity part 2, registered after dev): `run_command(command, cwd, timeout_s, shell)` (PowerShell default, `shell="cmd"` optional, 60 s default, 600 max, kills the process tree on timeout),
  `start_process/read_process_output/list_processes/stop_process` (reader thread per process, ids p1,p2.., all killed at exit; the server's job object also kills them), git writes `git_init` (also writes .gitignore with secrets/.venv/pcbridge_data),
  `git_add`, `git_commit` (falls back to identity pcbridge/pcbridge@localhost when git has none; never pushes), `git_checkout`, plus `get_workspace_info`, `get_project_context/update_project_context`
  (notes live in `pcbridge_data/project_context.json`), `get_diagnostics` (syntax errors of .py/.json only, no language server) and `file_symbols` (python via ast).
  APPROVAL MODEL (user decision 2026-12-05: "shouldn't need to ask permission"): ordinary commands and all git writes run without a prompt. Commands that look destructive/installing/downloading/history-rewriting
  (`RISKY` regex in ops.py: rm/del/Remove-Item/move/curl/iwr/pip|npm install/git push|reset|clean|rebase.., encoded commands) run as tool `run_command_risky`, which IS in the default `require_approval`.
  `fs_delete` also still asks. The regex is a mistake catcher, NOT a sandbox: whoever holds the connector URL can run any non-flagged command, so treat the URL as a password (README says so).
  Commands that mention secrets (`pcbridge.toml`, `*.toml`, ngrok, .env, keys, `pcbridge_data`) are refused outright by `mentions_secret` (word-level check, evadable by someone determined). Git never stages blocked files or pcbridge_data
  (pathspec excludes plus an unstage pass). Left out on purpose: git push/pull/merge and HTTP to anything but this PC (all 37 LocalBridge tools have a counterpart, `tests/test_parity.py` guards it, README has the name table). `read_terminal(process_id, max_lines)` = recent output of our background processes without consuming it (there is no VS Code terminal to scrape); `read_process_output` also takes `max_bytes`.
- Code + system tools (LocalBridge parity part 3; registered in `tools/__init__.py` after ops, ORDER MATTERS: `system` reads `ctx.processes`, `code` reads `ctx.workspace`).
  `tools/system.py`: `get_environment` (OS, shells, versions of git/node/npm/pnpm/yarn/bun/python/py/cargo/go/java/dotnet/docker/code, and per workspace folder its project type + package manager; a superset of LocalBridge's report; no environment variables), `list_local_servers` (netstat + process tree of our background processes), `http_request` (loopback only, no redirects, blocks pcbridge's ports and the ngrok inspector 4040-4049, secret names in the URL refused; POST/PUT/PATCH/DELETE go through approval as `run_command_risky`).
  `tools/code.py`: `get_active_editor`, `get_diagnostics`, `file_symbols`, `lsp_go_to_definition/lsp_find_references/lsp_hover`, answered by VS Code through `vscode_bridge.py` (HTTP to the extension in `vscode-extension/`, which announces itself with a port + random token in `~/.pcbridge/vscode/`, config `[workspace] vscode_dir`; only windows that have an allowed root open are asked; secret/outside files never shown).
  Without the bridge: diagnostics = .py/.json syntax check, symbols = ast/regex, the rest say "VS Code is not connected". `vscode_install.py` builds the .vsix by hand (zip, no Node) and installs it: CLI `python -m pcbridge vscode-install`; `doctor` has a `VS Code bridge` line (WARN when not reachable, never FAIL).
  `server.instructions(cfg)` adds `WORKSPACE_HINT` (tool overview for Claude) only when `[workspace] roots` is set.
- Parity source of truth: `tests/localbridge_tools.py` = LocalBridge's 37 tools with every option, copied from LocalBridge's own tool schemas (all 37 re-compared with the live LocalBridge schemas on 2026-12-06: no differences), plus `RENAMED` (file->path, isRegex->regex, timeout_ms->timeout_s, test->script, input->text; every other camelCase option is snake_case) and `EXTRA_OPTIONS` (`git_diff(staged)` stands in for `git_staged_diff`). If LocalBridge ever gets a new tool or option, add it there and `test_parity.py` / `live_parity_check.py` show the gap.
- `python -m pcbridge ...` works with ANY Python: `__main__.use_project_python()` re-runs the command with `.venv` when the Python that was typed cannot import `mcp` (stderr says so; env `PCBRIDGE_NO_HOP` stops a loop; without a `.venv` nothing happens). Checked live with the system Python 3.12 (`log -n 2`) and by 4 tests in `test_cli.py`.
- `tests/` 151 pytest tests (full run 2026-12-06 after the hotkey change: 151 passed in 52 s; `test_hotkeys.py` 21 is new: the hotkey strings, the fallback to the defaults, and `Hotkeys._filter` fed with fake key events for the default, a configured, a Break (Ctrl+Pause) and a swallowed media-key chord; the other 130 passed on their own earlier that day in 51 s; the 120 itemised below + `test_parity_behaviour.py` 10: run_tests(command), fs_patch/fs_mkdir/fs_delete/fs_rmdir, fs_add_root/fs_remove_root + the refusal rules, git_branch/git_show/git_diff(staged), the `shell` option): `test_tools.py` 11, `test_hardening.py` 14, `test_extras.py` 7, `test_monitors.py` 7, `test_browser.py` 8, `test_uia.py` 2, `test_workspace.py` 5, `test_dev.py` 4, `test_ops.py` 39, `test_code_system.py` 15 (fake VS Code window over HTTP, system tools, doctor check, installer with fake `code.cmd`), `test_parity.py` 4 (every LocalBridge tool and every one of its options exists on a counterpart, the gap checker itself, option spellings), `test_cli.py` 4 (`python -m pcbridge` run with a Python that lacks the packages hops to `.venv`). `pytest.ini` has `testpaths = tests` so pytest does not import `scripts/`
- UI Automation: tool `window_controls(handle, max_items)` -> `Backend.ui_controls()` (Windows impl uses the `uiautomation` package, installed in `.venv`, added to
  requirements.txt; walks the tree inside `UIAutomationInitializerInThread`, skips offscreen/unnamed controls, never reads field contents; also drops controls whose
  centre is outside the window rect (`base.visible_in`, UIA does not flag scrolled-away Notepad tabs as offscreen) and strips icon-font glyphs from names
  (`base.clean_control_name`)). It resets `ctx.view`
  to 1:1 so `mouse_click` with the printed `[x,y]` hits the control. Obeys `block_screenshots_when_sensitive`.
- Screen tools: `screenshot`, `window_screenshot(handle)` (crops to one window, clipped to the active monitor; tool return type must stay `list`, a `list | str`
  union crashed MCPServer), `screen_info`, `select_monitor`. Config `safety.block_screenshots_when_sensitive` (default False, the old behaviour: only input is
  refused for sensitive windows) makes screenshots/window_screenshot refuse too.
- Multi-monitor: `Backend.monitors()/set_monitor()/monitor_rect()`; tools `screen_info` (lists monitors) and `select_monitor(n)`; server publishes a
  `monitor` event (also sent to a freshly connected overlay) and `Canvas.follow_monitor` moves the overlay window onto that screen and shifts the dim hole by the monitor origin
- Browser (Playwright): `pcbridge/browser.py` (`Browser` lazy persistent Chromium context in `pcbridge_data/browser_profile`, `check_url`/`host_blocked`,
  a context-wide route guard that answers navigations to blocked hosts with a 403 stub) + `pcbridge/tools/browser.py` (`browser_open/snapshot(target="")/click/type/select/press/back/tabs/switch_tab/screenshot/close`;
  failing locators wait out a 5 s timeout, so the browser test takes ~12 s; `browser_press` only accepts key names
  matching `KEY_RE`, not free text;
  only registered when `browser.enabled`; sets `ctx.browser`). Config `[browser]` enabled (False), headless (False), blocked_hosts (claude.ai, anthropic.com), max_snapshot_chars.
  Password inputs are refused. New tabs/popups are followed (`context.on("page")`; `browser_click` checks `OPENS_TAB_JS` first: links/forms
  with a target other than _self/_parent/_top get up to 2 s for their tab, every other click only 0.15 s for fast JS popups). `serve()` closes the browser in a `finally`. `ALWAYS_BLOCKED`
  (claude.ai, anthropic.com) is merged into the configured list in code (`effective_blocked_hosts`), so the toml cannot unblock them.
  Turning it on: toml, or `serve --browser` (sets `cfg.browser.enabled`), or the tray switch "Automation browser" (overlay.json key `browser`,
  passed by `ServerProcess.start/restart(browser=...)`, toggling restarts a running server; disabled + checked when the toml already enables it).
  Live-checked: `ServerProcess(dry_run=True, browser=True)` -> server.log banner "(dry-run, browser)", doctor PASS, port freed on stop.
  The tray switch itself has not been clicked on screen (headless checks only). Overlay `LABELS` has friendly texts for browser_* and window_controls.
  `doctor` calls `admin.browser_checks(cfg)` (playwright importable + Chromium executable present; real run here: PASS). `playwright` is in requirements.txt and installed in `.venv`, Chromium is installed (headless test passes).
- Extras: tool `latest_screenshot_file` (every screenshot is also saved to `pcbridge_data/latest_screenshot.jpg|png`, switch off with
  `screen.save_latest = false`); tray shows "Pinned Claude window: ..." + "Forget pinned window" (ws messages `pin` / `forget_pin`, state lives in
  `Hotkeys`, reachable as `ctx.hotkeys`); tray "Action log..." viewer and CLI `python -m pcbridge log -n 30` (both read `audit.jsonl`)

## Run
1. `.venv\Scripts\python.exe -m pcbridge init` (once; writes `pcbridge.toml` with the URL secret)
2. Easiest: double-click `pcbridge.lnk` (or `.venv\Scripts\pythonw.exe pcbridge.pyw`). Starts overlay + server in DRY-RUN; the tray menu has
   "Real desktop mode" (asks for confirmation, persists in `overlay.json`), Start/Stop/Restart server, tunnel switch, effect switches. Quit stops everything.
3. Manual: `.venv\Scripts\python.exe -m pcbridge serve --dry-run` and `.venv\Scripts\python.exe -m pcbridge.overlay [--serve]`
4. Tunnel: `python -m pcbridge set-host <hostname> [--ngrok]` (`--ngrok` also writes `[tunnel] command = ["ngrok","http","--url=<host>","8765"]`),
   then `python -m pcbridge url` for the connector URL, `python -m pcbridge doctor` to check everything, `rotate-secret` if the URL leaks.

## Hotkey flow (works, tested by the user on real hardware)
- Trigger = Copilot key (sends physical LWin+LShift+F23; we swallow F23). Windows' Copilot-key setting is left at "None selected".
  Fallback: set `hotkeys.trigger = "ctrl+alt+space"`.
- Press trigger while a Claude Chrome window is focused -> that window is PINNED (5 Claude windows can be open; never guess).
  With several windows and none focused/pinned: console message + low beep.
- From another window: trigger jumps to the pinned Claude window and pauses the agent; physical Enter (no Shift) returns to the
  previous window (or minimizes if there was none); Esc cancels. Panic: Ctrl+Alt+Insert, reset: Ctrl+Alt+Shift+Insert (configurable, see `hotkeys.py` under Layout; it was Pause until 2026-12-06).

## Overlay (built; effects confirmed to look good by the user in a live demo)
Edge glow (white, red on panic), target ring contracting onto the click point, dimming of everything except the Claude window while
the user types, small action label. Each is switchable in the tray menu plus a master switch; settings persist in `pcbridge_data/overlay.json`.
Windows are click-through, never take focus, excluded from screen capture (so Claude's screenshots do not contain them).

## Security notes
- The secret in the URL is the only auth: treat the URL like a password. Secret must be 24+ chars when `public_host` is set (server refuses otherwise).
- The overlay websocket (8766) is loopback-only AND rejects any request with an `Origin` header, so web pages in the browser cannot connect,
  read events or answer approval prompts. Never tunnel port 8766 (server also refuses `overlay_port == port`).

## Tested vs not tested
Tested on the user's PC: pytest 151 passed on 2026-12-06 (the detail below is older and itemises the first 96; newer files are listed under Layout). LIVE on 2026-12-06 (run from a LocalBridge session on the user's PC): `scripts/live_parity_check.py` 25 of 25 checks PASS against a throwaway `--spawn` server AND against the user's RUNNING pcbridge (60 tools, all 37 LocalBridge tools with all their options present; its `get_environment` already lists docker, so it runs the current code); the VS Code bridge works against the REAL VS Code (extension `pcbridge.pcbridge-vscode` 0.1.0 is installed in the real profile, `doctor` says "VS Code bridge connected (1 window)", and problems, symbols, go-to-definition, hover and references of `fileUri` in `vscode-extension/extension.js` were answered by VS Code); `scripts/vscode_install_test.py` PASS (throwaway profile); `doctor` all PASS incl. the public ngrok URL; `python -m pcbridge` with the system Python hops to `.venv`. The `run_command_risky` approval prompt was seen and allowed (user-reported, 2026-12-06). (The `fs_delete` approval IS confirmed: in a pcbridge-connector chat on 2026-12-06 the user saw the Approve prompt for the scratch-file delete and approved it, so the approval gate works). NOT tested live: `run_tests(command=...)` through the connector. DONE 2026-12-06 in a pcbridge-connector chat (reported by that chat; the commit was checked with git_log): `git_init/add/commit` in the REAL Automizer folder (repo on main, first commit 9028edc, nothing pushed) and `get_active_editor` on README.md (VS Code bridge connected). Older detail: 96 pytest tests (`tests/test_ops.py` 38: risky/ordinary/secret command classification, run_command incl. exit codes, cwd and timeout, risky refused without overlay and run after a stubbed approval, background process start/read/stop, git init/add/commit/checkout incl. secrets never tracked and .gitignore, project notes, workspace info, diagnostics and symbols; all on tmp folders; `tests/test_dev.py` 4: git tools on a tmp repo incl. secret excluded from diff + outside-root refusal, run_tests runs real pytest on a tmp project without a prompt and asks only if configured; new `tests/test_workspace.py` 5: tools only listed with roots, read/list/search, edit/write/undo roundtrip, unique-match rule, outside-root + secret-file refusal; all via the dry backend on tmp dirs. `shell_run` cwd is untested (shell is off by default); browser: URL guard, always-blocked hosts, doctor checks, and a full headless Chromium flow against a local page incl. a blocked claude.ai link, refused password field, following a new tab, tabs/switch/press/back, select + scoped snapshot; guard 404/429, ws Origin gate, public_host/allowed hosts, toml editing, init/rotate/set-host, monitor tools + matching, window_screenshot, sensitive-screenshot option; all against the dry backend, not the real desktop);
overlay headless self-test incl. monitor-follow math (`scripts/overlay_selftest.py`, all PASS);
Windows backend smoke test (screenshot, windows, clipboard, injected-key filter); `ui_controls` run on real windows: VS Code 6 controls (title bar only, Electron limitation), Notepad 46, Chrome ~40, File Explorer 120 (hit the cap), all
under 0.5 s, none out of view, no glyph names (read-only runs; nothing clicked through it yet); real backend `monitors()` (one 2880x1800 monitor here) and the window-crop math on a real window (rects have -13 px invisible borders, clipped correctly); Copilot-key capture; hotkey flow in `--dry-run`;
overlay drawing (headless self-test + live demo with fake events).
Launcher: `scripts/launcher_test.py` and `scripts/overlay_launch_test.py` pass; `pythonw pcbridge.pyw` started overlay + dry-run server and killing
the overlay closed the server port (no leftovers). `python -m pcbridge doctor` against a live dry-run server: local initialize 200, wrong secret 404.
Not looked at on screen: the tray menu itself (headless only).
Real tunnel (2026-12-05): pcbridge has its OWN ngrok account/domain `shortly-cadet-bunkhouse.ngrok-free.dev` (LocalBridge keeps the user's other
domain; both run at once). Its authtoken lives in `pcbridge_data/ngrok.yml` (user added it themselves; never print it) and `[tunnel] command` passes
`--config <abs path to that file>`. Server + tunnel via ServerProcess/TunnelProcess in dry-run: doctor all PASS incl. the public URL; both stopped cleanly.
Connector (2026-12-05): user added pcbridge as Claude's custom connector; through it fs_roots, fs_list, git_status (correctly "not a git repository": Automizer has no .git) and the secret-file refusal on pcbridge.toml were called live and worked. run_tests ran live through the connector after the user approved it in the overlay: pytest on pcbridge, 58 passed, exit 0. fs_write, fs_edit and two-step fs_undo (restore, then remove) also ran live through the connector on a scratch file, which is gone again.
LIVE on the user's real keyboard 2026-12-06 (user-reported, after a server restart): Ctrl+Alt+Insert turned the overlay red and Ctrl+Alt+Shift+Insert cleared it (`server.log` has a "[pcbridge hotkey] emergency stop: ..." line at start). The first supervised run was done in Real desktop mode (user-reported; its first check confirmed the real desktop). NOT yet tested: server + overlay with real tool calls; the real prompt-dim via the Copilot key with the overlay running; multi-monitor on a REAL second screen (code + headless tests only: `select_monitor`, overlay follow, mixed-DPI placement).

Update 2026-12-06 (newer than the two paragraphs above where they differ):
- Supervised run (user-reported): `window_controls` FAILS on the script's own check window and the script returns early there, so its mouse and keyboard checks (move, click, typing, keys, drag, scroll) did NOT run. The other checks it reached passed.
- Follow-up (user-reported 2026-12-06, not re-run by Claude): that failure came from running the script in an Administrator PowerShell. Re-run from a NORMAL PowerShell, the supervised run passed 24/24.
- `window_controls` verified on Calculator (connector chat): clicking 7, +, 8, = at the printed points gave a display of 15.
- Approval gate verified live (user-reported): Deny blocked `fs_delete`, Approve deleted the file, `git push -h` ran after approval.
- Known cosmetic issues in `window_controls` output: controls are indented under "Open Navigation"; child Text entries repeat their parent's label.

## CURRENT GOAL (user decision 2026-12-05): replace LocalBridge
Claude free plan = ONE custom connector, and LocalBridge holds it. User chose to make pcbridge a full LocalBridge replacement: workspace
tools + commands with a cwd inside allowed roots. STATUS (2026-12-06): FULL PARITY, proven by tests and live. Every one of LocalBridge's 37 tools has a counterpart and every option it takes exists (`tests/localbridge_tools.py` + `tests/test_parity.py`; `scripts/live_parity_check.py` on the user's running server: 37 of 37 tools, 25 of 25 checks pass; README has the name table). The only differences are names: camelCase options are snake_case, `timeout_ms` is `timeout_s` (seconds), `test` is `script`, `file` is `path`, `isRegex` is `regex`, `input` is `text`, and `lsp_document_symbols` is `file_symbols`. pcbridge has more than LocalBridge (desktop control, `fs_add_root`/`fs_remove_root`, git init/add/commit/checkout, `latest_screenshot_file`). Real gaps found: (1) run_tests had no `command` option: FIXED 2026-12-05, `run_tests(command, cwd)` runs a custom test command under run_command's rules through `ctx.prepare_command` (set in ops.py, read lazily by dev.py), 3 tests; (2) the VS Code bridge (get_active_editor, lsp_*) was not installed on the real PC: FIXED, installed and live-checked 2026-12-06 (see Tested vs not tested). NOT done on purpose: git push/pull/merge, HTTP to anything but this PC. Baseline before this session's edits: `pytest -q` = 114 passed in 41.7 s; after: 124 passed in 50 s (both run 2026-12-05); 2026-12-06: 130 passed in 51 s (`test_parity.py` 2 -> 4, new `test_cli.py` 4). The code that had no behaviour test (fs_patch, fs_mkdir, fs_delete, fs_rmdir, fs_add_root/fs_remove_root, git_branch, git_show, git_diff(staged), the `shell` option) now has it in `tests/test_parity_behaviour.py`; before, test_parity only checked names/options.
The new code IS live: the user's running pcbridge answered all 37 tools on 2026-12-06. After any later code change restart it (tray Quit, then pcbridge.lnk) and rerun `live_parity_check.py`, because a running server only knows the code it was started with. `run_command` and `start_process`/`read_process_output`/`stop_process` ran live over real MCP HTTP in that check. git_init/add/commit in the REAL Automizer folder and the `run_command_risky` approval prompt are done (see Tested vs not tested).
The user's own step is DONE (2026-12-06, user-reported from a new chat; that session did not see the connector settings): Claude's custom-connector slot now points at pcbridge, and `fs_roots` and `get_environment` worked through it. `run_tests` called without `cwd` from the workspace root answered "No test setup found" because `pytest.ini` lives in `pcbridge/`: pass `cwd='pcbridge'` (re-run through the connector with it on 2026-12-06: 130 passed in 51.48 s, exit 0, no approval prompt; user-reported). The user should keep LocalBridge's URL somewhere safe in case of a rollback. The README has no "Roadmap" section any more, so there is nothing to update there.

## Next steps (agreed direction; user asked for 2-4 to be done in order)
1. DONE: one-click launcher.
2. DONE: tunnel + auth hardening, real ngrok run on pcbridge's own domain passed doctor (pcbridge has its OWN ngrok account/domain, LocalBridge keeps the user's other one; both run at once).
3. PARTLY DONE: tunnel host, `set-host`, tunnel, `doctor` and a first run through Claude's custom connector all passed on 2026-12-05 (see Tested). DONE 2026-12-06 (user-reported): the first real supervised run in Real desktop mode; the `window_controls` check on the script's own window failed and the script returned early, so the mouse and keyboard checks (move, click, typing, keys, drag, scroll) did NOT run.
4. DONE: small extras (tray items to show/forget the pinned window, `latest_screenshot_file` tool, action log viewer; see Extras under Layout).
5. DONE: Playwright browser module, UI Automation tree. Later: phone/ADB module, Linux (X11 first), Kaggle experiments (user's late-phase idea).
6. DONE 2026-12-06: LocalBridge parity (37 of 37 tools and options, VS Code bridge installed and live). DONE (user-reported 2026-12-06): connector slot swapped to pcbridge and a first check from a new chat passed for `fs_roots`, `get_environment` and `run_tests` (with `cwd='pcbridge'`: 130 passed; see CURRENT GOAL). Optional: open a NON-secret file in VS Code and ask `get_active_editor` once, which closes the one untested bridge path.

## Gotchas for the next session
- Administrator (elevated) windows are opaque to a non-elevated pcbridge: `window_controls` gets 0 items (UI Automation gave only an unnamed title bar on the admin PowerShell; no exception). LIKELY cause of the `--supervised` failure: script run from an admin shell, so the check window inherits elevation. NOT confirmed (shell used is unknown, no rerun yet). Diagnosed 2026-12-06: the check window launched by pcbridge, non-elevated, reads fine (3 connector calls + 3 fresh instances). Separate bug seen: on Qt windows the title bar buttons are dropped (root rect covers the client area only). Fix proposed, not applied.
- Elevation (user decision: pcbridge must NOT be run as administrator). pcbridge cannot read or control elevated windows or UAC prompts; input there has to be done by the user. So run `scripts/live_final_check.py` (all modes, especially `--supervised`) from a NORMAL PowerShell. Result: 24/24 from a normal PowerShell (user-reported). In code: `window_controls` now says when the target window is elevated and pcbridge is not (instead of "No named controls found"), `ui_controls` returns a `ControlList` whose `.errors` counts the controls it failed on (shown as "N UI Automation error(s)"), and `live_final_check.py` stops at once in an administrator shell, lists every planned check first, counts passed/failed/skipped/never run, and exits 1 if any check failed or never ran. Tests: `tests/test_elevation.py`.
- KNOWN, NOT FIXED: on Qt windows `window_controls` drops the title-bar buttons (minimize, maximize, close).
- Use the `shell: powershell` option of `run_command` for anything with quotes or pipes; plain cmd mangles quotes, `findstr` was unreliable here.
- LocalBridge's `start_process` + `stop_process` only kill the outer shell: the Python child can survive (this caused the demo to loop). Verify with
  `Get-CimInstance Win32_Process` and kill leftovers. (pcbridge's own `stop_process` is built to end the whole process tree; not re-checked with a Python child.)
- The overlay auto-reconnects to the overlay websocket forever; a fake server that closes connections makes it replay.
- `localbridge` file writes need the user's approval in VS Code.
- Windows build used `mcp` SDK v2 (`mcp.server.mcpserver.MCPServer`); ordinary errors are hidden from the model, so refusals use the
  `Blocked(ToolError)` type.
- Tests that start the server (`scripts/*_test.py`) use port 8765: stop any running pcbridge first. Never put `*_test.py` scripts where pytest collects them.
- Windows 11 Notepad is ONE tabbed process that restores the user's old tabs (some unsaved). `Start-Process notepad` opens a tab in it and the
  returned PID is a stub: NEVER kill notepad to clean up a test. Test UIA read-only against windows that are already open.
- Tests that fire many tool calls must raise `cfg.safety.max_actions_per_sec`, or the rate limiter refuses them (by design).
- `run_command` blocks reading environment variables in PowerShell (`$env:...`): pass values inline instead.
- `pcbridge.toml` holds the secret: do not print or paste it. `url` prints it on purpose; `doctor` masks it.
- `scripts/live_parity_check.py` without `--spawn` calls the running server with the secret from `pcbridge.toml` and never prints it. Its `get_active_editor` line says "outside the allowed folders or looks secret" while `pcbridge.toml` is the active editor in VS Code: that is the refusal working, still a PASS.
- LocalBridge's `edit_file` works on these LF-only files; when a line is very long (HANDOVER lines run to ~1500 characters) use a short unique fragment as `old_string`. Keep LocalBridge's shared project context (`update_project_context`) in step with this file.
