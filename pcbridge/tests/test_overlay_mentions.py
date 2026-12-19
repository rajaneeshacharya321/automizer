import pytest

pytest.importorskip("PySide6")
pytest.importorskip("websockets")

from pcbridge.overlay.app import complete_mention, current_mention  # noqa: E402


def test_mention_at_end_of_text():
    assert current_mention("hi @le") == (3, "le")
    assert current_mention("@") == (0, "")


def test_no_mention_cases():
    assert current_mention("hello") is None
    assert current_mention("mail me@x") is None          # @ inside a word is not a mention
    assert current_mention("@levi thanks") is None        # the @word is already finished


def test_complete_replaces_only_the_word():
    assert complete_mention("hi @le", "Levi") == "hi @Levi "
    assert complete_mention("@", "everyone") == "@everyone "
    assert complete_mention("no mention", "Levi") == "no mention"


def test_chat_toast_only_when_window_closed_and_sender_known():
    from pcbridge.overlay.app import chat_toast_text
    ev = {"type": "chat_update", "sender": "Levi", "channel": "general"}
    assert chat_toast_text(ev, chat_visible=False) == "Levi sent a message"
    assert chat_toast_text(ev, chat_visible=True) is None
    assert chat_toast_text({"type": "chat_update", "channel": "general"}, False) is None      # owner's own send has no sender
    assert chat_toast_text({"type": "intent", "sender": "Levi"}, False) is None
