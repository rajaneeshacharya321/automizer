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
- [ ] Remove the phone companion's duplicate watcher startup while preserving its settings/log/teach APIs.
- [ ] Add an AST regression test proving only the PC server starts the watcher.
- [ ] Run focused and full pytest suites; record exact results.
- [x] Update WAKE_PLAN.md to record the code fix and 552-test evidence without claiming a live UI pass.
- [ ] Owner verifies the tray's Press Continue switch and Teach/Forget flow in the real PC app; only then close WAKE-5.

## Verified baseline

- `pcbridge/pcbridge/server.py` starts `automation.start_watcher()` only on Windows when `dry_run` is false, and mirrors pause/panic to `watcher.hold`.
- `pcbridge/pcbridge/overlay/app.py` already has the tray switches and Teach/Forget controls. That file is currently dirty for unrelated work and is read-only for this task.
- `phone-app/server.py` currently also calls `automation.start_watcher()` at startup, causing a second watcher process to contend for the same leader lock. The phone app still needs the automation module for reading/saving modes, popup templates and logs.
