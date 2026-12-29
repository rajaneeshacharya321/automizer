"""The owner's lists on the PC, matching the phone app: drag to reorder or regroup, select several,
right-click to edit, re-prioritise, change status or delete."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut, QTextLayout
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QStyle, QStyledItemDelegate, QStyleFactory, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .smooth import Smooth
from .theme import BORDER, HIGH, HOVER, INDENT, INK, LINE, LIST_QSS, MUTED, PICKED, STUCK, SUBTLE, WHITE

ITEM = Qt.UserRole          # a task row's dict
GROUP = Qt.UserRole + 1     # a heading row's group id
SUB = Qt.UserRole + 2       # a row's grey second line
WARN = Qt.UserRole + 3      # true when the second line reports a stuck task
TASK_FLAGS = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled
HEAD_FLAGS = Qt.ItemIsEnabled | Qt.ItemIsDropEnabled
LEVELS = (("high", "High priority"), ("normal", "Normal"), ("low", "Low"))
STATES = (("open", "Open"), ("blocked", "Stuck"), ("done", "Finished"))


class DragDrop:
    """Mixed into a QTreeWidget of headings and task rows. A drop never moves rows by itself: it reports
    `dropped(tasks, group, before, after)` and the owner of the list saves the change and redraws."""
    dropped = None
    dragging = False

    def enable_drag(self):
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setContextMenuPolicy(Qt.CustomContextMenu)

    def picked(self):
        """Selected tasks, in the order they are shown."""
        out = []
        for i in range(self.topLevelItemCount()):
            head = self.topLevelItem(i)
            out += [head.child(j).data(0, ITEM) for j in range(head.childCount()) if head.child(j).isSelected()]
        return out

    def select_rows(self, head):
        for j in range(head.childCount()):
            head.child(j).setSelected(True)

    def selectAll(self):
        """Every task under an open heading. Folded ones are left out, so nothing unseen gets changed."""
        for i in range(self.topLevelItemCount()):
            if self.topLevelItem(i).isExpanded():
                self.select_rows(self.topLevelItem(i))

    def group_menu(self, head):
        """Right-click on a heading."""
        menu = QMenu(self)
        menu.addAction("Select all in this group", lambda: (head.setExpanded(True), self.select_rows(head)))
        menu.addAction("Unselect all", self.clearSelection)
        return menu

    def startDrag(self, actions):
        self.dragging = True
        try:
            super().startDrag(actions)
        finally:
            self.dragging = False

    def drop_place(self, target, below):
        """(group, before row, after row) for a drop on `target`; None where nothing can be dropped."""
        while target is not None and target.parent() is not None and target.data(0, ITEM) is None:
            target = target.parent()                      # an opened task's description box
        if target is None:
            return None
        if target.parent() is None:                       # a heading: the top of that group
            head, at = target, 0
        else:
            head = target.parent()
            at = head.indexOfChild(target) + (1 if below else 0)
        rows = [head.child(j) for j in range(head.childCount())]
        stay = [r for r in rows if not r.isSelected()]
        before = next((r for r in rows[at:] if not r.isSelected()), None)
        after = stay[-1] if before is None and stay else None
        return (head.data(0, GROUP), before.data(0, ITEM) if before else None, after.data(0, ITEM) if after else None)

    def dropEvent(self, event):
        event.setDropAction(Qt.IgnoreAction)              # Qt must not move or remove rows
        event.accept()
        point = event.position().toPoint()
        target = self.itemAt(point)
        below = bool(target) and point.y() > self.visualItemRect(target).center().y()
        place = self.drop_place(target, below)
        tasks = self.picked()
        if place and tasks and self.dropped:
            self.dropped(tasks, *place)


class TextDialog(QDialog):
    """A title, optionally a second text and a priority."""

    def __init__(self, parent, heading, first_label, first="", second_label=None, second="", priority=None):
        super().__init__(parent)
        self.setWindowTitle(heading)
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        self.first = QLineEdit(first)
        self.first.setMaxLength(500)
        form.addRow(first_label, self.first)
        self.second = None
        if second_label:
            self.second = QPlainTextEdit(second)
            form.addRow(second_label, self.second)
        self.priority = None
        if priority:
            self.priority = QComboBox()
            for value, word in LEVELS:
                self.priority.addItem(word, value)
            self.priority.setCurrentIndex(max(0, self.priority.findData(priority)))
            form.addRow("Priority", self.priority)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        save = buttons.button(QDialogButtonBox.Save)
        save.setEnabled(len(first.strip()) >= 3)
        self.first.textChanged.connect(lambda t: save.setEnabled(len(t.strip()) >= 3))
        form.addRow(buttons)

    def values(self):
        return (self.first.text().strip(), self.second.toPlainText().strip()[:2000] if self.second else "",
                self.priority.currentData() if self.priority else "")


def confirm_delete(parent, text):
    return QMessageBox.question(parent, "Delete?", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


class SelectionBar(QWidget):
    """Above a list: how many are selected, Select all, Unselect all, and an Actions menu of what can be done."""

    def __init__(self, tree, menu):
        super().__init__()
        self.tree, self.menu = tree, menu
        self.count = QLabel(objectName="muted")
        self.all = QPushButton("Select all")
        self.none = QPushButton("Unselect")
        self.more = QPushButton("Actions \u25be")
        self.more.setToolTip("Actions for the selected tasks")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.count, 1)
        for button in (self.all, self.none, self.more):
            lay.addWidget(button)
        self.all.clicked.connect(lambda _=False: tree.selectAll())
        self.none.clicked.connect(lambda _=False: tree.clearSelection())
        self.more.clicked.connect(lambda _=False: self.open())
        tree.itemSelectionChanged.connect(self.refresh)
        QShortcut(QKeySequence(Qt.Key_Escape), tree, context=Qt.WidgetShortcut).activated.connect(tree.clearSelection)
        self.refresh()

    def refresh(self):
        n = len(self.tree.picked())
        self.count.setText(f"{n} selected" if n else "")
        self.none.setVisible(bool(n))
        self.more.setVisible(bool(n))

    def open(self):
        if self.tree.picked():
            self.menu().exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))


class RowDelegate(QStyledItemDelegate):
    """One row look for the Projects page and the task queue: a bold title of up to two lines, a grey
    second line, a line under each row, and arrows on headings and on tasks that open."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    @staticmethod
    def fonts(option):
        title, small = QFont(option.font), QFont(option.font)
        title.setPixelSize(15)
        title.setWeight(QFont.Bold)
        small.setPixelSize(12)
        small.setWeight(QFont.Normal)
        return title, small

    @staticmethod
    def lines(title, font, width):
        """The title as at most two lines, the second cut short with an ellipsis."""
        layout = QTextLayout(title, font)
        layout.beginLayout()
        first = layout.createLine()
        first.setLineWidth(width)
        layout.endLayout()
        head = title[:first.textLength()]
        rest = title[first.textLength():].strip()
        out = [head.strip()]
        if rest:
            out.append(QFontMetrics(font).elidedText(rest, Qt.ElideRight, width))
        return out

    def text_width(self):
        indent = self.view.indentation() if isinstance(self.view, QTreeWidget) else 0
        return max(80, self.view.viewport().width() - indent - 40)

    def sizeHint(self, option, index):
        title, small = self.fonts(option)
        height = QFontMetrics(title).lineSpacing()
        if index.data(SUB) is not None:
            rows = len(self.lines(index.data() or "", title, self.text_width()))
            return QSize(self.text_width(), rows * height + QFontMetrics(small).lineSpacing() + 20)
        if index.data(GROUP) is None:      # an opened task's details
            return super().sizeHint(option, index)
        return QSize(self.text_width(), height + 20)

    @staticmethod
    def chevron(painter, centre, open_):
        points = ((-5, -2.5), (0, 2.5), (5, -2.5)) if open_ else ((-2.5, -5), (2.5, 0), (-2.5, 5))
        painter.setPen(QPen(QColor(SUBTLE), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolyline([centre + QPointF(x, y) for x, y in points])

    def paint(self, painter, option, index):
        sub, group = index.data(SUB), index.data(GROUP)
        if sub is None and group is None:
            return super().paint(painter, option, index)
        rect = option.rect
        title, small = self.fonts(option)
        height = QFontMetrics(title).lineSpacing()
        open_ = bool(option.state & QStyle.State_Open)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(rect, QColor(WHITE))
        selected = sub is not None and option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(PICKED if selected else HOVER))
            painter.drawRoundedRect(rect.adjusted(0, 0, 0, -1), 8, 8)
        painter.setFont(title)
        if sub is None:
            brush = index.data(Qt.ForegroundRole)
            self.chevron(painter, QPointF(rect.left() + 12, rect.center().y()), open_)
            painter.setPen(brush.color() if brush else QColor(INK))
            painter.drawText(rect.adjusted(28, 0, 0, 0), Qt.AlignVCenter, index.data())
        else:
            x, y, width = rect.left() + 10, rect.top() + 9, rect.width() - 40
            rows = self.lines(index.data() or "", title, width)
            painter.setPen(QColor(INK))
            for n, row in enumerate(rows):
                painter.drawText(QRect(x, y + n * height, width + 4, height), Qt.AlignLeft | Qt.AlignVCenter, row)
            if index.data(ITEM) is not None:      # a task opens; a project name does not
                end = x + QFontMetrics(title).horizontalAdvance(rows[-1])      # the arrow follows the title
                self.chevron(painter, QPointF(min(end + 14, rect.right() - 12), y + (len(rows) - 0.5) * height), open_)
            painter.setFont(small)
            painter.setPen(QColor(STUCK if index.data(WARN) else MUTED))
            painter.drawText(QRect(x, y + len(rows) * height, width, QFontMetrics(small).lineSpacing()), Qt.AlignLeft,
                             QFontMetrics(small).elidedText(sub, Qt.ElideRight, width))
        painter.setPen(QPen(QColor(LINE), 1))
        painter.drawLine(rect.left() + 6, rect.bottom(), rect.right() - 6, rect.bottom())
        painter.restore()


class ListTree(DragDrop, QTreeWidget):
    """The grouped list itself: headings that fold and tasks that open on one click."""

    def __init__(self):
        super().__init__()
        self.fusion = QStyleFactory.create("Fusion")    # no Windows 11 mark beside a selected row
        self.setStyle(self.fusion)
        self.setStyleSheet(LIST_QSS)
        self.setItemDelegate(RowDelegate(self))
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(INDENT)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setExpandsOnDoubleClick(False)          # one click opens a task; a double click must not undo it
        self.setMouseTracking(True)
        self.opened = set()                          # the opened tasks, kept across redraws
        self.folded = set()                          # headings the owner closed
        self.itemClicked.connect(self.toggle)
        self.itemExpanded.connect(self.was_opened)
        self.itemCollapsed.connect(self.was_closed)
        Smooth(self)

    @staticmethod
    def row_id(task):
        return task.get("file"), task.get("id") or task.get("title")

    def toggle(self, item, _=0):
        picking = QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier)
        if item.data(0, GROUP) is not None or (item.data(0, ITEM) and not picking):    # Ctrl or Shift only select
            item.setExpanded(not item.isExpanded())

    def was_opened(self, item):
        if item.data(0, GROUP) is not None:
            self.folded.discard(item.data(0, GROUP))
        elif item.data(0, ITEM):
            self.opened.add(self.row_id(item.data(0, ITEM)))
            self.fit(item)

    def was_closed(self, item):
        if item.data(0, GROUP) is not None:
            self.folded.add(item.data(0, GROUP))
        elif item.data(0, ITEM):
            self.opened.discard(self.row_id(item.data(0, ITEM)))

    def fit(self, item):
        """Size an opened task's details to their wrapped text."""
        body = item.child(0)
        box = self.itemWidget(body, 0) if body else None
        if box:
            box.ensurePolished()
            width = max(80, self.viewport().width() - 2 * self.indentation() - 4)
            body.setSizeHint(0, QSize(width, box.heightForWidth(width) + 12))
            self.scheduleDelayedItemsLayout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for i in range(self.topLevelItemCount()):
            head = self.topLevelItem(i)
            for j in range(head.childCount()):
                if head.child(j).isExpanded():
                    self.fit(head.child(j))
        self.scheduleDelayedItemsLayout()

    def drawRow(self, painter, option, index):
        if index.parent().parent().isValid():    # details row: no hover or selection behind the box
            painter.fillRect(option.rect, QColor(WHITE))
            return
        option.showDecorationSelected = False
        super().drawRow(painter, option, index)

    def drawBranches(self, painter, rect, index):
        painter.fillRect(rect, QColor(WHITE))    # the indent stays, never highlighted


class TaskQueue(QWidget):
    """The agents' shared queue, grouped by priority. `send` takes a message for the PC server."""

    def __init__(self, send):
        super().__init__()
        self.send = send
        self.tasks = []
        self._shown = None
        self.which = QComboBox()
        self.which.addItems(["To do", "Finished"])
        self.mine = QCheckBox("Added by me")
        self.tree = ListTree()
        self.tree.enable_drag()
        self.tree.dropped = self.place
        hint = QLabel("Drag to reorder or change priority. Right-click for more.", objectName="muted")
        hint.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.which)
        top.addWidget(self.mine)
        top.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        self.bar = SelectionBar(self.tree, self.actions_menu)
        lay.addWidget(self.bar)
        lay.addWidget(self.tree, 1)
        lay.addWidget(hint)
        self.which.currentIndexChanged.connect(lambda _: self.redraw())
        self.mine.toggled.connect(lambda _: self.redraw())
        self.tree.customContextMenuRequested.connect(self.menu)
        self.tree.itemDoubleClicked.connect(lambda item, _: item.data(0, ITEM) and self.edit(item.data(0, ITEM)))
        QShortcut(QKeySequence.Delete, self.tree, context=Qt.WidgetShortcut).activated.connect(self.delete)

    def set_tasks(self, tasks):
        self.tasks = list(tasks)
        if not self.tree.dragging:      # redrawing under a drag would drop the rows being held
            self.redraw()

    def redraw(self):
        finished = self.which.currentIndex() == 1
        shown = [t for t in self.tasks if (t.get("status") == "done") == finished
                 and (not self.mine.isChecked() or t.get("created_by") == "You")]
        if finished:
            shown.sort(key=lambda t: -(t.get("updated_at") or 0))
            groups = (("done", "Recently finished"),)
        else:
            shown.sort(key=lambda t: t.get("order") or t.get("created_at") or 0)
            groups = LEVELS
        state = repr((groups, shown))
        if state == self._shown:        # nothing changed: keep the selection and scroll as they are
            return
        self._shown = state
        selected = {t["id"] for t in self.tree.picked()}
        place = self.tree.verticalScrollBar().value()
        self.tree.clear()
        self.tree.setDragEnabled(not finished)
        for level, word in groups:
            rows = [t for t in shown if finished or (t.get("priority") or "normal") == level]
            head = QTreeWidgetItem([f"{word}  \u00b7  {len(rows)}"])
            head.setData(0, GROUP, level)
            head.setFlags(HEAD_FLAGS)
            head.setForeground(0, QColor({"high": HIGH, "low": MUTED}.get(level, INK)))
            self.tree.addTopLevelItem(head)
            for task in rows:
                who = task.get("assignee") or "unclaimed"
                status = str(task.get("status", "open")).replace("_", " ").capitalize()
                row = QTreeWidgetItem(head, [task.get("title", "")])
                row.setData(0, SUB, f"{status} \u00b7 {who}")
                row.setData(0, WARN, task.get("status") == "blocked")
                row.setData(0, ITEM, task)
                row.setFlags(TASK_FLAGS)
                notes = "".join("\n- " + str(n.get("note", "")) for n in (task.get("notes") or [])[-3:])
                row.setToolTip(0, f"{task['id']}\n{task.get('details') or 'No details'}{notes}")
                row.setSelected(task["id"] in selected)
                body = QTreeWidgetItem(row)
                body.setFlags(Qt.ItemIsEnabled)
                details = QLabel("\n".join([task.get("title", ""), "", task.get("details") or "No details"]) + notes)
                details.setTextFormat(Qt.PlainText)
                details.setWordWrap(True)
                details.setAlignment(Qt.AlignTop)
                details.setObjectName("body")
                self.tree.setItemWidget(body, 0, details)
                if self.tree.row_id(task) in self.tree.opened:
                    row.setExpanded(True)
            head.setExpanded(level not in self.tree.folded)
        self.tree.verticalScrollBar().setValue(place)
        self.bar.refresh()

    def change(self, op, ids, **fields):
        self.send({"type": "chat_task_edit", "op": op, "ids": ids, **fields})

    def place(self, tasks, group, before, after):
        if self.which.currentIndex() == 1:
            return
        for task in tasks:      # one at a time, each in front of the same row, so they keep their order
            self.change("place", [task["id"]], priority=group, before=before["id"] if before else "")

    def edit(self, task):
        dialog = TextDialog(self, "Edit task", "Title", task.get("title", ""), "Details", task.get("details") or "")
        if dialog.exec():
            title, details, _ = dialog.values()
            self.change("edit", [task["id"]], title=title[:160], details=details)

    def delete(self):
        tasks = self.tree.picked()
        if not tasks:
            return
        what = f"\u201c{tasks[0]['title']}\u201d is" if len(tasks) == 1 else f"{len(tasks)} tasks are"
        if confirm_delete(self, f"{what} removed from the queue. A copy is kept on the PC."):
            self.change("delete", [t["id"] for t in tasks])

    def menu(self, point):
        item = self.tree.itemAt(point)
        if not item:
            return
        if not item.data(0, ITEM):
            if item.parent():       # an opened task's details
                return
            self.tree.group_menu(item).exec(self.tree.viewport().mapToGlobal(point))
            return
        if not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
        self.actions_menu().exec(self.tree.viewport().mapToGlobal(point))

    def actions_menu(self):
        tasks = self.tree.picked()
        ids = [t["id"] for t in tasks]
        menu = QMenu(self)
        if len(tasks) == 1:
            menu.addAction("Edit\u2026", lambda: self.edit(tasks[0]))
        if self.which.currentIndex() == 1:
            menu.addAction("Reopen", lambda: self.change("edit", ids, status="open"))
        else:
            for title, options, field in (("Priority", LEVELS, "priority"), ("Status", STATES, "status")):
                sub = menu.addMenu(title)
                for value, word in options:
                    sub.addAction(word, lambda f=field, v=value: self.change("edit", ids, **{f: v}))
        menu.addAction("Delete\u2026", self.delete)
        return menu
