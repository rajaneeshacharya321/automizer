"""walk_bounds: which rectangle decides whether a control is inside a window (title-bar buttons of Qt windows)."""
from pcbridge.backends.base import visible_in, walk_bounds

# A Qt window at (100, 100) to (900, 700): the title bar is the top 30 px, but UI Automation's root rect starts below it.
QT_UIA_ROOT = (100, 130, 900, 700)
QT_WINDOW = (100, 100, 900, 700)
CLOSE_BUTTON = (860, 102, 898, 128)      # inside the title bar
SCROLLED_OUT_TAB = (-400, 105, -300, 125)  # e.g. Notepad tabs at negative x


def test_title_bar_buttons_were_dropped_by_the_client_only_root_rect():
    assert visible_in(CLOSE_BUTTON, QT_UIA_ROOT) is False        # the old behaviour


def test_union_of_both_rects_keeps_title_bar_buttons():
    bounds = walk_bounds(QT_UIA_ROOT, QT_WINDOW)
    assert bounds == (100, 100, 900, 700)
    assert visible_in(CLOSE_BUTTON, bounds) is True


def test_controls_scrolled_out_of_view_are_still_dropped():
    assert visible_in(SCROLLED_OUT_TAB, walk_bounds(QT_UIA_ROOT, QT_WINDOW)) is False


def test_either_rect_may_be_missing_or_empty():
    assert walk_bounds(QT_UIA_ROOT, None) == QT_UIA_ROOT
    assert walk_bounds(None, QT_WINDOW) == QT_WINDOW
    assert walk_bounds((0, 0, 0, 0), QT_WINDOW) == QT_WINDOW      # an empty rect is ignored
    assert walk_bounds(None, None) is None                        # no bounds: nothing is filtered out
