# T-690 plan — per-agent Continue campaigns and app parity

## Owner request

Replace the one-shot Continue switch with a per-agent campaign system. A campaign may target one agent, several selected agents, or all agents. Each target can use a shared campaign or its own settings.

Supported campaign patterns:
- one prompt / one continuation;
- one prompt repeated a fixed number of times;
- an ordered list of prompts, each sent only after the previous response has finished;
- a finite prefix of custom prompts followed by a repeating prompt;
- repeat-until-stopped with a configurable maximum send count;
- independent prompt sequence and maximum for each agent in a multi-agent run.

The UI must expose the same capabilities on PC and Android. Existing Continue and Nudge settings must remain compatible or be migrated clearly.

## Safety and correctness invariants

1. A prompt is sent only to a known, explicitly selected agent profile and supported AI chat page.
2. Never send while the model is replying, while a Continue button is still present, while a draft is already in the composer, or while the owner is actively using the PC.
3. Never send/click through login, verification, approval, payment, permission, or provider-limit screens. A limit pauses that target; it is never bypassed by switching accounts.
4. Every completed response may advance a campaign at most once. Persist the response/campaign cursor before or atomically with advancing so watcher ticks/restarts cannot duplicate sends.
5. Per-agent send caps are hard caps. A zero/unlimited setting is not the default; the owner must opt into a bounded or explicitly unbounded run.
6. Pause/panic stops campaign execution immediately. Stop and edit operations are available from both clients.
7. The scheduler must not depend on a fixed timer as proof that a response finished. Use observed working → finished state plus no Continue control and an empty composer; require a stable quiet interval to avoid racing provider UI transitions.
8. Tests use fakes only. No real agent chat prompts, server/ngrok restart, or GitHub push.

## Initial implementation findings

- pcbridge/automation.py currently persists only global booleans and nudge settings in ~/.automizer/modes.json. Continue presses are rate-limited; nudge is one prompt per observed response and is URL-scoped.
- pcbridge/watch.py supplies Agent Watch state, but campaign execution currently happens in the UI Automation watcher.
- phone-app/server.py exposes POST /api/modes; Android Home shows only Press Continue, Close popups, and Nudge stopped chats.
- Android Api.kt already has generic JSON GET/POST support. Home.kt and Model.kt are currently clean; phone-app/PLAN.md is dirty and protected.
- pcbridge/pcbridge/overlay/app.py is dirty and protected. PC UI integration must wait for its owner to release it; do not merge around/overwrite those edits.

## Phases and intended files

### Phase A — scheduler core and safety tests
- Add pcbridge/pcbridge/continue_campaigns.py: validated campaign schema, per-target sequence cursor, bounded repeat rules, persistent atomic state, stop/pause/limit handling, idempotent response event consumption.
- Extend pcbridge/pcbridge/automation.py and pcbridge/pcbridge/watch.py only where needed to expose exact observed response lifecycle and dispatch through the existing input lock / safe-send path.
- Add focused tests under pcbridge/tests/test_continue_campaigns.py and watcher regression tests.
- Preserve old continue, nudge, nudge_text, nudge_max behavior unless explicitly superseded by a saved campaign.

### Phase B — shared phone API and Android UI
- Add authenticated campaign list/save/start/stop/status endpoints to phone-app/server.py, backed by the same scheduler state.
- Extend phone-app/app/src/main/java/com/rajaneesh/automizer/Model.kt and Home.kt with target selection, shared/per-agent campaign editing, ordered prompt rows, repeat prompt, max sends, enabled state, and progress.
- Keep the phone UI practical: campaign builder screen/dialog rather than an oversized Home card. No new third-party libraries.

### Phase C — PC UI parity
- Add the equivalent campaign controls to the PC overlay. pcbridge/pcbridge/overlay/app.py is currently modified by another agent, so do not touch it until ownership is released and its diff is committed or handed over.
- Check PC-only automation controls and ensure Android exposes equivalents; check Android-only controls and ensure PC exposes equivalents.
- Update project docs/Backlog only when their owners release those files.

## Verification

- Unit tests for schema validation, target expansion, prompt order, finite-prefix/repeat behavior, max-send enforcement, restart persistence, duplicate watcher ticks, interrupted responses, stop/pause, limit/verification/draft/owner-activity blocks, and per-agent isolation.
- Python compile + focused pytest + full PCBridge suite if safe.
- Android offline signed build and source/unit validation.
- Git diff --check; commit explicit owned paths only.
- No live provider chat sends, no PCBridge/ngrok restart, no push.

## Current checkpoint (30 Dec 2026)

- Phase A implemented: campaign schema/store, atomic persistence with a Windows cross-process lock, per-agent prompt cursor, bounded repeat, idempotent response reservations, ambiguous-send review state, and watcher integration.
- Phase B implemented: phone API GET/configure/start/stop/pause and Android Continue Campaigns screen with shared or individual prompt settings, selected-agent/all-agent targeting, repeat prompt, per-agent cap and delay, progress and stop controls.
- PC owner-chat command interface implemented: /campaign status, /campaign stop [@agent ...], and /campaign @agent/@everyone <max> prompt1 ||| prompt2 ||| repeat:prompt. Separate commands preserve independent per-agent settings. /stop all also stops campaigns.
- PC overlay's dedicated graphical campaign editor remains gated because overlay/app.py has another agent's uncommitted work; it has not been edited. Existing phone-app/PLAN.md and other dirty owner files remain untouched.
- Verification: full PCBridge suite 657 passed (before the final focused safety refinements); final focused campaign/automation/owner-command suite 55 passed; phone campaign API tests 3 passed; full phone-app suite 61 passed; Android compileReleaseKotlin completed successfully offline. Python compilation and scoped git diff --check passed.

