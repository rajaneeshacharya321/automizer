"""Interaction tests for the Never-open Chrome profile picker (Qt offscreen)."""
import os
import sys
import types

import pytest

pytest.importorskip("PySide6")
if sys.platform != "win32":
    pytest.skip("the overlay only runs on Windows", allow_module_level=True)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget, QPushButton, QWidget  # noqa: E402

from pcbridge.overlay import app as overlay  # noqa: E402

QT_APP = QApplication.instance() or QApplication([])  # keep Qt alive for the module


class _Client:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)


class _Host(QWidget):
    def __init__(self, saved_profiles):
        super().__init__()
        self._never_profiles = list(saved_profiles)
        self.app = types.SimpleNamespace(client=_Client())


PROFILES = [
    {"dir": "Default", "name": "Rajaneesh 72", "email": "owner@example.test"},
    {"dir": "Profile 11", "name": "Rajaneesh 9926", "email": "test@example.test"},
    {"dir": "Profile 2", "name": "Rajaneesh 007", "email": "other@example.test"},
]


def _dialog_parts(dialog):
    listing = dialog.findChild(QListWidget, "picker")
    summary = next(
        label for label in dialog.findChildren(QLabel)
        if label.text().startswith("Selected (")
    )
    clear = next(
        button for button in dialog.findChildren(QPushButton)
        if button.text() == "Clear all"
    )
    assert listing is not None
    return listing, summary, clear


def test_picker_selection_summary_clear_all_and_accept_payload(monkeypatch):
    host = _Host(["Profile 11"])
    observed = {}

    def drive_dialog(dialog):
        listing, summary, clear = _dialog_parts(dialog)
        observed["initial_summary"] = summary.text()
        observed["initial_checks"] = [
            listing.item(i).checkState() == Qt.Checked
            for i in range(listing.count())
        ]

        listing.item(0).setCheckState(Qt.Checked)
        observed["multi_summary"] = summary.text()

        clear.click()
        observed["cleared_summary"] = summary.text()
        observed["cleared_checks"] = [
            listing.item(i).checkState() == Qt.Checked
            for i in range(listing.count())
        ]

        listing.item(1).setCheckState(Qt.Checked)
        listing.item(2).setCheckState(Qt.Checked)
        observed["final_summary"] = summary.text()
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", drive_dialog)
    overlay.AgentChatWindow.show_never_choices(host, PROFILES)

    assert observed == {
        "initial_summary": "Selected (1): Profile 11",
        "initial_checks": [False, True, False],
        "multi_summary": "Selected (2): Default, Profile 11",
        "cleared_summary": "Selected (0): none",
        "cleared_checks": [False, False, False],
        "final_summary": "Selected (2): Profile 11, Profile 2",
    }
    assert host._never_profiles == ["Profile 11", "Profile 2"]
    assert host.app.client.sent == [
        {"type": "chat_set_never_open", "profiles": ["Profile 11", "Profile 2"]}
    ]


def test_cancelling_picker_does_not_change_saved_selection_or_send(monkeypatch):
    host = _Host(["Profile 11"])
    observed = {}

    def cancel_after_local_change(dialog):
        listing, summary, _clear = _dialog_parts(dialog)
        listing.item(1).setCheckState(Qt.Unchecked)
        observed["summary_before_cancel"] = summary.text()
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", cancel_after_local_change)
    overlay.AgentChatWindow.show_never_choices(host, PROFILES)

    assert observed["summary_before_cancel"] == "Selected (0): none"
    assert host._never_profiles == ["Profile 11"]
    assert host.app.client.sent == []
