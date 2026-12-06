import json

import pytest

from conftest import call
from pcbridge import admin
from pcbridge.hotkeys import Hotkeys


@pytest.mark.asyncio
async def test_latest_screenshot_saved_and_reported(env):
    cfg, server, _, ctx = env
    assert "No screenshot" in str(await call(server, "latest_screenshot_file"))
    await call(server, "screenshot")
    saved = list(cfg.data_dir.glob("latest_screenshot.*"))
    assert len(saved) == 1 and saved[0].stat().st_size > 0
    out = str(await call(server, "latest_screenshot_file"))
    assert "latest_screenshot" in out and "taken" in out


@pytest.mark.asyncio
async def test_latest_screenshot_can_be_switched_off(env):
    cfg, server, _, ctx = env
    cfg.screen.save_latest = False
    await call(server, "screenshot")
    assert not list(cfg.data_dir.glob("latest_screenshot.*"))


def test_audit_lines_are_formatted_and_tailed(tmp_path):
    p = tmp_path / "audit.jsonl"
    rows = [{"t": f"2026-12-05 10:00:{i:02d}", "event": "ok", "tool": "mouse_click", "x": i} for i in range(5)]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json at all\n", encoding="utf-8")
    out = admin.read_audit(p, 3)
    assert len(out) == 3 and out[-1] == "not json at all"
    assert out[0].startswith("10:00:03  ok") and "mouse_click" in out[0] and "x=3" in out[0]
    assert "x=4" in out[1]
    assert admin.read_audit(tmp_path / "missing.jsonl") == []


def test_forget_pin_clears_and_announces(env):
    cfg, _, _, ctx = env
    hk = Hotkeys(cfg, ctx)
    hk.claude_hwnd = 4242
    q = ctx.bus.subscribe()
    hk.forget_pin()
    ev = q.get_nowait()
    assert hk.claude_hwnd == 0
    assert ev["type"] == "pin" and ev["hwnd"] == 0 and ev["title"] == ""
    assert hk.pin_info() == {"hwnd": 0, "title": ""}


@pytest.mark.asyncio
async def test_screenshot_of_sensitive_window_blocked_only_when_enabled(env):
    cfg, server, _, ctx = env
    ctx.backend.fg = 300                                  # KeePass window
    await call(server, "screenshot")                      # default: reading is allowed
    cfg.safety.block_screenshots_when_sensitive = True
    with pytest.raises(Exception, match="sensitive"):
        await call(server, "screenshot")
    ctx.backend.fg = 200                                  # Notepad is fine again
    await call(server, "screenshot")


@pytest.mark.asyncio
async def test_window_controls_outline_and_click_mapping(env):
    _, server, _, ctx = env
    ctx.view.update(ox=50, oy=50, scale=2.0)              # as if an earlier screenshot was downscaled
    out = str(await call(server, "window_controls", handle=200))
    assert 'Button "Save"' in out and "(disabled)" in out
    assert 'Edit "Text Editor" #15 [450,370] 700x420' in out
    assert '  MenuItem "File" [130,145]' in out           # nested one level deeper -> indented
    assert ctx.view == {"ox": 0, "oy": 0, "scale": 1.0}   # real pixels, so clicks land exactly
    await call(server, "mouse_click", x=450, y=370)
    assert ("click", 450, 370, "left", 1) in ctx.backend.calls


@pytest.mark.asyncio
async def test_window_controls_plain_errors_and_sensitive_option(env):
    cfg, server, _, ctx = env
    assert "No such window" in str(await call(server, "window_controls", handle=1))
    assert "No named controls" in str(await call(server, "window_controls", handle=100))
    cfg.safety.block_screenshots_when_sensitive = True
    assert "sensitive" in str(await call(server, "window_controls", handle=300))
