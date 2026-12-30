# T-16 — Live-check never-open list, window controls, and elevation note

## Implementation

- The owner-only never-open Chrome-profile picker now visibly prefixes each row with `☑` or `☐`, shows a live selected-folder summary, and offers **Clear all**. This avoids a silent toggle-state ambiguity in the prior QListWidget presentation.
- The persisted settings path and selection message are unchanged; profile exclusions remain folder-name based and owner-controlled.
- Files: `pcbridge/pcbridge/overlay/app.py`, `pcbridge/tests/test_overlay_target_menu.py`.

## Automated verification

- Focused overlay, limit-switch, BOM, and watch tests: **41 passed, exit 0**.
- Python compilation and scoped `git diff --check`: passed.

## Live verification after restart

- Used the tray's **Quit (stops the server)** action. The endpoint went offline, then the configured Administrator + auto-restart path brought PCBridge back automatically. The new `pythonw` process and reopened Automizer window were observed; there was no need to launch the shortcut manually. All existing Chrome windows remained open.
- Opened **Open chat window…** from the tray. The post-restart Automizer chat UI populated its 27-agent roster.
- `window_controls` on the post-restart Automizer window returned the title-bar **Close** button (handle 1706624). This confirms the Qt top-level control is present after restart.
- Opened the never-open picker after restart. It showed **Selected (0): none** initially. Through the UI, selected `Default` and `Profile 11`, saved, reopened the picker and verified **Selected (2): Default, Profile 11**. Then used **Clear all**, saved, reopened once more and verified **Selected (0): none**. The saved exclusion list is now empty, as requested.
- `window_controls` on the Administrator PowerShell window after restart returned its full normal UI Automation tree. The tray confirms PCBridge itself is also running as Administrator, so the ELEVATED warning branch (target elevated while PCBridge is not) is not applicable. I did not change the startup privilege policy just to force that condition.
- The read-only Chrome profile plan shows only one unassigned profile, and it is unsigned-in. All signed-in profiles are bound to agents. `limit_switch.pick_profile` intentionally skips profiles without an email, so a real new-window handoff cannot be performed safely until the owner adds a signed-in spare profile. No other account was signed into, no agent was marked limited for this test, and no Chrome window was closed.

## Remaining external prerequisite

- Actual handoff verification needs one signed-in Chrome profile not already bound to an agent. Until the owner creates/signs in such a spare profile, the test must remain blocked; do not substitute another agent's bound profile or sign into another agent's account.
