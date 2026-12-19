import pytest

from conftest import call
from pcbridge.window_pick import menu_entries, short


def text(res):
    return "".join(getattr(c, "text", "") for c in res.content)


@pytest.mark.asyncio
async def test_marking_a_window_only_marks_it(env):
    _, server, _, ctx = env
    assert "No window is marked" in text(await call(server, "window_target"))
    before = list(ctx.backend.calls)
    info = await ctx.set_target(200)
    assert info == {"hwnd": 200, "title": "Notepad", "minimized": False}
    assert ctx.backend.calls == before                    # nothing was focused, moved, resized or locked
    assert text(await call(server, "window_target")).startswith("200\topen\tNotepad")
    await call(server, "window_minimize", handle=200)     # the user can still use the window as they like
    assert "200\tminimized\tNotepad" in text(await call(server, "window_target"))


@pytest.mark.asyncio
async def test_the_mark_is_dropped_when_the_window_closes_or_is_cleared(env):
    _, server, _, ctx = env
    await ctx.set_target(300)
    ctx.backend.wins = [w for w in ctx.backend.wins if w.handle != 300]       # the window was closed
    assert "No window is marked" in text(await call(server, "window_target"))
    assert ctx.target_hwnd == 0
    await ctx.set_target(200)
    ctx.clear_target()
    assert ctx.target_hwnd == 0 and "No window is marked" in text(await call(server, "window_target"))
    with pytest.raises(ValueError):
        await ctx.set_target(999)                         # no such window: nothing gets marked
    assert ctx.target_hwnd == 0


@pytest.mark.asyncio
async def test_overlay_messages_set_and_clear_the_target(env):
    _, _, _, ctx = env
    await ctx.on_target_message({"type": "set_target", "hwnd": 200})
    assert ctx.target_hwnd == 200
    for bad in ({"type": "set_target"}, {"type": "set_target", "hwnd": "abc"}, {"type": "set_target", "hwnd": 999}):
        await ctx.on_target_message(bad)                  # bad input is ignored, the old mark stays
        assert ctx.target_hwnd == 200
    await ctx.on_target_message({"type": "clear_target"})
    assert ctx.target_hwnd == 0


def test_menu_entries_label_mark_and_limit():
    wins = [(10, "Program Manager", "Progman", False, (0, 0, 1, 1)),
            (11, "Notes - Notepad", "Notepad", False, (0, 0, 1, 1)),
            (12, "x" * 100, "Chrome", True, (0, 0, 1, 1))]
    got = menu_entries(wins, marked=12)
    assert [h for h, _, _ in got] == [11, 12]             # the desktop is not offered
    assert got[0] == (11, "Notes - Notepad", False)
    assert got[1][0] == 12 and got[1][2] is True
    assert got[1][1].endswith("... (minimized)") and len(short("x" * 100)) == 60
    many = [(i, f"w{i}", "c", False, (0, 0, 1, 1)) for i in range(100, 160)]
    assert len(menu_entries(many)) == 40


# ---- target_open_url: opens a site in a new tab of the MARKED window and brings it to the front ----------------------

@pytest.mark.asyncio
async def test_target_open_url_needs_a_marked_window(env):
    _, server, _, ctx = env
    before = list(ctx.backend.calls)
    res = text(await call(server, "target_open_url", url="https://example.com"))
    assert "No window is marked" in res
    assert ctx.backend.calls == before                    # nothing typed anywhere


@pytest.mark.asyncio
async def test_target_open_url_focuses_the_target_before_typing(env):
    _, server, _, ctx = env
    await ctx.set_target(200)
    ctx.backend.fg = 100                                  # the user is looking at a different window
    ctx.backend.wins[1].minimized = True                  # and the marked one is minimized
    res = text(await call(server, "target_open_url", url="example.com"))
    assert "Opened https://example.com" in res
    kinds = [c[0] for c in ctx.backend.calls if c[0] in ("restore", "focus", "press", "type")]
    assert kinds == ["restore", "focus", "press", "type"]          # window first, keystrokes after
    assert ("press", "ctrl+t") in ctx.backend.calls and ("type", "https://example.com\n") in ctx.backend.calls
    assert ctx.backend.fg == 200


@pytest.mark.asyncio
async def test_focus_returns_to_the_window_the_user_started_from(env):
    _, server, _, ctx = env
    await ctx.set_target(200)
    ctx.backend.fg = 100                                  # the user is in the Claude window
    await call(server, "target_open_url", url="https://example.com")
    assert ctx.backend.fg == 200 and ctx.origin_handle == 100
    await call(server, "target_open_url", url="https://example.org")
    assert ctx.origin_handle == 100                       # the first window is kept, not the browser
    assert "back in the window you started from" in text(await call(server, "focus_return"))
    assert ctx.backend.fg == 100 and ctx.origin_handle is None
    assert "no earlier window" in text(await call(server, "focus_return"))


@pytest.mark.asyncio
async def test_target_open_url_types_nothing_when_the_window_will_not_come_forward(env):
    _, server, _, ctx = env
    await ctx.set_target(200)
    ctx.backend.fg = 100
    ctx.backend.focus = lambda handle: ctx.backend.calls.append(("focus", handle))     # Windows refuses to switch
    res = text(await call(server, "target_open_url", url="https://example.com"))
    assert "Could not bring the marked window to the front" in res
    assert not [c for c in ctx.backend.calls if c[0] in ("press", "type")]


@pytest.mark.asyncio
async def test_target_open_url_refuses_bad_addresses(env):
    _, server, _, ctx = env
    await ctx.set_target(200)
    before = list(ctx.backend.calls)
    for bad in ("", "javascript:alert(1)", "https://a.com\nhttps://b.com", "two words.com", "file:///C:/x"):
        assert "Refused" in text(await call(server, "target_open_url", url=bad))
    assert ctx.backend.calls == before


def test_normalize_address():
    from pcbridge.tools.windows import normalize_address
    assert normalize_address(" example.com/x ") == "https://example.com/x"
    assert normalize_address("http://example.com") == "http://example.com"
    assert normalize_address("example.com:8080/x") == "https://example.com:8080/x"
    with pytest.raises(ValueError):
        normalize_address("ftp://example.com")
