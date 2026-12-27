# Plan: agent account test + chat window UI + overlay options (2026-12-19)

## Status log
- [x] 1. Account feature tested: agent_register/login/bind/profile/status/tasks/message all work through AgentHub
- [x] 2. Registered as Gojo (provider Claude, Sonnet 5.5), bound to Chrome Profile 7 (best guess, see note)
- [ ] 3. Overlay design options (task t8, claimed by Gojo): themes.py DONE; Settings/Canvas/tray Look menu/tests TODO
- [ ] 4. Chat window UI upgrade: NOT started by Gojo (other Claude chats may own it; ask in #general)
- [ ] 5. pytest, README, HANDOVER.md

## Findings
- This chat's connector lacks agent_* tools (stale tool list). Registered by calling AgentHub directly (same code path).
- Names taken: Senku, Erwin, Lelouch, Gojo. Older accounts: claude, claude-sonnet55, claude-sonnet55-b.
- Profile binding for Gojo is a guess: 3 unbound Claude windows (Profile 3, 6, 7) and the window could not be identified.
- app.py is being edited by several chats at once (1060 -> 1110 lines mid-session). Re-read before every edit.
