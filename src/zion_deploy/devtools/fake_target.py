"""An in-process fake Kria target: a real SSH/SFTP server (paramiko) with a scripted shell that understands exactly
the commands zion_deploy.core.steps issues (remoteproc sysfs, systemd, xmutil, install/tee/cat), plus a fake UART.

Used by `zion-deploy --demo` (the whole app with no hardware) and by the integration tests. It is a simulator of the
*commands*, not of Linux: anything else returns "command not found"."""
from __future__ import annotations

import os
import posixpath
import queue
import shlex
import shutil
import socket
import stat as statmod
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import paramiko
from paramiko import SFTPAttributes, SFTPHandle, SFTPServer, SFTPServerInterface
from paramiko.sftp import SFTP_FAILURE, SFTP_NO_SUCH_FILE, SFTP_OK

RP = "/sys/class/remoteproc/remoteproc0"
HOME = "/home/zion"


class FakeSerial:
    """Stands in for serial.Serial: read() returns what the fake RPU 'printed'."""

    def __init__(self):
        self._q: queue.Queue[bytes] = queue.Queue()
        self.closed = False

    def push(self, line: str) -> None:
        self._q.put((line + "\r\n").encode())

    def read(self, n: int = 1) -> bytes:
        try:
            return self._q.get(timeout=0.05)
        except queue.Empty:
            return b""

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    def __init__(self, root: Path | None = None):
        self._own_root = root is None
        self.root = Path(root or tempfile.mkdtemp(prefix="zion-fake-"))
        self.lock = threading.RLock()
        self.rp_state = "offline"
        self.rp_firmware = ""
        self.units: dict[str, str] = {}
        self.unit_files: dict[str, str] = {}
        self.unit_cmd: dict[str, list[str]] = {}
        self.xm_loaded = ""
        self.sudo_ok = True
        self.have_xmutil = True
        self.have_remoteproc = True
        self.password: str | None = None
        self.serial = FakeSerial()
        self.journal: dict[str, list[str]] = {}
        self._journal_q: dict[str, list[queue.Queue]] = {}
        self.commands: list[list[str]] = []           # every argv received, in order (tests assert on it)
        self.rpu_script = ["zion-rpu 0.1.0 (fake) Cortex-R5F, FreeRTOS", "rpmsg up, waiting for the APU",
                           "link: up", "rx Heartbeat seq=1 up=1000ms"]
        self.apu_script = ["zion-apud started", "link: up", "rx Heartbeat from RPU: seq=1 uptime=1000ms load=2%"]
        self.script_delay = 0.05
        self.rpu_crash_on = "bad"                      # firmware names containing this crash on start
        self.apu_fail_on = "crash"                     # binaries containing this fail immediately
        self.on_event: Callable[[str], None] | None = None

    # ---- fake filesystem ---------------------------------------------------------------------------
    def real(self, path: str) -> Path:
        p = posixpath.normpath(path if path.startswith("/") else posixpath.join(HOME, path))
        return self.root / p.lstrip("/")

    def read(self, path: str) -> bytes | None:
        f = self.real(path)
        return f.read_bytes() if f.is_file() else None

    def exists(self, path: str) -> bool:
        return self.real(path).exists()

    def cleanup(self) -> None:
        if self._own_root:
            shutil.rmtree(self.root, ignore_errors=True)

    # ---- emit helpers ------------------------------------------------------------------------------
    def _later(self, fn, delay: float | None = None) -> None:
        t = threading.Timer(self.script_delay if delay is None else delay, fn)
        t.daemon = True
        t.start()

    def emit_uart(self, line: str) -> None:
        self.serial.push(line)

    def emit_journal(self, unit: str, line: str) -> None:
        with self.lock:
            self.journal.setdefault(unit, []).append(line)
            for q in self._journal_q.get(unit, []):
                q.put(line)

    def _run_script(self, lines: list[str], sink: Callable[[str], None]) -> None:
        def go():
            for ln in lines:
                time.sleep(self.script_delay)
                sink(ln)
        threading.Thread(target=go, daemon=True).start()

    # ---- command interpreter -----------------------------------------------------------------------
    def exec(self, argv: list[str], stdin: bytes) -> tuple[int, str, str]:
        with self.lock:
            self.commands.append(list(argv))
        if argv and argv[0] == "sudo":
            if not self.sudo_ok:
                return 1, "", "sudo: a password is required"
            argv = argv[2:] if len(argv) > 1 and argv[1] == "-n" else argv[1:]
        if not argv:
            return 0, "", ""
        fn = getattr(self, "_cmd_" + argv[0].replace("-", "_"), None)
        if fn is None:
            return 127, "", f"{argv[0]}: command not found"
        with self.lock:
            return fn(argv[1:], stdin)

    def _cmd_uname(self, a, _):
        return 0, "Linux aarch64", ""

    def _cmd_true(self, a, _):
        return 0, "", ""

    def _cmd_which(self, a, _):
        ok = a and a[0] == "xmutil" and self.have_xmutil
        return (0, f"/usr/bin/{a[0]}", "") if ok else (1, "", "")

    def _cmd_test(self, a, _):
        if len(a) == 2 and a[0] == "-d":
            if a[1] == RP:
                return (0, "", "") if self.have_remoteproc else (1, "", "")
            return (0, "", "") if self.real(a[1]).is_dir() else (1, "", "")
        return 1, "", ""

    def _cmd_mkdir(self, a, _):
        for p in [x for x in a if not x.startswith("-")]:
            self.real(p).mkdir(parents=True, exist_ok=True)
        return 0, "", ""

    def _cmd_cat(self, a, _):
        if a and a[0] == f"{RP}/state":
            return 0, self.rp_state, ""
        if a and a[0] == f"{RP}/firmware":
            return 0, self.rp_firmware, ""
        data = self.read(a[0]) if a else None
        return (0, data.decode(), "") if data is not None else (1, "", f"cat: {a[0]}: No such file or directory")

    def _cmd_install(self, a, _):
        mode, rest = "0755", []
        i = 0
        while i < len(a):
            if a[i] == "-m":
                mode = a[i + 1]
                i += 2
            elif a[i].startswith("-"):
                i += 1
            else:
                rest.append(a[i])
                i += 1
        if len(rest) != 2:
            return 1, "", "install: bad arguments"
        src, dst = self.real(rest[0]), self.real(rest[1])
        if not src.is_file():
            return 1, "", f"install: cannot stat '{rest[0]}': No such file or directory"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        os.chmod(dst, int(mode, 8))
        return 0, "", ""

    def _cmd_tee(self, a, stdin):
        path = a[0]
        text = stdin.decode().strip()
        if path == f"{RP}/firmware":
            self.rp_firmware = text
            return 0, text, ""
        if path == f"{RP}/state":
            return self._rp_write_state(text)
        if path.startswith("/etc/systemd/system/") and path.endswith(".service"):
            self.unit_files[Path(path).stem] = stdin.decode()
        dst = self.real(path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(stdin)
        return 0, text, ""

    def _rp_write_state(self, text: str):
        if text == "stop":
            if self.rp_state == "offline":
                return 1, "", "tee: write error: Invalid argument"
            self.rp_state = "offline"
            self.emit_uart("-- RPU stopped --")
            return 0, text, ""
        if text == "start":
            if self.rp_state == "running":
                return 1, "", "tee: write error: Device or resource busy"
            if not self.rp_firmware or not self.exists(f"/lib/firmware/{self.rp_firmware}"):
                return 1, "", "tee: write error: No such file or directory"
            if self.rpu_crash_on and self.rpu_crash_on in self.rp_firmware:
                self.rp_state = "crashed"
                self._later(lambda: self.emit_uart("FAULT kind=1 dfsr=00000805"))
                return 0, text, ""
            self.rp_state = "running"
            self._run_script(self.rpu_script, self.emit_uart)
            return 0, text, ""
        return 1, "", "tee: write error: Invalid argument"

    def _start_unit(self, unit: str, argv: list[str]) -> None:
        exe = argv[0] if argv else ""
        if self.apu_fail_on and self.apu_fail_on in exe or not self.real(exe).is_file():
            self.units[unit] = "failed"
            self.emit_journal(unit, f"{Path(exe).name}: exited with status 1")
            return
        self.units[unit] = "active"
        self.unit_cmd[unit] = argv
        self._run_script(self.apu_script, lambda ln, u=unit: self.emit_journal(u, ln))

    def _cmd_systemd_run(self, a, _):
        unit, argv = "", []
        for i, x in enumerate(a):
            if x.startswith("--unit="):
                unit = x.split("=", 1)[1]
            elif x.startswith("-"):
                continue
            else:
                argv = a[i:]
                break
        if not unit or not argv:
            return 1, "", "systemd-run: bad arguments"
        self._start_unit(unit, argv)
        return 0, "", f"Running as unit: {unit}.service"

    def _cmd_systemctl(self, a, _):
        if not a:
            return 1, "", ""
        verb, rest = a[0], a[1:]
        unit = next((Path(x).stem for x in rest if x.endswith(".service")), "")
        if verb == "is-active":
            st = self.units.get(unit, "inactive")
            return (0 if st == "active" else 3), st, ""
        if verb == "stop":
            if unit in self.units and self.units[unit] == "active":
                self.units[unit] = "inactive"
            return 0, "", ""
        if verb == "reset-failed":
            if self.units.get(unit) == "failed":
                self.units[unit] = "inactive"
            return 0, "", ""
        if verb == "daemon-reload":
            return 0, "", ""
        if verb == "enable":
            text = self.unit_files.get(unit)
            if text is None:
                return 1, "", f"Unit {unit}.service does not exist"
            line = next((ln for ln in text.splitlines() if ln.startswith("ExecStart=")), "ExecStart=")
            self._start_unit(unit, shlex.split(line.split("=", 1)[1]))
            return 0, "", ""
        if verb == "disable":
            self.units[unit] = "inactive"
            return 0, "", ""
        return 1, "", f"unknown verb {verb}"

    def _cmd_journalctl(self, a, _):
        unit = ""
        for i, x in enumerate(a):
            if x == "-u" and i + 1 < len(a):
                unit = Path(a[i + 1]).stem
        n = int(a[a.index("-n") + 1]) if "-n" in a else 10
        return 0, "\n".join(self.journal.get(unit, [])[-n:] if n else []), ""

    def _cmd_xmutil(self, a, _):
        if not a:
            return 1, "", ""
        if a[0] == "unloadapp":
            self.xm_loaded = ""
            return 0, "Removing accelerator", ""
        if a[0] == "loadapp" and len(a) > 1:
            if not self.exists(f"/lib/firmware/xilinx/{a[1]}/shell.json"):
                return 1, "", f"Accelerator {a[1]} does not exist"
            self.xm_loaded = a[1]
            return 0, f"Accelerator loaded to slot 0 ({a[1]})", ""
        if a[0] == "listapps":
            return 0, self.xm_loaded or "(none)", ""
        return 1, "", ""

    def stream_journal(self, unit: str, is_open: Callable[[], bool], send: Callable[[bytes], None]) -> None:
        q: queue.Queue = queue.Queue()
        with self.lock:
            self._journal_q.setdefault(unit, []).append(q)
        try:
            while is_open():
                try:
                    send((q.get(timeout=0.1) + "\n").encode())
                except queue.Empty:
                    pass
        finally:
            with self.lock:
                self._journal_q[unit].remove(q)


# ---- SSH / SFTP front ends ----------------------------------------------------------------------------------
class _SftpHandle(SFTPHandle):
    def __init__(self, flags=0, path=None):
        super().__init__(flags)
        self.path = path

    def stat(self):
        try:
            return SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except (OSError, AttributeError):
            return SFTP_FAILURE

    def chattr(self, attr):
        return SFTP_OK


class _Sftp(SFTPServerInterface):
    def __init__(self, server, *a, device: FakeDevice, **k):
        super().__init__(server)
        self.dev = device

    def _r(self, path):
        return str(self.dev.real(path))

    def canonicalize(self, path):
        return posixpath.normpath(path if path.startswith("/") else posixpath.join(HOME, path))

    def list_folder(self, path):
        out = []
        for f in os.listdir(self._r(path)):
            a = SFTPAttributes.from_stat(os.stat(os.path.join(self._r(path), f)))
            a.filename = f
            out.append(a)
        return out

    def stat(self, path):
        try:
            return SFTPAttributes.from_stat(os.stat(self._r(path)))
        except OSError:
            return SFTP_NO_SUCH_FILE

    lstat = stat

    def open(self, path, flags, attr):
        real = self._r(path)
        Path(real).parent.mkdir(parents=True, exist_ok=True)
        binary = getattr(os, "O_BINARY", 0)
        mode = getattr(attr, "st_mode", None) or 0o644
        try:
            fd = os.open(real, flags | binary, mode)
        except OSError:
            return SFTP_FAILURE
        if flags & os.O_WRONLY:
            fobj = os.fdopen(fd, "wb")
            h = _SftpHandle(flags, real)
            h.writefile = fobj
        elif flags & os.O_RDWR:
            fobj = os.fdopen(fd, "r+b")
            h = _SftpHandle(flags, real)
            h.readfile = h.writefile = fobj
        else:
            fobj = os.fdopen(fd, "rb")
            h = _SftpHandle(flags, real)
            h.readfile = fobj
        return h

    def remove(self, path):
        try:
            os.remove(self._r(path))
        except OSError:
            return SFTP_NO_SUCH_FILE
        return SFTP_OK

    def rename(self, old, new):
        try:
            os.rename(self._r(old), self._r(new))
        except OSError:
            return SFTP_FAILURE
        return SFTP_OK

    def posix_rename(self, old, new):
        try:
            os.replace(self._r(old), self._r(new))
        except OSError:
            return SFTP_FAILURE
        return SFTP_OK

    def mkdir(self, path, attr):
        try:
            os.makedirs(self._r(path), exist_ok=True)
        except OSError:
            return SFTP_FAILURE
        return SFTP_OK

    def chattr(self, path, attr):
        try:
            if attr.st_mode is not None:
                os.chmod(self._r(path), statmod.S_IMODE(attr.st_mode))
        except OSError:
            return SFTP_NO_SUCH_FILE
        return SFTP_OK


class _Server(paramiko.ServerInterface):
    def __init__(self, dev: FakeDevice):
        self.dev = dev

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def get_allowed_auths(self, username):
        return "publickey,password"

    def check_auth_publickey(self, username, key):
        return paramiko.AUTH_SUCCESSFUL if self.dev.password is None else paramiko.AUTH_FAILED

    def check_auth_password(self, username, password):
        ok = self.dev.password is not None and password == self.dev.password
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_channel_exec_request(self, channel, command):
        threading.Thread(target=self._exec, args=(channel, command.decode()), daemon=True).start()
        return True

    def _exec(self, ch: paramiko.Channel, command: str) -> None:
        try:
            argv = shlex.split(command)
            stdin = b""
            handles_stream = "journalctl" in argv and "-f" in argv
            if not handles_stream:
                while True:                      # clients close their write side after sending stdin
                    d = ch.recv(65536)
                    if not d:
                        break
                    stdin += d
            if handles_stream:
                self.dev.commands.append(argv)
                unit = next((Path(argv[i + 1]).stem for i, x in enumerate(argv) if x == "-u"), "")
                self.dev.stream_journal(unit, lambda: not ch.closed and ch.active, ch.sendall)
                return
            rc, out, err = self.dev.exec(argv, stdin)
            if out:
                ch.sendall((out + "\n").encode())
            if err:
                ch.sendall_stderr((err + "\n").encode())
            ch.send_exit_status(rc)
        except (OSError, EOFError, paramiko.SSHException):
            pass
        finally:
            try:
                ch.close()
            except Exception:
                pass


_CACHED_KEY: paramiko.PKey | None = None


def _default_host_key() -> paramiko.PKey:
    """Generating an RSA key takes a moment: share one per process unless a test asks for its own."""
    global _CACHED_KEY
    if _CACHED_KEY is None:
        _CACHED_KEY = paramiko.RSAKey.generate(2048)
    return _CACHED_KEY


class FakeTarget:
    """Start with `with FakeTarget() as t:`; connect a Profile to 127.0.0.1:t.port."""

    def __init__(self, device: FakeDevice | None = None, host_key: paramiko.PKey | None = None):
        self.dev = device or FakeDevice()
        self._host_key = host_key or _default_host_key()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._transports: list[paramiko.Transport] = []
        self._t = threading.Thread(target=self._accept, name="fake-sshd", daemon=True)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._stop.set()
        for tr in self._transports:
            try:
                tr.close()
            except Exception:
                pass
        try:
            self._sock.close()
        except OSError:
            pass
        self.dev.cleanup()

    def fingerprint_sha256(self) -> str:
        from zion_deploy.core.ssh import fingerprint
        return fingerprint(self._host_key)

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                self._sock.settimeout(0.2)
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            tr = paramiko.Transport(conn)
            tr.add_server_key(self._host_key)
            tr.set_subsystem_handler("sftp", SFTPServer, sftp_si=_Sftp, device=self.dev)
            self._transports.append(tr)
            try:
                tr.start_server(server=_Server(self.dev))
            except (paramiko.SSHException, EOFError, OSError):
                continue
