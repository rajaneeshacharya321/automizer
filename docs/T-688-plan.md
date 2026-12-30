# T-688 plan — verify Agent Watch extension version mismatch reload handling

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. Stub `chrome.runtime.reload()`; do not actually reload the extension or interact with Chrome UI. No real network/provider, permissions, server restart, or push.

## Test design

Add a reload counter to the VM harness. With a report retained before ready, send a server message carrying `type: "ready"` and a mismatched version; assert exactly one reload request and no report replay from that message. Separately verify matching-version and versionless ready messages do not request reload and still activate normal ready replay.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production code changes unless a concrete defect is found and separately tasked.
