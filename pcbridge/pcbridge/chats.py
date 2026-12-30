"""Which open AI chats are working, cut off or idle, read as text (no screenshots, no tokens spent on pictures).

Only the visible tab of each Chrome window can be read. Chat titles and chat text are never returned.
"""
from __future__ import annotations

import time

from . import chrome_profiles
from .automation import CONTINUE, SEND, STOP
from .limit_switch import provider_key
from .watch import STALE_S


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
    has_composer = getattr(chrome, "has_composer", None)
    if callable(has_composer):
        present = has_composer(doc)
        if present is None:
            return "unreadable"
        if not present:
            return "no chat box"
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
            stop_controls = [name for _, name, enabled in chrome.buttons(doc) if enabled and STOP.fullmatch(name)]
            rows.append({"hwnd": hwnd, "window": title, "site": site, "url": str(url),
                         "state": state, "stop_controls": stop_controls})
    return rows


def working_windows(chrome, windows) -> list[tuple]:
    """(hwnd, window name) of each window whose chat is still writing, as windows_in_profile wants them."""
    return [(row["hwnd"], row["window"]) for row in survey(chrome, windows) if row["state"] == "working"]


def compare_watch(rows: list[dict], agents: list[dict], reports: list[dict], now: float | None = None) -> list[dict]:
    """Correlate UIA rows with exact Agent Watch URL/email/provider reports, without reading chat text."""
    now = time.time() if now is None else now

    def url_key(value):
        return str(value or "").split("#", 1)[0].split("?", 1)[0].rstrip("/").casefold()

    out = []
    for row in rows:
        owners = [agent for agent in agents
                  if provider_key(agent.get("provider") or "") == provider_key(row.get("site") or "")
                  and chrome_profiles.windows_in_profile(
                      [(row.get("hwnd"), row.get("window", ""))],
                      {"name": str(agent.get("chrome_profile_name") or "")})]
        matches = [report for report in reports
                   if url_key(report.get("url")) == url_key(row.get("url"))
                   and any(str(agent.get("chrome_email") or "").casefold()
                           == str(report.get("email") or "").casefold()
                           and provider_key(agent.get("provider") or "") == provider_key(report.get("site") or "")
                           for agent in owners)]
        latest = max(matches, key=lambda item: float(item.get("seen") or 0), default=None)
        age = max(0, int(now - float(latest.get("seen") or 0))) if latest else None
        fresh = latest is not None and age <= STALE_S
        watch_state = str(latest.get("state") or "unknown") if fresh else "unknown"
        if latest is None:
            verdict = "missing"
        elif not fresh:
            verdict = "stale"
        elif row.get("state") == "working" and watch_state == "quiet":
            verdict = "conflict"
        elif row.get("state") == "working" and watch_state == "replying":
            verdict = "agree-working"
        elif row.get("state") != "working" and watch_state == "replying":
            verdict = "conflict"
        else:
            verdict = "agree-or-nonreplying"
        out.append({
            "hwnd": row.get("hwnd"),
            "agents": sorted(str(agent.get("username") or "") for agent in owners),
            "site": row.get("site", ""),
            "url": row.get("url", ""),
            "uia_state": row.get("state", "unknown"),
            "uia_stop_controls": list(row.get("stop_controls") or []),
            "watch_state": watch_state,
            "watch_age_seconds": age,
            "verdict": verdict,
        })
    return out


def report(rows, agents, watch_rows=None) -> str:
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
    if watch_rows is not None:
        checks = compare_watch(rows, agents, watch_rows)
        conflicts = [item for item in checks if item["verdict"] in {"conflict", "stale", "missing"}]
        lines.append("UIA / Agent Watch exact-tab cross-check:")
        if conflicts:
            for item in conflicts:
                owner = ", ".join(item["agents"]) or "no agent"
                lines.append(f"  {owner}: {item['site']} UIA={item['uia_state']} Stop={item['uia_stop_controls']} "
                             f"AgentWatch={item['watch_state']} age={item['watch_age_seconds']}s verdict={item['verdict']}")
        else:
            lines.append("  no missing, stale or conflicting exact-tab reports")
    lines.append("Only the visible tab can be read; chat text is not returned.")
    return "\n".join(lines)


def look(agents, watch_rows=None) -> str:
    """The real thing, for this PC's Chrome windows."""
    from .automation import Chrome, chrome_windows
    chrome = Chrome()
    with chrome.com():
        return report(survey(chrome, chrome_windows()), agents, watch_rows)
