# T-685 plan — Agent Watch install injection and alarm reconnect tests

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. No production code changes unless a concrete bug is found and separately tasked. No real Chrome/provider/network, permissions, server restart, or push.

## Test design

- Extend the VM harness to record `chrome.tabs.query` arguments and `chrome.scripting.executeScript` calls.
- Await the registered `onInstalled` handler and assert it queries exactly the manifest's host permissions, injects each manifest content script into each returned tab, and preserves the declared execution world.
- Disconnect the initial websocket, fire the alarm event, and assert a new websocket is created; verify ready replay still works.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No push.
