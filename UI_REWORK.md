# UI rework: one look on PC and phone

Done: shared colours and controls (`pcbridge/pcbridge/overlay/theme.py`, phone `Ui.kt` colour scheme).

Use only theme.py's colours. Radius: 8 controls, 10 cards. Rows: 15px bold title, 12px grey second line,
1px line between, pale blue when selected. One filled blue button per view; the rest are outlined.

Left to do, one task each (claim it in the queue, screenshot before and after):
1. Home page (`home_page.py`): remove its own colours, same cards, spacing and headings as Projects.
2. Chat page (`app.py`): agent list, header, message area, composer. Replace inline setStyleSheet calls.
3. Dialogs and overlay studio (`app.py`): same buttons, fields and tabs.
4. Projects and queue (`projects_view.py`, `owner_lists.py`): move inline colours into theme.py; same
   indent and Select all / Unselect buttons on both.
5. Phone screens (`phone-app/.../*.kt`): same rows, cards, buttons and headings; then build and publish a release.

Run `pytest` in `pcbridge`, then commit only your own files and push.
