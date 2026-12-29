"""Projects page: one coloured bar per project, tasks grouped by status, details on click."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QMessageBox, QPushButton, QStyleFactory, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget, QApplication)

from .owner_lists import GROUP, HEAD_FLAGS, TASK_FLAGS, DragDrop, SelectionBar, TextDialog, confirm_delete
from .project_picture import LOOK
from .projects import GROUPS, WAITS, find_projects
from .smooth import Smooth

COLORS = {"Done": "#1f8a5b", "In review": "#7a5af5", "In progress": "#2457d6", "Blocked": "#d64545",
          "Not started": "#c3cad6", "At launch": "#0e7490", "Progress not recorded": "#e3e7ee"}
ORDER = ("Done", "In review", "In progress", "Blocked", "Not started", "At launch", "Progress not recorded")


class StackBar(QWidget):
    def __init__(self):
        super().__init__()
        self.counts = {}
        self.setFixedHeight(14)

    def paintEvent(self, _):
        total = sum(self.counts.values())
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(self.rect(), 7, 7)
        p.setClipPath(clip)
        p.fillRect(self.rect(), QColor(COLORS["Progress not recorded"]))
        seen = 0
        for group in ORDER:
            n = self.counts.get(group, 0)
            if n:
                x, end = self.width() * seen // total, self.width() * (seen + n) // total
                p.fillRect(x, 0, end - x, self.height(), QColor(COLORS[group]))
                seen += n


STATUSES = ("Not started", "In progress", "In review", "Blocked", "At launch", "Done")
WAIT_WORDS = (("you", "Waiting on me"), ("live", "Needs the live site"), ("polish", "Polish for later"))


def project_edit():
    """The phone app's careful one-line edits of the plan files, so both apps change them the same way."""
    path = Path(__file__).resolve().parents[3] / "phone-app" / "project_edit.py"
    spec = importlib.util.spec_from_file_location("automizer_project_edit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Tree(DragDrop, QTreeWidget):
    def __init__(self):
        super().__init__()
        self.setExpandsOnDoubleClick(False)    # one click opens a task; a double click must not undo it
        self.itemExpanded.connect(self.fit)
        self.itemClicked.connect(self.toggle)

    def toggle(self, item, _=0):
        # Ctrl or Shift clicks only select.
        if item.data(0, Qt.UserRole) and not QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            item.setExpanded(not item.isExpanded())

    def fit(self, item):
        """Size an open task's description box to its wrapped text."""
        body = item.child(0) if item.data(0, Qt.UserRole) else None
        box = self.itemWidget(body, 0) if body else None
        if box:
            box.ensurePolished()
            width = self.viewport().width() - 3 * self.indentation() - 20
            body.setSizeHint(0, QSize(width, box.heightForWidth(width) + 18))
            self.scheduleDelayedItemsLayout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for i in range(self.topLevelItemCount()):
            head = self.topLevelItem(i)
            for j in range(head.childCount()):
                if head.child(j).isExpanded():
                    self.fit(head.child(j))

    def drawRow(self, painter, option, index):
        if index.parent().parent().isValid():    # description row: no hover or selection behind the box
            painter.fillRect(option.rect, QColor("white"))
            return
        super().drawRow(painter, option, index)
        if not (index.parent().isValid() and self.model().hasChildren(index)):
            return
        row = self.visualRect(index)
        x = min(row.left() + 26 + self.fontMetrics().horizontalAdvance(index.data()), row.right() - 14)
        self.chevron(painter, QPointF(x, row.center().y()), self.isExpanded(index), "#475467")

    def chevron(self, painter, centre, open_, color):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        shape = ((-5, -2.5), (0, 2.5), (5, -2.5)) if open_ else ((-2.5, -5), (2.5, 0), (-2.5, 5))
        painter.drawPolyline([centre + QPointF(x, y) for x, y in shape])
        painter.restore()

    def drawBranches(self, painter, rect, index):
        painter.fillRect(rect, QColor("white"))    # every row: hover and selection never colour the indent
        if index.parent().isValid() or not self.model().hasChildren(index):
            return
        # Draw the arrow here: the style drops it when the row is hovered.
        self.chevron(painter, QPointF(rect.center()), self.isExpanded(index), "#475467")


class ProjectsView(QWidget):
    def __init__(self, owner=None):
        super().__init__()
        self.owner = owner    # the tray app; without it the task buttons are left out
        self.projects = {}
        self.names = QListWidget()
        self.names.setFixedWidth(210)
        self.names.setStyleSheet("QListWidget::item:hover{background:#f1f5fd}"
                                 "QListWidget::item:selected{background:#dfe9fd;color:#17212f}")
        refresh = QPushButton("Refresh")
        self.search = QLineEdit(placeholderText="Search tasks", clearButtonEnabled=True)
        left = QVBoxLayout()
        left.addWidget(self.names)
        left.addWidget(refresh)
        self.title = QLabel(objectName="title")
        self.summary = QLabel(objectName="muted")
        self.summary.setWordWrap(True)
        self.bar = StackBar()
        self.tree = Tree()
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setStyleSheet("QTreeWidget{background:white;alternate-background-color:#f1f4f9;font-size:15px;font-weight:600;color:#17212f}"
                                "QTreeWidget{show-decoration-selected:0}"
                                "QTreeWidget::item{padding:9px 10px;border-radius:6px;border-bottom:1px solid #e3e8f0}"
                                "QTreeWidget::item:hover{background:#f1f5fd}"
                                "QTreeWidget::item:selected{background:#dfe9fd;color:#17212f}")
        self.detail = QLabel(objectName="detail")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setMinimumHeight(90)
        self.detail.setAlignment(Qt.AlignTop)
        self.counts = QLabel()
        self.counts.setTextFormat(Qt.RichText)
        right = QVBoxLayout()
        self.selection = SelectionBar(self.tree, self.actions_menu)
        for widget in (self.title, self.counts, self.bar, self.search, self.selection, self.tree, self.detail):
            right.addWidget(widget, 1 if widget is self.tree else 0)
        Smooth(self.tree)
        self.tree_style = QStyleFactory.create("Fusion")  # no Windows 11 marks beside the selected row
        self.tree.setStyle(self.tree_style)
        Smooth(self.names)
        row = QHBoxLayout(self)
        row.addLayout(left)
        row.addLayout(right, 1)
        self.names.currentTextChanged.connect(self.show_project)
        self.tree.currentItemChanged.connect(self.show_task)
        refresh.clicked.connect(self.reload)
        self.search.textChanged.connect(lambda _: self.fill())
        self.tree.enable_drag()
        self.tree.dropped = self.move_tasks
        self.tree.customContextMenuRequested.connect(self.menu)
        for key, action in ((QKeySequence.Delete, self.delete), (QKeySequence(Qt.Key_F2), self.rename)):
            QShortcut(key, self.tree, context=Qt.WidgetShortcut).activated.connect(action)

    def reload(self):
        current = self.names.currentItem().text() if self.names.currentItem() else "CMAT"
        self.projects = find_projects()
        self.names.clear()
        self.names.addItems(list(self.projects))
        match = self.names.findItems(current, Qt.MatchExactly)
        if self.projects:
            self.names.setCurrentItem(match[0] if match else self.names.item(0))

    def show_project(self, name):
        if not name:
            return
        tasks = self.projects[name]
        groups = {g: [t for t in tasks if t["group"] == g] for g in GROUPS}
        self.title.setText(name)
        self.bar.counts = {g: len(v) for g, v in groups.items()}
        self.bar.update()
        cells = [("All tasks", "#17212f", len(tasks))] + [
            (LOOK[g][0], "#475467" if g == "Not started" else LOOK[g][1], len(groups[g]))
            for g in LOOK if g != "Progress not recorded" or groups[g]]
        self.counts.setText('<table width="100%" cellpadding="6"><tr>' + "".join(
            f'<td align="center"><span style="font-size:30px;font-weight:700;color:{c}">{n}</span>'
            f'<br><span style="color:{c}">{name}</span></td>' for name, c, n in cells) + "</tr></table>")
        self.detail.setText("Click a task to see what it is. Drag to move it, right-click to change it.")
        self.fill()

    def fill(self):
        """The task list alone, so searching and editing keep headings folded as they were."""
        if not self.names.currentItem():
            return
        name = self.names.currentItem().text()
        term = self.search.text().strip().lower()
        tasks = [t for t in self.projects.get(name, [])
                 if not term or term in f"{t.get('id', '')} {t.get('heading', '')} {t['title']}".lower()]
        groups = {g: [t for t in tasks if t["group"] == g] for g in GROUPS}
        folded = {}
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            folded[head.data(0, GROUP)] = not head.isExpanded()
        place = self.tree.verticalScrollBar().value()
        self.tree.clear()
        for group, items in groups.items():
            if not items:
                continue
            head = QTreeWidgetItem([f"{LOOK[group][0]}  ({len(items)})"])
            head.setForeground(0, QColor("#17212f" if "not" in group.lower() else COLORS[group]))
            head.setData(0, GROUP, group)
            head.setFlags(HEAD_FLAGS)
            self.tree.addTopLevelItem(head)
            for task in items:
                steps = f"   {task['done']} of {len(task['steps'])}" if task["steps"] else ""
                tag = f"{WAITS[task['wait']]}  ·  " if "wait" in task else ""
                item = QTreeWidgetItem([tag + (task.get("heading") or task["title"]) + steps])
                item.setToolTip(0, task["title"])
                item.setData(0, Qt.UserRole, task)
                item.setFlags(TASK_FLAGS)
                head.addChild(item)
                body = QTreeWidgetItem(item)
                body.setFlags(Qt.ItemIsEnabled)
                self.tree.setItemWidget(body, 0, self.task_box(name, task))
            head.setExpanded(bool(term) or not folded.get(group, group == "Done"))
        self.tree.verticalScrollBar().setValue(place)
        self.selection.refresh()

    def current(self):
        return self.names.currentItem().text()

    def apply(self, op, tasks, **fields):
        """Save one change to the plan files and redraw."""
        try:
            project_edit().edit(self.current(), {"op": op, "items": [{"file": t["file"], "id": t.get("id", "")} for t in tasks], **fields})
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Projects", str(exc))
        self.projects = find_projects()
        self.show_project(self.current())

    def move_tasks(self, tasks, group, before, after):
        for task in tasks:    # each goes in front of the same row, so they keep their order
            near = {k: (n.get("id", "") if n and n["file"] == task["file"] else "") for k, n in (("before", before), ("after", after))}
            changed = group != task["group"]
            if not changed and (task["file"] != "BACKLOG.md" or not any(near.values())):
                continue
            self.apply("move", [task], group=group if changed else "", **near)
            if not before:
                after = task    # dropped at the end: the next one follows this one

    def delete(self):
        tasks = self.tree.picked()
        if not tasks:
            return
        what = f"\u201c{self.label_of(tasks[0])}\u201d is" if len(tasks) == 1 else f"{len(tasks)} tasks are"
        whole = " A task that is its own plan file takes the whole file with it." if any(t["file"] != "BACKLOG.md" for t in tasks) else ""
        if confirm_delete(self, f"{what} removed from the project.{whole} A copy is kept in .automizer\\trash."):
            self.apply("delete", tasks)

    def rename(self):
        tasks = self.tree.picked()
        if len(tasks) != 1:
            return
        task = tasks[0]
        short = task.get("heading")
        dialog = TextDialog(self, "Edit task", "Short name" if short else "Task", short or task["title"],
                            "Task" if short else None, task["title"])
        if dialog.exec():
            first, second, _ = dialog.values()
            self.apply("title", tasks, title=(second if short else first), heading=first if short else "")

    def menu(self, point):
        item = self.tree.itemAt(point)
        if not item or not item.flags() & Qt.ItemIsDropEnabled:    # not on an opened task's description
            return
        if not item.data(0, Qt.UserRole):
            self.tree.group_menu(item).exec(self.tree.viewport().mapToGlobal(point))
            return
        if not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
        self.actions_menu().exec(self.tree.viewport().mapToGlobal(point))

    def actions_menu(self):
        tasks = self.tree.picked()
        menu = QMenu(self)
        if len(tasks) == 1:
            menu.addAction("Edit\u2026", self.rename)
        status = menu.addMenu("Status")
        for group in STATUSES:
            if group != "At launch":
                status.addAction(LOOK[group][0], lambda g=group: self.apply("status", tasks, group=g))
                continue
            later = status.addMenu(LOOK[group][0])
            for wait, word in WAIT_WORDS:
                later.addAction(word, lambda w=wait: self.apply("status", tasks, group="At launch", wait=w))
        menu.addAction("Delete\u2026", self.delete)
        return menu

    def task_box(self, project, task):
        """What an opened task shows: its description, then the buttons that hand it to an agent."""
        text = QLabel(self.body_text(task))
        text.setTextFormat(Qt.PlainText)
        text.setWordWrap(True)
        text.setAlignment(Qt.AlignTop)
        text.setStyleSheet("QLabel{background:#f4f6fa;border:1px solid #dbe2ec;border-radius:8px;"
                           "padding:10px 12px;font-size:14px;font-weight:400;color:#17212f}")
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(text)
        if getattr(self.owner, "chat_view", None):
            give = QPushButton("Give to agent", objectName="primary")
            queue = QPushButton("Add to queue")
            give.clicked.connect(lambda _=False: self.give(project, task))
            queue.clicked.connect(lambda _=False, button=queue: self.queue(project, task, button))
            row = QHBoxLayout()
            row.addWidget(give)
            row.addWidget(queue)
            row.addStretch(1)
            lay.addLayout(row)
        return box

    @staticmethod
    def label_of(task):
        return f"{task['id']} {task['title']}" if task.get("id") else task["title"]

    def give(self, project, task):
        # Same wording as the phone app's "Give to agent"; {agent} becomes each chosen agent's name.
        self.owner.chat_view().give_to_agent(
            f"{{agent}}, in the project \u201c{project}\u201d please take this task: {self.label_of(task)} "
            f"(file {task['file']}). Log in to Automizer as {{agent}} and update the project files as you go.")

    def queue(self, project, task, button):
        if self.owner.chat_view().add_to_queue(f"{project}: {self.label_of(task)}"[:160], f"File: {task['file']}"):
            button.setText("Added to queue")
            button.setEnabled(False)

    def show_task(self, item, _=None):
        task = item.data(0, Qt.UserRole) if item else None
        if task:
            self.describe(task)

    def describe(self, task):
        lines = [task.get("heading") or task["title"], "Right now: " + LOOK[task["group"]][0]]
        if task.get("heading"):
            lines.append("")
        self.detail.setText("\n".join(lines + [self.body_text(task)]))

    def body_text(self, task):
        lines = ["Full description: " + task["title"]]
        if task.get("why"):
            lines.append("It counts as finished when: " + task["why"])
        lines += [("Done: " if d else "To do: ") + label for d, label in task["steps"][:8]]
        return "\n".join(lines)
