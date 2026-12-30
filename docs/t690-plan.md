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
- Phase B implemented: phone API GET/configure/start/stop/pause and Android Continue Campaigns screen with shared or individual prompt settings, selected-agent/all-agent targeting, repeat prompt, per-agent cap and quiet period, progress, pause/resume/stop, and manual review actions. The Android review buttons use the existing authenticated /api/chat owner-command path; phone-app/server.py needed no new edits.
- PC owner-chat command interface implemented as the desktop control surface: /campaign status, /campaign pause|resume|stop @agent|@everyone, /campaign review-sent|review-not-sent|review-resolved @agent, and /campaign @agent/@everyone <max> [delay:<seconds>] prompt1 ||| prompt2 ||| repeat:prompt. Separate commands configure independent prompt sequences and quiet periods. /stop all also stops campaigns. Android exposes matching campaign builder, per-agent quiet periods, pause/resume/stop and review controls.
- Scheduler hardening: campaign-only runs start the watcher even when legacy switches are off; restart recovery moves uncertain in-flight sends to needs_review; approval/permission controls pause for review; send limits auto-disable the watcher after all targets complete; prompt text and quiet-period validation is strict. Pause/Stop during an in-flight prompt is deferred until that send resolves, preserving pending state and any more restrictive limit/review outcome.
- Unrelated Wake/startup edits in the PC overlay remain untouched; the owner-chat interface supplies the campaign controls without modifying protected overlay/app.py. phone-app/server.py also has unrelated power-control edits from another workstream; it was not modified in this checkpoint. No AGENTS.md or STATUS.md exists at the Automizer root, so AGENT_NAMES.md and WAKE_PLAN.md were used as the project instructions.
- Verification after campaign hardening: focused campaign/automation/owner-command suite 74 passed (clean exit); phone campaign API suite 4 passed; full phone-app suite 62 passed (clean exit); Android `compileReleaseKotlin` passed offline; Python `py_compile` and scoped `git diff --check` passed. Full PCBridge pytest summary: 677 passed, 0 failed; the Automizer process wrapper nevertheless reported exit code 1, so treat the full-suite wrapper status as unresolved rather than claiming a clean process exit. A prior full run had 670 passed and one unrelated Playwright `test_browser_flow_against_local_page` locator timeout on its `New tab` link.
