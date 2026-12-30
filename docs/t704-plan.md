# T-704 — PC graphical Continue Campaigns panel

## Outcome

Implemented a dedicated graphical campaign builder and monitor in the PC Agent Chat window. The entry is in **Manage → Continue campaigns…**. It is a UI over the existing owner-only `/campaign` commands and `CampaignStore`; no second campaign engine, provider automation path, or campaign persistence layer was introduced.

## UI

- Checkable roster supports one, several, or all registered agents.
- Shared mode applies one ordered prompt sequence, repeat prompt, send cap, and quiet period to all checked agents.
- Individual mode maintains a separate sequence, repeat prompt, send cap, and quiet period for each agent.
- Prompt sequences use a line containing only `---` as the separator.
- Progress is refreshed from the existing locked campaign state and displays status, sends/cap, quiet period, last error, or uncertain prompt.
- Start, save paused, pause, resume, stop selected, and stop all controls use the owner command route. Saving paused is a backend paused configuration, not a start-then-pause sequence.
- The review actions appear only for the appropriate selected campaign state. Mark-sent/not-sent asks the owner to confirm that the agent chat was inspected first.
- All commands are sent to the owner-only `general` channel through the existing `chat_send` route. They are not sent to agent DMs or broadcast as agent messages.

## Files

- `pcbridge/pcbridge/overlay/continue_campaigns_view.py` — dialog, prompt validation/serialization, progress and controls.
- `pcbridge/pcbridge/overlay/app.py` — Manage menu entry and dialog launcher.
- `pcbridge/pcbridge/owner_commands.py` — explicit `paused` campaign configuration support.
- `pcbridge/tests/test_continue_campaigns_view.py` — input validation and command serialization.
- `pcbridge/tests/test_continue_campaigns_dialog.py` — Qt interaction and command-routing tests, including Save paused.
- `pcbridge/tests/test_owner_commands.py` — paused owner-command state verification.
- `docs/t704-plan.md` — implementation record.

The pre-existing Wake-selected-agent and elevated-startup edits in `overlay/app.py` were retained. The campaign feature only adds its own menu action and launcher method.

## Verification

- Focused campaign / owner-command / watcher / overlay tests after final changes: **72 passed**.
- Python compilation of the new view and overlay module: passed.
- Scoped `git diff --check`: passed.
- No live prompts were sent, and PCBridge/ngrok was not restarted.
- Full PCBridge suite: pytest reports **698 passed, 0 failed**. The Windows Python process then exits with status `0xC0000005` (access violation) during interpreter shutdown; treat the suite result as all tests passed, but the process exit is not clean. This is consistent with the Qt/native teardown issue seen in the prior full run.
- GitHub push: requested by project owner; pending commit and push approval.
