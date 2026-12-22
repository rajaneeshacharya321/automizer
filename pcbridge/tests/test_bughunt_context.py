import json

from pcbridge.vscode_bridge import VSCodeBridge


def announce(folder, name, **fields):
    data = {"port": 5000, "token": "t", "folders": [], **fields}
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


def test_damaged_announcements_are_skipped(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    ads = tmp_path / "ads"
    ads.mkdir()
    good = [str(root)]
    announce(ads, "good", folders=good, lastFocused=2)
    announce(ads, "older", folders=good, lastFocused="1", port=5001)
    announce(ads, "no_time", folders=good, lastFocused=None, port=5002)
    announce(ads, "huge_port", folders=good, port=99999)
    announce(ads, "infinite_port", folders=good, port=float("inf"))
    announce(ads, "bad_time", folders=good, lastFocused="yesterday")
    announce(ads, "text_folders", folders=str(root))
    found = VSCodeBridge(str(ads), [str(root)]).windows()
    assert [w["port"] for w in found] == [5000, 5001, 5002]
