"""The "Allow everything" choice is remembered in overlay.json."""
import json

from pcbridge.overlay import app as overlay


def test_allow_all_is_off_until_chosen(tmp_path):
    assert overlay.Settings(tmp_path / "o.json")["allow_all"] is False


def test_allow_all_is_remembered_both_ways(tmp_path):
    path = tmp_path / "o.json"
    overlay.Settings(path).set("allow_all", True)
    assert overlay.Settings(path)["allow_all"] is True
    overlay.Settings(path).set("allow_all", False)
    assert overlay.Settings(path)["allow_all"] is False
    assert json.loads(path.read_text("utf-8"))["allow_all"] is False
