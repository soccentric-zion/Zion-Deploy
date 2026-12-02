"""The deploy steps with a status glyph, a title and a one-line detail."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from zion_deploy.ui.widgets.basic import label

_COLORS = {"pending": "#C7C7CC", "running": "#007AFF", "ok": "#248A3D", "warn": "#B25000", "failed": "#D70015",
           "skipped": "#C7C7CC"}


def glyph(status: str, size: int = 18, dpr: float = 2.0) -> QPixmap:
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(_COLORS.get(status, "#C7C7CC"))
    r = QRectF(1.5, 1.5, size - 3, size - 3)
    if status in ("ok", "failed", "warn"):
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(r)
        pen = QPen(QColor("white"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        s = size
        if status == "ok":
            p.drawPolyline([QPointF(s * .30, s * .52), QPointF(s * .44, s * .66), QPointF(s * .72, s * .36)])
        elif status == "failed":
            p.drawLine(QPointF(s * .34, s * .34), QPointF(s * .66, s * .66))
            p.drawLine(QPointF(s * .66, s * .34), QPointF(s * .34, s * .66))
        else:
            p.drawLine(QPointF(s * .5, s * .27), QPointF(s * .5, s * .56))
            p.drawPoint(QPointF(s * .5, s * .72))
    elif status == "running":
        p.setPen(QPen(c, 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(size / 2 - 3, size / 2 - 3, 6, 6))
    else:  # pending, skipped
        p.setPen(QPen(c, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        if status == "skipped":
            p.drawLine(QPointF(size * .33, size * .5), QPointF(size * .67, size * .5))
    p.end()
    return px


class StepRow(QWidget):
    def __init__(self, title: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title, "stepTitle")
        self.detail = label("", "stepDetail", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.hide()
        col.addWidget(self.title)
        col.addWidget(self.detail)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(col, 1)
        self.set_status("pending", "")

    def set_status(self, status: str, detail: str) -> None:
        self.icon.setPixmap(glyph(status))
        self.detail.setText(detail)
        self.detail.setToolTip(detail)
        self.detail.setVisible(bool(detail))
        self.status = status


class StepList(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self.rows: dict[str, StepRow] = {}
        self._empty = label("Nothing deployed yet. Choose the RPU firmware and the APU application, "
                            "then press Deploy & Run.", "muted", wrap=True)
        self._lay.addWidget(self._empty)

    def set_plan(self, plan: list[tuple[str, str]]) -> None:
        self.clear()
        self._empty.hide()
        for sid, title in plan:
            row = StepRow(title)
            self.rows[sid] = row
            self._lay.addWidget(row)

    def update_step(self, sid: str, title: str, status: str, detail: str) -> None:
        row = self.rows.get(sid)
        if row is None:
            row = StepRow(title)
            self.rows[sid] = row
            self._empty.hide()
            self._lay.addWidget(row)
        row.set_status(status, detail)

    def clear(self) -> None:
        for row in self.rows.values():
            self._lay.removeWidget(row)
            row.deleteLater()
        self.rows.clear()
        self._empty.show()
