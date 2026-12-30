# WAKE-5 PC watcher ownership

Updated: 2026-12-30 by Rajaneesh2-ChatGPT.

## Request

Make the PC-side pcbridge server the sole owner of the automatic Continue watcher. The tray already exposes Continue/popups/nudge switches and the taught-popup controls. The phone companion should remain a configuration/status client and must not start a second watcher process.

## Scope and safety

- Only edit `phone-app/server.py`, a new isolated `pcbridge/tests/test_watcher_startup.py`, and this report/plan.
- Preserve dirty `pcbridge/pcbridge/overlay/app.py`, `overlay/shortcuts.py`, `tools/__init__.py`, and all unrelated/untracked Automizer files.
- Do not turn any mode on. Modes remain owner-controlled and off by default.
- Do not interact with live Chrome windows or press Continue. Unit tests only.

## Steps

- [x] Confirm the PC server starts the watcher only on Windows in real-desktop mode and mirrors pause/panic into the shared hold file.
- [x] Confirm the tray exposes Press Continue, popup closing, nudge, Teach popup button and Forget taught buttons.
- [x] Remove the phone companion's duplicate watcher startup while preserving its settings/log/teach APIs.
- [x] Add an AST regression test proving only the PC server starts the watcher.
- [x] Run focused tests; the original implementation checkpoint also recorded a 552-test full-suite pass.
- [x] Update WAKE_PLAN.md to record the code fix and current live tray evidence.
- [x] Live read-only tray inspection: server reports connected/running in REAL desktop mode; all five watcher switches are visible and unchecked; Teach and Forget are visible. Persisted modes are all false. Automated Qt tests exercise the switch callbacks and Teach/Forget scheduling/notifications.

No live switch was enabled, Teach was not run against the real desktop, and Forget was not clicked because those actions can change running automation or delete the user's stored popup templates.

## Verified baseline

- `pcbridge/pcbridge/server.py` starts `automation.start_watcher()` only on Windows when `dry_run` is false, and mirrors pause/panic to `watcher.hold`.
- `phone-app/server.py` no longer calls `automation.start_watcher()`; the AST regression test verifies that the PC server is the sole watcher starter. The phone app continues to use the automation module for reading/saving modes, popup templates and logs.
- The live tray submenu contains the five watcher switches and Teach/Forget actions. All five persisted mode values are false and all switches were unchecked during the read-only inspection.
- `pcbridge/pcbridge/overlay/app.py` contains the tray implementation; it was inspected read-only and was not edited for this task.
