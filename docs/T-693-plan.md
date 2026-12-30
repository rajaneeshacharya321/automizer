# T-693 plan — align Agent Watch test manifest fixture

## Scope

Own only `agent-watch-extension/test-background.mjs` and this plan. Confirm fixture against the actual `agent-watch-extension/manifest.json`. No production code, browser/provider/network, permissions, service restart, or push.

## Finding and change

The real manifest declares `reset_hook.js` with `world: "MAIN"`, but `content.js` has no `world` property. The test fixture currently hardcodes `world: "ISOLATED"` for content.js, so it does not exercise the production fallback in `background.js` (`s.world || "ISOLATED"`). Remove that explicit property from the fixture and retain the expected injected world as ISOLATED.

## Verification

Run Node's built-in harness, JS syntax checks, focused Python Agent Watch tests, and scoped `git diff --check`. Commit only the test file and this plan.
