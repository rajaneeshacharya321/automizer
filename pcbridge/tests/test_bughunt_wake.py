import pytest

from pcbridge.guard import AuthGuard

SECRET = "s3cretS3cretS3cret"


async def _hit(guard, path):
    sent = []

    async def send(message):
        sent.append(message)

    await guard({"type": "http", "path": path, "method": "GET", "headers": []}, None, send)
    return sent[0]["status"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [f"//{SECRET}/mcp", f"/x/{SECRET}", f"/a{SECRET}"])
async def test_a_misplaced_secret_never_reaches_the_audit_log(path):
    log = []
    guard = AuthGuard(None, SECRET, audit=lambda event, **data: log.append(data))
    assert await _hit(guard, path) == 404
    assert SECRET[:6] not in log[0]["path"]


@pytest.mark.asyncio
async def test_a_flood_does_not_grow_memory_without_limit():
    guard = AuthGuard(None, SECRET, max_bad_per_min=5)
    for _ in range(3000):
        await _hit(guard, "/nope")
    assert len(guard._bad) <= 1000
    assert await _hit(guard, "/nope") == 429
