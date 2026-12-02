"""Application-wide look: the font, the macOS-light stylesheet, the Fusion style underneath."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from zion_deploy.ui.theme import qss
from zion_deploy.ui.theme.tokens import BASE_PX, FONT_FAMILIES, LIGHT, MONO_FAMILIES
from zion_deploy.util.paths import config_dir

_CHECK_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" fill="none" '
              'stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def pick_family(candidates: list[str]) -> str:
    have = set(QFontDatabase.families())
    return next((f for f in candidates if f in have), candidates[-1])


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")  # a neutral base, so the stylesheet looks the same on all three systems
    font = QFont(pick_family(FONT_FAMILIES))
    font.setPixelSize(BASE_PX)
    app.setFont(font)
    assets = config_dir() / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    check = assets / "check.svg"
    check.write_text(_CHECK_SVG, encoding="utf-8")
    mono = ", ".join(f'"{f}"' if " " in f else f for f in MONO_FAMILIES)
    app.setStyleSheet(qss.build(LIGHT, mono).replace("%CHECK%", Path(check).as_posix()))
