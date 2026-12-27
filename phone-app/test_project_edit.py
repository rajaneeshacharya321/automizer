"""Run from phone-app/: ..\\pcbridge\\.venv\\Scripts\\python.exe -m pytest -q test_project_edit.py"""
import pathlib
import sys

import pytest

sys.path[:0] = [str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent.parent / "pcbridge")]

import project_edit                     # noqa: E402
from project_edit import board          # noqa: E402


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(board, "ROOT", tmp_path)
    # find_projects() took ROOT as its default when it was defined
    monkeypatch.setattr(board.find_projects, "__defaults__", (tmp_path,))
    return tmp_path


def backlog(root, newline="\r\n"):
    folder = root / "Shop"
    folder.mkdir()
    rows = ["# Backlog", "| ID | Status | Task | Size |", "|---|---|---|---|", "| T-001 | todo | Cart | S |",
            "| T-002 | done | Login | M |", "", "Notes after the table.", ""]
    (folder / "BACKLOG.md").write_bytes(newline.join(rows).encode())
    return folder / "BACKLOG.md"


def test_status_change_touches_one_cell_and_keeps_line_endings(root):
    path = backlog(root)
    before = path.read_bytes()
    project_edit.set_status("Shop", "BACKLOG.md", "T-001", "In progress")
    assert path.read_bytes() == before.replace(b"| T-001 | todo |", b"| T-001 | in progress |")
    assert project_edit.detail("Shop")[0]["group"] == "In progress"


def test_new_task_goes_after_the_last_row_with_the_next_number(root):
    path = backlog(root)
    assert project_edit.add_task("Shop", "  Add | search\nbox ") == "T-003"
    text = path.read_bytes().decode()
    assert "| T-002 | done | Login | M |\r\n| T-003 | todo | Add / search box | - |\r\n\r\nNotes" in text


def test_tick_a_step_only_when_the_label_still_matches(root):
    folder = root / "App"
    folder.mkdir()
    (folder / "PLAN.md").write_bytes("# Plan\n\n- [ ] One\n- [ ] Two\n".encode())
    with pytest.raises(ValueError):
        project_edit.set_step("App", "PLAN.md", 1, "One", True)
    project_edit.set_step("App", "PLAN.md", 1, "Two", True)
    assert (folder / "PLAN.md").read_text() == "# Plan\n\n- [ ] One\n- [x] Two\n"
    assert project_edit.add_task("App", "Three things") == "PLAN.md"
    assert project_edit.detail("App")[0]["steps"][-1] == (False, "Three things")


def test_cannot_reach_outside_the_projects_folder(root):
    backlog(root)
    for project, file in (("..", "BACKLOG.md"), ("Shop\\..\\..", "BACKLOG.md"), ("Shop", "..\\x.md"), ("Shop", "secret.md")):
        with pytest.raises(ValueError):
            project_edit.set_status(project, file, "T-001", "Done")
