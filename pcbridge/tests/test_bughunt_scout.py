"""t131 (Rajaneesh-7): odd recordings must be refused or tolerated, never crash."""
import io
import zipfile

import pytest

from pcbridge.scout_plugin import PluginError, base_url, unpack


def _zip(name: str, data: bytes = b"hello") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, data)
    return buf.getvalue()


def test_colon_anywhere_in_a_path_is_refused(tmp_path):
    # "page.html:extra" would be a hidden NTFS stream of page.html.
    with pytest.raises(PluginError):
        unpack(_zip("site.com/page.html:extra"), tmp_path)


def test_damaged_entry_is_a_plugin_error(tmp_path):
    data = _zip("site.com/a.txt").replace(b"hello", b"jello")  # CRC no longer matches
    with pytest.raises(PluginError):
        unpack(data, tmp_path)


@pytest.mark.parametrize("pages", [
    ["not a dict"],
    {"home": ["not a dict"]},
    {"home": [{"url": "http://[broken"}]},
    {"home": "text"},
])
def test_odd_profile_falls_back_to_the_domain(pages):
    assert base_url({"pageUrlsByType": pages}, "site.com") == "https://site.com"
