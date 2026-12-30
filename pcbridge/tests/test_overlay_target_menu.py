"""The tray's "Target window" submenu, run under Qt's offscreen platform with a stand-in for the App object."""
import os
import sys
import types

import pytest

pytest.importorskip("PySide6")
if sys.platform != "win32":
    pytest.skip("the overlay only runs on Windows", allow_module_level=True)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu    # noqa: E402

from pcbridge.backends import winapi                 # noqa: E402
from pcbridge.overlay import app as overlay          # noqa: E402

QT_APP = QApplication.instance() or QApplication([])      # kept alive for the whole module

WINS = [(11, "Notes - Notepad", "Notepad", False, (0, 0, 1, 1)),
        (12, "Q&A - Chrome", "Chrome", True, (0, 0, 1, 1))]


class _Client:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)


def _me(monkeypatch, marked=0):
    monkeypatch.setattr(winapi, "enum_windows", lambda: WINS)
    return types.SimpleNamespace(target_menu=QMenu(), target_hwnd=marked, client=_Client())


def _actions(menu):
    return [a for a in menu.actions() if not a.isSeparator()]


def test_never_open_item_label_exposes_checked_state():
    profile = {"dir": "Profile 11", "name": "Test profile", "email": "test@example.com"}
    assert overlay.never_open_item_label(profile, True).startswith("☑ Profile 11")
    assert overlay.never_open_item_label(profile, False).startswith("☐ Profile 11")


def test_target_menu_lists_windows_and_a_click_only_sends_a_mark(monkeypatch):
    me = _me(monkeypatch, marked=12)
    overlay.App.fill_target_menu(me)
    acts = _actions(me.target_menu)
    assert [a.text() for a in acts] == ["No target (Claude finds the window by its title)", "Notes - Notepad",
                                        "Q&&A - Chrome (minimized)"]
    assert [a.isChecked() for a in acts] == [False, False, True]
    acts[1].trigger()
    acts[0].trigger()
    assert me.client.sent == [{"type": "set_target", "hwnd": 11}, {"type": "clear_target"}]


def test_target_menu_forgets_a_mark_whose_window_is_gone(monkeypatch):
    me = _me(monkeypatch, marked=999)
    overlay.App.fill_target_menu(me)
    assert [a.isChecked() for a in _actions(me.target_menu)] == [True, False, False]


def test_target_title_follows_the_server_event(monkeypatch):
    me = _me(monkeypatch)
    overlay.App.on_target(me, {"hwnd": 11, "title": "Notes - Notepad"})
    assert me.target_hwnd == 11 and me.target_menu.title() == "Target window: Notes - Notepad"
    overlay.App.on_target(me, {"hwnd": 0, "title": ""})
    assert me.target_hwnd == 0 and me.target_menu.title() == "Target window: none"
