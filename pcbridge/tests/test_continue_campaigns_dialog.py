"""Qt integration tests for the PC Continue Campaigns dialog."""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from pcbridge.overlay import continue_campaigns_view as view


_QT_APP = QApplication.instance() or QApplication([])


class FakeClient:
    def __init__(self):
        self.sent = []

    def isRunning(self):
        return True

    def send(self, payload):
        self.sent.append(payload)


class FakeStore:
    data = {"targets": {}}

    def snapshot(self):
        return self.data


def make_dialog(monkeypatch, agents=None, campaigns=None):
    FakeStore.data = {"targets": campaigns or {}}
    monkeypatch.setattr(view, "CampaignStore", FakeStore)
    owner = QDialog()
    owner.app = SimpleNamespace(client=FakeClient())
    owner._last = {"agents": agents or [
        {"username": "Agent-1", "chat_state": "waiting"},
        {"username": "Agent-2", "limited": True},
    ]}
    dialog = view.ContinueCampaignsDialog(owner)
    return owner, dialog


def test_shared_campaign_sends_one_owner_command_for_checked_agents(monkeypatch):
    owner, dialog = make_dialog(monkeypatch)
    dialog.agent_list.item(0).setCheckState(Qt.Checked)
    dialog.agent_list.item(1).setCheckState(Qt.Checked)
    dialog.sequence.setPlainText("First step\n---\nSecond step")
    dialog.maximum.setValue(8)
    dialog.delay.setValue(42)

    dialog.start_selected()

    assert owner.app.client.sent == [{
        "type": "chat_send",
        "channel": "general",
        "message": "/campaign @Agent-1 @Agent-2 8 delay:42 First step ||| Second step",
    }]
    dialog.close()
    owner.close()


def test_individual_mode_keeps_distinct_sequences_and_limits(monkeypatch):
    owner, dialog = make_dialog(monkeypatch)
    dialog.mode.setCurrentIndex(1)
    dialog.sequence.setPlainText("Agent one task")
    dialog.maximum.setValue(3)
    dialog.agent_editor.setCurrentIndex(1)
    dialog.sequence.setPlainText("Agent two task")
    dialog.delay.setValue(90)
    dialog.agent_list.item(1).setCheckState(Qt.Checked)

    dialog.start_selected()

    assert dialog._drafts["Agent-1"]["sequence"] == "Agent one task"
    assert owner.app.client.sent[-1]["message"] == (
        "/campaign @Agent-2 10 delay:90 Agent two task"
    )
    dialog.close()
    owner.close()


def test_selected_campaign_review_buttons_follow_uncertain_state(monkeypatch):
    owner, dialog = make_dialog(monkeypatch, campaigns={
        "Agent-1": {
            "status": "needs_review", "sent": 1, "max_sends": 4,
            "delay_seconds": 30, "uncertain_prompt": "Do the next task",
            "last_error": "send outcome uncertain",
        }
    })
    dialog.status_table.selectRow(0)
    assert dialog.mark_sent_btn.isEnabled()
    assert dialog.mark_not_sent_btn.isEnabled()
    assert not dialog.blocker_resolved_btn.isEnabled()
    assert "Uncertain prompt: Do the next task" in dialog.status_table.item(0, 4).text()

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes)
    dialog._review("review-sent")

    assert owner.app.client.sent[-1]["message"] == "/campaign review-sent @Agent-1"
    dialog.close()
    owner.close()


def test_save_paused_button_configures_without_starting_campaign(monkeypatch):
    owner, dialog = make_dialog(monkeypatch)
    dialog.agent_list.item(0).setCheckState(Qt.Checked)
    dialog.sequence.setPlainText("Saved for later")
    dialog.maximum.setValue(5)
    dialog.save_paused_btn.click()

    assert owner.app.client.sent[-1]["message"] == (
        "/campaign @Agent-1 5 paused delay:30 Saved for later"
    )
    dialog.close()
    owner.close()


def test_pause_resume_and_stop_buttons_use_owner_command_path(monkeypatch):
    owner, dialog = make_dialog(monkeypatch)
    dialog.agent_list.item(0).setCheckState(Qt.Checked)

    dialog.control_selected("pause")
    dialog.control_selected("resume")
    dialog.control_selected("stop")

    assert [row["message"] for row in owner.app.client.sent] == [
        "/campaign pause @Agent-1",
        "/campaign resume @Agent-1",
        "/campaign stop @Agent-1",
    ]
    dialog.close()
    owner.close()
