# T-691 plan — verify concurrent alarm connection guard

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. All fetch, Chrome, and websocket APIs remain stubbed. No real local bridge/browser/network, permissions, server restart, or push.

## Test design

Add an optional deferred token fetch to the VM harness. While the initial `connect()` is suspended on that fetch, fire several link alarms. Assert only one fetch attempt exists and no websocket has been constructed. Resolve the original fetch and assert exactly one websocket is constructed, opened, and marked ready.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production changes unless a concrete defect is found and separately tasked.
