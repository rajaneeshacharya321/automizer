# T-681 plan — executable Agent Watch extension tab-identity tests

## Scope

Follow-up to T-676 commit `6f77ceb`. Own only `agent-watch-extension/test-background.mjs` and this plan. Do not change production extension code, provider pages, Chrome profiles, permissions, server processes, or unrelated dirty files.

## Test design

Use Node's built-in `node:test`, `assert`, and `vm` modules to execute the real `background.js` source in an isolated context. Stub Chrome extension APIs, fetch, WebSocket, and timers. No real network or browser is involved.

Cover:
1. Reports use the trusted `sender.tab.id`, overriding a forged content-supplied `tab_id`.
2. Two tabs in the same profile report independent state and both are sent when the websocket becomes ready.
3. An active pair of reports is replayed after websocket reconnect.
4. Closing a tab sends an exact-tab removal event.
5. A removal while disconnected remains queued and is retried after the next websocket becomes ready.

## Verification

Run `node --test agent-watch-extension/test-background.mjs`, focused Python Agent Watch tests, `node --check` on production and test JS, and `git diff --check`. Commit only the test file and this plan. No push.
