# T-643 plan — selectable provider effort mode on wake/send

## Goal
Let the owner choose the provider's actual reasoning/effort control when waking or prompting an agent: Claude effort where exposed, and ChatGPT Think/reasoning mode where exposed. Selection must be applied through the provider UI before the prompt is sent; prompt wording is not a substitute for a UI setting.

## Existing flow
- `pcbridge/pcbridge/overlay/app.py` builds the owner Wake Agents dialog and calls `wake_all.wake_steps(...)`.
- `pcbridge/pcbridge/wake_all.py` opens a new Chrome window in the bound profile, waits for the provider new-chat composer, then pastes and sends. Existing safeguards include new-chat-only targeting, foreground checks, input lock, working-profile checks and safe failure reporting.
- `pcbridge/pcbridge/limit_switch.py` identifies provider start pages.
- `pcbridge/tests/test_wake_all.py` exercises the pure wake generator with FakeOps.

## Ownership and dirty-tree checkpoint
- Baseline git status: branch `main`, `ahead 7`.
- Existing unrelated dirty paths must be preserved: `pcbridge/README.md`, `pcbridge/pcbridge/overlay/app.py`, `pcbridge/pcbridge/overlay/shortcuts.py`, `pcbridge/pcbridge/tools/__init__.py`, plus untracked system tool modules, logs, startup scripts and reports.
- In particular, `overlay/app.py` already contains another change adding “Wake selected agent…” and startup-task controls. Owner explicitly authorized edits to the Wake Agents dialog only, preserving those unrelated changes; the dialog has not yet been edited.
- No root `AGENTS.md` or `STATUS.md` exists in the Automizer root; project handover guidance is in `pcbridge/HANDOVER.md`, agent naming in `AGENT_NAMES.md`, and wake-specific guidance in `pcbridge/WAKE_PLAN.md`.

## Implementation plan
1. Inspect read-only provider UI structure for ChatGPT and Claude new-chat pages, including visible mode controls and their UI Automation names. Do not click or change settings during reconnaissance.
2. Define normalized provider-specific choices and a clear unsupported/auto state. Do not assume Claude's or ChatGPT's available labels from memory; derive from the live UI. Keep defaults conservative and persist per-agent choices only if existing settings storage can do so without leaking credentials.
3. Add a provider-mode application seam to `wake_all.py` and its Ops abstraction. Apply mode only after the correct new-chat composer is confirmed and before pasting/sending. If explicit selection cannot be verified, fail closed with a precise outcome; Auto may proceed without a mode change.
4. Add owner dialog controls and per-agent overrides after coordinating ownership of `overlay/app.py`. Ensure selected agents can have different modes in one batch and that selected-agent wake uses the same control.
5. Add FakeOps tests for provider-specific choice, application ordering (mode before paste/Enter), unsupported controls, failure handling, Auto, and unchanged safety/skip behavior.
6. Update wake documentation and HANDOVER.md with actual implementation/test state. Run focused tests and full pytest. Commit only explicitly owned paths; no push and no server restart.

## Acceptance criteria
- Claude and ChatGPT mode options are provider-specific and reflect controls actually exposed by the live UI.
- Mode selection is made in the provider UI, not simulated by prompt text.
- A mode change is verified before sending; failures are visible and do not silently claim success.
- Auto does not alter provider mode and remains compatible with existing wake behavior.
- Existing new-chat-only, profile, focus, draft, busy, limited and input-lock safeguards remain intact.
- No other agent's dirty work is staged, overwritten or included in the commit.

## Read-only provider UI reconnaissance (30 Dec 2026)
- Ran a read-only UI Automation inventory against currently open AI chat pages (no clicks, no prompts, no settings changed).
- ChatGPT composer exposes an enabled button named `think` on multiple profiles (for example Rajaneesh 3 and Rajaneesh 72).
- Claude composer/model footer exposes an enabled button named `model: sonnet 5.6 medium` on multiple profiles. This appears to combine model and effort in the accessible label; it is not yet proven that clicking it opens a distinct effort menu or that all levels are offered.
- These observations came from existing chats. Do not interact with those chats because some belong to agents and may be active; validate the controls only in a newly opened, safe test chat before applying a mode.
- `chats_status` continues to classify many tabs as working while Agent Watch labels most as quiet. A current limit screen is visible for Rajaneesh1-ChatGPT. No wake prompt was sent during this check.

## Current checkpoint
Plan written before implementation. Provider UI labels are now grounded by read-only UIA inspection, but the actual selection interaction and state verification remain unproven. No code or provider UI settings changed. Existing server remains running; no restart attempted.

## Owner coordination and wake-batch evidence (30 Dec 2026)
- Owner explicitly authorized editing the Wake Agents dialog in `pcbridge/pcbridge/overlay/app.py`, with the condition to preserve its unrelated dirty changes (selected-agent wake and startup-task UI).
- Sent the CMAT continuation instruction to the 25 agents eligible for the wake batch. The batch completed 25/25 checks, but 0 prompts were sent: every target was skipped because `chats.working_windows` found a chat still working in that Chrome profile. This is not evidence that agents received the prompt.
- Agent Watch simultaneously reported most profiles quiet, while `chats_status` reported them working. This status disagreement is a concrete follow-up; do not bypass the working-chat safeguard until the discrepancy is resolved.
- Safe Claude test window `132426` still exposed no provider-page controls in UI Automation at the latest check (only the browser shell/document placeholder); no provider settings changed and no prompt was sent.
- Next: reconcile the status-reader mismatch and validate provider controls in a genuinely loaded new-chat page before adding selectable modes. Do not advertise an unverified mode selector.


## 30 Dec 2026 — backend mode handoff seam

- Added optional `mode_by_agent` to `wake_steps`, `run`, and `Runner.start`. Resolution supports per-agent overrides and provider defaults; `auto`/`default` leaves provider settings untouched.
- Explicit modes are applied after the new-chat page/composer is confirmed and before any prompt is pasted. The backend requires `ops.select_mode(hwnd, provider, mode)` to return exactly `True`; missing selector, exception, or unverified selection blocks the send and tells the owner to choose Auto. This preserves fail-closed behavior.
- Added tests for ordering, Auto, unsupported selectors, unverified selection, and provider defaults. Focused wake/owner-command tests: 23 passed. Full suite: 560 passed.
- Live reconnaissance: Claude new-chat exposes `model: sonnet 5.6 medium`; ChatGPT exposes `think`. The current UIA Invoke pattern could not activate either provider control in the safe test windows; no menu choices were confirmed and no prompt was sent. The safe test windows were created as new chats in test profiles.
- Remaining: implement provider-specific `select_mode` with a reliable live interaction/verification path; expose owner-selectable provider defaults and per-agent overrides in Wake Agents and the explicit send path. Owner authorized the dialog edit; preserve the existing selected-agent wake and startup-task changes in `overlay/app.py`.

## 30 Dec 2026 — wake-status follow-up
- Tightened the PC-side working-state check to match Agent Watch's exact Stop-button pattern (`stop`, `stop response`, `stop generating`, `stop streaming`, `stop answering`) instead of treating every button beginning with `stop` as an active response. Added regression cases for `stop dictation` and `stop sharing`.
- Focused tests (`test_chats.py`, `test_wake_all.py`): 18 passed. Full PCBridge suite rerun via `run_command`: 560 passed in 211.18s, exit 0.
- Retried the 25-agent CMAT wake batch after this change. It still completed 25/25 with 0 prompts sent; all 25 were skipped as working. The stricter label match did not resolve the mismatch.
- Read-only diagnosis found the UIA survey sees enabled Stop/Stop response buttons in many agent windows, while Agent Watch reports those profiles quiet. A screenshot request for a specific window handle displayed a different active browser window, so screenshot-based verification is unreliable in this environment. Do not bypass the working-chat guard or send to these windows until we establish which provider page/UIA document is actually visible and authoritative.
- This status-reader discrepancy is now a concrete follow-up; provider-mode UI implementation remains blocked on reliable safe-page interaction and verification, not on owner permission.

## 30 Dec 2026 — fresh read-only status/UIA recheck

- Re-ran `chats_status` and its exact-tab Agent Watch cross-check. It returned 24 UIA rows: 20 exact-tab matches where UIA said `working` but a fresh Agent Watch report (age 57 s) said `quiet`, plus 4 rows with no exact Agent Watch match. The roster/Agent Watch feed still reports the visible Rajaneesh72 ChatGPT profile as both quiet and replying across separate tabs; the exact tab selected by UIA is not reliably distinguished by the current profile-level summary.
- Inspected the raw UIA Stop controls on representative ChatGPT and Claude tabs without clicking or focusing them. The Stop control was enabled, `IsOffscreen=False`, and its bounding rectangle was inside the document bounds; ChatGPT's class included `cursor-interaction size-token-button-composer`. Therefore a simple offscreen/hidden-control filter is not supported by this evidence and must not be added as a speculative fix.
- Followed each Stop control upward through the UIA control-view tree. On both ChatGPT tabs, the Stop button is nested under a `Conversation` container; on Claude, `Stop response` is nested under the `dock` composer container. This is stronger evidence that the controls belong to the actual chat composer, not a browser toolbar or detached overlay. The mismatch is therefore likely in the Agent Watch DOM-side state/reporting or tab/report correlation; the evidence does not justify treating these pages as idle.
- Rechecked the pre-existing safe Claude new-chat window `132426` and ChatGPT window `918380` using read-only `window_controls`. Both still expose only the Chrome shell/document placeholder, not a loaded composer or provider mode menu. No provider control was invoked, no prompt was sent, no page was navigated, and no provider settings changed.
- Current safe conclusion: the wake guard remains fail-closed; UIA/Agent Watch disagreement is still unresolved, and live mode selection cannot be implemented or advertised until a genuinely loaded, safe new-chat page exposes a verifiable control. Next diagnostic should compare the same exact tab's DOM/extension report and UIA element identity, not weaken the working-chat guard.

## 30 Dec 2026 � Agent Watch state-source audit

- Read the installed Agent Watch extension source without interacting with Chrome. `agent-watch-extension/content.js` reports `replying` when `[data-is-streaming="true"]` exists or a visible button label matches `^stop( (response|generating|streaming|answering))?$` (case-insensitive); it reports `quiet` when a visible contenteditable/textarea exists and neither replying nor limited matched.
- The extension's Stop-label regex matches the PC-side exact Stop matcher already added in `pcbridge/automation.py`; the mismatch is therefore not explained by an obvious label-pattern divergence in source.
- `background.js` tracks the latest report per Chrome `sender.tab.id` in its local Map, but the report sent to PCBridge contains email and URL, not tab ID. `watch.Store.report()` then keys persisted live state as `email + URL`. This means duplicate tabs for the same account and URL collapse to one server-side row; it is a concrete identity limitation, but does not by itself explain the observed conflicts across distinct URLs.
- Next safe diagnostic: capture, for one exact tab only, its URL, UIA Stop control name/ancestor and a fresh extension report from that same tab, including a temporary diagnostic tab identifier if safely available. Until that is possible, retain the fail-closed wake guard. No extension files, provider settings, or live chats were changed.

## 30 Dec 2026 - corrected live provider inspection and implementation

- The earlier conclusion that the safe test windows were unloaded was incorrect: it relied on stale/sparse window-control results and did not reflect the user's active desktop. Withdraw that conclusion. Focused the actual Claude window before capturing the screen and inspecting provider controls.
- Safe Claude test: window 132426, profile Rajaneesh 007, URL `https://claude.ai/new`, blank composer present. Its model popover exposes an Effort submenu with Low, Medium (Recommended), High, Extra and Max. Max shows a high-usage warning (4x or more on this account's menu). The separate `Manual / Auto` footer menu is permission mode, not effort.
- On that empty new-chat page, selected High through the UI and verified the accessible model label changed to `model: sonnet 5.6 high`; selected Medium again and verified `model: sonnet 5.6 medium`. No prompt was entered or sent.
- Safe ChatGPT test: window 918380, URL `https://chatgpt.com/`, blank composer present. The Think button exposes a UIA ToggleState. Verified state transition On -> Off -> On, restoring the original On state. No prompt was entered or sent.
- Implemented `WindowsOps.select_mode` in `pcbridge/wake_all.py`: Claude selection uses the live model chip bounds, Effort submenu, then verifies the exact resulting model/effort label; ChatGPT sets and verifies its Think toggle state. It refuses non-new-chat pages, non-foreground windows, blocked/login/verification/limit screens, missing composers, ambiguous controls, unsupported Claude models/options, or unverified selection. Auto still leaves provider state untouched.
- Added provider defaults plus per-agent overrides to the Wake Agents dialog in `pcbridge/overlay/app.py`; preferences are stored locally in `provider_modes.json` under the Automizer data directory. Existing selected-agent wake and startup-task dirty changes remain preserved.
- The saved provider defaults/agent overrides are also loaded by owner `/wake` and `/send`, and the MCP `wake_agents` tool so they share the same new-chat mode-selection path. Auto/nudge sends to existing conversations do not alter effort/Think settings.
- Added preference-loading tests and /send preference propagation coverage. Targeted suite after implementation: 53 passed (`test_wake_all.py`, `test_owner_commands.py`, `test_tools.py`, `test_bughunt_wake.py`, `test_chats.py`). Full PCBridge suite: 583 passed in 154.90s; Python compilation and `git diff --check` also passed.
- No provider messages were sent, no provider account settings or permission modes were changed, no usage-limit dialog was bypassed, and the running PCBridge server was not restarted.
