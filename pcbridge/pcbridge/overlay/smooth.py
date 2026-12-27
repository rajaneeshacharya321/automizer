"""Gliding mouse-wheel scrolling for any scroll area."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation
from PySide6.QtWidgets import QAbstractItemView


class Smooth(QObject):
    def __init__(self, area):
        super().__init__(area)
        self.bar = area.verticalScrollBar()
        if isinstance(area, QAbstractItemView):
            area.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.anim = QPropertyAnimation(self.bar, b"value", self)
        self.anim.setDuration(220)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.target = 0
        area.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        # touchpads send pixel deltas and are already smooth, so only wheel notches are animated
        if event.type() != QEvent.Wheel or not event.pixelDelta().isNull() or not event.angleDelta().y():
            return False
        running = self.anim.state() == QPropertyAnimation.Running
        start = self.target if running else self.bar.value()
        self.target = max(self.bar.minimum(), min(self.bar.maximum(), start - event.angleDelta().y()))
        self.anim.stop()
        self.anim.setStartValue(self.bar.value())
        self.anim.setEndValue(self.target)
        self.anim.start()
        return True
