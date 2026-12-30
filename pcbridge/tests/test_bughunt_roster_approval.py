"""Regression coverage for Agent Watch approval state in the PC roster model."""
from pcbridge.overlay.app import split_roster
from pcbridge.overlay.roster_view import STATES, row_for


def agent(**overrides):
    return {
        "username": "Rajaneesh72-ChatGPT",
        "provider": "openai",
        "status": "available",
        "open_chat": True,
        "chat_state": "quiet",
        **overrides,
    }


def test_waiting_for_approval_is_not_misrepresented_as_free():
    row = row_for(agent(chat_state="approval"))

    assert row["state"] == "approval"
    assert row["detail"] == "Waiting for approval · In chat"
    assert STATES["approval"][0] == "Approval needed"


def test_approval_state_is_distinct_from_replying_and_limited():
    approval = row_for(agent(chat_state="approval"))
    replying = row_for(agent(chat_state="replying"))
    limited = row_for(agent(chat_state="limited", reset_at="2026-12-30T19:15"))

    assert approval["state"] == "approval"
    assert replying["state"] == "working"
    assert limited["state"] == "limited"
    assert "Resets" in limited["detail"]


def test_approval_state_remains_visible_without_open_chat_flag():
    row = row_for(agent(chat_state="approval", open_chat=False))

    assert row["state"] == "approval"
    assert row["detail"] == "Waiting for approval"


def test_split_roster_sorts_approval_between_working_and_free():
    rows = [
        agent(username="Z-Free", chat_state="quiet"),
        agent(username="B-Approval", chat_state="approval"),
        agent(username="A-Working", chat_state="replying"),
        agent(username="Y-Limited", limited=True, chat_state="limited"),
    ]

    ordered, inactive = split_roster(rows)

    assert [row["username"] for row in ordered] == [
        "A-Working", "B-Approval", "Z-Free", "Y-Limited"
    ]
    assert inactive == []
