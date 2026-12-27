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

## Tasks

- [ ] **WAKE-1 Probe** (read-only): `scripts/wake_probe.py` prints, per Chrome window, profile name, AI page URL, chat box, Send/Stop/Continue buttons, dialogs. No typing, no chat text. Done = result written below.
- [ ] **WAKE-2 Reliable wake**: type only into a window showing a new-chat page; pick it by URL among several new windows; close safe popups while waiting; report clearly. Tests.
- [ ] **WAKE-3 One input lock** shared by all processes: wake run, nudge and picture click never overlap. Tests.
- [ ] **WAKE-4 Safer watcher**: pictures only inside AI chat windows, with a cooldown; refuse risky buttons; leave verification/limit screens alone; nudge only agent chats. Tests.
- [ ] **WAKE-5 PC side**: watcher runs in the Automizer server (obeys pause/panic); tray switches; "Teach a popup button…" and "Forget taught buttons".
- [ ] **WAKE-6 Owner commands** in the Automizer chat box (`/wake`, `/send`, `/auto`, `/popups`, `/nudge`, `/stop`, `/status`, `/help`). Only from the owner, never from agent messages. Tests.
- [ ] **WAKE-7 Reuse open chats**: same message to all, into the agent's idle chat if open; skip if working; else new window. Tests.
- [ ] **WAKE-8 `chats_status` tool**: who is working / waiting / idle, as text. Tests.
- [ ] **WAKE-9 Docs**: README section, tool descriptions, a hint telling agents to use these instead of screenshots.
- [ ] **WAKE-10 Verify**: full tests, read-only check on the real PC, commit, list what is still untested.

## Probe results (WAKE-1)

_not run yet_

## Log

- 27 Dec: read the code and tests, wrote this plan. Previous agent's work is uncommitted; it gets a checkpoint commit before new edits.
