# Automizer "wake agents": plan and task list

Started 27 Dec 2026 by Gojo. Any agent can continue: take the first unfinished task, tick it, add a line to the log.
Queue tasks are titled `WAKE-1` … `WAKE-10`.

## What the owner asked (PC side only; the phone app is NOT part of this work)

1. Wake agents by command from Automizer, reliably (on slow pages the pasted text was lost).
2. A mode that notices a stopped Claude chat and presses Continue.
3. Send the same message to all agents, differing only in each agent's own name.
4. Close popups without AI: match what is on screen, click, carry on (like a macro).
5. Spend fewer Claude tokens: Automizer looks and clicks itself instead of agents taking screenshots.

## Where the code is

| File (under `pcbridge/`) | What it does |
|---|---|
| `pcbridge/wake_all.py` | Opens a chat per agent, types the prompt; slow-page checks (previous agent) |
| `pcbridge/automation.py` | UI Automation view of Chrome + watcher: Continue, popups, taught pictures, nudge (previous agent) |
| `pcbridge/tools/automation.py` | MCP tools `wake_agents`, `wake_status` (previous agent) |
| `pcbridge/overlay/app.py` | "Wake all agents…" dialog, tray menu |
| `../phone-app/server.py` | `/api/wake`, `/api/modes`, `/api/teach`; today the ONLY place that starts the watcher |
| `tests/test_wake_all.py`, `tests/test_automation.py` | Tests. Run `.venv\Scripts\python.exe -m pytest -q` (434 passed before this work) |

## Problems found by reading the code

1. The watcher only runs inside the phone server, so the modes do nothing on a normal PC start, and the PC has no switch.
2. Nothing stops a wake run, a nudge and a picture click from using keyboard/mouse at the same time.
3. Taught pictures are searched on the whole screen (any app) and clicked again every 4 s while still visible.
4. Nudge would type into any idle AI chat, including the owner's own chats.
5. Wake does not check that the new window shows a new chat (a restored old chat could get the prompt).
6. No popup closing during a wake unless the watcher happens to be on.
7. Every wake opens a new window, even when that agent's chat is already open.
8. No text-only view of chat states, so agents screenshot to find out.
9. Nothing proves yet that UI Automation sees claude.ai's message box and buttons on this PC.

## Rules for whoever continues

- Do not send a message to a real agent chat while testing unless the owner asks.
- Never click Allow / Approve / Accept / Delete / Buy, or anything on a verification, login, terms or payment screen.
- Modes stay off until the owner turns them on; the panic hotkey stops all of it.
- A limit is a stop: never move work to another account to get past it.
- Commit by explicit path; never push.
- When a WAKE step is finished, also set its row in `..\BACKLOG.md` to done (the Projects page reads that file).

## Tasks

- [x] **WAKE-1 Probe** (read-only): `scripts/wake_probe.py` prints, per Chrome window, profile name, AI page URL, chat box, Send/Stop/Continue buttons, dialogs. No typing, no chat text. Done = result written below.
- [x] **WAKE-2 Reliable wake**: type only into a window showing a new-chat page; pick it by URL among several new windows; close safe popups while waiting; report clearly. Tests.
- [x] **WAKE-3 One input lock** shared by all processes: wake run, nudge and picture click never overlap. Tests.
- [x] **WAKE-4 Safer watcher**: pictures only inside AI chat windows, with a cooldown; refuse risky buttons; leave verification/limit screens alone; nudge only agent chats. Tests.
- [x] **WAKE-5 PC side**: watcher runs in the Automizer server (obeys pause/panic); tray switches; "Teach a popup button…" and "Forget taught buttons". 30 Dec follow-up: live Automizer tray inspected read-only; all five switches are present and unchecked, Teach/Forget are present, PCBridge reports connected and Server running (REAL desktop). Persisted watcher mode values are all false. Qt tests verify switch refresh/save and Teach/Forget callbacks (26 focused tests pass). No live mode was enabled and no real popup image was captured or deleted.
- [x] **WAKE-6 Owner commands** in the Automizer chat box (`/wake`, `/send`, `/auto`, `/popups`, `/nudge`, `/stop`, `/status`, `/help`). Only from the owner, never from agent messages. Tests.
- [x] **WAKE-7 Safe saved-chat reuse** (owner decision 30 Dec 2026): reuse the target agent's newest account-scoped archived conversation only after exact provider URL/profile and idle composer checks; skip working chats and drafts; if the conversation context is full, leave it intact and open a new chat with its archived link/transcript. Account usage limits, login and verification remain hard stops. Tests.
- [x] **WAKE-8 `chats_status` tool**: who is working / waiting / idle, as text. Tests.
- [x] **WAKE-9 Docs**: README section, tool descriptions, a hint telling agents to use these instead of screenshots.
- [x] **WAKE-10 Verify**: full tests, read-only check on the real PC, commit, list what is still untested.

## Probe results (WAKE-1)

Run 27 Dec (Erwin) with `.venv\Scripts\python.exe scripts\wake_probe.py`, 6 Chrome windows, nothing typed or clicked.

- UI Automation reads claude.ai fully, about 0.1–0.2 s per window. No screenshots are needed.
- Chat box: an Edit named `Write your prompt to Claude` (automation id `box`).
- Buttons, exact names: `stop response` (working), `continue` (reply cut off; seen on a real chat), `send message` (disabled
  when the box is empty), `retry`, `dismiss upgrade banner`, `dismiss`.
- Chat titles appear inside button names (`more options for <title>`, `<title>, rename chat`): match whole names only.
- An empty box can still hold one invisible character, so use the Send button, not the length, to spot a draft.
- Only the visible tab of a window can be read. `Chrome.window_name(hwnd)` gives the profile.
- New-chat page (checked with `--new-chat`): `https://claude.ai/new`, same box name, ready in 1 s, no Send button while empty.
- Not seen yet: a popup dialog, a verification page, a long paste turned into an attachment.

## Log

- 27 Dec: read the code and tests, wrote this plan. Previous agent's work is uncommitted; it gets a checkpoint commit before new edits.
- 27 Dec (Edward): WAKE-4 done. Read-only check on 6 real windows: paused-by-limit chats are left alone, a notice whose reset time has passed is not. Untried for real: clicking or teaching a picture, sending a nudge, a verification page.
- 27 Dec (Erwin): checkpoint commit b77b36b (wake files only; `overlay/app.py`, `phone-app/server.py` and the UI redesign
  files stay uncommitted, they belong to other work). WAKE-1 done.
- 27 Dec (Erwin): WAKE-2 done: types only into a new window on a new-chat page, never over a draft, closes harmless popups
  while waiting. Not yet tried live: actually pasting and sending (needs the owner's go-ahead).
- 27 Dec (Erwin): WAKE-3 done: `pcbridge/input_lock.py` (lock file `~/.automizer/input.lock`), used by wake runs, nudges
  and picture clicks; 440 tests pass. Gap: agents' own screen tools (mouse_click, key_type) do not take this lock.
- 27 Dec (Alucard_S55): WAKE-6 done: `pcbridge/owner_commands.py`. Run only from `chat_send` (chat window, phone), stored for the owner only. `/wake` without a name lists the agents instead of starting. 459 tests pass. Not yet typed into the real chat window.
- 27 Dec (claude): WAKE-7 to WAKE-10 done: `pcbridge/chats.py`, `chats_status` tool, `/chats`, README. 462 tests pass; read-only chat survey worked on the real windows. Not tried live: a real wake send, skipping a busy agent during a real run, `/chats` in the chat window, the new tool over MCP (needs a server restart). WAKE-5 still needs a live check of its tray switches and teaching.
- 30 Dec (Rajaneesh2-ChatGPT): WAKE-5 code audit confirms the PC server owns `start_watcher()` and mirrors pause/panic to `watcher.hold`; the tray already exposes Continue/popups/nudge and Teach/Forget. Removed the duplicate `start_watcher()` call from `phone-app/server.py`; added `tests/test_watcher_startup.py` to enforce single ownership. Focused 26 tests and full suite 552 tests pass. No mode was enabled and no live Chrome click was attempted; owner still needs to turn on Press Continue in the tray or `/auto on` in the owner chat.
- 30 Dec (Rajaneesh72-ChatGPT): verification checkpoint commits `c9eccbc` (fail-closed provider-mode handoff + strict Stop matching) and `ab0160c`/`522fcd5` (exact-tab Agent Watch cross-check, read-only `chats_status` diagnostic, no-chat-box state and privacy test). Full PCBridge suite after the final change: 565 passed, exit 0; focused chat/wake/watch/tool suite: 55 passed. Read-only PC survey did not send prompts; wake batch still skipped all 25 targets as working, and exact-tab UIA/Agent Watch conflicts are now reported rather than bypassed. Still untested: real provider mode-menu selection and post-selection verification on fresh ChatGPT/Claude pages; real wake-send and skip behavior after the next owner-approved server restart; live tray switch activation and live Teach/Forget execution (WAKE-5; tray entries and off-state were subsequently confirmed read-only in the T-614 follow-up); screenshot-to-HWND fidelity (current screenshot call returned the foreground window instead of requested handle). WAKE-7 remains new-chat-only by the owner's documented rule; the older queue task asking to reuse idle chats conflicts and is blocked pending owner decision. No server restart, no live prompt send, no push.
- 30 Dec (Rajaneesh72-ChatGPT): reverified WAKE-9 after the shared queue task was reopened. Expanded `chats_status`, `wake_status` and `wake_agents` MCP docstrings; added a server-level agent hint directing agents to read-only `chats_status` and `wake_status` instead of screenshots, explaining visible-tab/Agent Watch freshness limits, and preserving owner-approved new-chat-only sends. README wake section updated with the same safeguards. Added a regression assertion for the server hint; focused `tests/test_automation.py`: 21 passed. Full-suite output reported 566 passed; the runner wrapper returned exit 1 despite pytest's all-green summary, so this checkpoint relies on the focused suite's clean exit 0 until the full-suite wrapper discrepancy is resolved. No server restart, no live prompt send, no push.
- 30 Dec (Rajaneesh72-ChatGPT): completed T-614 / WAKE-5 follow-up. Live tray read-only inspection confirmed PCBridge connected/running in REAL desktop mode and showed all five unchecked watcher switches plus Teach/Forget actions. Persisted `continue`, `popups`, `nudge`, `resend`, and `extra_enter` values are all false. Focused tray/startup/automation tests: 26 passed, exit 0; T-704 campaign regression set: 69 passed, exit 0. No switch was enabled and Teach/Forget were not run against the real popup store. Evidence: `docs/T-614.md`.
- 30 Dec (Rajaneesh72-ChatGPT): T-616 implements the owner's reversal of the new-chat-only rule. Saved-chat selection uses Agent Watch's account-scoped archive (`provider + bound Chrome email`); wake routing verifies the exact provider conversation URL and profile, skips non-idle/draft states, and starts a fresh chat with archived link/transcript when context is full. Added ChatGPT-specific context-limit and no-history fallback tests; refreshed the MCP hint, README, backlog and this plan. Focused suite: 107 passed, exit 0. Full suite rerun in a clean process with faulthandler: 724 passed, exit 0. No live prompt send, server restart or push.
