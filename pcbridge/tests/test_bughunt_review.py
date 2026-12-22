"""The extension walks subdomains too, so each review_walk page is checked against the off-limits hosts."""
import pytest

from conftest import call
from test_review import stub  # noqa: F401  (fixture)
from test_scout import approve_all


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://mail.example.com/x", "//mail.example.com/x", "https:\\\\mail.example.com\\x"])
async def test_walk_refuses_an_off_limits_subdomain(stub, url):  # noqa: F811
    cfg, server, ctx, calls = stub
    cfg.scout.blocked_hosts = ["mail.example.com"]
    asked = approve_all(ctx)
    with pytest.raises(Exception, match="Off limits"):
        await call(server, "review_walk", site="example.com", urls=["/a", url])
    assert not calls and not asked
