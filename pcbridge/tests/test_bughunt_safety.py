"""Emergency stop and approvals (t123)."""
import asyncio
from types import SimpleNamespace

import pytest

from pcbridge.safety import Blocked, Safety


class Bus:
    has_subscribers = True

    def __init__(self):
        self.requests = []

    def publish(self, kind, **data):
        if kind == "approval_request":
            self.requests.append(data["id"])


def make(tmp_path):
    cfg = SimpleNamespace(data_dir=tmp_path,
                          safety=SimpleNamespace(require_approval=["fs_delete"], approval_timeout_s=2))
    bus = Bus()
    return Safety(cfg, bus), bus


async def pending(safety, bus):
    task = asyncio.create_task(safety.approve("fs_delete", "delete x"))
    while not bus.requests:
        await asyncio.sleep(0)
    return task, bus.requests[0]


@pytest.mark.parametrize("answer_first", [False, True])
def test_panic_cancels_a_waiting_approval(tmp_path, answer_first):
    async def run():
        safety, bus = make(tmp_path)
        task, rid = await pending(safety, bus)
        if answer_first:
            safety.answer_approval(rid, True)
            safety.panic()
        else:
            safety.panic()
            safety.answer_approval(rid, True)
        with pytest.raises(Blocked, match="Emergency stop"):
            await task
    asyncio.run(run())


def test_no_prompt_after_panic(tmp_path):
    async def run():
        safety, bus = make(tmp_path)
        safety.panic()
        with pytest.raises(Blocked):
            await safety.approve("fs_delete", "delete x")
        assert bus.requests == []
    asyncio.run(run())


def test_double_answer_is_ignored(tmp_path):
    async def run():
        safety, bus = make(tmp_path)
        errors = []
        asyncio.get_running_loop().set_exception_handler(lambda loop, ctx: errors.append(ctx))
        task, rid = await pending(safety, bus)
        safety.answer_approval(rid, True)
        safety.answer_approval(rid, False)
        await task
        await asyncio.sleep(0)
        assert errors == []
    asyncio.run(run())
