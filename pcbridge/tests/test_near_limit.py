"""A "90% used" heads-up shows as Near limit, never as a reached limit."""
import json
import time
from datetime import datetime, timedelta

from pcbridge import watch
from pcbridge.agents import AgentHub
from pcbridge.overlay.roster_view import row_for


def _rows(tmp_path, state="quiet", hours=1):
    reset = (datetime.now() + timedelta(hours=hours)).isoformat(timespec="minutes")
    chat = {"url": "https://claude.ai/chat/x", "email": "a@b.c", "site": "claude", "state": state, "seen": time.time(),
            "reset_at": "", "notice": "", "near": "Over 90% of your 5-hour limit used", "near_reset": reset}
    (tmp_path / "watch.json").write_text(json.dumps({"k": chat}), encoding="utf-8")
    return watch.annotate([{"username": "A", "chrome_email": "a@b.c", "provider": "anthropic", "status": "available"}], tmp_path)[0]


def test_near_limit_is_its_own_state(tmp_path):
    row = _rows(tmp_path)
    assert row["near_percent"] == 90
    shown = row_for(row)
    assert shown["state"] == "near" and "90%" in shown["detail"]


def test_writing_stays_working_and_says_near_limit(tmp_path):
    shown = row_for(_rows(tmp_path, "replying"))
    assert shown["state"] == "working" and "Near limit" in shown["detail"]


def test_passed_reset_is_free_again(tmp_path):
    assert row_for(_rows(tmp_path, hours=-1))["state"] == "free"


def test_pc_window_snapshot_carries_the_live_state(tmp_path):
    hub = AgentHub(tmp_path)
    hub.register("AgentAlpha", "a-strong-password-123", "Claude")
    token = hub.login("AgentAlpha", "a-strong-password-123")
    hub.bind_chrome_profile(token, {"dir": "Profile 1", "name": "x", "email": "a@b.c"})
    _rows(tmp_path, "replying")
    assert row_for(hub.owner_snapshot()["agents"][0])["state"] == "working"
