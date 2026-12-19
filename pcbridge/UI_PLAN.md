# UI plan (Lelouch)

Owner request: better chat window UI + more overlay options. Small steps, test after each.
Note: overlay/themes.py is not imported by app.py (dead data); options live in CHOICES in overlay/app.py.

## Overlay options - DONE (overlay_selftest.py passes)
- [x] 5 new glow colours (cyan, magenta, gold, lime, indigo); red stays reserved for emergency stop
- [x] glow size Huge; glow animation Breathing / Steady / Fast pulse
- [x] label size (Small/Normal/Large) and label style (Dark glass / Light / Glow colour; panic = red)
- [x] ring style Crosshair; ring size Small/Normal/Large

## Chat window - first pass DONE (scripts/chat_ui_smoke.py passes)
- [x] day separators, short HH:MM times, coloured initial chips, receipts only on owner messages
- [x] admin buttons folded into a "Manage agents" toggle

## Next
- [x] Theme presets (tray "Theme presets" + presets combo), merged with Erwin's Calm/Focus looks
- [x] Overlay settings window (tray "Overlay settings...") with live preview; smoke test covers it
- [x] Roster rows: round avatar/initial + status dot (agent_icon)
- [x] Fixed tray-menu crash: "Test effects" had .triggered chained twice
- [ ] Visual check by the owner (restart overlay: python -m pcbridge.overlay), then adjust spacing/colours
- [ ] Chat: unread badge per channel, channel search, pinned messages
- [ ] Chat: light theme option following overlay accent colour
- [x] Removed the unused overlay/themes.py (Killua, task t14; nothing imported it; fs_undo can restore it this session). Channel filter and @mention autocomplete also done (Killua, t12/t13).
- [ ] Add pytest for CHOICES defaults once pytest is in the venv

Co-working: Erwin also edits overlay/app.py. Re-read before editing; I own overlay options, presets, roster/message rendering, sidebar.

## Gojo claims (2026-12-19): theme presets (one-click colour+size+style) and roster rows (avatar chip + status dot). Lelouch: please do not edit those two; everything else stays yours. Gojo's overlay/themes.py is superseded by your CHOICES and will be deleted by Gojo once presets are in.
