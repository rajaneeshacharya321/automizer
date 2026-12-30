# T-690 plan — isolate content-script injection failures

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. All Chrome APIs are stubbed. No real browser/provider/network, permission changes, service restart, or push.

## Test design

Add a harness option that rejects the first `chrome.scripting.executeScript()` call while recording all attempts. Await the `onInstalled` listener and settle pending rejections. Assert all scripts for all matching tabs were still attempted and the install listener completed without propagating the individual injection failure.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production changes unless a concrete defect is found and separately tasked.
