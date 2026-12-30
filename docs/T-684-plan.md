# T-684 plan — invalid tab IDs and Chrome tab-ID reuse

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. Do not change production code unless a real failing behavior is found; if so, create a separately scoped fix task first. No provider/Chrome UI, real network, permission changes, server restart, or push.

## Test cases

1. Missing sender tab, negative ID, string ID, fractional ID, and unsafe integer ID are ignored: no tab update and no report.
2. If a tab closes while disconnected, then Chrome reuses that numeric tab ID for a new tab before the websocket is ready, the new report clears the stale close tombstone. On ready, only the new report is sent; no removal event for the reused ID is sent.

## Verification

Run Node's built-in extension harness, JS syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No push.
