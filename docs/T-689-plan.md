# T-689 plan — verify Agent Watch websocket keepalive

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. Stub timers and WebSocket; no real browser/network, service restart, permission changes, or push.

## Test design

Capture the callback and delay passed to `setInterval`. Assert the worker registers a 20,000 ms interval, emits no ping before ready, emits one JSON `{type: "ping"}` when the socket is open and ready, and emits no further ping after disconnect.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production changes unless a concrete defect is found and separately tasked.
