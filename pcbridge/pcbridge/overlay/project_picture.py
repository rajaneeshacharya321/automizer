"""The project drawn as a building: one brick per task, finished work at the bottom."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

# group -> (plain name, colour, mark), bottom of the building first
LOOK = {"Done": ("Finished", "#1f8a5b", "✓"),
        "In review": ("Being checked", "#7a5af5", "?"),
        "In progress": ("Being worked on", "#2457d6", "⚒"),
        "Blocked": ("Stuck", "#d64545", "!"),
        "Not started": ("Not started yet", "#c3cad6", ""),
        "At launch": ("Saved for launch", "#0e7490", "»"),
        "Progress not recorded": ("No progress written down", "#e3e7ee", "")}


def headline(tasks: list[dict]) -> str:
    total = len(tasks)
    count = {g: sum(t["group"] == g for t in tasks) for g in LOOK}
    if not total:
        return "No tasks yet."
    if count["Progress not recorded"] == total:
        return "Nobody has written down progress for this project yet."
    share = count["Done"] * 100 // total
    text = f"{share}% finished: {count['Done']} of {total} tasks."
    extra = [f"{count[g]} {LOOK[g][0].lower()}" for g in list(LOOK)[1:] if count[g]]
    return text + ("  The rest: " + ", ".join(extra) + "." if extra else "")


class Building(QWidget):
    picked = Signal(dict)

    def __init__(self):
        super().__init__()
        self.tasks, self.bricks = [], []
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def set_tasks(self, tasks):
        order = list(LOOK)
        self.tasks = sorted(tasks, key=lambda t: order.index(t["group"]))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.bricks = []
        n = len(self.tasks)
        if not n:
            return
        width, height = self.width() - 90, self.height() - 70
        # widest brick size that still lets every task fit
        size = 40
        while size > 8 and (width // (size * 3 // 2)) * (height // size) < n:
            size -= 1
        bw, bh = size * 3 // 2, size
        cols = max(1, min(width // bw, max(6, round((n * 1.2) ** 0.5))))
        while -(-n // cols) * bh > height and (cols + 1) * bw <= width:
            cols += 1
        rows = -(-n // cols)
        left, ground = (self.width() - cols * bw) / 2, self.height() - 14
        font = p.font()
        font.setPixelSize(max(8, bh // 2))
        p.setFont(font)
        for i, task in enumerate(self.tasks):
            row, col = divmod(i, cols)
            rect = QRectF(left + col * bw + 1, ground - (row + 1) * bh + 1, bw - 2, bh - 2)
            _, colour, mark = LOOK[task["group"]]
            waiting = task["group"] in ("Not started", "Progress not recorded")
            p.setPen(QPen(QColor("#98a2b3"), 1, Qt.DashLine) if waiting else Qt.NoPen)
            p.setBrush(Qt.NoBrush if waiting else QColor(colour))
            p.drawRoundedRect(rect, 3, 3)
            p.setPen(QColor("white"))
            p.drawText(rect, Qt.AlignCenter, mark)
            self.bricks.append((rect, task))
        # roof: solid only when everything is finished
        top = ground - rows * bh - 4
        done = all(t["group"] == "Done" for t in self.tasks)
        p.setPen(QPen(QColor("#1f8a5b" if done else "#98a2b3"), 2, Qt.SolidLine if done else Qt.DashLine))
        p.setBrush(QColor("#1f8a5b") if done else Qt.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(left - 8, top), QPointF(left + cols * bw / 2, top - 34),
                                 QPointF(left + cols * bw + 8, top)]))
        p.setPen(QPen(QColor("#17212f"), 2))
        p.drawLine(QPointF(10, ground), QPointF(self.width() - 10, ground))
        if any(t["group"] == "In progress" for t in self.tasks):
            x = max(22.0, left - 26)        # a builder, only while something is being worked on
            p.setBrush(QColor("#f2b134"))
            p.drawEllipse(QPointF(x, ground - 34), 7, 7)
            for a, b in (((0, -27), (0, -13)), ((0, -13), (-7, 0)), ((0, -13), (7, 0)),
                         ((0, -23), (-8, -16)), ((0, -23), (12, -28))):
                p.drawLine(QPointF(x + a[0], ground + a[1]), QPointF(x + b[0], ground + b[1]))

    def _at(self, pos):
        return next((task for rect, task in self.bricks if rect.contains(pos)), None)

    def mouseMoveEvent(self, event):
        task = self._at(event.position())
        if task:
            QToolTip.showText(event.globalPosition().toPoint(),
                              f"{LOOK[task['group']][0]}: {task['title']}", self)
        else:
            QToolTip.hideText()

    def mousePressEvent(self, event):
        task = self._at(event.position())
        if task:
            self.picked.emit(task)
