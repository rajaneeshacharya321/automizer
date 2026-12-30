# T-687 plan — verify the Agent Watch websocket hello handshake

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. All APIs remain stubbed. No real bridge/browser/network, provider UI, permission changes, service restart, or push.

## Test design

Wait for the initial stubbed websocket to be constructed. Assert no messages are sent before its `open` event. Fire `open` and assert exactly one JSON hello message containing the token read from the stubbed `token.txt` and the manifest version `0.3.14`.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production code changes unless a concrete defect is found and separately tasked.
