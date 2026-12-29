"""The Automizer window: hidden until opened from the tray or the Start menu."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QStackedWidget, QWidget

from .home_page import HomePage
from .projects_view import ProjectsView
from .theme import SHARED_QSS

STYLE = """
QWidget { font-family: "Segoe UI"; font-size: 14px; color: #111a2b; }
QWidget#automizer, QWidget#home, QStackedWidget, QScrollArea { background: #dfe4ec; border: 0; }
QListWidget#nav { background: #111a2b; border: 0; border-radius: 0; padding: 14px 8px; outline: 0; }
QListWidget#nav::item { color: #c9d2e3; padding: 11px 12px; border-radius: 6px; }
QListWidget#nav::item:selected { background: #2457d6; color: #ffffff; }
QFrame#card { background: #ffffff; border: 1px solid #b8c1d1; border-radius: 10px; }
QFrame#danger { background: #fdecec; border: 2px solid #c62f2f; border-radius: 10px; }
QFrame#hero { background: #111a2b; border-radius: 10px; }
QFrame#hero QLabel { color: #ffffff; font-size: 16px; }
QLabel#title { font-size: 24px; font-weight: 600; }
QLabel#section { font-size: 18px; font-weight: 600; margin-top: 6px; }
QLabel#muted { color: #46536a; }
QLabel#detail { background: #ffffff; border: 1px solid #b8c1d1; border-radius: 8px; padding: 10px; }
QPushButton { background: #ffffff; border: 1px solid #8e9ab0; border-radius: 6px; padding: 8px 14px; }
QPushButton:hover, QPushButton:focus { border: 2px solid #2457d6; }
QPushButton#primary { background: #2457d6; border-color: #2457d6; color: #ffffff; font-weight: 600; }
QPushButton#switch:checked { background: #146c45; border-color: #146c45; color: #ffffff; font-weight: 600; }
QFrame#danger QPushButton#switch:checked { background: #c62f2f; border-color: #c62f2f; }
QPushButton#chip:checked { background: #111a2b; border-color: #111a2b; color: #ffffff; }
QPushButton:disabled { color: #7a8498; }
QListWidget, QTreeWidget { background: #ffffff; border: 1px solid #b8c1d1; border-radius: 8px; padding: 6px; outline: 0; }
QListWidget::item, QTreeWidget::item { padding: 8px 10px; border-radius: 6px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: #e7eefc; }
QListWidget::item:selected, QTreeWidget::item:selected { background: #2457d6; color: #ffffff; }
QListWidget#nav::item:hover:!selected { background: #1f2b44; color: #ffffff; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; border: 0; }
QScrollBar::handle:vertical { background: #b8c1d1; border-radius: 3px; min-height: 40px; }
QScrollBar::handle:vertical:hover { background: #7d8aa3; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"""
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
