# T-627 plan — surface Agent Watch states in the PC and phone rosters

## Scope and ownership gate

T-627 is claimed by Rajaneesh72-ChatGPT. The task explicitly says not to edit `pcbridge/pcbridge/overlay/app.py` or `phone-app/` until the existing uncommitted changes there are committed by their owners. Git status still shows `pcbridge/pcbridge/overlay/app.py` and `phone-app/PLAN.md` modified. Those files remain untouched. This checkpoint is read-only research plus this new plan document.

## Existing data path (already implemented)

- `pcbridge/pcbridge/watch.py::annotate()` reads `Store.live()`, maps each live tab to its exact profile/provider owner, and attaches `chat_state`, `open_chat`, `open_chat_count`, and `reset_at` to each agent. State precedence is replying, limited, then approval/other observed states. A limited chat's reset time is copied onto the agent when needed.
- `pcbridge/pcbridge/agents.py::AgentHub.roster()` and `owner_snapshot()` already call `watch.annotate()`. The PC chat window therefore already receives the live fields.
- `phone-app/server.py::roster()` also calls `watch.annotate()` and serializes `chat_state`, `open_chat`, `open_chat_count`, and `reset_at`. The backend API already carries the needed fields.
- PC presentation is in `pcbridge/pcbridge/overlay/roster_view.py::row_for()` and `AgentRowDelegate`; `overlay/app.py::split_roster()` currently ranks only working/free/near/limited.
- Phone presentation is in `phone-app/app/src/main/java/com/rajaneesh/automizer/Model.kt::agentState/agentDetail()` and `Home.kt::AgentRow()`. `Model.kt` already parses `chatState`, `openChat`, `openChatCount`, and `resetAt`.

## Current presentation gap

`row_for()` and phone `agentState()` handle replying and limited, but neither maps `chat_state == "approval"` to a visible waiting-for-approval state. They currently fall through to a Free/ready presentation. The PC roster's `split_roster()` also needs a rank for any new approval state. Limited reset-time presentation already exists in both the PC `row_for()` and phone `agentDetail()` paths; it needs regression coverage, not a new backend field.

## Planned implementation after ownership release

1. Add a distinct `approval` presentation state and detail text (“Waiting for approval”) to the PC roster row model; preserve limited/reset-time and replying precedence.
2. Update `overlay/app.py::split_roster()` ranking and tooltip/row text handling for the new state, but only after the current owner releases/commits its dirty changes.
3. Update phone `Model.kt::agentState()` and `agentDetail()` to show waiting for approval distinctly; keep the existing limit reset detail. Update the Home status dot/count summary if needed, then verify Agent list and Home rows.
4. Add focused PC row-model/roster tests and phone model/UI tests where the existing test harness supports them. Verify backend API serialization still includes `chat_state`, `open_chat_count`, and `reset_at`.
5. Run focused tests, full PCBridge tests, Android unit tests/build as available, `git diff --check`, and commit only owned files. No push.

## Verification and blocker

Read-only source inspection confirms the backend data path is already wired on both PC and phone. No code files were edited. Implementation is blocked solely by the explicit ownership gate: `pcbridge/pcbridge/overlay/app.py` and `phone-app/PLAN.md` remain dirty. Do not modify either directory until the owning changes are committed/released.
