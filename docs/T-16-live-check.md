# T-16 — Live-check never-open list, window controls, and elevation note

## Implementation

- The owner-only never-open Chrome-profile picker now visibly prefixes each row with `☑` or `☐`, shows a live selected-folder summary, and offers **Clear all**. This avoids a silent toggle-state ambiguity in the prior QListWidget presentation.
- The persisted settings path and selection message are unchanged; profile exclusions remain folder-name based and owner-controlled.
- Files: `pcbridge/pcbridge/overlay/app.py`, `pcbridge/tests/test_overlay_target_menu.py`.

## Automated verification

- Focused overlay, limit-switch, BOM, and watch tests: **41 passed, exit 0**.
- Python compilation and scoped `git diff --check`: passed.

## Live observations before restart

- Tray identifies the PCBridge overlay and reports the local server/tunnel running. The tray policy currently indicates Administrator + auto-restart and Allow everything enabled; those existing settings were not changed.
- The Automizer chat top-level window's UI Automation list includes a **Close** button.
- `window_controls` on the visible Administrator PowerShell window returned its normal UI Automation control tree without an elevation-block note. The tray shows PCBridge itself is running in Administrator mode, so the expected 'target elevated but PCBridge is not' branch is not active. I did not lower PCBridge privileges or alter startup policy merely to force that case.
- The read-only Chrome profile plan reports only one unassigned profile, and it is unsigned-in. All signed-in profiles are already assigned to agents. The handoff selector deliberately requires a signed-in profile, so a real handoff cannot be verified without the owner adding a signed-in spare profile. No other account was signed into, and no Chrome window was closed.

## Remaining live checks

- Restart the overlay from its tray Quit action and relaunch the existing `pcbridge/pcbridge.lnk` shortcut, then re-open the never-open picker to verify the visible selection markers and save/clear `Default` + `Profile 11` via the owner UI.
- Re-run `window_controls` after restart. The close button check is already observed before restart.
- Actual new-window handoff remains dependent on a signed-in spare profile; do not substitute a bound account or sign into another agent's profile.
