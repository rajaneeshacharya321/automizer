"""Delete, rename, drag and "saved for launch" for project tasks, and the owner's queue edits.
Run from phone-app/: ..\\pcbridge\\.venv\\Scripts\\python.exe -m pytest -q test_task_edit.py"""
import pytest

from test_project_edit import backlog, root   # noqa: F401  (first: it puts pcbridge on the path; root is a fixture)

import project_edit                           # noqa: E402
from project_edit import board                # noqa: E402
from pcbridge.agents import AgentError, AgentHub   # noqa: E402


@pytest.fixture
def shop(root, monkeypatch):                  # noqa: F811
    monkeypatch.setattr(board, "__file__", str(root / "projects.py"))   # later_*.txt lives beside it
    monkeypatch.setattr(project_edit, "TRASH", root / "trash")
    return backlog(root)


def groups():
    return {t["id"]: t["group"] for t in project_edit.detail("Shop")}


def test_saved_for_launch_and_back(shop):
    project_edit.set_status("Shop", "BACKLOG.md", "T-002", "At launch", "you")
    assert groups()["T-002"] == "At launch"
    assert project_edit.detail("Shop")[-1]["wait"] == "you" or project_edit.detail("Shop")[0]["wait"] == "you"
    project_edit.set_status("Shop", "BACKLOG.md", "T-002", "Done")
    assert groups()["T-002"] == "Done"


def test_drag_moves_one_row(shop):
    before = shop.read_bytes()
    project_edit.move_row("Shop", "BACKLOG.md", "T-002", before="T-001")
    assert [t["id"] for t in project_edit.detail("Shop")] == ["T-002", "T-001"]
    project_edit.move_row("Shop", "BACKLOG.md", "T-002", after="T-001")
    assert shop.read_bytes() == before


def test_delete_keeps_a_copy(shop, root):     # noqa: F811
    project_edit.edit("Shop", {"op": "delete", "items": [{"file": "BACKLOG.md", "id": "T-001"}]})
    assert [t["id"] for t in project_edit.detail("Shop")] == ["T-002"]
    assert "Cart" in next((root / "trash").iterdir()).read_text()


def test_rename_changes_only_the_task_cell(shop):
    before = shop.read_bytes()
    project_edit.retitle("Shop", "BACKLOG.md", "T-001", "Basket | page")
    assert shop.read_bytes() == before.replace(b"| Cart |", b"| Basket / page |")


def test_owner_places_edits_and_deletes_queue_tasks(tmp_path):
    hub = AgentHub(tmp_path)
    a, b, c = (hub.owner_add_task(name)["id"] for name in ("First", "Second", "Third"))
    hub.owner_place_task(c, "normal", a)
    assert [t["id"] for t in hub.list_tasks(owner=True)] == [c, a, b]
    hub.owner_place_task(b, "high")
    assert hub.list_tasks(owner=True)[0]["id"] == b
    hub.owner_edit_tasks([a], title="Renamed", details="More")
    hub.owner_edit_tasks([a, c], priority="low")
    assert {t["id"]: t["priority"] for t in hub.list_tasks(owner=True)} == {a: "low", b: "high", c: "low"}
    hub.owner_delete_tasks([a, c])
    assert [t["id"] for t in hub.list_tasks(owner=True)] == [b]
    assert "Renamed" in (hub.tasks_path.with_name("tasks_deleted.json")).read_text()
    with pytest.raises(AgentError):
        hub.owner_delete_tasks([a])
