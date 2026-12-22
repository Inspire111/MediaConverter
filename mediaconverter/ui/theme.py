"""Colors, type and the style sheet.

The interface is neutral grey on purpose, as in photo and video editors: tinted panels change how
the colors in a picture look. The only accent is film-can yellow, kept for the next thing to do.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

ASSETS = Path(__file__).resolve().parent.parent / "assets"


@dataclass(frozen=True)
class Theme:
    window: str
    panel: str
    field: str
    ink: str
    muted: str
    line: str
    hover: str
    stage: str
    check_a: str  # the two squares of the transparency checkerboard
    check_b: str
    error: str
    accent: str = "#FFC21A"
    accent_hover: str = "#FFD24F"
    on_accent: str = "#1C1C1C"


LIGHT = Theme(
    window="#E8E8E8",
    panel="#F6F6F6",
    field="#FFFFFF",
    ink="#1C1C1C",
    muted="#5E5E5E",
    line="#C4C4C4",
    hover="#E0E0E0",
    stage="#D4D4D4",
    check_a="#FFFFFF",
    check_b="#E2E2E2",
    error="#B3261E",
)
DARK = Theme(
    window="#2B2B2B",
    panel="#353535",
    field="#262626",
    ink="#F2F2F2",
    muted="#B0B0B0",
    line="#555555",
    hover="#454545",
    stage="#1F1F1F",
    check_a="#4A4A4A",
    check_b="#3C3C3C",
    error="#FF9A8C",
)

current: Theme = LIGHT


def color(name: str) -> QColor:
    return QColor(getattr(current, name))


def load_fonts(app: QApplication) -> None:
    for file in sorted((ASSETS / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(file))
    font = QFont("Barlow")
    font.setPixelSize(15)
    app.setFont(font)
    # Windows gives these their own system font, which the line above does not replace.
    for widget in ("QAbstractItemView", "QHeaderView", "QMenu", "QToolTip", "QMessageBox"):
        app.setFont(font, widget)


def apply(app: QApplication) -> None:
    """Match the light or dark setting of the system."""
    global current
    dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    current = DARK if dark else LIGHT
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: current.window,
        QPalette.ColorRole.Base: current.field,
        QPalette.ColorRole.AlternateBase: current.panel,
        QPalette.ColorRole.Button: current.panel,
        QPalette.ColorRole.Text: current.ink,
        QPalette.ColorRole.WindowText: current.ink,
        QPalette.ColorRole.ButtonText: current.ink,
        QPalette.ColorRole.PlaceholderText: current.muted,
        QPalette.ColorRole.Highlight: current.accent,
        QPalette.ColorRole.HighlightedText: current.on_accent,
        QPalette.ColorRole.ToolTipBase: current.panel,
        QPalette.ColorRole.ToolTipText: current.ink,
    }
    for role, value in roles.items():
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    app.setStyleSheet(_style_sheet(current))


def _style_sheet(t: Theme) -> str:
    return f"""
    QMainWindow, #left {{ background: {t.window}; }}
    #settings, #settingsBody, #footer {{ background: {t.panel}; }}
    QScrollArea {{ border: none; background: {t.panel}; }}
    QLabel {{ color: {t.ink}; background: transparent; }}
    QLabel[role="heading"] {{ font-weight: 600; }}
    QLabel[role="hint"] {{ color: {t.muted}; font-size: 14px; }}
    QLabel[role="error"] {{ color: {t.error}; }}

    QPushButton {{
        background: {t.panel}; color: {t.ink}; border: 1px solid {t.line};
        border-radius: 4px; padding: 7px 14px; font-weight: 500;
    }}
    QPushButton:hover {{ background: {t.hover}; }}
    QPushButton:focus {{ border: 2px solid {t.ink}; padding: 6px 13px; }}
    QPushButton:disabled {{ color: {t.muted}; background: transparent; }}
    QPushButton[role="primary"] {{
        background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent};
        padding: 12px 18px; font-size: 17px; font-weight: 600;
    }}
    QPushButton[role="primary"]:hover {{ background: {t.accent_hover}; }}
    QPushButton[role="primary"]:focus {{ border: 2px solid {t.ink}; padding: 11px 17px; }}
    QPushButton[role="primary"]:disabled {{
        background: {t.hover}; color: {t.muted}; border-color: {t.hover};
    }}
    QPushButton[role="quiet"] {{ background: transparent; border-color: transparent; }}
    QPushButton[role="quiet"]:hover {{ background: {t.hover}; }}
    QPushButton[role="quiet"]:focus {{ border-color: {t.ink}; }}
    QPushButton[role="tile"] {{
        background: {t.on_accent}; color: #FFFFFF; border: 1px solid {t.on_accent};
    }}
    QPushButton[role="tile"]:hover {{ background: #3A3A3A; }}
    QPushButton[role="tile"]:focus {{ border: 2px solid #FFFFFF; }}
    #tile {{ background: {t.accent}; }}
    #tile QLabel {{ color: {t.on_accent}; }}
    #tileTitle {{ font-size: 26px; font-weight: 600; }}

    QComboBox, QLineEdit, QDoubleSpinBox {{
        background: {t.field}; color: {t.ink}; border: 1px solid {t.line};
        border-radius: 4px; padding: 6px 10px; min-height: 20px;
        selection-background-color: {t.accent}; selection-color: {t.on_accent};
    }}
    QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus {{
        border: 2px solid {t.ink}; padding: 5px 9px;
    }}
    QComboBox:disabled, QLineEdit:disabled, QDoubleSpinBox:disabled {{ color: {t.muted}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: none; }}
    QComboBox QAbstractItemView {{
        background: {t.field}; color: {t.ink}; border: 1px solid {t.line}; outline: none;
        selection-background-color: {t.accent}; selection-color: {t.on_accent};
    }}
    QComboBox QAbstractItemView::item {{ min-height: 28px; padding-left: 8px; }}
    QComboBox QAbstractItemView::item:disabled {{ color: {t.muted}; }}

    QTableView {{
        background: {t.field}; color: {t.ink}; border: none; outline: none;
        selection-background-color: {t.hover}; selection-color: {t.ink};
    }}
    QTableView::item {{ padding: 0 10px 0 13px; }}
    QHeaderView {{ background: {t.panel}; }}
    QHeaderView::section {{
        background: {t.panel}; color: {t.muted}; border: none; font-size: 14px;
        border-bottom: 1px solid {t.line}; padding: 6px 10px 6px 16px;
    }}
    QSplitter::handle {{ background: {t.line}; }}
    QToolTip {{ background: {t.panel}; color: {t.ink}; border: 1px solid {t.line}; padding: 4px; }}
    QMenu {{ background: {t.field}; color: {t.ink}; border: 1px solid {t.line}; padding: 4px; }}
    QMenu::item {{ padding: 6px 20px; }}
    QMenu::item:selected {{ background: {t.accent}; color: {t.on_accent}; }}
    QMenu::item:disabled {{ color: {t.muted}; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar::handle:vertical {{
        background: {t.line}; min-height: 32px; border-radius: 4px; margin: 2px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {t.muted}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """
