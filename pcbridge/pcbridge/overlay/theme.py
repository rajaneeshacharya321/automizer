"""One look for every Automizer window. Added after each window's own sheet, so it wins.
The phone uses the same colours (phone-app Ui.kt): change both together."""

INK, MUTED, BLUE, BLUE_DARK = "#17212f", "#667085", "#2457d6", "#1d47b3"
PAGE, LINE, BORDER, HOVER, PICKED = "#f4f6fa", "#e3e8f0", "#c9d1de", "#f1f5fd", "#dfe9fd"
WHITE, SUBTLE, STUCK, HIGH = "#ffffff", "#475467", "#a85f00", "#c62f2f"

# task group -> colour (bars, counts and headings on the Projects page)
STATUS = {"Done": "#1f8a5b", "In review": "#7a5af5", "In progress": BLUE, "Blocked": "#d64545",
          "Not started": "#c3cad6", "At launch": "#0e7490", "Progress not recorded": "#e3e7ee"}

INDENT = 22    # how far a task sits in from its heading, on every grouped list

# The Projects list and the task queue: rows are painted by owner_lists.RowDelegate.
LIST_QSS = f"""
QTreeWidget {{ background:{WHITE}; color:{INK}; show-decoration-selected:0; border:1px solid {BORDER}; border-radius:8px; padding:6px; }}
QTreeWidget::item {{ padding:3px 0; border:0; }}
QLabel#body {{ background:{PAGE}; border:1px solid {LINE}; border-radius:10px; padding:10px 12px;
              font-size:14px; font-weight:400; color:{INK}; }}
"""

SHARED_QSS = f"""
QWidget#automizer, QWidget#home, QStackedWidget, QScrollArea {{ background:{PAGE}; }}
QFrame#card, QLabel#detail {{ background:#ffffff; border:1px solid {LINE}; border-radius:10px; }}
QLabel#title {{ font-size:22px; font-weight:700; color:{INK}; }}
QLabel#muted {{ color:{MUTED}; }}
QWidget#side {{ border-left:1px solid {LINE}; }}
QTextBrowser {{ background:{PAGE}; border-top:1px solid {LINE}; }}
QPushButton {{ background:#ffffff; color:{INK}; border:1px solid {BORDER}; border-radius:8px; padding:7px 14px; font-weight:600; }}
QPushButton:hover {{ background:{HOVER}; border:1px solid {BLUE}; }}
QPushButton:focus {{ border:1px solid {BLUE}; }}
QPushButton:disabled {{ color:#98a2b3; background:{PAGE}; }}
QPushButton#primary, QPushButton#send {{ background:{BLUE}; border-color:{BLUE}; color:#ffffff; }}
QPushButton#primary:hover, QPushButton#send:hover {{ background:{BLUE_DARK}; }}
QLineEdit, QPlainTextEdit {{ background:#ffffff; color:{INK}; border:1px solid {BORDER}; border-radius:8px; padding:8px 10px; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border:1px solid {BLUE}; }}
QListWidget, QTreeWidget {{ border-color:{BORDER}; border-radius:8px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background:{HOVER}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background:{PICKED}; color:{INK}; }}
QMenu {{ background:#ffffff; color:{INK}; border:1px solid {BORDER}; padding:6px; }}
QMenu::item {{ padding:8px 20px; border-radius:6px; }}
QMenu::item:selected {{ background:{PICKED}; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; border:0; }}
QScrollBar::handle:vertical {{ background:{BORDER}; border-radius:3px; min-height:36px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
"""
