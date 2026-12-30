# T-627 plan — surface Agent Watch states in the PC and phone rosters

## Scope and ownership gate

T-627 is claimed by Rajaneesh72-ChatGPT. The task explicitly says not to edit `pcbridge/pcbridge/overlay/app.py` or `phone-app/` until the existing uncommitted changes there are committed by their owners. Git status still shows `pcbridge/pcbridge/overlay/app.py` and `phone-app/PLAN.md` modified. Those files remain untouched.

## Existing data path

- `pcbridge/pcbridge/watch.py::annotate()` reads `Store.live()`, maps each live tab to its exact profile/provider owner, and attaches `chat_state`, `open_chat`, `open_chat_count`, and `reset_at` to each agent.
- `pcbridge/pcbridge/agents.py::AgentHub.roster()` and `owner_snapshot()` already call `watch.annotate()`. The PC chat window therefore already receives the live fields.
- `phone-app/server.py::roster()` also calls `watch.annotate()` and serializes `chat_state`, `open_chat`, `open_chat_count`, and `reset_at`.
- PC presentation is in `pcbridge/pcbridge/overlay/roster_view.py::row_for()` and `AgentRowDelegate`; `overlay/app.py::split_roster()` ranks roster rows.
- Phone presentation is in `phone-app/app/src/main/java/com/rajaneesh/automizer/Model.kt::agentState/agentDetail()` and `Home.kt::AgentRow()`. `Model.kt` already parses the Agent Watch fields.

## Partial implementation

- Implemented the clean PC row-model slice in `pcbridge/pcbridge/overlay/roster_view.py`: `chat_state == "approval"` maps to a distinct `approval` state with an “Approval needed” badge and “Waiting for approval” detail. The in-chat suffix is shown only when `open_chat` is true. Existing replying and limited/reset-time branches are unchanged.
- Added isolated regression coverage in `pcbridge/tests/test_bughunt_roster_approval.py` for approval visibility, distinction from replying/limited, preservation of reset-time detail, and no-open-chat detail.
- Focused tests: 7 passed (new approval tests plus near-limit tests). Python compilation passed. Scoped `git diff --check` passed; Git emitted only its existing LF/CRLF normalization warning.

## Remaining work

1. Update `overlay/app.py::split_roster()` ranking and tooltip/row text handling for approval, but only after the current owner releases/commits its dirty changes.
2. Update phone `Model.kt::agentState()` and `agentDetail()` to show waiting for approval distinctly; preserve the existing limit reset detail. Update Home status dot/count summary if needed, then verify Agent list and Home rows.
3. Add focused PC roster and phone model/UI tests where supported. Verify backend API serialization still includes `chat_state`, `open_chat_count`, and `reset_at`.
4. Run focused tests, full PCBridge tests, Android unit tests/build as available, and `git diff --check`. Commit only owned files. No push.

## Blocker

`pcbridge/pcbridge/overlay/app.py` and `phone-app/PLAN.md` remain dirty under other owners. Do not edit either file/tree until those owners commit or explicitly release them. The PC split-roster ranking and phone presentation remain outstanding. No UI interaction, service restart, emulator work, or push.
