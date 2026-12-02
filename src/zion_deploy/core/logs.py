"""Log channels: a bounded line buffer with listeners and a wait-for-pattern primitive (used to verify a run)."""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

MAX_LINES = 20000


@dataclass(frozen=True)
class LogLine:
    index: int
    ts: float          # epoch seconds, taken on the host
    text: str
    system: bool = False   # produced by the app itself (connection notes), not by the target


class LogChannel:
    """Thread-safe. Streams append from their own threads; listeners are called on that thread."""

    def __init__(self, name: str):
        self.name = name
        self._lines: deque[LogLine] = deque(maxlen=MAX_LINES)
        self._next = 0
        self._cv = threading.Condition()
        self._listeners: list[Callable[[LogLine], None]] = []

    def add_listener(self, fn: Callable[[LogLine], None]) -> None:
        self._listeners.append(fn)

    def append(self, text: str, *, system: bool = False) -> LogLine:
        with self._cv:
            line = LogLine(self._next, time.time(), text.rstrip("\r\n"), system)
            self._next += 1
            self._lines.append(line)
            self._cv.notify_all()
        for fn in list(self._listeners):
            fn(line)
        return line

    def mark(self) -> int:
        """Index to pass to wait_for() so only lines logged after this point count."""
        with self._cv:
            return self._next

    def snapshot(self) -> list[LogLine]:
        with self._cv:
            return list(self._lines)

    def search(self, pattern: str, since: int = 0) -> LogLine | None:
        rx = re.compile(pattern)
        with self._cv:
            for ln in self._lines:
                if ln.index >= since and not ln.system and rx.search(ln.text):
                    return ln
        return None

    def wait_for(self, pattern: str, timeout: float, since: int = 0,
                 cancelled: Callable[[], bool] | None = None) -> LogLine | None:
        rx = re.compile(pattern)
        deadline = time.monotonic() + timeout
        with self._cv:
            seen = since
            while True:
                for ln in self._lines:
                    if ln.index >= seen and not ln.system and rx.search(ln.text):
                        return ln
                seen = self._next
                left = deadline - time.monotonic()
                if left <= 0 or (cancelled and cancelled()):
                    return None
                self._cv.wait(min(left, 0.2))

    def clear(self) -> None:
        with self._cv:
            self._lines.clear()


class LogHub:
    RPU = "rpu"
    APU = "apu"

    def __init__(self):
        self.channels = {self.RPU: LogChannel("RPU (UART)"), self.APU: LogChannel("APU (journal)")}

    def __getitem__(self, name: str) -> LogChannel:
        return self.channels[name]
