import http.client
import json
import pathlib
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "pcbridge")]

import server  # noqa: E402
from pcbridge.continue_campaigns import CampaignStore  # noqa: E402


@pytest.fixture
def phone_api(tmp_path, monkeypatch):
    made = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    made.daemon_threads = True
    thread = threading.Thread(target=made.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(server, "CODE", "test-code", raising=False)
    monkeypatch.setattr(server, "bad_codes", [0])
    monkeypatch.setattr(server, "continue_campaigns", CampaignStore(tmp_path / "campaigns.json"))
    yield made.server_port
    made.shutdown()
    made.server_close()
    thread.join(timeout=2)


def ask(port, method="GET", path="/api/continue-campaigns", body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, None if body is None else json.dumps(body),
                 {"X-Code": "test-code", "Content-Type": "application/json"})
    reply = conn.getresponse()
    raw = reply.read()
    conn.close()
    return reply.status, json.loads(raw) if raw else {}


def test_campaign_api_configures_independent_targets_and_reports_progress(phone_api):
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {
        "op": "configure",
        "enabled": True,
        "targets": {
            "A": {"prompts": ["first", "second"], "repeat_prompt": "again", "max_sends": 4},
            "B": {"prompts": ["only"], "max_sends": 1},
        },
    })
    assert status == 200
    assert data["campaigns"]["targets"]["A"]["prompts"] == ["first", "second"]
    assert data["campaigns"]["targets"]["B"]["max_sends"] == 1
    status, data = ask(phone_api)
    assert status == 200
    assert data["campaigns"]["enabled"] is True


def test_campaign_api_can_start_and_stop_selected_agents(phone_api):
    ask(phone_api, "POST", "/api/continue-campaigns", {
        "op": "configure", "enabled": False,
        "targets": {"A": {"prompts": ["one"]}, "B": {"prompts": ["two"]}},
    })
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {"op": "start", "agents": ["A"]})
    assert status == 200
    assert data["campaigns"]["targets"]["A"]["status"] == "active"
    assert data["campaigns"]["targets"]["B"]["status"] == "paused"
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {"op": "stop", "agents": ["A"]})
    assert status == 200
    assert data["campaigns"]["targets"]["A"]["status"] == "stopped"
    assert data["campaigns"]["targets"]["B"]["status"] == "paused"


def test_campaign_api_pause_and_resume_one_agent_without_affecting_another(phone_api):
    ask(phone_api, "POST", "/api/continue-campaigns", {
        "op": "configure", "enabled": True,
        "targets": {"A": {"prompts": ["one"]}, "B": {"prompts": ["two"]}},
    })
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {
        "op": "pause", "agent": "A", "reason": "paused",
    })
    assert status == 200
    assert data["campaigns"]["targets"]["A"]["status"] == "paused"
    assert data["campaigns"]["targets"]["B"]["status"] == "active"
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {
        "op": "start", "agents": ["A"],
    })
    assert status == 200
    assert data["campaigns"]["targets"]["A"]["status"] == "active"
    assert data["campaigns"]["targets"]["B"]["status"] == "active"


def test_campaign_api_rejects_unknown_operations(phone_api):
    status, data = ask(phone_api, "POST", "/api/continue-campaigns", {"op": "launch-the-moon"})
    assert status == 400
    assert "Unknown continuation campaign operation" in data["error"]
