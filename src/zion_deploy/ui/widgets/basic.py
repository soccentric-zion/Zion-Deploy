"""Small reusable widgets: Card, Banner, StatusPill, hairline. Sizing and spacing are enforced here, not per use."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from zion_deploy.ui.theme import icons


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def hairline() -> QFrame:
    f = QFrame()
    f.setObjectName("hairline")
    f.setFrameShape(QFrame.Shape.NoFrame)
    return f


class Card(QFrame):
    """White rounded panel with a title row (icon, title, optional right-hand widget) and a body layout."""

    def __init__(self, title: str, icon_name: str = "", subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        if icon_name:
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, "#6E6E73", 18))
            ic.setFixedSize(18, 18)
            head.addWidget(ic)
        self.title = label(title, "section")
        head.addWidget(self.title)
        self.subtitle = label(subtitle, "muted")
        head.addWidget(self.subtitle)
        head.addStretch(1)
        self.head = head
        outer.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body)

    def add_header_widget(self, w: QWidget) -> None:
        self.head.addWidget(w)


class Banner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        self.text = QLabel()
        self.text.setObjectName("bannerText")
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.text)
        self.hide()

    def show_message(self, kind: str, text: str) -> None:
        self.setProperty("kind", kind)
        self.text.setText(text)
        repolish(self)
        self.show()


class StatusPill(QFrame):
    """A rounded 'dot + text' connection indicator."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pill")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 12, 2)
        lay.setSpacing(6)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.text = QLabel()
        lay.addWidget(self.dot)
        lay.addWidget(self.text)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_state("off", "Not connected")

    def set_state(self, state: str, text: str) -> None:
        colors = {"off": "#A1A1A6", "busy": "#007AFF", "ok": "#248A3D", "error": "#D70015"}
        pill_state = {"off": "", "busy": "", "ok": "ok", "error": "error"}[state]
        self.dot.setStyleSheet(f"QLabel {{ background: {colors[state]}; border-radius: 5px; }}")
        self.text.setText(text)
        self.setProperty("state", pill_state)
        repolish(self)
