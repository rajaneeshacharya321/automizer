# BACKLOG: every task, with "done when"
Updated: 2026-12-27 by claude (statuses matched to commits and release phone-83)
Status: todo, doing, blocked, review, done. Size: S under 5 tool calls, M under 15, L bigger (split it before starting). "Needs" = other tasks or the user.
IDs are never reused. Add new tasks at the end of their part. Short headings for the Projects page: pcbridge/pcbridge/overlay/headings_Automizer.txt.

## Waking agents (owner request 27 Dec; steps and rules in pcbridge/WAKE_PLAN.md)
| ID | Status | Task | Size | Needs | Done when |
|---|---|---|---|---|---|
| T-001 | done | WAKE-1: read-only probe of what Automizer can see on claude.ai | S | - | result written in WAKE_PLAN.md |
| T-002 | done | WAKE-2: reliable wake on slow pages; types only into a new chat, never over a draft [not yet tried with a real send] | M | T-001 | tests pass; a real blank chat is recognised |
| T-003 | done | WAKE-3: one keyboard and mouse lock for wake runs, nudges and picture clicks | S | T-002 | the three can never overlap; tests pass |
| T-004 | done | WAKE-4: safer watcher for popups, Continue and nudges | M | T-003 | taught pictures only clicked inside AI chat windows, with a cooldown; risky buttons and login or limit screens left alone; only agent chats nudged; tests pass |
| T-005 | done | WAKE-5: run the watcher on the PC, with switches and "teach a popup button" | L | T-004 | modes work on a normal PC start, obey pause and panic, and can be switched in the tray |
| T-006 | done | WAKE-6: owner commands in the Automizer chat (/wake /send /auto /popups /nudge /stop /status /help) [not yet typed into the real chat window] | M | T-005 | each command replies in the channel; agent messages can never run them; tests pass |
| T-007 | done | WAKE-7: reuse a saved idle agent chat safely; skip working chats and drafts | M | T-006 | exact provider/profile URL verified; context-limit fallback carries archived link/transcript; account limits remain hard stops; tests pass |
| T-008 | done | WAKE-8: chats_status tool that lists who is working, waiting or idle, as text | S | T-004 | an agent can check chats without a screenshot; no message text is returned; tests pass |
| T-009 | done | WAKE-9: docs for waking and a hint for agents to use these tools instead of screenshots | S | T-006, T-007, T-008 | README section and tool descriptions updated |
| T-010 | done | WAKE-10: full tests, read-only check on the real PC, list what is still untested | S | T-009 | all tests pass and WAKE_PLAN.md says what was not tried |

## Automizer window (PLAN_ui_and_accounts.md, pcbridge/UI_PLAN.md)
| ID | Status | Task | Size | Needs | Done when |
|---|---|---|---|---|---|
| T-011 | review | New Automizer window: home page, Projects page and shortcuts (built, not committed) | M | the user | the owner has checked it and it is committed |
| T-012 | todo | Projects page: a plain-words explanation for each task (short headings come first) | M | T-011 | opening a task explains it in everyday words |
| T-013 | todo | Chat window: pinned messages and a light theme that follows the accent colour | M | T-011 | both work and the smoke test covers them |

## Phone app (phone-app/PLAN.md)
| ID | Status | Task | Size | Needs | Done when |
|---|---|---|---|---|---|
| T-014 | doing | Try the newer phone app on the real phone: home screen, projects list, auto-click | S | the user | the owner has tried it and faults are written down |
| T-015 | review | Manage projects from the phone: tick steps, set status, add a task (committed; not tried on the real phone) | M | T-014 | works on the real phone and is committed |
| T-016 | todo | Rest of the phone timeline: far-away access, start from either device, sync, macros | L | the user | each step in phone-app/PLAN.md is ticked |
| T-021 | done | Phone app: PC server API (server.py, project_edit.py) | M | - | every endpoint answers and project edits are tested |
| T-022 | done | Phone app: Kotlin Gradle project and signed offline build | M | - | build.ps1 produces a signed APK |
| T-023 | review | Phone app: pair screen, pinned HTTPS, bottom navigation, back behaviour | M | T-022 | back returns to the previous screen; old pairing is kept |
| T-024 | review | Phone app: home screen like the PC | S | T-023 | status, switches, quick actions, agents and projects show |
| T-025 | review | Phone app: agents, task queue, chat, wake and message all | M | T-023 | works against the running server |
| T-026 | review | Phone app: PC screen section with zoom, tap, keys and teach a popup | M | T-023 | tap clicks where touched |
| T-027 | review | Phone app: settings and self-update | S | T-023 | update check and settings work |
| T-028 | review | Phone app: test on the emulator and fix faults | M | T-024, T-015, T-025, T-026, T-027 | each screen opened on the emulator without a crash |
| T-029 | review | Phone app: start server, commit phone-app, publish release, docs | S | T-028 | the phone can update itself to the new app |
| T-030 | review | Phone app: Phone access panel for permissions, accessibility, notifications and device admin (on the phone; owner is granting them) | M | the user | each item shows [on] on the real phone |
| T-031 | review | Phone app: fix the update popup that came back every time (release labelled 83 held 82) | S | - | a newer published release installs from the app and does not ask again |
| T-032 | review | phone.ps1: mobile data and location from the PC over wireless debugging (only status tried) | S | - | on and off work on the real phone |
| T-033 | todo | Phone app: control link without wireless debugging, with a visible notification and a stop button | L | T-030 | the PC can tap, type and take a screenshot through the app, and the owner can stop it |
| T-034 | done | Phone app: Agent Watch parity (live ChatGPT/Claude states, reset times, provider filters and account order) | M | T-025 | API carries watcher fields, phone UI displays Working/Free/Limit reached, 48 phone-side tests pass and signed APK builds |
| T-035 | done | Phone app: verify final Agent Watch build and live PC connection on the real handset | S | T-034 | latest APK is installed and live watcher states/reset times are confirmed on the handset |
| T-036 | done | Phone app: parity for PC chat/agent management (channels, DMs, image attachments, model and plan) | M | T-025 | phone can create channels, open DMs, upload/view images and register model/plan metadata; tests pass |

## Checks and bug hunts (queue t16, t124, t137, t150)
| ID | Status | Task | Size | Needs | Done when |
|---|---|---|---|---|---|
| T-017 | todo | Live-check the never-open profile list and the title-bar fix after a restart (t16) | S | the user watching | results noted on t16 |
| T-018 | todo | Bug hunt in pcbridge/tools/network.py (t124) | M | - | new test file passes |
| T-019 | todo | Bug hunt in the window, screen, input and clipboard tools (t137) | M | - | new test file passes with a fake backend |
| T-020 | todo | Bug hunt in hotkeys.py, launcher.py and admin.py (t150) | M | - | new test file passes |
