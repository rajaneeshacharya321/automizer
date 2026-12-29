# UI rework: one look on PC and phone

Done: shared colours and controls (`pcbridge/pcbridge/overlay/theme.py`, phone `Ui.kt` colour scheme).
The owner allows changing any existing design. The goal is one look across the whole app.

## Look
- Colours come from theme.py only. Radius: 8 for controls, 10 for cards.
- List rows: 15px bold title, 12px grey second line, 1px line between rows, pale blue when selected.
- One filled blue button per view; the rest outlined.

## Tasks (one agent each; edit only your own files)
1. Home: `overlay/home_page.py` (and `main_window.py` for the side bar).
2. Chat, dialogs and overlay studio: `overlay/app.py`.
3. Projects and task queue: `overlay/projects_view.py`, `overlay/owner_lists.py`, `overlay/theme.py`.
   Only this task edits theme.py. Same indent and Select all / Unselect buttons on both lists.
4. Phone: `phone-app/app/src/main/java/com/rajaneesh/automizer/*.kt`, then build and publish a release.

## Rules
- Do not restart Automizer or pcbridge: that cuts off every agent.
- PC: check your screen with a temporary preview window and `window_screenshot`, then close and remove it.
- Run `pytest` in `pcbridge`, commit only your files by path, then push.
