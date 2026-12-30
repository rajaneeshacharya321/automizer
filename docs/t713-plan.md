# T-713 plan and evidence — Never-open Qt picker interaction tests

## Ownership and baseline
- Project: Automizer / `pcbridge/`; task T-713, claimed by `Rajaneesh72-ChatGPT`.
- Read `pcbridge/HANDOVER.md` and the relevant picker implementation/tests. No root or `pcbridge/` `AGENTS.md` or `STATUS.md` is present in this checkout.
- Existing unrelated dirty paths were preserved and remain unstaged.
- Production code target: `pcbridge/pcbridge/overlay/app.py`, method `AgentChatWindow.show_never_choices` (read-only for this task).

## Test approach
- Added `pcbridge/tests/test_overlay_never_open_dialog.py`.
- Uses an offscreen Qt application and a lightweight QWidget host with a stub websocket client.
- Monkeypatches `QDialog.exec` to drive and inspect the real dialog synchronously, without opening Chrome, reading private data, or changing live agent accounts.
- Acceptance covers: initial checked rows and summary; multiple selection updates the summary in profile order; Clear all unchecks every row and updates the summary; accepting sends the normalized `chat_set_never_open` message and updates the host selection; rejecting after local changes sends nothing and preserves the previous selection.

## Verification
- `.venv\\Scripts\\python.exe -m pytest -q tests/test_overlay_never_open_dialog.py tests/test_overlay_never_open.py tests/test_overlay_target_menu.py tests/test_limit_switch.py`: **22 passed**, exit 0.
- `.venv\\Scripts\\python.exe -m py_compile tests/test_overlay_never_open_dialog.py`: passed.
- Scoped `git diff --check -- docs/t713-plan.md pcbridge/tests/test_overlay_never_open_dialog.py`: passed.
- No production code changes, live Chrome operations, agent status changes, or private-data changes were made for T-713.

## Commit and push
- Commit only `docs/t713-plan.md` and `pcbridge/tests/test_overlay_never_open_dialog.py`.
- Push the resulting `main` commit to `origin`; unrelated dirty paths remain excluded.
