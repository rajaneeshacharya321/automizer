import json

from pcbridge import chrome_profiles as cp


def test_profile_name_with_brackets_finds_its_window():
    wins = [(1, "Chat - Google Chrome - Work (old)"),
            (2, "Chat - Google Chrome - Ann (Work (old))"),
            (3, "Chat - Google Chrome - Work"),
            (4, "Notepad (Work (old))")]
    assert cp.windows_in_profile(wins, {"name": "Work (old)"}) == [1, 2]
    assert cp.windows_in_profile(wins, {"name": "Work"}) == [3]


def test_odd_local_state_gives_no_profiles(tmp_path):
    path = tmp_path / "Local State"
    for data in ({"profile": {"info_cache": None}}, {"profile": {"info_cache": []}}, {"profile": None}, []):
        path.write_text(json.dumps(data), encoding="utf-8")
        assert cp.load_chrome_profiles(path) == []
