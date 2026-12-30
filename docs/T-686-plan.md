# T-686 plan — recover after initial Agent Watch token fetch failure

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. All Chrome/network APIs remain stubbed. No local bridge/server or real Chrome profile interaction, permission changes, service restart, or push.

## Test design

Add a harness option that makes the first token-file fetch reject and later fetches succeed, while counting fetch attempts. Send a tab report while the startup connection attempt is still in progress so it is retained in `latest`. Assert the failed first fetch creates no websocket. Fire the link alarm, assert the second fetch creates a websocket, deliver ready, and assert the retained report is sent exactly once.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production code changes unless a concrete defect is found and separately tasked.
