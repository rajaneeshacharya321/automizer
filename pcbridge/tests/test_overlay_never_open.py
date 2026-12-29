import pytest

pytest.importorskip("PySide6")
pytest.importorskip("websockets")

from pcbridge.overlay.app import never_open_message, profile_label  # noqa: E402


def test_never_open_message_dedupes_keeps_order_and_drops_blanks():
    msg = never_open_message(["Default", "", None, "Profile 11", "Default"])
    assert msg == {"type": "chat_set_never_open", "profiles": ["Default", "Profile 11"]}


def test_empty_selection_clears_the_list():
    assert never_open_message([]) == {"type": "chat_set_never_open", "profiles": []}


def test_profile_label_shows_folder_name_and_email():
    assert profile_label({"dir": "Profile 15", "name": "NEP_ZAMAZENTA", "email": "a@b.c"}) == "Profile 15 · NEP_ZAMAZENTA · a@b.c"
    assert profile_label({"dir": "Default", "name": "Rajaneesh 72"}) == "Default · Rajaneesh 72"


def test_only_a_confirmed_limit_triggers_a_status_alert():
    from pcbridge.overlay.app import agent_flag
    assert agent_flag({"limited": True, "stalled": True}) == "limited"
    assert agent_flag({"stalled": True, "effective_status": "offline", "status": "busy"}) is None
    assert agent_flag({"effective_status": "offline", "status": "available"}) is None
    assert agent_flag({"effective_status": "offline", "status": "offline"}) is None
    assert agent_flag({"effective_status": "available", "status": "available"}) is None


def test_flag_messages_only_announce_limits():
    from pcbridge.overlay.app import flag_message
    assert "Levi" in flag_message("Levi", "limited") and "usage limit" in flag_message("Levi", "limited")
    assert flag_message("Levi", "offline") == ""
    assert flag_message("Levi", "stalled") == ""
