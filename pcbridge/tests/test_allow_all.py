"""Tray "Allow everything": approvals pass without a prompt, and emergency stop ends it."""
import asyncio

import pytest

from pcbridge.events import EventBus
from pcbridge.safety import Blocked, Safety


class Cfg:
    class safety:
        require_approval = ["fs_delete"]
        approval_timeout_s = 1

    def __init__(self, path):
        self.data_dir = path


def test_allow_all(tmp_path):
    async def run():
        bus = EventBus()
        s = Safety(Cfg(tmp_path), bus)
        assert not s.allow_all
        with pytest.raises(Blocked):                 # normal mode still needs the overlay
            await s.approve("fs_delete", "x")
        s.set_allow_all(True)
        await s.approve("fs_delete", "x")            # global override works without overlay
        q = bus.subscribe()
        await s.approve("fs_delete", "x")            # and returns at once, no prompt
        await s.approve("git_push", "x")             # ALWAYS_ASK tools too
        assert q.empty()
        s.panic()
        assert not s.allow_all
        s.set_allow_all(True)                        # cannot be switched on during a stop
        assert not s.allow_all

    asyncio.run(run())
