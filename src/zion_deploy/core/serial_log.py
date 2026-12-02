"""RPU log from the board's UART, read on the host with pyserial in a background thread."""
from __future__ import annotations

import threading
from collections.abc import Callable

from zion_deploy.core.logs import LogChannel


def list_ports() -> list[tuple[str, str]]:
    """[(device, description)] for the serial ports present now. Empty if pyserial is unavailable."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    return [(p.device, p.description or p.device) for p in sorted(lp.comports(), key=lambda p: p.device)]


class SerialLog:
    """Opens `port` and appends every received line to `channel`. `opener(port, baud)` is injectable for tests
    and for the demo mode; it must return an object with read(n)/close()."""

    def __init__(self, channel: LogChannel, opener: Callable[[str, int], object] | None = None):
        self.channel = channel
        self._opener = opener or self._default_open
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ser = None
        self.port = ""

    @staticmethod
    def _default_open(port: str, baud: int):
        import serial
        return serial.Serial(port, baud, timeout=0.1)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, port: str, baud: int) -> None:
        self.stop()
        self._stop.clear()
        try:
            self._ser = self._opener(port, baud)
        except Exception as e:  # serial.SerialException, OSError, PermissionError ...
            self._ser = None
            raise SerialOpenError(self._explain(port, e)) from e
        self.port = port
        self.channel.append(f"-- {port} @ {baud} opened --", system=True)
        self._thread = threading.Thread(target=self._run, name="serial-log", daemon=True)
        self._thread.start()

    @staticmethod
    def _explain(port: str, e: Exception) -> str:
        msg = str(e)
        if "ermission" in msg or "denied" in msg:
            return (f"Cannot open {port}: permission denied. On Linux add your user to the 'dialout' "
                    f"group (or 'uucp') and log in again.")
        if "busy" in msg.lower() or "in use" in msg.lower() or "Resource" in msg:
            return f"Cannot open {port}: the port is in use by another program (a terminal?)."
        return f"Cannot open {port}: {msg}"

    def _run(self) -> None:
        buf = b""
        ser = self._ser
        while not self._stop.is_set() and ser is not None:
            try:
                chunk = ser.read(1024)
            except Exception as e:
                self.channel.append(f"-- serial read failed: {e} (cable unplugged?) --", system=True)
                break
            if chunk:
                buf += chunk
                while True:
                    nl = min((i for i in (buf.find(b"\n"), buf.find(b"\r")) if i >= 0), default=-1)
                    if nl < 0:
                        break
                    raw, buf = buf[:nl], buf[nl + 1:]
                    if raw:  # skip empty segments created by \r\n
                        self.channel.append(raw.decode("utf-8", "replace"))
                if len(buf) > 8192:  # runaway line without a terminator
                    self.channel.append(buf.decode("utf-8", "replace"))
                    buf = b""
        if buf:
            self.channel.append(buf.decode("utf-8", "replace"))
        try:
            if ser is not None:
                ser.close()
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)
        if self._thread is not None:
            self.channel.append(f"-- {self.port} closed --", system=True)
        self._thread = None
        self._ser = None


class SerialOpenError(Exception):
    pass
