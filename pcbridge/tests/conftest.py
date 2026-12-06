import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from pcbridge import config
from pcbridge.server import build


@pytest.fixture
def env(tmp_path):
    cfg = config.load(None)
    cfg.data_dir = tmp_path
    cfg.server.secret = "s3cret"
    cfg.input.intent_delay_ms = 0
    cfg.safety.pause_wait_s = 0.3
    server, app, ctx = build(cfg, dry_run=True)
    return cfg, server, app, ctx


async def call(server, name, **args):
    res = await server.call_tool(name, args)
    return res