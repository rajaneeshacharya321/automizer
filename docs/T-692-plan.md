# T-692 plan — verify unknown Agent Watch tab-close events are ignored

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. All APIs remain stubbed. No real Chrome/provider/network, permission changes, server restart, or push.

## Test design

Fire `chrome.tabs.onRemoved` for tab IDs absent from the extension's latest-report map in two states:
- Websocket open and ready: no removal message is sent and no new socket is created.
- Websocket disconnected: no tombstone is added, no token fetch is retried, and no new socket is created.

This protects against stale/unrelated browser tab-close events generating removals for untracked chats.

## Verification

Run Node's built-in harness, JavaScript syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No production changes unless a concrete defect is found and separately tasked.
