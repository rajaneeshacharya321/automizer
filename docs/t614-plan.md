# T-614 plan — isolated WAKE-5 tray interaction regression

## Ownership and baseline
- Task T-614 / WAKE-5, Automizer only; claimed as `Rajaneesh72-ChatGPT` after the previous holder was offline for over 15 minutes.
- Existing watcher implementation and the one-watcher startup guard are already committed. No production source change is planned unless tests expose a defect.
- Live PCBridge context: server is listening on 8765 and is started by `python -m pcbridge serve`; tray reports Server running (REAL desktop). Five persisted watcher switches currently read false. The watcher hold file is absent; no watcher activity is enabled by these switches.
- Existing taught-popup store count is zero. Preserve it.
- Do not edit/stage unrelated dirty paths such as `pcbridge/HANDOVER.md`, `pcbridge/README.md`, `pcbridge/pcbridge/tools/__init__.py`, or phone-app files.

## Test approach
- Add `pcbridge/tests/test_watcher_tray_menu.py` using Qt offscreen and a stub tray-notification sink.
- Call `App._add_watcher_menu` with a lightweight host and a real QMenu; stub `automation.load_modes/save_modes`, `automation.teach_at_cursor/forget_taught`, and `QTimer.singleShot`.
- Verify the five checkable controls reflect persisted state, switching a menu action sends exactly the expected boolean update, and opening the submenu refreshes state.
- Verify Teach schedules capture after 5000 ms and emits the success/failure toast through the tray; verify Forget calls the storage function and reports its count. These tests never read or alter the user's real popup image store.
- No live mode is enabled and no real Teach/Forget action is executed. The live tray menu is checked read-only; all modes remain off.

## Verification
- Focused tests: `tests/test_watcher_tray_menu.py`, `tests/test_watcher_startup.py`, and `tests/test_automation.py`: **26 passed**, clean exit 0.
- Campaign regression suite run in this session: 69 passed, clean exit 0 (separate T-704 coverage).
- Live tray inspection: Automizer context menu shows `Server: running (REAL desktop)`; the `Popups, Continue and nudge` submenu displays all five checkable switches plus `Teach a popup button…` and `Forget taught buttons`.
- Read-only `automation.load_modes()` inspection: `continue`, `popups`, `nudge`, `resend`, and `extra_enter` are all false; UI shows no checked switch.
- Server source starts the watcher only on Windows in real-desktop mode and mirrors safety pause/panic into the hold file; the AST regression confirms `phone-app/server.py` has no `start_watcher()` call.
- py_compile and scoped diff checks are recorded in `docs/T-614.md` after execution.
- No live mode was enabled; Teach and Forget were not clicked against the real popup store. Their callback behavior is covered with stubs in Qt tests. Preserve all unrelated dirty files.
