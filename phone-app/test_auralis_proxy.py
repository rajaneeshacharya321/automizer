"""The phone server's Auralis calls against a fake controller API (never the real Auralis server).

Run from phone-app/: ..\\pcbridge\\.venv\\Scripts\\python.exe -m pytest -q test_auralis_proxy.py"""
import http.client
import json
import pathlib
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "pcbridge")]

import auralis_proxy          # noqa: E402
import server                 # noqa: E402

TOKEN = "fake-controller-token-for-tests-only-0123456789"
CODE = "fake-pairing-code"
SEEN_AT = int(datetime(2026, 12, 28, 10, tzinfo=timezone.utc).timestamp() * 1000)
EXPIRES_AT = SEEN_AT + 600_000
STATUS = {"lastContactAt": "2026-12-28T10:00:00.000Z", "recoveryActive": False, "ringActive": True,
          "battery": {"percent": 63}, "network": {"value": "Wi-Fi", "connected": True},
          "location": {"available": True, "latitude": 1.25, "longitude": 2.5, "accuracyMeters": 12,
                       "freshness": "fresh"},
          "pendingCommand": "RING", "deviceKey": "must-not-reach-the-phone"}


class Fake(BaseHTTPRequestHandler):
    """The controller API as the contract describes it; server.reply = (status, body, headers) overrides it."""

    def log_message(self, *a):
        pass

    def serve_one(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        time.sleep(self.server.delay)
        headers = {}
        if self.server.reply:
            status, data, headers = self.server.reply
        elif self.headers.get("Authorization") != f"Bearer {TOKEN}":
            status, data = 401, b'{"error": "unauthorized"}'
        elif (self.command, self.path) == ("GET", "/auralis/controller/v1/status"):
            status, data = 200, json.dumps(STATUS).encode()
        elif (self.command, self.path) == ("POST", "/auralis/controller/v1/command"):
            status, data = 200, json.dumps({"queued": True, "command_id": "cmd-1", "expires_at": EXPIRES_AT}).encode()
        else:
            status, data = 404, b'{"error": "not_found"}'
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = serve_one


def serve(handler):
    made = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    made.daemon_threads = True
    made.handle_error = lambda *a: None          # a caller that gave up is part of some tests
    made.seen, made.reply, made.delay = [], None, 0
    threading.Thread(target=made.serve_forever, args=(0.05,), daemon=True).start()
    return made


def stop(made):
    made.shutdown()
    made.server_close()


def write_config(path, token):
    path.write_text(json.dumps({"controllerToken": token, "ownerPassword": "never-shown"}), encoding="utf-8")


@pytest.fixture
def phone(tmp_path, monkeypatch):
    """The real server.Handler (plain HTTP: TLS is not under test) in front of a fake Auralis."""
    fake, front = serve(Fake), serve(server.Handler)
    config = tmp_path / "access-config.local.json"
    write_config(config, TOKEN)
    state = SimpleNamespace(auralis=fake, port=front.server_port, config=config, notes=[],
                            section={"url": f"http://127.0.0.1:{fake.server_port}", "config_file": str(config)})
    monkeypatch.setattr(server, "settings", lambda: {"auralis": state.section})
    monkeypatch.setattr(server, "CODE", CODE, raising=False)
    monkeypatch.setattr(server, "bad_codes", [0])
    monkeypatch.setattr(server.automation, "note", state.notes.append)    # not the owner's real activity log
    yield state
    stop(front)
    stop(fake)


def ask(phone, method="GET", path="/api/auralis/status", body=None, code=CODE):
    link = http.client.HTTPConnection("127.0.0.1", phone.port, timeout=15)
    link.request(method, path, None if body is None else json.dumps(body), {"X-Code": code})
    reply = link.getresponse()
    raw = reply.read()
    link.close()
    assert TOKEN.encode() not in raw
    return reply.status, json.loads(raw) if raw else {}


def send(phone, name):
    return ask(phone, "POST", "/api/auralis/command", {"command": name})


def fails(phone, status, words):
    got, data = ask(phone)
    assert got == status, data
    assert words in data["error"], data


def test_status_reaches_the_phone_with_only_the_fields_it_shows(phone):
    status, data = ask(phone)
    assert status == 200
    age = data.pop("secondsSinceContact")
    assert isinstance(age, int) and age >= 0
    assert data == {
        "lastContactAt": SEEN_AT, "recoveryActive": False, "ringActive": True, "battery": {"percent": 63},
        "network": {"value": "Wi-Fi", "connected": True},
        "location": {"available": True, "latitude": 1.25, "longitude": 2.5, "accuracyMeters": 12,
                     "freshness": "fresh"},
        "pendingCommand": "RING"}
    method, path, headers, _ = phone.auralis.seen[0]
    assert (method, path) == ("GET", "/auralis/controller/v1/status")
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert not [h for h in headers if h.lower().startswith(("x-forwarded", "forwarded", "cf-connecting"))]


def test_agent_roster_passes_agent_watch_limit_and_open_chat_context_to_the_phone(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "read_json", lambda name, fallback: {"a": {"username": "Rajaneesh1-ChatGPT"}}
                        if name == "accounts.json" else fallback)
    monkeypatch.setattr(server, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(server.AgentHub, "_presence", staticmethod(lambda account: {
        "username": account["username"], "effective_status": "limited", "provider": "ChatGPT",
        "limited": True, "reset_at": "2026-12-29T03:00:00Z", "limit_reset_passed": False,
        "limit_suspected": False, "chat_state": "limited", "open_chat": True, "open_chat_count": 1,
        "activity": "", "model": "GPT-5.6", "plan": "Plus", "chrome_profile_name": "Profile 1",
        "chrome_profile_dir": "Profile 1", "chrome_email": "owner@example.test",
    }))
    monkeypatch.setattr(server.watch, "annotate", lambda rows, _directory: rows)
    row = server.roster()[0]
    assert row["limited"] is True
    assert row["reset_at"] == "2026-12-29T03:00:00Z"
    assert row["chat_state"] == "limited" and row["open_chat"] is True
    assert row["open_chat_count"] == 1 and row["limit_reset_passed"] is False
    assert row["model"] == "GPT-5.6" and row["plan"] == "Plus"


def test_phone_chat_forwards_attachments_and_channel_creation(monkeypatch):
    seen = []
    def fake_hub(message, expect):
        seen.append((message, expect))
        return {"filename": "shared-image.jpg"}
    monkeypatch.setattr(server, "hub", fake_hub)
    server.post("/api/chat", {"channel": "general", "message": "See this", "attachment": "shared-image.jpg"})
    server.post("/api/chat/channel", {"name": "research"})
    assert seen[0] == ({"type": "chat_send", "channel": "general", "message": "See this", "attachment": "shared-image.jpg"}, "chat_sent")
    assert seen[1] == ({"type": "chat_create_channel", "name": "research"}, "chat_update")


def test_phone_agent_message_opens_the_same_direct_message_as_the_pc(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "hub", lambda message, expect: seen.append((message, expect)) or {"channel": "dm-agent-1"})
    assert server.post("/api/agent/dm", {"username": "Rajaneesh1-ChatGPT"}) == {"channel": "dm-agent-1"}
    assert seen == [({"type": "chat_open_dm", "username": "Rajaneesh1-ChatGPT"}, "chat_dm_opened")]


def test_phone_agent_registration_keeps_model_and_plan_metadata(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "hub", lambda message, expect: seen.append((message, expect)) or {})
    server.post("/api/agent/add", {"username": "New-Agent", "provider": "ChatGPT", "model": "GPT-6", "plan": "Plus"})
    assert seen == [({"type": "chat_register_agent", "username": "New-Agent", "provider": "ChatGPT",
                      "model": "GPT-6", "plan": "Plus"}, "chat_agent_registered")]


def test_phone_image_upload_uses_the_existing_agent_attachment_store(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "hub", lambda message, expect: seen.append((message, expect)) or {"filename": "saved.jpg"})
    result = server.post("/api/chat/upload", {"filename": "shared-image.jpg", "data": "aGVsbG8="})
    assert result == {"filename": "saved.jpg"}
    assert seen == [({"type": "chat_upload", "filename": "shared-image.jpg", "data": "aGVsbG8="}, "chat_uploaded")]
    with pytest.raises(ValueError, match="8 MB"):
        server.post("/api/chat/upload", {"filename": "x.jpg", "data": "x" * 11_200_001})


def test_phone_can_read_shared_chat_images_only_by_safe_attachment_name(phone, monkeypatch, tmp_path):
    folder = tmp_path / "agents" / "attachments"
    folder.mkdir(parents=True)
    (folder / "shared.jpg").write_bytes(b"fake-image-bytes")
    monkeypatch.setattr(server, "data_dir", lambda: tmp_path)
    link = http.client.HTTPConnection("127.0.0.1", phone.port, timeout=5)
    link.request("GET", "/api/attachment?name=shared.jpg", headers={"X-Code": CODE})
    reply = link.getresponse()
    assert reply.status == 200 and reply.read() == b"fake-image-bytes"
    link.close()
    link = http.client.HTTPConnection("127.0.0.1", phone.port, timeout=5)
    link.request("GET", "/api/attachment?name=..%2Fsecret.txt", headers={"X-Code": CODE})
    reply = link.getresponse()
    assert reply.status == 400
    link.close()


def test_values_that_make_no_sense_are_dropped(phone):
    odd = {"lastContactAt": None, "battery": {"percent": 900}, "network": "x", "ringActive": "yes",
           "location": {"available": True, "latitude": 200, "longitude": 0}, "pendingCommand": {"command": "NONE"}}
    phone.auralis.reply = (200, json.dumps(odd).encode(), {})
    assert ask(phone)[1] == {
        "lastContactAt": None, "secondsSinceContact": None, "recoveryActive": False, "ringActive": False,
        "battery": {"percent": None}, "network": {"value": "", "connected": None},
        "location": {"available": False, "latitude": None, "longitude": None, "accuracyMeters": None,
                     "freshness": ""},
        "pendingCommand": ""}


@pytest.mark.parametrize("name", auralis_proxy.COMMANDS)
def test_allow_listed_commands_are_passed_on(phone, name):
    assert send(phone, name) == (200, {"queued": True, "command": name, "expiresAt": EXPIRES_AT})
    method, path, _, body = phone.auralis.seen[-1]
    assert (method, path) == ("POST", "/auralis/controller/v1/command")
    assert json.loads(body) == {"command": name, "actor": "automizer-phone"}
    assert phone.notes == [f"auralis: {name} sent from the phone app"]


@pytest.mark.parametrize("body, status", [({"command": "STOP_RECOVERY"}, 400), ({"command": "NONE"}, 400),
                                          ({"command": "ring"}, 400), ({"command": ["RING"]}, 400), ({}, 404)])
def test_anything_else_never_reaches_auralis(phone, body, status):
    assert ask(phone, "POST", "/api/auralis/command", body)[0] == status
    assert phone.auralis.seen == [] and phone.notes == []


def test_without_the_pairing_code_nothing_is_asked(phone):
    assert ask(phone, code="wrong")[0] == 403
    assert ask(phone, "POST", "/api/auralis/command", {"command": "RING"}, code="")[0] == 403
    assert phone.auralis.seen == []


def test_not_set_up(phone):
    for section in (None, {}, "yes", {"url": "http://127.0.0.1:8787"}):
        phone.section = section
        fails(phone, 503, "not set up")


@pytest.mark.parametrize("url", ["http://192.0.2.1:8787", "https://127.0.0.1:8787", "http://user@127.0.0.1:8787",
                                 "http://127.0.0.1.example.com", "http://127.0.0.1:99999",
                                 "http://127.0.0.1:8787/elsewhere", "127.0.0.1:8787"])
def test_the_token_goes_to_this_pc_only(phone, url):
    phone.section["url"] = url
    fails(phone, 503, "must be this PC")


def test_server_down(phone):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    phone.section["url"] = f"http://127.0.0.1:{free}"
    fails(phone, 502, "not running")
    assert send(phone, "RING")[0] == 502 and phone.notes == []


def test_a_bad_token_is_not_taken_for_a_bad_pairing_code(phone):
    write_config(phone.config, "another-fake-token-0123456789-abcdefgh")
    fails(phone, 502, "refused the controller token")      # not 403, which would unpair the app
    phone.auralis.reply = (403, b'{"error": "forbidden"}', {})
    fails(phone, 502, "refused the controller token")


@pytest.mark.parametrize("token", [None, 5, "short", "x" * 40 + "\r\nX-Evil: 1", "é" * 40])
def test_an_unusable_token_is_never_sent(phone, token):
    write_config(phone.config, token)
    fails(phone, 503, "controllerToken")
    assert phone.auralis.seen == []


@pytest.mark.parametrize("text", [None, "{", "[1]", "\udcff"])
def test_an_unreadable_config(phone, text):
    if text is None:
        phone.config.unlink()
    else:
        phone.config.write_bytes(text.encode("utf-8", "surrogateescape"))
    fails(phone, 503, "cannot be read")


def test_a_relative_config_file_starts_at_the_pcbridge_folder(phone, monkeypatch):
    monkeypatch.setattr(server, "PCBRIDGE", phone.config.parent)
    phone.section["config_file"] = phone.config.name
    assert ask(phone)[0] == 200


def test_no_controller_api_and_rate_limit(phone):
    phone.auralis.reply = (404, b'{"error": "not_found"}', {})
    fails(phone, 502, "no controller API")
    phone.auralis.reply = (429, b'{"error": "slow down"}', {})
    assert send(phone, "RING") == (429, {"error": "Wait a few seconds between commands."})


def test_an_error_from_auralis_is_passed_on_without_the_token(phone):
    phone.auralis.reply = (500, json.dumps({"error": "x" * 190 + TOKEN}).encode(), {})
    status, data = ask(phone)
    assert status == 502 and data["error"].startswith("Auralis answered 500: xxx")
    assert TOKEN[:8] not in data["error"]


def test_slow(phone, monkeypatch):
    monkeypatch.setattr(auralis_proxy, "TIMEOUT", 0.3)
    phone.auralis.delay = 1.5
    fails(phone, 504, "in time")


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1, 2]", b"\xff\xfe", b"[" * 60_000,
                                 b'{"a": "' + b"y" * 70_000 + b'"}'],
                         ids=["empty", "text", "list", "bytes", "deep", "huge"])
def test_answers_that_cannot_be_read(phone, raw):
    phone.auralis.reply = (200, raw, {})
    fails(phone, 502, "could not be read")


def test_a_command_that_was_not_queued(phone):
    phone.auralis.reply = (200, b'{"queued": false}', {})
    status, data = send(phone, "RING")
    assert status == 502 and "did not queue" in data["error"] and phone.notes == []


def test_redirects_are_not_followed(phone):
    other = serve(Fake)
    phone.auralis.reply = (302, b"", {"Location": f"http://127.0.0.1:{other.server_port}/elsewhere"})
    fails(phone, 502, "answered 302")
    assert other.seen == []
    stop(other)


def test_proxy_settings_are_ignored(phone, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    assert ask(phone)[0] == 200
