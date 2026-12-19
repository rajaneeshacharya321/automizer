"""Pure helpers for the tray's "Target window" menu: no Qt and no Windows calls, so tests can run them anywhere."""
from __future__ import annotations

MAX_ENTRIES = 40
MAX_TITLE = 60


def short(title: str, limit: int = MAX_TITLE) -> str:
    """One line, at most `limit` characters, with '...' when it was cut."""
    title = " ".join((title or "").split())
    return title if len(title) <= limit else title[: limit - 3] + "..."


def menu_entries(windows, marked: int = 0, limit: int = MAX_ENTRIES) -> list[tuple[int, str, bool]]:
    """(hwnd, label, is_marked) for every window the user can mark, in the order given (front to back).
    `windows` are the tuples winapi.enum_windows() returns: (hwnd, title, class, minimized, rect)."""
    out = []
    for hwnd, title, cls, minimized, _rect in windows:
        if cls == "Progman":                         # the desktop itself
            continue
        out.append((hwnd, short(title) + (" (minimized)" if minimized else ""), hwnd == marked))
        if len(out) >= limit:
            break
    return out
