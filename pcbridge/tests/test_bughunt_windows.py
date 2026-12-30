"""Fake-backend regressions for window, screenshot and input tool boundaries."""
from __future__ import annotations

import pytest

from conftest import call
from pcbridge.tools.windows import normalize_address
from test_workspace import text


@pytest.mark.parametrize("address", [
    "http://example.test:abc/path",
    "https://example.test:65536/path",
    "http://[::1/path",
    "https://example.test:12xyz/path",
])
def test_normalize_address_rejects_malformed_authorities(address):
    with pytest.raises(ValueError, match="valid http"):
        normalize_address(address)


def test_normalize_address_keeps_valid_ports_and_ipv6():
    assert normalize_address("example.test:8080/path") == "https://example.test:8080/path"
    assert normalize_address("http://[::1]:8080/path") == "http://[::1]:8080/path"


@pytest.mark.asyncio
async def test_target_open_url_rejects_invalid_ports_before_any_input(env):
    _, server, _, ctx = env
    await ctx.set_target(200)
    before = list(ctx.backend.calls)

    for address in ("http://example.test:bad/", "https://example.test:70000/", "http://[::1/"):
        result = text(await call(server, "target_open_url", url=address))
        assert "Refused" in result

    assert ctx.backend.calls == before


@pytest.mark.asyncio
async def test_stale_window_handles_are_not_reported_as_success(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)

    assert "No such window" in text(await call(server, "window_focus", handle=999))
    assert "No such window" in text(await call(server, "window_minimize", handle=999))
    assert "No such window" in text(await call(server, "window_restore", handle=999))

    assert ctx.backend.calls == before


@pytest.mark.asyncio
async def test_window_focus_confirms_the_requested_window_became_foreground(env):
    _, server, _, ctx = env
    result = text(await call(server, "window_focus", handle=200))
    assert result == "focused"
    assert ctx.backend.fg == 200
    assert ("focus", 200) in ctx.backend.calls


@pytest.mark.asyncio
async def test_screenshot_requires_a_complete_positive_region_inside_active_monitor(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)

    invalid = (
        ({"x": 10}, "all four values"),
        ({"x": 10, "y": 10, "width": 20}, "all four values"),
        ({"x": -1, "y": 0, "width": 10, "height": 10}, "non-negative"),
        ({"x": 0, "y": 0, "width": 0, "height": 10}, "positive"),
        ({"x": 1910, "y": 10, "width": 20, "height": 10}, "fit inside"),
        ({"x": 0, "y": 1070, "width": 10, "height": 20}, "fit inside"),
    )
    for kwargs, expected in invalid:
        result = text(await call(server, "screenshot", **kwargs))
        assert expected in result

    assert not any(call[0] == "screenshot" for call in ctx.backend.calls[len(before):])

    await call(server, "screenshot", x=10, y=20, width=30, height=40)
    assert ctx.backend.calls[-1] == ("screenshot", (10, 20, 30, 40))


@pytest.mark.asyncio
async def test_input_tools_refuse_points_outside_active_monitor_before_moving_or_clicking(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)

    cases = (
        ("mouse_move", {"x": 1920, "y": 10}),
        ("mouse_click", {"x": -1, "y": 10}),
        ("mouse_drag", {"x1": 10, "y1": 10, "x2": 10, "y2": 1080}),
        ("mouse_scroll", {"amount": 1, "x": 1920, "y": 10}),
    )
    for name, kwargs in cases:
        result = text(await call(server, name, **kwargs))
        assert "outside the active monitor" in result

    assert ctx.backend.calls == before


@pytest.mark.asyncio
async def test_input_coordinates_are_clipped_to_the_latest_cropped_screenshot(env):
    _, server, _, ctx = env
    await call(server, "screenshot", x=100, y=200, width=400, height=300)
    before = list(ctx.backend.calls)

    result = text(await call(server, "mouse_click", x=400, y=10))
    assert "outside the latest screenshot" in result
    assert ctx.backend.calls == before

    await call(server, "mouse_click", x=399, y=299)
    assert ctx.backend.calls[-1] == ("click", 499, 499, "left", 1)


@pytest.mark.asyncio
async def test_selecting_another_monitor_invalidates_old_screenshot_coordinates(env):
    _, server, _, ctx = env
    await call(server, "screenshot", x=10, y=10, width=100, height=100)
    await call(server, "select_monitor", number=2)
    before = list(ctx.backend.calls)

    result = text(await call(server, "mouse_click", x=10, y=10))
    assert "outside the latest screenshot (0x0)" in result
    assert ctx.backend.calls == before

    await call(server, "screenshot")
    await call(server, "mouse_click", x=1279, y=1023)
    assert ctx.backend.calls[-1] == ("click", 1279, 1023, "left", 1)


@pytest.mark.asyncio
async def test_mouse_scroll_requires_both_coordinates_or_neither(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)

    for kwargs in ({"x": 10}, {"y": 10}):
        result = text(await call(server, "mouse_scroll", amount=1, **kwargs))
        assert "both x and y" in result

    assert ctx.backend.calls == before


@pytest.mark.asyncio
async def test_mouse_click_accepts_only_single_or_double_click(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)

    for clicks in (0, 3):
        result = text(await call(server, "mouse_click", x=10, y=10, clicks=clicks))
        assert "clicks must be 1 or 2" in result

    assert ctx.backend.calls == before
    await call(server, "mouse_click", x=10, y=10, clicks=2)
    assert ctx.backend.calls[-1] == ("click", 10, 10, "left", 2)
