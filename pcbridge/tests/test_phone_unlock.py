import json

import pytest

from conftest import call
from pcbridge import config
from pcbridge.backends.dry import DryBackend
from pcbridge.server import build
from pcbridge.tools import phone, phone_unlock as unlock
from pcbridge.tools.phone_unlock import PhoneUnlockError
from test_workspace import text


@pytest.fixture
def unlock_env(tmp_path):
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "u" * 32
    cfg.input.intent_delay_ms = 0
    server, _app, ctx = build(cfg, dry_run=True)
    return server, ctx


def go_live(ctx):
    ctx.backend.__class__ = type("LiveBackend", (DryBackend,), {})


async def no_wait(_seconds):
    return None


def fake_devices():
    return "List of devices attached\n100.64.0.12:40231\tdevice product:tailnet\n"


def fake_adb_for(states, calls):
    def fake_adb(*args, binary=False, serial=None, input_data=None):
        calls.append({"args": args, "serial": serial, "input_data": input_data})
        if args == ("devices", "-l"):
            return fake_devices()
        if args == ("shell", "dumpsys", "window"):
            return next(states)
        if args == ("shell", "-T"):
            return ""
        return ""
    return fake_adb


@pytest.mark.asyncio
async def test_phone_unlock_is_registered_approved_and_checks_unlocked_state(unlock_env, monkeypatch):
    server, ctx = unlock_env
    approvals = []
    calls = []

    async def approve(tool, summary, **kwargs):
        approvals.append((tool, summary))

    monkeypatch.setattr(phone, "adb", fake_adb_for(iter(("isKeyguardShowing=false",)), calls))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    monkeypatch.setattr(phone, "adb", fake_adb_for(iter(("isKeyguardShowing=false",)), calls))
    monkeypatch.setattr(unlock, "load_password", lambda: pytest.fail("already-unlocked phone must not load password"))
    ctx.safety.approve = approve
    go_live(ctx)

    names = {tool.name for tool in await server.list_tools()}
    assert "phone_unlock" in names
    result = text(await call(server, "phone_unlock", device_serial="100.64.0.12:40231"))

    assert '"already_unlocked": true' in result
    assert approvals and approvals[0][0] == "phone_unlock"
    assert "DPAPI" in approvals[0][1]
    assert not any(call["args"] == ("shell", "-T") for call in calls)


@pytest.mark.asyncio
async def test_phone_unlock_uses_saved_password_over_stdin_once_and_never_in_adb_args(unlock_env, monkeypatch):
    server, ctx = unlock_env
    approvals = []
    calls = []
    password = "Win% s'1!"
    states = iter(("isKeyguardShowing=true", "isKeyguardShowing=false"))

    async def approve(tool, summary, **kwargs):
        approvals.append((tool, summary))

    monkeypatch.setattr(phone, "adb", fake_adb_for(states, calls))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    monkeypatch.setattr(unlock, "load_password", lambda: password)
    monkeypatch.setattr(unlock, "prompt_password_setup", lambda: pytest.fail("saved password should be reused"))
    ctx.safety.approve = approve
    go_live(ctx)

    result = text(await call(server, "phone_unlock", device_serial="100.64.0.12:40231"))
    parsed = json.loads(result)

    assert parsed["unlocked"] is True
    assert parsed["attempts"] == 1
    assert password not in result
    assert password not in str(approvals)
    shell_calls = [item for item in calls if item["args"] == ("shell", "-T")]
    assert len(shell_calls) == 1
    assert password.encode() not in shell_calls[0]["args"].__repr__().encode()
    script = shell_calls[0]["input_data"].decode("ascii")
    assert "input text %" in script
    assert "input text s" in script
    assert "input keyevent 62" in script
    assert "input text" not in " ".join(shell_calls[0]["args"])
    assert shell_calls[0]["serial"] == "100.64.0.12:40231"
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_first_use_prompts_once_and_saves_the_separate_phone_password(unlock_env, monkeypatch):
    server, ctx = unlock_env
    calls = []
    saved = []
    states = iter(("isKeyguardShowing=true", "isKeyguardShowing=false"))
    password = "same-as-pc-login!"

    monkeypatch.setattr(phone, "adb", fake_adb_for(states, calls))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    monkeypatch.setattr(unlock, "load_password", lambda: None)
    monkeypatch.setattr(unlock, "prompt_password_setup", lambda: password)
    monkeypatch.setattr(unlock, "save_password", lambda value: saved.append(value))
    ctx.safety.set_allow_all(True)
    go_live(ctx)

    result = json.loads(text(await call(server, "phone_unlock", device_serial="100.64.0.12:40231")))
    assert result["unlocked"] is True
    assert saved == [password]
    assert all(password not in str(item["args"]) for item in calls)
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_phone_unlock_change_password_updates_only_phone_credential(unlock_env, monkeypatch):
    server, ctx = unlock_env
    saved = []
    calls = []

    monkeypatch.setattr(phone, "adb", fake_adb_for(iter(()), calls))
    monkeypatch.setattr(unlock, "prompt_password_setup", lambda: "future-phone-password")
    monkeypatch.setattr(unlock, "save_password", lambda value: saved.append(value))
    ctx.safety.set_allow_all(True)
    go_live(ctx)

    result = json.loads(text(await call(
        server, "phone_unlock", device_serial="100.64.0.12:40231", change_password=True
    )))
    assert result == {"password_updated": True, "credential": "phone_unlock_password"}
    assert saved == ["future-phone-password"]
    assert not any(item["args"][:2] == ("shell", "input") for item in calls)
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_phone_unlock_does_not_retry_when_android_keeps_keyguard_showing(unlock_env, monkeypatch):
    server, ctx = unlock_env
    calls = []
    states = iter(("isKeyguardShowing=true", "isKeyguardShowing=true"))

    async def approve(tool, summary, **kwargs):
        return None

    monkeypatch.setattr(phone, "adb", fake_adb_for(states, calls))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    monkeypatch.setattr(unlock, "load_password", lambda: "stored-password")
    ctx.safety.approve = approve
    go_live(ctx)

    result = json.loads(text(await call(server, "phone_unlock", device_serial="100.64.0.12:40231")))
    assert result["unlocked"] is False
    assert result["attempts"] == 1
    shell_calls = [item for item in calls if item["args"] == ("shell", "-T")]
    assert len(shell_calls) == 1
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_phone_unlock_cancelled_password_setup_sends_no_password(unlock_env, monkeypatch):
    server, ctx = unlock_env
    calls = []

    async def approve(tool, summary, **kwargs):
        return None

    monkeypatch.setattr(phone, "adb", fake_adb_for(iter(("isKeyguardShowing=true",)), calls))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    monkeypatch.setattr(unlock, "load_password", lambda: None)
    monkeypatch.setattr(unlock, "prompt_password_setup", lambda: None)
    ctx.safety.approve = approve
    go_live(ctx)

    result = json.loads(text(await call(server, "phone_unlock", device_serial="100.64.0.12:40231")))
    assert result["cancelled"] is True
    assert not any(item["args"] == ("shell", "-T") for item in calls)
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_phone_unlock_fails_closed_when_keyguard_diagnostics_are_unknown(unlock_env, monkeypatch):
    server, ctx = unlock_env
    prompted = []

    async def approve(tool, summary, **kwargs):
        return None

    def fake_adb(*args, binary=False, serial=None, input_data=None):
        if args == ("devices", "-l"):
            return fake_devices()
        if args == ("shell", "dumpsys", "window"):
            return "OEM changed the diagnostics format"
        return ""

    monkeypatch.setattr(phone, "adb", fake_adb)
    monkeypatch.setattr(unlock, "prompt_password_setup", lambda: prompted.append(True))
    monkeypatch.setattr(phone, "_unlock_delay", no_wait)
    ctx.safety.approve = approve
    go_live(ctx)

    with pytest.raises(Exception, match="Could not verify"):
        await call(server, "phone_unlock", device_serial="100.64.0.12:40231")
    assert prompted == []
    assert ctx.safety.paused is False


@pytest.mark.asyncio
async def test_allow_everything_bypasses_phone_unlock_approval(unlock_env):
    _server, ctx = unlock_env
    ctx.safety.set_allow_all(True)
    # Global override bypasses approval even without an overlay subscriber.
    await ctx.safety.approve("phone_unlock", "unlock this phone")


def test_password_validation_and_character_command_generation():
    import shlex

    assert unlock.shell_input_commands("Ab% s'!") == (
        "input text A",
        "input text b",
        "input text %",
        "input keyevent 62",
        "input text s",
        "input text " + shlex.quote("'"),
        "input text " + shlex.quote("!"),
        "input keyevent 66",
    )
    for invalid in ("", "123", "a" * 129, "line\nbreak", "contains-☃"):
        with pytest.raises(PhoneUnlockError):
            unlock.shell_input_commands(invalid)


def test_keyguard_state_parser_fails_closed_on_unknown_oem_output():
    assert unlock.keyguard_showing("isKeyguardShowing=true") is True
    assert unlock.keyguard_showing("isKeyguardShowing=false") is False
    assert unlock.keyguard_showing("mShowingLockscreen=true") is True
    with pytest.raises(PhoneUnlockError, match="Could not verify"):
        unlock.keyguard_showing("unrecognised keyguard output")


def test_phone_password_is_dpapi_protected_at_rest(tmp_path, monkeypatch):
    class FakeDpapi:
        @staticmethod
        def CryptProtectData(data, *_args):
            return b"cipher:" + bytes(value ^ 0x5A for value in data)

        @staticmethod
        def CryptUnprotectData(data, *_args):
            assert data.startswith(b"cipher:")
            return "description", bytes(value ^ 0x5A for value in data[7:])

    monkeypatch.setattr(unlock, "_dpapi", lambda: FakeDpapi)
    destination = tmp_path / "phone-password.dpapi"
    secret = "PC-password-is-separate"

    unlock.save_password(secret, destination)
    stored = destination.read_bytes()

    assert stored.startswith(b"AUP1")
    assert secret.encode() not in stored
    assert unlock.load_password(destination) == secret
    assert unlock.delete_password(destination) is True
    assert unlock.load_password(destination) is None
