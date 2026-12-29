"""The PC's queue and project lists save the same changes the phone app does."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from pcbridge.overlay import projects, projects_view
from pcbridge.overlay.owner_lists import TaskQueue


def app():
    return QApplication.instance() or QApplication([])


def queue_task(n, priority):
    return {"id": f"t{n}", "title": f"Task {n}", "priority": priority, "status": "open", "order": n}


def test_queue_groups_and_drop():
    app()
    sent = []
    queue = TaskQueue(sent.append)
    queue.set_tasks([queue_task(1, "normal"), queue_task(2, "high"), queue_task(3, "normal")])
    heads = [queue.tree.topLevelItem(i) for i in range(queue.tree.topLevelItemCount())]
    assert [h.childCount() for h in heads] == [1, 2, 0]
    heads[0].child(0).setSelected(True)                 # drag t2 above t3
    group, before, after = queue.tree.drop_place(heads[1].child(1), False)
    queue.place(queue.tree.picked(), group, before, after)
    assert sent == [{"type": "chat_task_edit", "op": "place", "ids": ["t2"], "priority": "normal", "before": "t3"}]


def test_project_drag_and_status(tmp_path, monkeypatch):
    app()
    plan = tmp_path / "Shop" / "BACKLOG.md"
    plan.parent.mkdir()
    plan.write_text("| T-001 | todo | One | S | - | x |\n| T-002 | todo | Two | S | - | x |\n", encoding="utf-8")
    monkeypatch.setattr(projects, "ROOT", tmp_path)
    monkeypatch.setattr(projects_view, "find_projects", lambda: projects.find_projects(tmp_path))
    view = projects_view.ProjectsView()
    view.reload()

    def rows():
        tree = view.tree
        return [tree.topLevelItem(i).child(j).data(0, 0x100)["id"] for i in range(tree.topLevelItemCount())
                for j in range(tree.topLevelItem(i).childCount())]

    head = view.tree.topLevelItem(0)
    head.child(1).setSelected(True)                     # drag T-002 to the top
    view.move_tasks(view.tree.picked(), *view.tree.drop_place(head.child(0), False))
    assert rows() == ["T-002", "T-001"]
    view.apply("status", [view.tree.topLevelItem(0).child(0).data(0, 0x100)], group="Done")
    assert "| T-002 | done |" in plan.read_text(encoding="utf-8")


def test_selection_bar():
    app()
    queue = TaskQueue(lambda _: None)
    queue.set_tasks([queue_task(1, "normal"), queue_task(2, "high")])
    bar = queue.bar
    assert bar.more.isHidden() and bar.none.isHidden()
    bar.all.click()
    assert bar.count.text() == "2 selected" and not bar.more.isHidden()
    assert any("Delete" in a.text() for a in queue.actions_menu().actions())
    bar.none.click()
    assert not queue.tree.picked() and bar.more.isHidden()
    queue.tree.topLevelItem(0).setExpanded(False)       # folded tasks are not selected
    bar.all.click()
    assert [t["id"] for t in queue.tree.picked()] == ["t1"]

def test_both_lists_paint_alike(tmp_path, monkeypatch, capfd):
    a = app()
    plan = tmp_path / "Shop" / "BACKLOG.md"
    plan.parent.mkdir()
    plan.write_text("| T-001 | todo | One | S | - | x |\n", encoding="utf-8")
    monkeypatch.setattr(projects_view, "find_projects", lambda: projects.find_projects(tmp_path))
    view = projects_view.ProjectsView()
    view.reload()
    queue = TaskQueue(lambda _: None)
    queue.set_tasks([queue_task(1, "high")])
    assert view.tree.indentation() == queue.tree.indentation()
    assert type(view.tree) is type(queue.tree)
    for widget in (view, queue):
        widget.resize(700, 500)
        widget.show()
    a.processEvents()
    view.grab()
    queue.grab()
    assert "Error calling Python override" not in capfd.readouterr().err

    row = view.tree.topLevelItem(0).child(0)
    view.tree.toggle(row)
    view.fill()                                         # a redraw keeps the opened task open
    assert view.tree.topLevelItem(0).child(0).isExpanded()


def test_selected_row_leaves_the_indent_plain():
    a = app()
    queue = TaskQueue(lambda _: None)
    queue.set_tasks([queue_task(1, "high")])
    queue.resize(360, 300)
    row = queue.tree.topLevelItem(0).child(0)
    row.setSelected(True)
    queue.show()
    a.processEvents()
    rect = queue.tree.visualItemRect(row)
    image = queue.tree.viewport().grab().toImage()
    base = "#ffffff"
    assert rect.left() > 2
    assert {image.pixelColor(x, rect.center().y()).name() for x in range(rect.left() - 1)} == {base}


def test_task_opens_and_stays_open():
    a = app()
    queue = TaskQueue(lambda _: None)
    queue.set_tasks([queue_task(1, "high")])
    queue.resize(360, 300)
    queue.show()
    a.processEvents()
    queue.tree.toggle(queue.tree.topLevelItem(0).child(0))
    queue.set_tasks([queue_task(1, "high"), queue_task(2, "low")])       # a refresh keeps it open
    row = queue.tree.topLevelItem(0).child(0)
    assert row.isExpanded() and row.childCount() == 1
    assert [t["id"] for t in queue.tree.picked()] == []
    queue.tree.selectAll()
    assert len(queue.tree.picked()) == 2
    queue.tree.viewport().grab()
