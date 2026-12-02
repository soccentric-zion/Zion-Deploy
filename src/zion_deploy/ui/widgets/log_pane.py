"""A live log view for one channel: timestamps, colour by severity, filter, pause, clear, save, copy.

LogChannel listeners run on the producer's thread (serial or SSH reader). They only append to a deque; a GUI-thread
timer drains it in batches, so a chatty target cannot flood the event loop."""
from __future__ import annotations

import html
import re
import threading
import time
from collections import deque

from PySide6.QtCore import QSize, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from zion_deploy.core.logs import LogChannel, LogLine
from zion_deploy.ui.theme import icons
from zion_deploy.ui.theme.tokens import LIGHT
from zion_deploy.ui.widgets.basic import hairline, label

_ERR = re.compile(r"\b(error|fatal|fault|panic|fail(ed|ure)?|crash(ed)?)\b", re.I)
_WARN = re.compile(r"\b(warn(ing)?|timeout|lost|degraded)\b", re.I)
_OK = re.compile(r"\b(link: up|running|started|ready)\b", re.I)
MAX_BLOCKS = 20000


def classify(text: str, system: bool) -> str:
    if system:
        return "log_sys"
    if _ERR.search(text):
        return "log_err"
    if _WARN.search(text):
        return "log_warn"
    if _OK.search(text):
        return "log_ok"
    return "log_text"


class LogPane(QFrame):
    def __init__(self, title: str, channel: LogChannel, parent=None):
        super().__init__(parent)
        self.setObjectName("logPane")
        self.channel = channel
        self._incoming: deque[LogLine] = deque()
        self._lock = threading.Lock()
        self._paused = False
        self._held: list[LogLine] = []
        self._filter = ""
        self._count = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(12, 8, 8, 8)
        head.setSpacing(8)
        self.title = label(title, "section")
        self.status = label("", "muted")
        head.addWidget(self.title)
        head.addWidget(self.status)
        head.addStretch(1)
        self._head = head
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.setClearButtonEnabled(True)
        self.filter.setFixedWidth(140)
        head.addWidget(self.filter)
        self.btn_pause = self._tool("pause", "Pause (keeps collecting in the background)", checkable=True)
        self.btn_copy = self._tool("copy", "Copy the log to the clipboard")
        self.btn_save = self._tool("save", "Save the log to a file…")
        self.btn_clear = self._tool("trash", "Clear")
        for b in (self.btn_pause, self.btn_copy, self.btn_save, self.btn_clear):
            head.addWidget(b)
        lay.addLayout(head)
        lay.addWidget(hairline())

        self.view = QPlainTextEdit()
        self.view.setObjectName("logView")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(MAX_BLOCKS)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setUndoRedoEnabled(False)
        lay.addWidget(self.view, 1)
        lay.addWidget(hairline())

        foot = QHBoxLayout()
        foot.setContentsMargins(12, 6, 12, 6)
        foot.setSpacing(16)
        self.chk_time = QCheckBox("Timestamps")
        self.chk_time.setChecked(True)
        self.chk_follow = QCheckBox("Follow")
        self.chk_follow.setChecked(True)
        self.count = label("0 lines", "muted")
        foot.addWidget(self.chk_time)
        foot.addWidget(self.chk_follow)
        foot.addStretch(1)
        foot.addWidget(self.count)
        lay.addLayout(foot)

        channel.add_listener(self._on_line)
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._drain)
        self._timer.start()
        self.btn_pause.toggled.connect(self._set_paused)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_copy.clicked.connect(self.copy_all)
        self.btn_save.clicked.connect(self.save)
        self.filter.textChanged.connect(self._set_filter)
        self.chk_time.toggled.connect(lambda _on: self._rerender())
        self._rerender()

    def add_action(self, w) -> None:
        """Insert an extra control (e.g. open/close the serial port) at the left of the header's right-hand group."""
        self._head.insertWidget(self._head.count() - 5, w)

    def _tool(self, icon_name: str, tip: str, checkable: bool = False) -> QPushButton:
        b = QPushButton()
        b.setProperty("role", "flat")
        b.setIcon(icons.icon(icon_name, "#6E6E73"))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setFixedSize(28, 28)
        return b

    # ---- intake (any thread) ------------------------------------------------------------------------------
    def _on_line(self, line: LogLine) -> None:
        with self._lock:
            self._incoming.append(line)

    # ---- GUI thread ---------------------------------------------------------------------------------------------
    def _drain(self) -> None:
        with self._lock:
            batch = list(self._incoming)
            self._incoming.clear()
        if not batch:
            return
        if self._paused:
            self._held.extend(batch)
            self.status.setText(f"paused · {len(self._held)} new")
            return
        self._append(batch)

    def _fmt(self, ln: LogLine) -> str:
        cls = classify(ln.text, ln.system)
        color = LIGHT[cls]
        ts = ""
        if self.chk_time.isChecked():
            t = time.localtime(ln.ts)
            ts = f'<span style="color:{LIGHT["text3"]}">{time.strftime("%H:%M:%S", t)}.{int(ln.ts * 1000) % 1000:03d}</span>&nbsp;&nbsp;'
        txt = html.escape(ln.text).replace(" ", "&nbsp;") or "&nbsp;"
        return f'{ts}<span style="color:{color}">{txt}</span>'

    def _matches(self, ln: LogLine) -> bool:
        return not self._filter or self._filter in ln.text.lower() or ln.system

    def _append(self, lines: list[LogLine]) -> None:
        shown = [ln for ln in lines if self._matches(ln)]
        self._count += len(lines)
        if shown:
            bar = self.view.verticalScrollBar()
            keep = bar.value()
            self.view.appendHtml("<br>".join(self._fmt(ln) for ln in shown))
            bar.setValue(bar.maximum() if self.chk_follow.isChecked() else keep)
        self.count.setText(f"{self._count} lines")

    def _rerender(self) -> None:
        self.view.clear()
        lines = self.channel.snapshot()
        self._count = 0
        self._held.clear()
        if lines:
            self._append(lines)
        else:
            self.count.setText("0 lines")

    def _set_filter(self, text: str) -> None:
        self._filter = text.strip().lower()
        self._rerender()

    def _set_paused(self, on: bool) -> None:
        self._paused = on
        self.btn_pause.setIcon(icons.icon("play" if on else "pause", "#6E6E73"))
        if not on:
            held, self._held = self._held, []
            self.status.setText("")
            if held:
                self._append(held)
        else:
            self.status.setText("paused")

    def set_status(self, text: str) -> None:
        if not self._paused:
            self.status.setText(text)

    def clear(self) -> None:
        self.channel.clear()
        with self._lock:
            self._incoming.clear()
        self._held.clear()
        self.view.clear()
        self._count = 0
        self.count.setText("0 lines")

    def text(self) -> str:
        out = []
        for ln in self.channel.snapshot():
            if self._matches(ln):
                out.append(f"{time.strftime('%H:%M:%S', time.localtime(ln.ts))}  {ln.text}")
        return "\n".join(out) + ("\n" if out else "")

    def copy_all(self) -> None:
        QGuiApplication.clipboard().setText(self.text())

    def save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save log", f"{self.channel.name.split()[0].lower()}-log.txt",
                                              "Text files (*.txt);;All files (*)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text())

