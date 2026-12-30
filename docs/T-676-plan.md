# T-676 plan — preserve Agent Watch per-tab identity

## Scope

Own only `agent-watch-extension/background.js`, `pcbridge/pcbridge/watch.py`, this plan note, and the new `pcbridge/tests/test_bughunt_watch_tabs.py`. Do not edit `overlay/app.py`, `phone-app/`, or unrelated dirty files. No live provider interaction, prompt sends, server restart, or push.

## Problem

The extension already retains the latest report by `sender.tab.id`, but drops that identity when sending the report over the local websocket. `Store.report()` currently keys live state by normalized profile email plus URL, so two tabs in one profile on the same URL overwrite one another.

## Implementation plan

1. Attach the trusted Chrome `sender.tab.id` to each report in `background.js`, including reconnect replays. Do not trust a tab ID supplied by the content script. Send a tab-close event when a tracked tab is removed.
2. Validate tab identifiers in the Python receiver/store. Accept only non-negative safe integers (reject booleans, strings, floats, negatives, and out-of-range values); preserve legacy email+URL keys when no valid identity is supplied.
3. Key identified reports independently by profile email, URL, and tab ID. Remove only the exact tab's live entry on a valid close event; retain existing time-based expiry for stale reports and legacy records.
4. Keep `live()`, `summary()`, `replying()`, and annotation output shapes unchanged; tab identity is additive metadata.
5. Add isolated regression tests for same-email/same-URL tabs with independent states/notices/reset times, legacy no-tab fallback, invalid IDs, exact-tab removal, and expiry safety.
6. Run focused tests, full PCBridge tests if feasible, Python compilation, JavaScript syntax check, and `git diff --check`. Commit only the explicitly owned files. Never push.

## Initial evidence

- Git status before edits: target source/test files clean; unrelated existing modifications are present in `pcbridge/HANDOVER.md`, `pcbridge/README.md`, `pcbridge/pcbridge/overlay/app.py`, `pcbridge/pcbridge/overlay/shortcuts.py`, `pcbridge/pcbridge/tools/__init__.py`, `phone-app/PLAN.md`, and untracked unrelated files. Preserve all of them.
- `background.js` keys its in-memory `latest` map by `sender.tab.id` but `post()` sends only the report and email.
- `Store.report()` keys state as `f"{email} {url}"` and expires old entries after `KEEP_S`.
- `WatchHub.serve_socket()` currently accepts only `report` and `ping` messages.
- Existing live/summary APIs consume report dictionaries and should retain their current outward shape.

## Implementation and verification

- The extension now attaches the trusted `sender.tab.id` to every report and keeps the ID through reconnect replay. It sends an exact-tab removal event on tab close and retries close tombstones after websocket reconnects.
- Python accepts only non-negative 32-bit integer tab IDs; an explicitly supplied invalid ID is rejected rather than falling back to the legacy key. Reports without a `tab_id` keep the historical `email URL` key. Identified tabs use `email URL tab:<id>` keys; navigation prunes only the previous URL for that exact email/tab pair.
- Exact-tab removal deletes only identified state for that email and leaves legacy/sibling records untouched. Existing stale/live expiry and public live/summary shapes are preserved.
- Added `pcbridge/tests/test_bughunt_watch_tabs.py` with coverage for independent same-URL tabs and reset notices, legacy fallback/reload, invalid IDs, exact removal, expiry, and websocket removal dispatch.

Verification:

- Focused Agent Watch suite: 36 passed, exit 0.
- Full PCBridge suite: 634 passed; the test runner reported exit 1 after the all-green summary, so this is recorded as a wrapper/process-exit discrepancy rather than a clean full-suite exit.
- `node --check agent-watch-extension/background.js`: passed.
- `py_compile` for `watch.py` and the new test: passed.
- `git diff --check`: passed (Git emitted existing LF/CRLF normalization warnings only).

No provider tabs were touched, no prompts sent, no server or extension restart performed, and no push made. Existing unrelated dirty files were preserved. The extension reload/activation is intentionally deferred so it does not interrupt other agents.

## Status

Implementation complete; focused tests clean. Full-suite process exit remains anomalous despite 634 passing tests. Commit only the four scoped files; no push.
