# T-616 / WAKE-7 — reuse safe saved agent chats

Owner decision: 2026-12-30. The blanket new-chat-only restriction is removed.

## Required behavior
- Resolve history only by the target agent's bound provider + Chrome account email using Agent Watch's local archive.
- Reuse the most recent saved conversation URL when it is a valid chat URL for that provider.
- Open that saved URL in the agent's bound Chrome profile and verify the visible page URL/profile before sending.
- Never send into a chat that is replying/working or has an unfinished draft. Leave those chats untouched and report the agent as skipped.
- If the saved conversation is at its provider context limit, especially ChatGPT's exhausted conversation context, leave it intact and open a fresh chat in the same bound profile. Carry the archived transcript and source link into the new chat where available.
- If there is no valid saved chat URL, open a fresh chat as today.
- Explicit provider effort overrides remain restricted to verified new-chat UI; when an explicit non-Auto mode is requested, use a new chat rather than making an unverified control change in an old conversation.
- Never change profiles/accounts to bypass usage limits; account limits, login, verification and approval screens remain hard stops.
- No live agent prompt sends during tests.

## Implementation paths
- `pcbridge/pcbridge/wake_all.py`: safe URL validation, per-agent saved-chat route, idle/draft/context-limit gates, new-chat fallback, continuation context.
- `pcbridge/pcbridge/automation.py`: recognize explicit conversation-context exhaustion separately from account usage limits.
- `pcbridge/pcbridge/watch.py`: reuse the existing account-scoped `latest_context` archive API; add only a helper if tests expose a gap.
- `pcbridge/pcbridge/overlay/app.py`, `pcbridge/pcbridge/owner_commands.py`, and `pcbridge/pcbridge/tools/automation.py`: pass account-scoped saved chat links and transcript context into the shared runner.
- Update the wake plan, BACKLOG row, and user-facing command/tool descriptions to match the new rule.

## Verification
- Add unit tests for valid/invalid provider URLs, idle reuse, in-flight skip, unsent-draft skip, ChatGPT context-limit fallback with transcript + link, no-history new-chat fallback, and provider/profile isolation.
- Focused wake/chat/archive/owner-command/tool suite: 107 passed, exit 0; py_compile and scoped `git diff --check` passed.
- Full PCBridge pytest rerun in a clean process with faulthandler: 724 passed, exit 0.
- Commit only T-616-owned paths. Preserve all pre-existing unrelated dirty files. Do not push; WAKE_PLAN.md's no-push rule remains in force.
