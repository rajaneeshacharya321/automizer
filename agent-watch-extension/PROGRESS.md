# Agent Watch: exact reset time

- [x] Cause found: a notice already on screen was never trusted; dates and 24-hour times were ignored
- [x] Exact time from the site's data (reset_hook.js, checked against the screen in watch.py)
- [x] Screen text fallback: dates, 24-hour times, live banners already on screen
- [x] Extension reloads itself when its version changes
- [x] Unit tests pass
- [x] Open tabs keep reporting after the extension reloads (0.3.1; they went silent before)
- 🟠 Live check: restart Automizer once, then compare the limited chats with `python -m pcbridge.watch`
  (2026-12-28: Rajaneesh 3 and 4 showed a limit screen that was not reported, likely for the reason above)
- [ ] If the time is missing or wrong, save that page's HTML and see where the site keeps it
- [ ] Commit the Agent Watch wiring that sits in files shared with other work

## Now (2026-12-28 session)
Order: run tests, read the live reports, fix a missing or wrong time, commit only the Agent Watch parts, update this file and the README.
