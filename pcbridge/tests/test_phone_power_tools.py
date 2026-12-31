import pytest

from conftest import call
from pcbridge import config
from pcbridge.backends.dry import DryBackend
from pcbridge.server import build
from pcbridge.tools import phone


@pytest.fixture
def phone_env(tmp_path):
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
@pytest.mark.parametrize(
    ("tool", "expected"),
    [
        ("phone_restart", ("reboot",)),
        ("phone_screen_off", ("shell", "input", "keyevent", "223")),
        ("phone_screen_wake", ("shell", "input", "keyevent", "224")),
    ],
)
async def test_phone_power_commands_target_explicit_device(phone_env, monkeypatch, tool, expected):
    server, ctx = phone_env
    calls = []
    approvals = []

    def fake_adb(*args, binary=False, serial=None, input_data=None):
        calls.append((args, serial))
        if args == ("devices", "-l"):
            return "List of devices attached\nusb-phone\tdevice product:oppo\n"
        return ""

    async def approve(name, summary, **kwargs):
        approvals.append((name, summary))

    monkeypatch.setattr(phone, "adb", fake_adb)
    ctx.safety.approve = approve
    go_live(ctx)

    result = await call(server, tool, device_serial="usb-phone")

    assert calls == [
        (("devices", "-l"), None),
        (expected, "usb-phone"),
    ]
    if tool in {"phone_restart", "phone_screen_off"}:
        assert approvals and approvals[0][0] == tool
    else:
        assert approvals == []
    assert "usb-phone" in str(result)


@pytest.mark.asyncio
async def test_phone_restart_refuses_ambiguous_adb_devices(phone_env, monkeypatch):
    server, ctx = phone_env
    calls = []

    def fake_adb(*args, binary=False, serial=None, input_data=None):
        calls.append((args, serial))
        if args == ("devices", "-l"):
            return "List of devices attached\nusb-phone\tdevice\nwifi-phone\tdevice\n"
        return ""

    monkeypatch.setattr(phone, "adb", fake_adb)
    go_live(ctx)

    with pytest.raises(Exception, match="More than one ADB device"):
        await call(server, "phone_restart")

    assert calls == [(("devices", "-l"), None)]


@pytest.mark.asyncio
async def test_phone_power_commands_are_registered(phone_env):
    server, _ctx = phone_env
    names = {tool.name for tool in await server.list_tools()}
    assert {"phone_restart", "phone_screen_off", "phone_screen_wake"} <= names