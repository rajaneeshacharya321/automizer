import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("websockets")

from pcbridge.overlay import app as overlay  # noqa: E402


def test_defaults_for_choices(tmp_path):
    s = overlay.Settings(tmp_path / "o.json")
    for key, (_title, opts) in overlay.CHOICES.items():
        assert s[key] == opts[0][0]
    assert s["glow"] is True


def test_choice_round_trip(tmp_path):
    path = tmp_path / "o.json"
    s = overlay.Settings(path)
    s.set("glow_color", "pink")
    s.set("ring", False)
    again = overlay.Settings(path)
    assert again["glow_color"] == "pink"
    assert again["ring"] is False


def test_unknown_choice_value_falls_back(tmp_path):
    path = tmp_path / "o.json"
    path.write_text(json.dumps({"glow_color": "nope", "glow": False}), "utf-8")
    s = overlay.Settings(path)
    assert s["glow_color"] == "white"
    assert s["glow"] is False


def test_corrupt_file_is_ignored(tmp_path):
    path = tmp_path / "o.json"
    path.write_text("[1, 2", "utf-8")
    assert overlay.Settings(path)["glow_color"] == "white"


def test_lookup_tables_cover_every_choice():
    assert {v for v, _ in overlay.CHOICES["glow_color"][1]} == set(overlay.GLOW_COLORS)
    assert {v for v, _ in overlay.CHOICES["glow_size"][1]} == set(overlay.GLOW_SIZES)
    assert {v for v, _ in overlay.CHOICES["dim_level"][1]} == set(overlay.DIM_ALPHA)


@pytest.mark.parametrize("name", list(overlay.PRESETS))
def test_presets_only_use_valid_values(name):
    for key, value in overlay.PRESETS[name].items():
        assert key in overlay.CHOICES
        assert value in [v for v, _ in overlay.CHOICES[key][1]]
