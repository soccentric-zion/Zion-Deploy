import threading
import time

from zion_deploy.core.logs import MAX_LINES, LogChannel
from zion_deploy.core.serial_log import SerialLog, SerialOpenError
from zion_deploy.devtools.fake_target import FakeSerial


def test_wait_for_sees_existing_and_future_lines():
    ch = LogChannel("x")
    ch.append("boot ok")
    assert ch.wait_for("boot", 0.1).text == "boot ok"
    mark = ch.mark()
    assert ch.wait_for("boot", 0.1, since=mark) is None
    threading.Timer(0.1, lambda: ch.append("late line")).start()
    assert ch.wait_for("late", 2, since=mark).text == "late line"


def test_system_lines_never_satisfy_a_pattern():
    ch = LogChannel("x")
    ch.append("-- port opened --", system=True)
    assert ch.search("port") is None and ch.wait_for("port", 0.05) is None


def test_wait_for_can_be_cancelled():
    ch = LogChannel("x")
    t0 = time.monotonic()
    assert ch.wait_for("never", 10, cancelled=lambda: True) is None
    assert time.monotonic() - t0 < 1


def test_buffer_is_bounded_and_indices_keep_counting():
    ch = LogChannel("x")
    for i in range(MAX_LINES + 50):
        ch.append(f"l{i}")
    snap = ch.snapshot()
    assert len(snap) == MAX_LINES and snap[-1].index == MAX_LINES + 49


def test_listener_gets_every_line():
    ch, got = LogChannel("x"), []
    ch.add_listener(lambda ln: got.append(ln.text))
    ch.append("a\r\n")
    ch.append("b")
    assert got == ["a", "b"]


def test_serial_splits_lines_and_handles_crlf():
    ch, ser = LogChannel("rpu"), FakeSerial()
    log = SerialLog(ch, opener=lambda p, b: ser)
    log.start("FAKE0", 115200)
    ser.push("hello")
    ser._q.put(b"partial ")
    ser._q.put(b"line\nsecond\r")
    assert ch.wait_for("second", 2)
    texts = [ln.text for ln in ch.snapshot() if not ln.system]
    assert texts == ["hello", "partial line", "second"]
    log.stop()
    assert ser.closed and not log.running


def test_serial_open_errors_are_explained():
    ch = LogChannel("rpu")

    def deny(p, b):
        raise PermissionError("[Errno 13] could not open port: Permission denied")

    try:
        SerialLog(ch, opener=deny).start("/dev/ttyUSB0", 115200)
    except SerialOpenError as e:
        assert "dialout" in str(e)
    else:
        raise AssertionError("expected SerialOpenError")

    def busy(p, b):
        raise OSError("Resource busy")

    try:
        SerialLog(ch, opener=busy).start("COM3", 115200)
    except SerialOpenError as e:
        assert "in use" in str(e)


def test_serial_unplug_is_reported():
    ch = LogChannel("rpu")

    class Dying:
        n = 0

        def read(self, n):
            self.n += 1
            if self.n > 2:
                raise OSError("device disconnected")
            return b"x\n"

        def close(self):
            pass

    log = SerialLog(ch, opener=lambda p, b: Dying())
    log.start("P", 9600)
    assert ch.wait_for("x", 2)
    deadline = time.monotonic() + 2
    while log.running and time.monotonic() < deadline:
        time.sleep(0.02)
    assert any("read failed" in ln.text for ln in ch.snapshot())
    log.stop()
