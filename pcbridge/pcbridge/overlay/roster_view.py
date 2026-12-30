"""How one agent looks in the chat window's list: avatar, name, AI, one status badge, one short line."""
from __future__ import annotations

import re
import time

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from ..agents import parse_reset_time

ROW_ROLE = Qt.UserRole + 1

# state: (badge text, text colour, badge background, avatar dot)
STATES = {
    "working": ("Working", "#1d47b3", "#dbe6ff", (36, 87, 214)),
    "free": ("Free", "#12703c", "#d8f3e3", (34, 170, 96)),
    "near": ("Near limit", "#8a5300", "#ffecc7", (224, 148, 20)),
    "limited": ("Limit reached", "#a32020", "#fbdfdf", (220, 70, 70)),
    "approval": ("Approval needed", "#765000", "#fff0c2", (210, 151, 34)),
}

_BOILERPLATE = ("Registered", "Online; confirm quota", "Marked ")


def _ago(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} days ago"


def _when(ts: float, now: float) -> str:
    then, today = time.localtime(ts), time.localtime(now)
    clock = time.strftime("%I:%M %p", then).lstrip("0")
    if then[:3] == today[:3]:
        return clock
    return f"{time.strftime('%a', then)} {then.tm_mday} {time.strftime('%b', then)}, {clock}"


def row_for(agent: dict, now: float | None = None) -> dict:
    """{title, ai, state, detail} for one roster entry. Pure, no Qt."""
    now = time.time() if now is None else now
    username = str(agent.get("username", "?"))
    title, ai = username, ""
    head, sep, tail = username.rpartition("-")
    if sep and tail.casefold() in ("claude", "chatgpt"):
        title, ai = head, tail
    else:
        provider = str(agent.get("provider", "")).casefold()
        if "claude" in provider or "anthropic" in provider:
            ai = "Claude"
        elif "chatgpt" in provider or "openai" in provider:
            ai = "ChatGPT"
    for prefix in ("Rajaneesh",):
        if title.startswith(prefix) and title[len(prefix):].isdigit():
            title = f"{prefix} {title[len(prefix):]}"

    status = str(agent.get("status", "unknown"))
    activity = str(agent.get("activity") or "").strip()
    never = activity.startswith("Registered")
    if activity.startswith(_BOILERPLATE):
        activity = ""
    activity = " ".join(activity.split())
    near = ""
    if agent.get("near_limit"):
        near = "Near limit" + (f" ({agent['near_percent']}% used)" if agent.get("near_percent") else "")
        near_reset = parse_reset_time(agent.get("near_reset"))
        if near_reset is not None:
            near += " · resets " + _when(near_reset, now)
    if agent.get("limited") or agent.get("chat_state") == "limited":
        state = "limited"
        reset = parse_reset_time(agent.get("reset_at"))
        if reset is not None:
            detail = "Resets " + _when(reset, now)
        else:
            detail = "Reset time unknown"
        if agent.get("open_chat"):
            detail += " · In chat"
    elif agent.get("chat_state") == "approval":
        state, detail = "approval", "Waiting for approval" + (" · In chat" if agent.get("open_chat") else "")
    elif agent.get("chat_state") == "replying":
        state, detail = "working", near or "Generating a response · In chat"
    elif near:
        state, detail = "near", near.removeprefix("Near limit").strip(" ·") or "Still usable"
    elif agent.get("open_chat"):
        state, detail = "free", "In chat · Ready for a prompt"
    else:
        state, detail = "free", "No active chat" if never or status in ("offline", "unknown") else (activity or "No active chat")
    minutes = int(agent.get("work_minutes_5h") or 0)
    if agent.get("work_seconds_5h") is not None:
        detail = (detail + " · " if detail else "") + f"{minutes}m generating / 5h"
    return {"title": title, "ai": ai, "state": state, "detail": detail}


def provider_for(agent: dict) -> str:
    """Canonical provider used by the sidebar filter."""
    row = row_for(agent)
    ai = row["ai"].casefold()
    if ai == "claude":
        return "claude"
    if ai == "chatgpt":
        return "chatgpt"
    provider = str(agent.get("provider", "")).casefold()
    if "claude" in provider or "anthropic" in provider:
        return "claude"
    if "chatgpt" in provider or "openai" in provider:
        return "chatgpt"
    return "other"


def account_sort_key(agent: dict) -> tuple:
    """Owner's preferred account order, independent of provider suffix."""
    title = row_for(agent)["title"].strip()
    match = re.fullmatch(r"Rajaneesh\s*(\d+)", title, re.IGNORECASE)
    if match:
        number_text = match.group(1)
        number = int(number_text)
        # 72 first, ordinary numeric profiles, then zero-padded 007/013,
        # followed by the school account (9926).
        if number == 72 and len(number_text) <= 2:
            rank = (0, 0)
        elif number == 9926:
            rank = (3, 0)
        elif len(number_text) > 1 and number_text.startswith("0"):
            rank = (2, number)
        else:
            rank = (1, number)
        return (*rank, {"chatgpt": 0, "claude": 1}.get(provider_for(agent), 2), title.casefold())
    named = {"manjiro": 4, "zacian": 5}
    return (named.get(title.casefold(), 6), {"chatgpt": 0, "claude": 1}.get(provider_for(agent), 2), title.casefold())


class AgentRowDelegate(QStyledItemDelegate):
    HEIGHT = 56

    def sizeHint(self, option, index):
        return QSize(200, self.HEIGHT)

    def paint(self, p, option, index):
        row = index.data(ROW_ROLE)
        if not row:
            super().paint(p, option, index)
            return
        label, fg, bg, _dot = STATES[row["state"]]
        r = option.rect.adjusted(2, 2, -2, -2)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        if option.state & QStyle.State_Selected:
            p.setBrush(QColor("#dbe6ff"))
            p.drawRoundedRect(r, 8, 8)
        elif option.state & QStyle.State_MouseOver:
            p.setBrush(QColor("#f0f3f9"))
            p.drawRoundedRect(r, 8, 8)

        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon):
            icon.paint(p, QRect(r.left() + 6, r.top() + (r.height() - 36) // 2, 36, 36))
        x, right = r.left() + 52, r.right() - 8

        badge_font = QFont("Segoe UI")
        badge_font.setPixelSize(11)
        badge_font.setBold(True)
        width = QFontMetrics(badge_font).horizontalAdvance(label) + 16
        badge = QRect(right - width, r.top() + 7, width, 19)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(badge, 9, 9)
        p.setFont(badge_font)
        p.setPen(QColor(fg))
        p.drawText(badge, Qt.AlignCenter, label)

        name_font = QFont("Segoe UI")
        name_font.setPixelSize(14)
        name_font.setBold(True)
        small = QFont("Segoe UI")
        small.setPixelSize(12)
        ai_width = QFontMetrics(small).horizontalAdvance(row["ai"]) + 8 if row["ai"] else 0
        metrics = QFontMetrics(name_font)
        name = metrics.elidedText(row["title"], Qt.ElideRight, max(20, badge.left() - x - ai_width - 6))
        p.setFont(name_font)
        p.setPen(QColor("#111a2b"))
        p.drawText(QRect(x, r.top() + 7, badge.left() - x, 19), Qt.AlignVCenter, name)
        p.setFont(small)
        p.setPen(QColor("#8b93a7"))
        if row["ai"]:
            p.drawText(QRect(x + metrics.horizontalAdvance(name) + 8, r.top() + 7, ai_width, 19), Qt.AlignVCenter, row["ai"])
        p.setPen(QColor("#5b6780"))
        detail = QFontMetrics(small).elidedText(row["detail"], Qt.ElideRight, right - x)
        p.drawText(QRect(x, r.top() + 29, right - x, 18), Qt.AlignVCenter, detail)
        p.restore()
