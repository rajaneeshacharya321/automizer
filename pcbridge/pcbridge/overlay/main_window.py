"""The Automizer window: hidden until opened from the tray or the Start menu."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QStackedWidget, QWidget

from .home_page import HomePage
from .projects_view import ProjectsView
from .theme import BLUE, BLUE_DARK, BORDER, HOVER, INK, LINE, MUTED, PAGE, PICKED, SHARED_QSS

# Red marks "Allow everything" as risky; theme.py has no danger colour.
DANGER, DANGER_PALE = "#c62f2f", "#fdecec"

STYLE = f"""
QWidget {{ font-family: "Segoe UI"; font-size: 14px; color: {INK}; }}
QStackedWidget, QScrollArea {{ border: 0; }}
QListWidget#nav {{ background: #ffffff; border: 0; border-right: 1px solid {LINE}; border-radius: 0; padding: 14px 8px; outline: 0; font-size: 15px; font-weight: 700; }}
QListWidget#nav::item {{ color: {INK}; padding: 11px 12px; border-radius: 8px; }}
QListWidget#nav::item:hover:!selected {{ background: {HOVER}; }}
QListWidget#nav::item:selected {{ background: {PICKED}; color: {INK}; }}
QFrame#row {{ background: transparent; border: 0; }}
QFrame#rule {{ background: {LINE}; border: 0; }}
QFrame#danger {{ background: {DANGER_PALE}; border: 1px solid {DANGER}; border-radius: 8px; }}
QLabel#rowTitle {{ font-size: 15px; font-weight: 700; background: transparent; }}
QLabel#rowNote {{ font-size: 12px; color: {MUTED}; background: transparent; }}
QLabel#section {{ font-size: 15px; font-weight: 700; margin-top: 8px; }}
QPushButton#switch:checked, QPushButton#chip:checked {{ background: {PICKED}; border: 1px solid {BLUE}; color: {BLUE_DARK}; }}
QPushButton#switch:checked:disabled {{ background: {PAGE}; border-color: {BORDER}; color: {MUTED}; }}
QFrame#danger QPushButton#switch:checked {{ background: {DANGER}; border-color: {DANGER}; color: #ffffff; }}
QListWidget, QTreeWidget {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px; outline: 0; }}
QListWidget::item, QTreeWidget::item {{ padding: 8px 10px; border-radius: 6px; }}
"""
STYLE += SHARED_QSS


class MainWindow(QWidget):
    CHAT = 2    # the Chat page's row in the side bar

    def __init__(self, owner):
        super().__init__()
        self.setObjectName("automizer")
        self.setWindowTitle("Automizer")
        self.setStyleSheet(STYLE)
        self.resize(940, 700)
        self.projects = ProjectsView(owner)
        self.home = HomePage(owner, self._project_data)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.home)
        self.pages.addWidget(self.projects)
        self.nav = QListWidget(objectName="nav")
        self.nav.addItems(["Home", "Projects"])
        chat_view = getattr(owner, "chat_view", None)
        if chat_view:    # the agent chat lives here as a page, not as its own window
            chat = chat_view()
            chat.setWindowFlags(Qt.Widget)
            chat.setSizeGripEnabled(False)
            chat.setMinimumSize(0, 0)
            chat.reject = lambda: None    # Esc must not blank the page
            self.pages.addWidget(chat)
            self.nav.addItem("Chat")
            self.resize(1200, 760)
        self.nav.setFixedWidth(170)
        self.nav.setFocusPolicy(Qt.TabFocus)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)    # no pale strip between the side bar and the dark chat page
        row.addWidget(self.nav)
        row.addWidget(self.pages, 1)

    def _project_data(self):
        return self.projects.projects

    def showEvent(self, event):
        self.projects.reload()
        self.home.load_projects()
        self.home.refresh()
        super().showEvent(event)
