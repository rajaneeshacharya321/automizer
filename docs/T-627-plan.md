# T-627 — Show Agent Watch states in PC and phone rosters

## Outcome

Completed the presentation layer for Agent Watch approval states. The existing watch/storage/backend path already annotates the roster with `chat_state`, `open_chat`, `open_chat_count`, and `reset_at`; no server or watch protocol changes were needed.

## PC

- `roster_view.py::row_for()` (previous T-627 slice, commit `d9ce410`) already renders approval as an `Approval needed` badge and `Waiting for approval` detail.
- `overlay/app.py::split_roster()` now gives approval its own rank between Working and Free. The approval row no longer triggers a missing-rank error while sorting the roster.
- `test_bughunt_roster_approval.py` adds ordering coverage and retains checks for in-chat context, no-open-chat context, replying and limit reset detail.

## Phone

- `Model.kt::agentState()` now maps `chat_state == approval` to `Approval needed`, after confirmed limit precedence and before replying/free.
- `agentDetail()` shows `Waiting for approval` and adds `In chat` only when the watch reports an open chat. Confirmed limits still take precedence and retain their reset-time detail.
- `Home.kt::AgentRow()` uses a distinct violet dot for approval; the Home summary counts waiting-for-approval agents separately instead of including them in Free.
- The Agent list and Continue Campaigns target rows reuse `agentState()` / `AgentRow()`, so they show the same distinction.
- Added four JUnit tests for approval vs free/replying, open-chat detail, confirmed-limit precedence/reset time, and near-limit precedence. JUnit 4.13.2 is the only new test dependency.

## Verification

- PC roster/watch/agent focused tests: **69 passed, exit 0**.
- PC Python syntax and scoped `git diff --check`: passed.
- Android JUnit: **4 tests, 0 failures, 0 errors, 0 skipped**.
- Android `:app:compileReleaseKotlin`: passed; combined Gradle command `:app:testDebugUnitTest :app:compileReleaseKotlin` exited 0 in offline mode.
- Existing phone power-control edits in `phone-app/server.py`, `phone-app/power.html`, `phone-app/test_power.py`, and `phone-app/PLAN.md` were preserved and excluded from this task.
- No PCBridge/ngrok restart, Chrome interaction, emulator action, or live agent prompt was performed.

## Ownership note

The task's original dirty-file gate was overridden explicitly by the project owner. Only the now-clean PC `overlay/app.py` and phone source/build/test files listed in this task's commit were changed; other uncommitted power/system-tool work remains untouched.
