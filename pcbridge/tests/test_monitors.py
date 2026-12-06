import pytest

from conftest import call
from pcbridge.monitors import match_screen, relative_rect

TWO = [(0, 0, 1920, 1080), (1920, 0, 2560, 1440)]


def test_match_screen_exact_and_nearest():
    assert match_screen(TWO, (1920, 0, 2560, 1440)) == 1
    assert match_screen(TWO, (0, 0, 1920, 1080)) == 0
    # DPI rounding: sizes off by a pixel or two still pick the right one
    assert match_screen([(0.0, 0.0, 1920.0, 1080.0), (1919.5, 0.0, 2559.0, 1441.0)], (1920, 0, 2560, 1440)) == 1
    assert match_screen([], (0, 0, 1, 1)) is None
    assert match_screen(TWO, None) is None


def test_relative_rect_shifts_to_monitor_origin():
    assert relative_rect((2000, 100, 2800, 700), (1920, 0)) == (80, 100, 880, 700)
    assert relative_rect((10, 20, 30, 40), (0, 0)) == (10, 20, 30, 40)


@pytest.mark.asyncio
async def test_screen_info_lists_monitors(env):
    _, server, _, _ = env
    out = str(await call(server, "screen_info"))
    assert "Controlling monitor 1 (1920x1080)" in out and "monitor 2: 1280x1024 at (1920,0)" in out


@pytest.mark.asyncio
async def test_select_monitor_switches_and_announces(env):
    _, server, _, ctx = env
    q = ctx.bus.subscribe()
    out = str(await call(server, "select_monitor", number=2))
    assert "monitor 2" in out and "1280x1024" in out
    ev = q.get_nowait()
    assert ev["type"] == "monitor" and ev["index"] == 2 and (ev["left"], ev["width"]) == (1920, 1280)
    await call(server, "screenshot")
    assert ctx.view["ox"] == 0 and ctx.view["scale"] == 1.0   # 1280 wide fits max_width, no scaling
    assert "1280x1024" in str(await call(server, "screen_info"))


@pytest.mark.asyncio
async def test_select_monitor_rejects_bad_number(env):
    _, server, _, ctx = env
    out = str(await call(server, "select_monitor", number=5))
    assert "between 1 and 2" in out and ctx.backend.monitor_index == 1


@pytest.mark.asyncio
async def test_window_screenshot_crops_to_window_and_sets_view(env):
    _, server, _, ctx = env
    out = await call(server, "window_screenshot", handle=200)          # Notepad (100,100)-(800,600)
    assert ctx.backend.calls[-1] == ("screenshot", (100, 100, 700, 500))
    assert ctx.view["ox"] == 100 and ctx.view["oy"] == 100
    assert "Notepad" in str(out)


@pytest.mark.asyncio
async def test_window_screenshot_errors_are_plain_messages(env):
    cfg, server, _, ctx = env
    assert "No such window" in str(await call(server, "window_screenshot", handle=9999))
    ctx.backend.minimize(200)
    assert "minimized" in str(await call(server, "window_screenshot", handle=200))
    cfg.safety.block_screenshots_when_sensitive = True
    assert "sensitive" in str(await call(server, "window_screenshot", handle=300))
    await call(server, "select_monitor", number=2)                      # Notepad is on monitor 1 only
    ctx.backend.restore(200)
    assert "not on the monitor" in str(await call(server, "window_screenshot", handle=200))
