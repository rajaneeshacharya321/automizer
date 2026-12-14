import pytest

from conftest import call
from pcbridge.safety import Blocked


@pytest.mark.asyncio
async def test_tools_listed_and_shell_hidden_by_default(env):
    _, server, _, _ = env
    names = {t.name for t in await server.list_tools()}
    assert {"screenshot", "mouse_click", "key_type", "key_press", "window_minimize", "clipboard_get"} <= names
    assert "shell_run" not in names


@pytest.mark.asyncio
async def test_screenshot_downscale_and_coordinate_mapping(env):
    _, server, _, ctx = env
    await call(server, "screenshot")
    assert ctx.view["scale"] == pytest.approx(1920 / 1280)
    await call(server, "mouse_click", x=640, y=360)
    assert ctx.backend.calls[-1] == ("click", 960, 540, "left", 1)


@pytest.mark.asyncio
async def test_region_screenshot_offsets_clicks(env):
    _, server, _, ctx = env
    await call(server, "screenshot", x=100, y=200, width=400, height=300)
    await call(server, "mouse_click", x=10, y=20)
    assert ctx.backend.calls[-1][:3] == ("click", 110, 220)


@pytest.mark.asyncio
async def test_panic_blocks_everything_until_reset(env):
    _, server, _, ctx = env
    ctx.safety.panic("test")
    with pytest.raises(Exception, match="Emergency stop"):
        await call(server, "mouse_click", x=1, y=1)
    assert not any(c[0] == "click" for c in ctx.backend.calls)
    ctx.safety.reset()
    await call(server, "mouse_click", x=1, y=1)
    assert any(c[0] == "click" for c in ctx.backend.calls)


@pytest.mark.asyncio
async def test_pause_blocks_then_times_out(env):
    _, server, _, ctx = env
    ctx.safety.pause("user is typing a prompt")
    with pytest.raises(Exception, match="paused"):
        await call(server, "key_press", combo="enter")


@pytest.mark.asyncio
async def test_sensitive_window_refuses_input_but_not_screenshots(env):
    _, server, _, ctx = env
    ctx.backend.fg = 300  # KeePass window
    with pytest.raises(Exception, match="sensitive"):
        await call(server, "key_type", text="hunter2")
    assert not any(c[0] == "type" for c in ctx.backend.calls)
    await call(server, "screenshot")  # reading is allowed; only input is blocked


@pytest.mark.asyncio
async def test_rate_limit(env):
    cfg, server, _, ctx = env
    cfg.safety.max_actions_per_sec = 3
    with pytest.raises(Exception, match="Rate limit"):
        for _ in range(6):
            await call(server, "key_press", combo="a")


@pytest.mark.asyncio
async def test_typed_text_not_logged_by_default(env, tmp_path):
    cfg, server, _, ctx = env
    await call(server, "key_type", text="my-password")
    log = (cfg.data_dir / "audit.jsonl").read_text()
    assert "my-password" not in log and "<11 chars>" in log


@pytest.mark.asyncio
async def test_window_minimize_defaults_to_focused(env):
    _, server, _, ctx = env
    await call(server, "window_minimize")
    assert ("minimize", 100) in ctx.backend.calls


@pytest.mark.asyncio
async def test_approval_denied_without_overlay(env):
    cfg, server, _, ctx = env
    cfg.safety.require_approval = ["key_press"]
    with pytest.raises(Blocked, match="overlay is not connected"):
        await ctx.safety.approve("key_press", "x")


@pytest.mark.asyncio
async def test_approval_roundtrip(env):
    import asyncio
    cfg, server, _, ctx = env
    cfg.safety.require_approval = ["shell_run"]
    ctx.bus.bind_loop(asyncio.get_running_loop())
    q = ctx.bus.subscribe()

    async def user():
        ev = await q.get()
        assert ev["type"] == "approval_request"
        ctx.safety.answer_approval(ev["id"], True)

    await asyncio.gather(ctx.safety.approve("shell_run", "Run: git status"), user())