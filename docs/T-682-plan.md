# T-682 plan — prevent duplicate Agent Watch websocket sends

## Scope

Own only `agent-watch-extension/background.js`, the isolated `agent-watch-extension/test-background.mjs` harness created for T-677, and this plan. Do not interact with provider pages, Chrome profiles, permissions, server processes, or unrelated dirty files.

## Reproduced defect

The T-677 VM harness reports each tab twice when messages arrive before the websocket's `ready` event. The message handler calls `post()`, which awaits profile identity; the ready handler independently replays `latest`. Both paths then observe `ready === true` and send the same report. `postRemoval()` has the same race with close tombstones.

## Fix

- Make `post()` and `postRemoval()` capture the current websocket and check readiness before awaiting the profile identity promise.
- After the await, send only if the same socket is still current, ready, and open. If not ready at invocation, rely on the ready handler's replay.
- Preserve latest-report and removal-tombstone retry behavior.

## Verification

Require exact single-send assertions for two tabs on initial ready and reconnect, exact-tab close, and a close tombstone queued while disconnected and sent after reconnect. Run Node's built-in test, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the three scoped files. No push.
