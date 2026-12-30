"""Which open AI chats are working, cut off or idle, read as text (no screenshots, no tokens spent on pictures).

Only the visible tab of each Chrome window can be read. Chat titles and chat text are never returned.
"""
from __future__ import annotations

from . import chrome_profiles
from .automation import CONTINUE, SEND, STOP


def state_of(chrome, doc, url) -> str:
    buttons = chrome.buttons(doc)
    if any(enabled and STOP.fullmatch(name) for _, name, enabled in buttons):
        return "working"            # asked first: a working chat may still show an old limit notice
    why = chrome.blocked(doc, url)
    if why:
        return f"{why} screen"
    if any(enabled and name in CONTINUE for _, name, enabled in buttons):
        return "reply cut off"
    if any(enabled and SEND.match(name) for _, name, enabled in buttons):
        return "unsent draft"
    return "idle"


def survey(chrome, windows) -> list[dict]:
    """One row per AI page: {hwnd, window, site, state}."""
    rows = []
    for hwnd in sorted(windows):
        title = chrome.window_name(hwnd)
        for doc, url in chrome.documents(hwnd):
            try:
                state = state_of(chrome, doc, url)
            except Exception:
                state = "unreadable"
            site = str(url).split("://", 1)[-1].split("/", 1)[0]
            rows.append({"hwnd": hwnd, "window": title, "site": site, "state": state})
    return rows


def working_windows(chrome, windows) -> list[tuple]:
    """(hwnd, window name) of each window whose chat is still writing, as windows_in_profile wants them."""
    return [(row["hwnd"], row["window"]) for row in survey(chrome, windows) if row["state"] == "working"]


def report(rows, agents) -> str:
    """Plain text for an agent or the owner. `agents` are roster rows."""
    names = {str(a.get("username") or ""): str(a.get("chrome_profile_name") or "") for a in agents}
    lines, seen = [], set()
    for row in rows:
        owners = sorted(name for name, profile in names.items()
                        if chrome_profiles.windows_in_profile([(row["hwnd"], row["window"])], {"name": profile}))
        seen.update(owners)
        lines.append(f"{', '.join(owners) or 'no agent'}: {row['site']}, {row['state']}")
    missing = sorted(name for name in names if name and name not in seen)
    if missing:
        lines.append(f"No open chat seen for: {', '.join(missing)}.")
    if not rows:
        lines.insert(0, "No AI chat page is showing in any Chrome window.")
    lines.append("Only the visible tab of each window can be read.")
    return "\n".join(lines)


def look(agents) -> str:
    """The real thing, for this PC's Chrome windows."""
    from .automation import Chrome, chrome_windows
    chrome = Chrome()
    with chrome.com():
        return report(survey(chrome, chrome_windows()), agents)
