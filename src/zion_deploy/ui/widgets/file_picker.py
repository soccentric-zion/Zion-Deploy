"""A path field with Browse, drag and drop, and a one-line verdict about the chosen file (architecture, size)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from zion_deploy.core import elfcheck
from zion_deploy.ui.theme import icons
from zion_deploy.ui.widgets.basic import label, repolish


def human_size(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def verdict(kind: str, path: str) -> tuple[str, str]:
    """(level, text) for the chosen path. level: muted | ok | warn | error"""
    if not path:
        return "muted", ""
    p = Path(path).expanduser()
    checkers = {"rpu": elfcheck.check_rpu_elf, "apu": elfcheck.check_apu_bin, "fpga": elfcheck.check_fpga_dir}
    errs, warns = checkers[kind](str(p))
    if errs:
        return "error", errs[0] if len(errs) == 1 else "; ".join(errs)
    if kind == "fpga":
        names = sorted(f.name for f in p.iterdir() if f.is_file())
        return "ok", f"{len(names)} files: " + ", ".join(names)
    info = elfcheck.read_elf(p)
    size = human_size(p.stat().st_size)
    desc = f"{info.bits}-bit {info.machine_name()} ELF · {size}" if info.is_elf else f"{size} · not an ELF file"
    return ("warn", f"{desc}. {warns[0]}") if warns else ("ok", desc)


class DropLineEdit(QLineEdit):
    """Accepts a dragged file or folder and puts its local path in the field."""

    dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        md = event.mimeData()
        if md.hasUrls() and md.urls() and md.urls()[0].isLocalFile():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        md = event.mimeData()
        if md.hasUrls() and md.urls() and md.urls()[0].isLocalFile():
            self.dropped.emit(md.urls()[0].toLocalFile())
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class FilePicker(QWidget):
    changed = Signal(str)

    def __init__(self, kind: str, placeholder: str, dialog_title: str, name_filter: str = "All files (*)",
                 directory: bool = False, parent=None):
        super().__init__(parent)
        self.kind, self._dir, self._title, self._filter = kind, directory, dialog_title, name_filter
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit = DropLineEdit()
        self.edit.setProperty("mono", True)
        self.edit.setPlaceholderText(placeholder)
        self.btn = QPushButton("Choose…")
        self.btn.setIcon(icons.icon("folder", "#1D1D1F"))
        self.btn.setIconSize(QSize(16, 16))
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.hint = label("", "muted", wrap=True)
        lay.addWidget(self.hint)
        self.btn.clicked.connect(self._browse)
        self.edit.dropped.connect(self.set_path)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._refresh)
        self.edit.textChanged.connect(lambda _t: self._debounce.start())

    def path(self) -> str:
        return self.edit.text().strip()

    def set_path(self, path: str) -> None:
        self.edit.setText(path)
        self._refresh()

    def _browse(self) -> None:
        start = self.path() or str(Path.home())
        if self._dir:
            chosen = QFileDialog.getExistingDirectory(self, self._title, start)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, self._title, start, self._filter)
        if chosen:
            self.set_path(chosen)

    def _refresh(self) -> None:
        level, text = verdict(self.kind, self.path())
        self.hint.setProperty("role", {"muted": "muted", "ok": "hint-ok", "warn": "hint-warn",
                                       "error": "hint-error"}[level])
        self.hint.setText(text)
        self.hint.setToolTip(text)
        self.hint.setVisible(bool(text))
        repolish(self.hint)
        self.changed.emit(self.path())

    def setEnabled(self, on: bool) -> None:  # noqa: N802 (Qt naming)
        super().setEnabled(on)
