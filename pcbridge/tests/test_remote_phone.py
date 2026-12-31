import asyncio
import json
from io import BytesIO

from PIL import Image as PilImage
import pytest

from conftest import call
from pcbridge import config
from pcbridge.backends.dry import DryBackend
from pcbridge.server import build
from pcbridge.safety import Blocked
from pcbridge.tools import phone
from test_workspace import text
import remote_control


@pytest.fixture
def remote_env(tmp_path, monkeypatch):
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "s" * 32
    cfg.input.intent_delay_ms = 0
    server, _app, ctx = build(cfg, dry_run=True)

    store = remote_control.RemoteControlStore(tmp_path / "remote-control.db")
    device, _secret = store.enroll_device()
    session = store.start_session(device, "Owner", 600)
    monkeypatch.setattr(phone, "_REMOTE_STORE", store)

    ctx.agents.register("Rajaneesh72-ChatGPT", "")
    token = ctx.agents.login("Rajaneesh72-ChatGPT")
    yield server, ctx, store, session, token
    store.close()


def go_live(ctx):
    ctx.backend.__class__ = type("LiveBackend", (DryBackend,), {})


@pytest.mark.asyncio
async def test_remote_phone_tools_are_registered(remote_env):
    server, *_ = remote_env
    names = {tool.name for tool in await server.list_tools()}
    assert {
        "remote_phone_status", "remote_phone_stop", "remote_phone_revoke",
        "remote_phone_command", "remote_phone_screenshot"
    } <= names


@pytest.mark.asyncio
async def test_remote_phone_status_lists_the_active_session(remote_env):
    server, _ctx, _store, session, token = remote_env
    output = json.loads(text(await call(server, "remote_phone_status", token=token)))
    assert output["active_sessions"][0]["session_id"] == session["session_id"]
    assert output["active_sessions"][0]["device_id"] == session["device_id"]
    assert output["devices"][0]["device_id"] == session["device_id"]
    assert output["devices"][0]["revoked"] == 0


@pytest.mark.asyncio
async def test_remote_phone_revoke_requires_approval_and_erases_device_key(remote_env):
    server, ctx, store, session, token = remote_env

    async def approve(tool, summary, **kwargs):
        assert tool == "remote_phone_revoke"
        assert session["device_id"] in summary

    ctx.safety.approve = approve
    go_live(ctx)
    output = text(await call(
        server, "remote_phone_revoke", token=token, device_id=session["device_id"]
    ))
    assert json.loads(output)["revoked"] is True
    status = store.device_status(session["device_id"])
    assert status["revoked"] == 1
    assert status["active_session"] is None
    secret = store._db.execute(
        "SELECT secret FROM devices WHERE device_id=?", (session["device_id"],)
    ).fetchone()["secret"]
    assert bytes(secret) == bytes(32)
    assert store.session_status(session["session_id"])["state"] == "stopped"


@pytest.mark.asyncio
async def test_remote_phone_revoke_denial_preserves_enrollment(remote_env):
    server, ctx, store, session, token = remote_env

    async def deny(tool, summary, **kwargs):
        raise Blocked("The owner denied device revocation.")

    ctx.safety.approve = deny
    go_live(ctx)
    with pytest.raises(Exception, match="owner denied"):
        await call(server, "remote_phone_revoke", token=token, device_id=session["device_id"])
    assert store.device_status(session["device_id"])["revoked"] == 0


@pytest.mark.asyncio
async def test_remote_phone_stop_is_an_immediate_release_action(remote_env):
    server, _ctx, store, session, token = remote_env
    output = text(await call(
        server, "remote_phone_stop", token=token, session_id=session["session_id"]
    ))
    assert json.loads(output)["stopped"] is True
    assert store.session_status(session["session_id"])["state"] == "stopped"


@pytest.mark.asyncio
async def test_remote_command_queues_typed_action_with_agent_identity(remote_env):
    server, ctx, store, session, token = remote_env

    async def approve(tool, summary, **kwargs):
        assert tool == "remote_phone_command"
        assert "Rajaneesh72-ChatGPT" in summary

    ctx.safety.approve = approve
    go_live(ctx)
    output = json.loads(text(await call(
        server, "remote_phone_command", token=token, session_id=session["session_id"],
        action="tap", arguments={"x": 0.5, "y": 0.25}
    )))
    assert output["queued"] is True
    assert output["action"] == "TAP"
    assert output["issued_by"] == "Rajaneesh72-ChatGPT"
    command = store.fetch_next(session["session_id"], session["device_id"])
    assert command["action"] == "TAP"
    assert command["args"] == {"x": 0.5, "y": 0.25}


@pytest.mark.asyncio
async def test_remote_phone_command_requires_owner_approval(remote_env):
    server, ctx, store, session, token = remote_env

    async def deny(tool, summary, **kwargs):
        raise Blocked("The owner denied the phone action.")

    ctx.safety.approve = deny
    go_live(ctx)
    with pytest.raises(Exception, match="owner denied"):
        await call(
            server, "remote_phone_command", token=token, session_id=session["session_id"],
            action="HOME", arguments={}
        )
    assert store.command_status.__name__ == "command_status"
    assert store._db.execute("SELECT COUNT(*) AS n FROM commands").fetchone()["n"] == 0


@pytest.mark.asyncio
async def test_remote_phone_tool_refuses_shell_and_unimplemented_screenshots(remote_env):
    server, ctx, store, session, token = remote_env
    with pytest.raises(Exception, match="not in the remote-control allow-list"):
        await call(
            server, "remote_phone_command", token=token, session_id=session["session_id"],
            action="SHELL", arguments={"command": "whoami"}
        )
    with pytest.raises(Exception, match="remote_phone_screenshot"):
        await call(
            server, "remote_phone_command", token=token, session_id=session["session_id"],
            action="SCREENSHOT", arguments={}
        )
    assert store._db.execute("SELECT COUNT(*) AS n FROM commands").fetchone()["n"] == 0


@pytest.mark.asyncio
async def test_remote_phone_screenshot_returns_the_matching_one_time_frame(remote_env):
    server, ctx, store, session, token = remote_env
    approvals = []

    async def approve(tool, summary, **kwargs):
        approvals.append((tool, summary))

    ctx.safety.approve = approve
    go_live(ctx)

    async def fake_phone():
        command = None
        for _ in range(100):
            command = await ctx.sync(store.fetch_next, session["session_id"], session["device_id"])
            if command:
                break
            await asyncio.sleep(0.03)
        assert command and command["action"] == "SCREENSHOT"
        output = BytesIO()
        PilImage.new("RGB", (320, 180), (5, 90, 160)).save(output, format="JPEG")
        store.record_frame(
            session["session_id"], session["device_id"], command["command_id"],
            output.getvalue(), 320, 180
        )
        store.acknowledge(
            session["session_id"], command["command_id"], True, "frame uploaded",
            session["device_id"]
        )

    phone_task = asyncio.create_task(fake_phone())
    result = await call(
        server, "remote_phone_screenshot", token=token, session_id=session["session_id"]
    )
    await phone_task
    assert approvals and approvals[0][0] == "remote_phone_screenshot"
    assert result.content and result.content[0].type == "image"
    assert result.content[0].mime_type == "image/jpeg"
    assert store._db.execute("SELECT COUNT(*) AS n FROM frames").fetchone()["n"] == 0


@pytest.mark.asyncio
async def test_remote_phone_tool_does_not_queue_in_dry_run(remote_env):
    server, ctx, store, session, token = remote_env

    async def approve(tool, summary, **kwargs):
        assert tool == "remote_phone_command"

    ctx.safety.approve = approve
    output = text(await call(
        server, "remote_phone_command", token=token, session_id=session["session_id"],
        action="BACK", arguments={}
    ))
    assert "dry-run" in output
    assert store._db.execute("SELECT COUNT(*) AS n FROM commands").fetchone()["n"] == 0
