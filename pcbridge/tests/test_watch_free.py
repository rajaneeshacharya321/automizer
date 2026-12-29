"""A chat that is writing must beat an old "limited" mark on the roster."""
import json
import time

from pcbridge import watch


def _live(tmp_path, state):
    chat = {"url": "https://claude.ai/chat/x", "email": "a@b.c", "site": "claude", "state": state, "seen": time.time(),
            "reset_at": "", "notice": ""}
    (tmp_path / "watch.json").write_text(json.dumps({"k": chat}), encoding="utf-8")


def _row():
    return {"username": "A", "chrome_email": "a@b.c", "provider": "anthropic", "limited": True, "effective_status": "limited"}


def test_replying_chat_clears_the_shown_limit(tmp_path):
    _live(tmp_path, "replying")
    row = watch.annotate([_row()], tmp_path)[0]
    assert row["limited"] is False and row["effective_status"] == "available"


def test_quiet_chat_leaves_the_limit(tmp_path):
    _live(tmp_path, "quiet")
    row = watch.annotate([_row()], tmp_path)[0]
    assert row["limited"] is True and row["effective_status"] == "limited"
