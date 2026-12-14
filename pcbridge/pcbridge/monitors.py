"""Pure helpers for multi-monitor support (no Qt, no Windows calls, so they are easy to test)."""
from __future__ import annotations


def match_screen(candidates, rect):
    """Pick the entry of `candidates` that is the monitor described by `rect`.

    candidates: list of (left, top, width, height) in PHYSICAL pixels, one per Qt screen (in Qt's order).
    rect:       (left, top, width, height) of the monitor the server controls, physical pixels.
    Returns the index into `candidates`, or None if the list is empty. An exact match wins; otherwise the
    candidate with the closest top-left corner and size is used (Qt and mss can round DPI-scaled edges differently).
    """
    if not candidates or rect is None:
        return None
    rect = tuple(int(v) for v in rect)
    best, best_cost = None, None
    for i, c in enumerate(candidates):
        # size is more trustworthy than position: with mixed-DPI monitors Qt's virtual positions drift
        cost = abs(c[0] - rect[0]) + abs(c[1] - rect[1]) + 4 * (abs(c[2] - rect[2]) + abs(c[3] - rect[3]))
        if best_cost is None or cost < best_cost:
            best, best_cost = i, cost
            if cost == 0:
                break
    return best


def relative_rect(rect, origin):
    """Shift a rectangle (l, t, r, b) from desktop coordinates to monitor-relative ones."""
    ox, oy = origin
    l, t, r, b = rect
    return l - ox, t - oy, r - ox, b - oy
