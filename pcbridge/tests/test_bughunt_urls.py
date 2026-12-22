"""The off-limits host check must read an address the way Chrome does."""
import pytest

from pcbridge.browser import check_url, host_blocked
from pcbridge.safety import Blocked


@pytest.mark.parametrize("url", [
    "https://anthropic.com\\@example.com/",
    "https://api.anthropic%2Ecom/",
    "https://anthropic\uff0ecom/",
    "https://anthropic\u3002com/",
    "https://anthro\u00adpic.com/",
])
def test_disguised_blocked_host_is_refused(url):
    assert host_blocked(url, ["anthropic.com"])
    with pytest.raises(Blocked):
        check_url(url, ["anthropic.com"])


@pytest.mark.parametrize("url", ["https://example.com/a\\b?q=%2E", "https://notanthropic.com/", "localhost:8080"])
def test_ordinary_addresses_still_pass(url):
    assert check_url(url, ["anthropic.com"]).endswith(url)
