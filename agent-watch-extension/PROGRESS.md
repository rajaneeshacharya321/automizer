# Agent Watch: exact reset time

- [x] Cause found: a notice already on screen was never trusted; dates and 24-hour times were ignored
- [x] Exact time from the site's data (reset_hook.js, checked against the screen in watch.py)
- [x] Screen text fallback: dates, 24-hour times, live banners already on screen
- [x] Extension reloads itself when its version changes
- [x] Unit tests pass
- 🟠 Live check: reload the extension once, open a limited chat, compare with `python -m pcbridge.watch`
- [ ] If the time is missing or wrong, save that page's HTML and see where the site keeps it
- [ ] Commit the Agent Watch wiring that sits in files shared with other work
