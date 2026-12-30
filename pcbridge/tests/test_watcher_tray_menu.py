"""Qt interaction tests for the PC watcher tray menu (no live modes or popup store)."""
import os
import sys
import types
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
if sys.platform != "win32":
    pytest.skip("the Automizer tray is Windows-only", allow_module_level=True)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from pcbridge import automation  # noqa: E402
from pcbridge.overlay import app as overlay  # noqa: E402

QT_APP = QApplication.instance() or QApplication([])


class _Tray:
    def __init__(self):
        self.messages = []

    def showMessage(self, *args):
        self.messages.append(args)


def _menu(monkeypatch, modes=None):
    state = dict(modes or automation.DEFAULTS)
    writes = []

    def save(changes):
        changes = dict(changes)
        writes.append(changes)
        state.update(changes)
        return dict(state)

    monkeypatch.setattr(automation, "load_modes", lambda: dict(state))
    monkeypatch.setattr(automation, "save_modes", save)

    host = types.SimpleNamespace(tray=_Tray())
    menu = QMenu()
    overlay.App._add_watcher_menu(host, menu)
    submenu = next(action.menu() for action in menu.actions()
                   if action.text() == "Popups, Continue and nudge")
    actions = {action.text(): action for action in submenu.actions() if action.text()}
    return host, menu, submenu, actions, state, writes


def test_watcher_tray_switches_reflect_state_refresh_and_save_boolean(monkeypatch):
    modes = {
        **automation.DEFAULTS,
        "popups": True,
        "continue": False,
        "nudge": True,
        "extra_enter": False,
        "resend": True,
    }
    _host, menu, submenu, actions, state, writes = _menu(monkeypatch, modes)
    labels = (
        "Close harmless popups",
        "Press Continue",
        "Nudge stopped agent chats",
        "Fallback: third Enter if not sent",
        "Fallback: resend up to 3 times",
    )

    assert all(actions[label].isCheckable() for label in labels)
    assert [actions[label].isChecked() for label in labels] == [True, False, True, False, True]

    # The live tray refreshes again whenever its submenu is shown.
    state["continue"] = True
    submenu.aboutToShow.emit()
    assert actions["Press Continue"].isChecked() is True

    # Triggering one action in this isolated menu only calls the stubbed save function.
    actions["Press Continue"].trigger()
    assert writes == [{"continue": False}]
    assert state["continue"] is False
    assert actions["Press Continue"].isChecked() is False
    menu.deleteLater()


def test_teach_and_forget_actions_are_wired_without_touching_real_popup_store(monkeypatch):
    host, menu, _submenu, actions, _state, _writes = _menu(monkeypatch)
    scheduled = []
    learned = []

    def fake_single_shot(milliseconds, callback):
        scheduled.append((milliseconds, callback))

    def fake_teach():
        learned.append(True)
        return Path("temporary-test-button.png")

    monkeypatch.setattr(QTimer, "singleShot", fake_single_shot)
    monkeypatch.setattr(automation, "teach_at_cursor", fake_teach)
    monkeypatch.setattr(automation, "forget_taught", lambda: 2)

    actions["Teach a popup button…"].trigger()
    assert len(host.tray.messages) == 1
    assert "captured in 5 seconds" in host.tray.messages[0][1]
    assert len(scheduled) == 1 and scheduled[0][0] == 5000

    scheduled[0][1]()
    assert learned == [True]
    assert "Button learned" in host.tray.messages[-1][1]

    actions["Forget taught buttons"].trigger()
    assert "Forgot 2 taught button(s)." == host.tray.messages[-1][1]
    assert len(learned) == 1
    menu.deleteLater()
