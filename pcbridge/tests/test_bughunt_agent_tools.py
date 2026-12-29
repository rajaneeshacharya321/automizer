from types import SimpleNamespace

import pytest

from pcbridge import chrome_profiles
from pcbridge.tools import agents as agent_tools


class Server:
    def __init__(self):
        self.tools = {}

    def tool(self):
        return lambda fn: self.tools.setdefault(fn.__name__, fn)


@pytest.mark.asyncio
async def test_profile_listing_keeps_brackets_in_a_profile_name(tmp_path, monkeypatch):
    monkeypatch.setattr(chrome_profiles, "load_chrome_profiles",
                        lambda: [{"dir": "Default", "name": "Work (old)", "email": ""}])
    window = SimpleNamespace(handle=7, cls="Chrome_WidgetWin_1", title="Chat")

    async def sync(fn, *args):
        return fn(*args)

    ctx = SimpleNamespace(
        cfg=SimpleNamespace(data_dir=tmp_path), safety=SimpleNamespace(audit=lambda *a, **k: None), sync=sync,
        backend=SimpleNamespace(list_windows=lambda: [window],
                                window_accessible_name=lambda h: "Chat - Google Chrome - Work (old)"))
    server = Server()
    agent_tools.register(server, ctx)
    ctx.agents.register("tester", "")
    token = (await server.tools["agent_login"]("tester")).rsplit(" ", 1)[1]
    assert "profile: Work (old)" in await server.tools["agent_chrome_profiles"](token)
