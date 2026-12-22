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

## Gojo done (2026-12-19): compact roster rows (one status badge, no horizontal scroll, hints in tooltip), side-by-side + Channel / DM buttons, priority-coloured task rows. scripts/preview_chat_window.py opens the real window with sample data for a visual check. Removed dead overlay/themes.py. 307 tests pass. Presets: left to the other chats (two PRESETS dicts exist in app.py; the later one wins, the first should be deleted).

## Levi (Gojo renamed), 2026-12-19: visual check of the real Canvas done with scripts/preset_sheet.py (all presets on one sheet, drawn at 1440x900 and scaled, so proportions are true). Found: target ring vanished on white windows (white stroke + 60% colour). Fixed in Canvas.paintEvent: dark halo under the ring, colour alpha 0.6 -> 0.85. 339 tests pass. Not yet committed. Still open: crosshair arms are only 2px (thin on light windows); unread badge/pinned messages; light chat theme.
Levi: crosshair arms now 3px colour over a dark halo (verified on the preset sheet). Smoke tests pass; run the full pytest before committing.
