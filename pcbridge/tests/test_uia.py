from pcbridge.backends.base import clean_control_name, visible_in


def test_clean_control_name_drops_icon_glyphs():
    assert clean_control_name("\ue827") == ""
    assert clean_control_name("  Save \ue74e  file ") == "Save file"
    assert clean_control_name(None) == ""


def test_visible_in_uses_centre():
    win = (100, 100, 900, 700)
    assert visible_in((150, 150, 250, 200), win)
    assert not visible_in((-1092, 360, -932, 424), win)          # Notepad tab scrolled out to the left
    assert visible_in((50, 150, 300, 200), win)                  # partly cut off but centre inside
