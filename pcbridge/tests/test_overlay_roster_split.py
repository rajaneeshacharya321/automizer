"""Every account stays visible in one roster with only Working, Free and Limit reached."""
import os

import pytest

from pcbridge.overlay.app import is_inactive, split_roster
from pcbridge.overlay.roster_view import account_sort_key, provider_for, row_for


def agent(name, status="available", **kw):
    return {"username": name, "status": status, "presence": "recent", **kw}


def names(rows):
    return [a["username"] for a in rows]


def test_roster_shows_everyone_together_and_sorts_by_the_three_real_states():
    rows = [agent("Zoro"), agent("Levi", "busy", open_chat=True, chat_state="replying"),
            agent("Gojo", "busy", open_chat=True), agent("Itachi", "unknown"), agent("Alucard"),
            agent("Senku", "busy", limited=True)]
    online, inactive = split_roster(rows)
    assert names(online) == ["Levi", "Alucard", "Gojo", "Itachi", "Zoro", "Senku"]
    assert inactive == []


def test_offline_stalled_and_stale_are_free_not_extra_statuses():
    rows = [
        agent("Killua", "available"),
        agent("Edward", "busy", limited=True),
        agent("Erwin", "busy", stalled=True),
        agent("Senku", "offline"),
        agent("Lelouch", "available", effective_status="offline"),
        agent("Old", "available", presence="stale"),
    ]
    online, inactive = split_roster(rows)
    assert names(online) == ["Erwin", "Killua", "Lelouch", "Old", "Senku", "Edward"]
    assert inactive == []
    assert all(not is_inactive(a) for a in rows)


def test_three_states_and_open_chat_context_are_separate():
    assert row_for(agent("A", "busy", open_chat=True, chat_state="replying"))["state"] == "working"
    free = row_for(agent("B", "busy", open_chat=True, chat_state="quiet"))
    assert free["state"] == "free" and free["detail"] == "In chat · Ready for a prompt"
    limited = row_for(agent("C", "available", limited=True, reset_at="2026-12-29T02:05"))
    assert limited["state"] == "limited" and "Resets" in limited["detail"]


def test_account_sort_order_matches_the_owner_directory_order():
    rows = [agent(n) for n in (
        "Zacian-Claude", "Rajaneesh013-ChatGPT", "Manjiro-Claude", "Rajaneesh9926-ChatGPT",
        "Rajaneesh5-Claude", "Rajaneesh72-ChatGPT", "Rajaneesh007-Claude", "Rajaneesh1-ChatGPT",
        "Rajaneesh13-Claude", "Rajaneesh8-ChatGPT", "Rajaneesh4-Claude", "Rajaneesh2-ChatGPT",
        "Rajaneesh3-Claude", "Rajaneesh7-ChatGPT",
    )]
    ordered = [row["username"] for row in sorted(rows, key=account_sort_key)]
    assert ordered == [
        "Rajaneesh72-ChatGPT", "Rajaneesh1-ChatGPT", "Rajaneesh2-ChatGPT", "Rajaneesh3-Claude",
        "Rajaneesh4-Claude", "Rajaneesh5-Claude", "Rajaneesh7-ChatGPT", "Rajaneesh8-ChatGPT",
        "Rajaneesh13-Claude", "Rajaneesh007-Claude", "Rajaneesh013-ChatGPT", "Rajaneesh9926-ChatGPT",
        "Manjiro-Claude", "Zacian-Claude",
    ]


def test_provider_filter_recognizes_suffix_and_provider_metadata():
    assert provider_for(agent("Rajaneesh 1-Claude")) == "claude"
    assert provider_for(agent("Rajaneesh 2", provider="openai")) == "chatgpt"
    assert provider_for(agent("Rajaneesh 3", provider="anthropic")) == "claude"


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
    assert listed(win.roster) == ["Gojo", "Kurisu", "Senku", "Zoro"] and listed(win.roster_off) == []
    assert not win.roster_off.isVisibleTo(win) and not win.off_toggle.isVisibleTo(win)
    assert win.header.text() == "Agents: 4"
    win.off_toggle.setChecked(True)
    win.roster.setCurrentRow(2)                       # Senku, who is limited: still selectable
    assert win._selected_agent_item().data(Qt.UserRole) == "Senku"
    win.roster.setCurrentRow(0)
    assert win._selected_agent_item().data(Qt.UserRole) == "Gojo" and not win.roster_off.selectedItems()
    win.roster.setCurrentRow(1)
    win.open_dm()
    assert FakeApp.client.sent[-1] == {"type": "chat_open_dm", "username": "Kurisu"}


def test_provider_tabs_filter_the_same_sorted_roster():
    import tempfile
    from pathlib import Path

    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QObject, Qt, Signal
    from PySide6.QtWidgets import QApplication
    from pcbridge.overlay import app as overlay

    keep = QApplication.instance() or QApplication([])  # noqa: F841

    class Client(QObject):
        event = Signal(dict)
        def send(self, _message): pass
        def isRunning(self): return False

    class FakeApp:
        client = Client()
        cfg = type("C", (), {"data_dir": Path(tempfile.gettempdir())})()

    win = overlay.AgentChatWindow(FakeApp())
    win.timer.stop()
    win.render({"channels": [{"id": "general", "kind": "channel", "name": "general"}],
                "messages": [], "tasks": [], "agents": [
                    agent("Manjiro-Claude"), agent("Rajaneesh1-ChatGPT"),
                    agent("Rajaneesh72-Claude"), agent("Rajaneesh72-ChatGPT"),
                ]})
    listed = lambda: [win.roster.item(i).data(Qt.UserRole) for i in range(win.roster.count())]
    assert listed() == ["Rajaneesh72-ChatGPT", "Rajaneesh72-Claude", "Rajaneesh1-ChatGPT", "Manjiro-Claude"]
    assert [win.provider_tabs.tabText(i) for i in range(3)] == ["All  4", "ChatGPT  2", "Claude  2"]
    win.provider_tabs.setCurrentIndex(1)
    assert listed() == ["Rajaneesh72-ChatGPT", "Rajaneesh1-ChatGPT"]
    win.provider_tabs.setCurrentIndex(2)
    assert listed() == ["Rajaneesh72-Claude", "Manjiro-Claude"]


def test_nobody_is_dropped_and_input_is_not_changed():
    rows = [agent("B", limited=True), agent("A"), agent("C", "offline")]
    before = [dict(a) for a in rows]
    online, inactive = split_roster(rows)
    assert sorted(names(online) + names(inactive)) == ["A", "B", "C"]
    assert rows == before                     # display only: the agent-facing roster is untouched
