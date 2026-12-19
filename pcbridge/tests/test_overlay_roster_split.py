"""Chat window roster: online accounts first, inactive ones (limited, stalled, offline, silent) in their own section. Pure helpers, no Qt window."""
import os

import pytest

from pcbridge.overlay.app import is_inactive, split_roster


def agent(name, status="available", **kw):
    return {"username": name, "status": status, "presence": "recent", **kw}


def names(rows):
    return [a["username"] for a in rows]


def test_online_accounts_sorted_busy_then_available_then_unknown_by_name():
    rows = [agent("Zoro"), agent("Levi", "busy"), agent("Gojo", "busy"), agent("Itachi", "unknown"), agent("Alucard")]
    online, inactive = split_roster(rows)
    assert names(online) == ["Gojo", "Levi", "Alucard", "Zoro", "Itachi"]
    assert inactive == []


def test_limited_stalled_offline_and_stale_accounts_move_to_inactive():
    rows = [
        agent("Killua", "available"),
        agent("Edward", "busy", limited=True),
        agent("Erwin", "busy", stalled=True),
        agent("Senku", "offline"),
        agent("Lelouch", "available", effective_status="offline"),
        agent("Old", "available", presence="stale"),
    ]
    online, inactive = split_roster(rows)
    assert names(online) == ["Killua"]
    assert names(inactive) == ["Edward", "Erwin", "Lelouch", "Old", "Senku"]
    assert all(is_inactive(a) for a in inactive)


def test_off_section_is_collapsed_and_selection_is_shared_between_the_two_lists():
    import tempfile
    from pathlib import Path

    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QObject, Qt, Signal
    from PySide6.QtWidgets import QApplication

    from pcbridge.overlay import app as overlay

    keep = QApplication.instance() or QApplication([])      # noqa: F841

    class Client(QObject):
        event = Signal(dict)
        sent: list = []

        def send(self, m): self.sent.append(m)
        def isRunning(self): return False

    class FakeApp:
        client = Client()
        cfg = type("C", (), {"data_dir": Path(tempfile.gettempdir())})()

    win = overlay.AgentChatWindow(FakeApp())
    win.timer.stop()
    win.render({"channels": [{"id": "general", "kind": "channel", "name": "general"}], "messages": [], "tasks": [],
                "agents": [agent("Zoro"), agent("Gojo", "busy"), agent("Senku", "busy", limited=True), agent("Kurisu", "offline")]})
    listed = lambda lst: [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]
    assert listed(win.roster) == ["Gojo", "Zoro"] and listed(win.roster_off) == ["Kurisu", "Senku"]
    assert not win.roster_off.isVisibleTo(win) and win.off_toggle.text().startswith("Inactive accounts (2)")
    assert win.header.text().endswith("2 online of 4")
    win.off_toggle.setChecked(True)
    win.roster_off.setCurrentRow(1)                       # Senku, who is limited: the owner can still select, DM and clear the limit
    assert win._selected_agent_item().data(Qt.UserRole) == "Senku"
    win.roster.setCurrentRow(0)
    assert win._selected_agent_item().data(Qt.UserRole) == "Gojo" and not win.roster_off.selectedItems()
    win.roster_off.setCurrentRow(0)
    win.open_dm()
    assert FakeApp.client.sent[-1] == {"type": "chat_open_dm", "username": "Kurisu"}


def test_nobody_is_dropped_and_input_is_not_changed():
    rows = [agent("B", limited=True), agent("A"), agent("C", "offline")]
    before = [dict(a) for a in rows]
    online, inactive = split_roster(rows)
    assert sorted(names(online) + names(inactive)) == ["A", "B", "C"]
    assert rows == before                     # display only: the agent-facing roster is untouched
