import asyncio

import pytest

from conftest import call
from pcbridge import config
from pcbridge.backends.dry import DryBackend
from pcbridge.server import build
from pcbridge.safety import Blocked
from pcbridge.tools import phone


@pytest.fixture
def adb_env(tmp_path):
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "a" * 32
    cfg.input.intent_delay_ms = 0
    server, _app, ctx = build(cfg, dry_run=True)
    yield server, ctx


def go_live(ctx):
    ctx.backend.__class__ = type("LiveBackend", (DryBackend,), {})


@pytest.mark.asyncio
async def test_private_wireless_adb_tools_are_registered(adb_env):
    server, _ctx = adb_env
    names = {tool.name for tool in await server.list_tools()}
    assert {
        "phone_adb_wireless_status",
        "phone_adb_wireless_pair",
        "phone_adb_wireless_connect",
        "phone_adb_wireless_disconnect",
    } <= names


@pytest.mark.asyncio
async def test_pair_requires_approval_and_keeps_pairing_code_out_of_prompt(adb_env, monkeypatch):
    server, ctx = adb_env
    approvals = []
    pairs = []

    async def approve(tool, summary, **kwargs):
        approvals.append((tool, summary))

    def pair(host, port, code):
        pairs.append((host, port, code))
        return "Successfully paired to 100.64.0.12:38123"

    ctx.safety.approve = approve
    monkeypatch.setattr(phone.adb_transport, "pair", pair)
    go_live(ctx)
    result = await call(
        server,
        "phone_adb_wireless_pair",
        host="100.64.0.12",
        pairing_port=38123,
        pairing_code="123456",
    )
    assert "Successfully paired" in str(result)
    assert pairs == [("100.64.0.12", 38123, "123456")]
    assert approvals and approvals[0][0] == "phone_adb_wireless_pair"
    assert "123456" not in approvals[0][1]
    assert "100.64.0.12:38123" in approvals[0][1]


@pytest.mark.asyncio
async def test_pair_denial_never_calls_adb(adb_env, monkeypatch):
    server, ctx = adb_env
    called = []

    async def deny(tool, summary, **kwargs):
        raise Blocked("owner denied pairing")

    monkeypatch.setattr(phone.adb_transport, "pair", lambda *a, **kw: called.append(a))
    ctx.safety.approve = deny
    go_live(ctx)
    with pytest.raises(Exception, match="owner denied pairing"):
        await call(
            server,
            "phone_adb_wireless_pair",
            host="100.64.0.12",
            pairing_port=38123,
            pairing_code="123456",
        )
    assert called == []


@pytest.mark.asyncio
async def test_connect_requires_approval(adb_env, monkeypatch):
    server, ctx = adb_env
    approvals = []
    connected = []

    async def approve(tool, summary, **kwargs):
        approvals.append((tool, summary))

    def connect(host, port):
        connected.append((host, port))
        return "connected to 100.64.0.12:40231"

    ctx.safety.approve = approve
    monkeypatch.setattr(phone.adb_transport, "connect", connect)
    go_live(ctx)
    result = await call(
        server,
        "phone_adb_wireless_connect",
        host="100.64.0.12",
        connect_port=40231,
    )
    assert "connected to" in str(result)
    assert approvals and approvals[0][0] == "phone_adb_wireless_connect"
    assert connected == [("100.64.0.12", 40231)]


@pytest.mark.asyncio
async def test_disconnect_is_release_only_and_private_endpoint_scoped(adb_env, monkeypatch):
    server, ctx = adb_env
    disconnected = []
    ctx.safety.approve = lambda *a, **kw: pytest.fail("disconnect must not require approval")
    monkeypatch.setattr(
        phone.adb_transport,
        "disconnect",
        lambda host, port: disconnected.append((host, port)) or "disconnected",
    )
    go_live(ctx)
    result = await call(
        server,
        "phone_adb_wireless_disconnect",
        host="100.64.0.12",
        connect_port=40231,
    )
    assert "disconnected" in str(result)
    assert disconnected == [("100.64.0.12", 40231)]


@pytest.mark.asyncio
async def test_phone_input_targets_exact_requested_device(adb_env, monkeypatch):
    server, ctx = adb_env
    calls = []

    def fake_adb(*args, binary=False, serial=None):
        calls.append((args, serial))
        if args == ("devices", "-l"):
            return "List of devices attached\nusb-phone\tdevice product:usb\n100.64.0.12:40231\tdevice product:tailnet\n"
        return ""

    monkeypatch.setattr(phone, "adb", fake_adb)
    go_live(ctx)
    await call(server, "phone_tap", x=12, y=34, device_serial="100.64.0.12:40231")
    assert calls[-1] == (("shell", "input", "tap", "12", "34"), "100.64.0.12:40231")


@pytest.mark.asyncio
async def test_phone_input_refuses_ambiguous_devices_without_sending(adb_env, monkeypatch):
    server, ctx = adb_env
    calls = []

    def fake_adb(*args, binary=False, serial=None):
        calls.append((args, serial))
        if args == ("devices", "-l"):
            return "List of devices attached\nusb-phone\tdevice\n100.64.0.12:40231\tdevice\n"
        return ""

    monkeypatch.setattr(phone, "adb", fake_adb)
    go_live(ctx)
    with pytest.raises(Exception, match="More than one ADB device"):
        await call(server, "phone_key", key="back")
    assert calls == [(("devices", "-l"), None)]

