# T-683 plan — exercise delayed identity lookup during reconnect

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. Production fix is already committed in T-678 / `6eb9e19`. No browser/provider interaction, real network, permission changes, service restart, or unrelated file edits.

## Test design

Extend the VM harness with an optional deferred identity promise and an explicit resolver. Add deterministic cases where a report send and a tab-removal send have begun against socket A, socket A disconnects, socket B reconnects and becomes ready, and only then profile identity resolves.

Assertions: socket A receives no late send; socket B receives exactly one replayed report or removal. This directly exercises the post-await socket identity guard in both `post()` and `postRemoval()`.

## Verification

Run `node --test agent-watch-extension/test-background.mjs`, JS syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan. No push.
