"""Thèmes de Trophy Forge : « XMB » (sombre, façon PS3) et « classique » (PS3TrophyIsGood)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

GRADE_COL = {"P": "#9fc3ef", "G": "#e2b93b", "S": "#c3c8d2", "B": "#c4814f"}

# couleurs des lignes : (fond, texte) pour verrouillé / obtenu / synchronisé
ROWS = {
    "xmb": {"locked": ("#141b29", "#7f8aa0"), "got": ("#1d2b45", "#eef3fb"), "sync": ("#3b2440", "#f4dcef")},
    "classique": {"locked": ("lightgray", "black"), "got": ("white", "black"), "sync": ("lightpink", "black")},
}

XMB_QSS = """
QMainWindow, QDialog { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 #0a1a3a, stop:0.55 #10295a, stop:1 #071226); }
QWidget { color: #e8eef8; font-size: 13px; }
QLabel { background: transparent; }
QLabel#hint { color: #9fb0cc; }
QMenuBar { background: rgba(0,0,0,0.25); color: #e8eef8; }
QMenuBar::item:selected { background: rgba(120,170,255,0.25); border-radius: 4px; }
QMenu { background: #13213f; border: 1px solid #2d4675; padding: 4px; }
QMenu::item { padding: 5px 18px; border-radius: 4px; }
QMenu::item:selected { background: #2b5cb8; }
QMenu::item:disabled { color: #5d6b86; }
QTreeWidget, QListWidget { background: rgba(6,14,32,0.72); border: 1px solid #23385f; border-radius: 8px;
    alternate-background-color: rgba(255,255,255,0.03); outline: 0; }
QTreeWidget::item { padding: 2px; border: 0; }
QTreeWidget::item:selected, QListWidget::item:selected { background: rgba(70,140,255,0.45); color: white; }
QListWidget::item { border-radius: 8px; padding: 4px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: rgba(120,170,255,0.14); }
QHeaderView::section { background: #0f1f40; color: #9fb7e0; border: 0; border-bottom: 1px solid #2d4675;
    padding: 5px 6px; font-weight: 600; }
QPushButton { background: #1c3566; border: 1px solid #335a9e; border-radius: 7px; padding: 6px 14px; }
QPushButton:hover { background: #24468a; }
QPushButton:pressed { background: #17305e; }
QPushButton:default { background: #2f6be0; border-color: #5b8ff0; }
QPushButton:checked { background: #2f6be0; border-color: #8fb3ff; }
QPushButton:disabled { color: #5d6b86; background: #142446; border-color: #1f3358; }
QPushButton#flat { background: transparent; border: 0; color: #8fb3ff; padding: 2px 6px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit, QComboBox, QPlainTextEdit {
    background: #0b1730; border: 1px solid #2d4675; border-radius: 6px; padding: 4px 6px;
    selection-background-color: #2f6be0; }
QComboBox QAbstractItemView { background: #13213f; selection-background-color: #2b5cb8; }
QCheckBox::indicator { width: 15px; height: 15px; }
QProgressBar { background: #0b1730; border: 1px solid #2d4675; border-radius: 6px; height: 12px;
    text-align: center; color: white; font-size: 11px; }
QProgressBar::chunk { border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #3a7bff, stop:1 #9fc3ef); }
QWidget#header { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 rgba(255,255,255,0.10), stop:1 rgba(255,255,255,0.02));
    border-bottom: 1px solid rgba(160,190,255,0.25); }
QLabel#title { font-size: 20px; font-weight: 700; color: white; }
QLabel#sub { color: #9fb0cc; }
QLabel#gcount { font-size: 14px; font-weight: 700; }
QToolTip { background: #13213f; color: #e8eef8; border: 1px solid #2d4675; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #2d4675; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

CLASSIC_QSS = """
QWidget#header { border-bottom: 1px solid #ccc; }
QLabel#title { font-size: 18px; font-weight: 700; }
QLabel#sub, QLabel#hint { color: gray; }
QLabel#gcount { font-size: 13px; font-weight: 700; }
QPushButton#flat { border: 0; color: #1a5fd0; }
"""


def apply_theme(app, name: str) -> None:
    app.setStyle("Fusion")
    if name == "xmb":
        pal = QPalette()
        for role, col in ((QPalette.Window, "#0d1f45"), (QPalette.Base, "#0b1730"), (QPalette.Text, "#e8eef8"),
                          (QPalette.WindowText, "#e8eef8"), (QPalette.Button, "#1c3566"),
                          (QPalette.ButtonText, "#e8eef8"), (QPalette.Highlight, "#2f6be0"),
                          (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#13213f"),
                          (QPalette.ToolTipText, "#e8eef8"), (QPalette.Link, "#8fb3ff"),
                          (QPalette.AlternateBase, "#111d36"), (QPalette.PlaceholderText, "#6c7c99")):
            pal.setColor(role, QColor(col))
        app.setPalette(pal)
        app.setStyleSheet(XMB_QSS)
    else:
        app.setPalette(app.style().standardPalette())
        app.setStyleSheet(CLASSIC_QSS)


def row_colors(name: str, state: str) -> tuple[QColor, QColor]:
    bg, fg = ROWS.get(name, ROWS["xmb"])[state]
    return QColor(bg), QColor(fg)
