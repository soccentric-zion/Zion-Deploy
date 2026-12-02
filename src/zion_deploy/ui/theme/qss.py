"""One centralised stylesheet in the macOS light idiom. Every rule is scoped by class + property or objectName:
QLabel is a QFrame in Qt, so a bare `QFrame { border }` would draw a box around every label."""
from __future__ import annotations


def build(t: dict, mono: str) -> str:
    return f"""
QMainWindow, QDialog {{ background: {t['bg']}; }}
QWidget#page, QWidget#pageBody {{ background: {t['bg']}; }}
QScrollArea#pageScroll {{ background: {t['bg']}; border: none; }}
QWidget#topBar {{ background: {t['toolbar']}; border-bottom: 1px solid {t['divider']}; }}
QStatusBar {{ background: {t['toolbar']}; color: {t['text2']}; border-top: 1px solid {t['divider']}; font-size: 12px; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background: {t['bg']}; }}
QSplitter::handle:vertical {{ height: 8px; }}
QSplitter::handle:horizontal {{ width: 8px; }}

QLabel {{ color: {t['text']}; background: transparent; }}
QLabel[role="title"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="section"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {t['text2']}; font-size: 12px; }}
QLabel[role="hint-ok"] {{ color: {t['ok']}; font-size: 12px; }}
QLabel[role="hint-warn"] {{ color: {t['warn']}; font-size: 12px; }}
QLabel[role="hint-error"] {{ color: {t['danger']}; font-size: 12px; }}
QLabel[role="stepTitle"] {{ font-size: 13px; }}
QLabel[role="stepDetail"] {{ color: {t['text2']}; font-size: 12px; }}

QFrame#card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QFrame#logPane {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QFrame#pill {{ border-radius: 11px; background: {t['track']}; }}
QFrame#pill[state="ok"] {{ background: {t['ok_bg']}; }}
QFrame#pill[state="warn"] {{ background: {t['warn_bg']}; }}
QFrame#pill[state="error"] {{ background: {t['danger_bg']}; }}
QFrame#banner {{ border-radius: 8px; border: 1px solid {t['border']}; background: {t['info_bg']}; }}
QFrame#banner[kind="ok"] {{ background: {t['ok_bg']}; border-color: {t['ok']}; }}
QFrame#banner[kind="warn"] {{ background: {t['warn_bg']}; border-color: {t['warn']}; }}
QFrame#banner[kind="error"] {{ background: {t['danger_bg']}; border-color: {t['danger']}; }}
QFrame#banner[kind="info"] {{ background: {t['info_bg']}; border-color: {t['accent']}; }}
QLabel#bannerText {{ background: transparent; }}
QFrame#hairline {{ background: {t['divider']}; border: none; max-height: 1px; min-height: 1px; }}

QPushButton {{ min-height: 28px; padding: 0 14px; border-radius: 6px; border: 1px solid {t['border']};
    border-bottom: 1px solid #C4C4C9; background: {t['surface']}; color: {t['text']}; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['pressed']}; }}
QPushButton:focus {{ border: 2px solid {t['accent_hi']}; padding: 0 13px; }}
QPushButton:disabled {{ color: {t['text3']}; background: {t['bg']}; border: 1px solid {t['border']}; }}
QPushButton[role="primary"] {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {t['accent_hi']}, stop:1 {t['accent']});
    color: {t['on_accent']}; border: 1px solid {t['accent_lo']}; font-weight: 500; padding: 0 16px; min-height: 32px; }}
QPushButton[role="primary"]:hover {{ background: {t['accent_hi']}; }}
QPushButton[role="primary"]:pressed {{ background: {t['accent_lo']}; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {t['accent_lo']}; padding: 0 15px; }}
QPushButton[role="primary"]:disabled {{ background: {t['track']}; border: 1px solid {t['border']}; color: {t['text3']}; }}
QPushButton[role="danger"] {{ color: {t['danger']}; }}
QPushButton[role="danger"]:disabled {{ color: {t['text3']}; }}
QPushButton[role="compact"] {{ min-height: 24px; padding: 0 10px; font-size: 12px; }}
QPushButton[role="compact"]:checked {{ background: {t['info_bg']}; color: {t['accent']}; border: 1px solid {t['accent']}; }}
QPushButton[role="flat"] {{ background: transparent; border: 1px solid transparent; border-bottom: 1px solid transparent;
    min-height: 24px; padding: 0 8px; }}
QPushButton[role="flat"]:hover {{ background: {t['hover']}; }}
QPushButton[role="flat"]:pressed {{ background: {t['pressed']}; }}
QPushButton[role="flat"]:checked {{ background: {t['info_bg']}; color: {t['accent']}; }}
QPushButton[role="flat"]:disabled {{ background: transparent; border-color: transparent; }}

QLineEdit, QSpinBox {{ min-height: 26px; padding: 0 8px; border: 1px solid {t['border']}; border-radius: 6px;
    background: {t['surface']}; color: {t['text']}; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QLineEdit:focus, QSpinBox:focus {{ border: 2px solid {t['accent_hi']}; padding: 0 7px; }}
QLineEdit:disabled, QSpinBox:disabled {{ color: {t['text3']}; background: {t['bg']}; }}
QLineEdit[mono="true"] {{ font-family: {mono}; font-size: 12px; }}
QComboBox {{ min-height: 26px; padding: 0 28px 0 10px; border: 1px solid {t['border']}; border-bottom: 1px solid #C4C4C9;
    border-radius: 6px; background: {t['surface']}; color: {t['text']}; }}
QComboBox:hover {{ background: {t['hover']}; }}
QComboBox:focus {{ border: 2px solid {t['accent_hi']}; padding: 0 27px 0 9px; }}
QComboBox:disabled {{ color: {t['text3']}; background: {t['bg']}; }}
QComboBox::drop-down {{ border: none; width: 24px; subcontrol-origin: padding; subcontrol-position: right center; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px;
    padding: 4px; outline: none; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QCheckBox {{ color: {t['text']}; spacing: 8px; background: transparent; }}
QCheckBox:disabled {{ color: {t['text3']}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {t['icon']}; background: {t['surface']}; }}
QCheckBox::indicator:checked {{ background: {t['accent']}; border: 1px solid {t['accent_lo']}; image: url(%CHECK%); }}
QCheckBox::indicator:disabled {{ background: {t['bg']}; border-color: {t['border']}; }}
QCheckBox::indicator:focus {{ border: 2px solid {t['accent_hi']}; }}

QListWidget {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; outline: none; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 5px; }}
QListWidget::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}

QPlainTextEdit#logView {{ background: {t['log_bg']}; color: {t['log_text']}; border: none; padding: 4px 8px;
    font-family: {mono}; font-size: 12px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QPlainTextEdit#regexEdit {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 6px; }}

QProgressBar {{ min-height: 6px; max-height: 6px; border: none; border-radius: 3px; background: {t['track']}; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}

QMenuBar {{ background: {t['toolbar']}; color: {t['text']}; border-bottom: 1px solid {t['divider']}; }}
QMenuBar::item {{ padding: 4px 10px; background: transparent; border-radius: 4px; }}
QMenuBar::item:selected {{ background: {t['pressed']}; }}
QMenu {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}
QMenu::item:disabled {{ color: {t['text3']}; }}
QMenu::separator {{ height: 1px; background: {t['divider']}; margin: 4px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #C7C7CC; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #A9A9AF; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #C7C7CC; border-radius: 4px; min-width: 28px; }}
QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px 6px; }}
"""
