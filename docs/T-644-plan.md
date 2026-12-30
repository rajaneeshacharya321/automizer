# T-644 plan — reconcile UIA and Agent Watch working-chat state

## Goal
Determine why the UI Automation (UIA) working-chat survey reports enabled Stop buttons for many bound Chrome windows while Agent Watch reports the same provider/profile as quiet. Preserve the wake safety guard until evidence supports a safe correction.

## Ownership and baseline
- Follow-up task: T-650, assigned to Rajaneesh72-ChatGPT.
- T-643 checkpoint commit: c9eccbc. Do not rewrite it.
- Existing unrelated dirty paths remain: `pcbridge/HANDOVER.md`, `pcbridge/README.md`, `pcbridge/pcbridge/overlay/app.py`, `pcbridge/pcbridge/overlay/shortcuts.py`, `pcbridge/pcbridge/tools/__init__.py`, and the untracked system tool modules, logs, startup scripts, report and image. Preserve all.
- T-643's strict Stop matcher is already committed. Its retry still skipped 25/25, so that change did not resolve the observed mismatch.
- No server restart, prompt send, tab navigation, window close, or provider-control click.

## Evidence so far
- `chats.survey` enumerates UIA Document elements under each Chrome HWND, then calls `Chrome.buttons` and considers exact Stop/Stop response controls active.
- Agent Watch's content script independently reports each tab's state from DOM streaming/Stop controls, and `Store.live()` considers only reports seen within `STALE_S = 90` seconds.
- Agent Watch maps reports by lower-cased Chrome email plus provider URL; roster ownership maps by the same email/provider pair.
- Current read-only `chats_status` output still disagrees: many UIA rows say working while Agent Watch rows for the corresponding profiles say quiet.
- A `window_screenshot(handle)` request for a Claude handle returned an image of a different active ChatGPT window. Do not use that screenshot result as evidence about the requested HWND.
- A diagnostic UIA query showed many buttons named exactly `stop` or `stop response`, enabled and not marked offscreen. This alone does not prove that the page is actively streaming.

## Plan
1. Read the UIA enumeration and Agent Watch Store/annotation paths; map exactly how each UIA HWND is associated with a profile and how Agent Watch reports are keyed to email/provider.
2. Add a narrowly scoped, read-only diagnostic representation that correlates HWND, profile name, provider, URL, Stop control label/enabled/offscreen metadata, and Agent Watch state/freshness. Never include chat transcript or prompt text.
3. Add fixture tests for (a) same-profile different-provider reports, (b) stale Agent Watch reports, (c) active replying reports, (d) quiet reports plus a stale/ambiguous UIA Stop control, and (e) duplicate windows/profile bindings.
4. Fix the authority rule only if tests and live evidence show a reliable mapping. If evidence remains ambiguous, retain the conservative skip and document the exact blocker.
5. Run focused tests and full PCBridge pytest; commit only T-644-owned files by explicit path. No push or server restart.

## Acceptance
- Diagnostic clearly distinguishes a fresh Agent Watch quiet report from stale/missing data.
- Provider/email matching is exact and does not conflate ChatGPT and Claude for one email.
- A genuine fresh replying state remains protected.
- Ambiguous, stale, missing, or conflicting evidence never results in a wake/send.

## Implementation checkpoint — 30 Dec 2026
- `chats.survey` now retains the exact provider URL and exact enabled Stop-control labels in its internal row (no transcript text).
- Added `compare_watch`, which matches by exact normalized URL, profile-bound agent email and provider key; reports `conflict`, `stale`, `missing`, `agree-working`, or non-replying agreement with report age.
- `chats.report` can render mismatch details without including Agent Watch transcript/context text. `chats_status` now supplies the Store's report snapshot to this comparison; the existing `watch.with_live` summary remains.
- Regression coverage: exact-tab fresh quiet vs UIA Stop conflict; stale and missing report distinction; provider isolation; fresh replying agreement; diagnostic output excludes private context.
- Focused tests: 54 passed. Full PCBridge suite: 564 passed in 256.70s, exit 0.
- The running server was not restarted, so the live `chats_status` endpoint still runs its previously loaded code until the owner chooses a later restart. No wake was attempted from the new diagnostic.
