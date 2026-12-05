"""SSH/SFTP access to the target (paramiko). Blocking by design: callers run it on worker threads.

Host keys: trust on first use through a callback, stored in the app's own known_hosts file; a changed key is
refused. Authentication: key file, ssh-agent / default keys, then (only if asked by the callback) a password
that is kept in memory for this connection and never written anywhere."""
from __future__ import annotations

import base64
import hashlib
import posixpath
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import paramiko

from zion_deploy.core import steps
from zion_deploy.core.profile import Profile
from zion_deploy.util.paths import config_dir


class SshError(Exception):
    pass


class HostKeyRejected(SshError):
    pass


class HostKeyChanged(SshError):
    pass


class AuthFailed(SshError):
    pass


class Cancelled(Exception):
    pass


@dataclass
class RunResult:
    rc: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.rc == 0


def fingerprint(key: paramiko.PKey) -> str:
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


class _TrustPolicy(paramiko.MissingHostKeyPolicy):
    def __init__(self, owner: SshTarget):
        self.owner = owner

    def missing_host_key(self, client, hostname, key):
        cb = self.owner.trust_cb
        if cb is None or not cb(hostname, key.get_name(), fingerprint(key)):
            raise HostKeyRejected(f"Host key for {hostname} was not trusted.")
        client.get_host_keys().add(hostname, key.get_name(), key)
        try:
            client.get_host_keys().save(str(self.owner.known_hosts))
        except OSError:
            pass  # trusting for this session still works


class Stream:
    """A long-running remote command whose output is delivered line by line (journalctl -f)."""

    def __init__(self, channel: paramiko.Channel, on_line: Callable[[str], None],
                 on_end: Callable[[int | None], None] | None):
        self._ch = channel
        self._on_line = on_line
        self._on_end = on_end
        self._stopped = threading.Event()
        self._t = threading.Thread(target=self._run, name="ssh-stream", daemon=True)
        self._t.start()

    def _run(self) -> None:
        buf = b""
        rc: int | None = None
        try:
            while not self._stopped.is_set():
                if self._ch.recv_ready():
                    data = self._ch.recv(4096)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        self._on_line(raw.decode("utf-8", "replace"))
                elif self._ch.exit_status_ready() and not self._ch.recv_ready():
                    rc = self._ch.recv_exit_status()
                    break
                else:
                    self._stopped.wait(0.05)
        except (OSError, EOFError, paramiko.SSHException):
            pass
        finally:
            if buf:
                self._on_line(buf.decode("utf-8", "replace"))
            if self._on_end and not self._stopped.is_set():
                self._on_end(rc)

    def stop(self) -> None:
        self._stopped.set()
        try:
            self._ch.close()
        except Exception:
            pass
        if self._t is not threading.current_thread():
            self._t.join(timeout=2)


class SshTarget:
    def __init__(self, profile: Profile, *, trust_cb: Callable[[str, str, str], bool] | None = None,
                 password_cb: Callable[[str], str | None] | None = None, known_hosts: Path | None = None):
        self.profile = profile
        self.trust_cb = trust_cb
        self.password_cb = password_cb
        self.known_hosts = known_hosts or (config_dir() / "known_hosts")
        self._client: paramiko.SSHClient | None = None
        self._sftp: paramiko.SFTPClient | None = None
        self._home: str | None = None
        self._lock = threading.Lock()

    # ---- connection ---------------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        t = self._client.get_transport() if self._client else None
        return bool(t and t.is_active())

    def connect(self, timeout: float = 10.0) -> None:
        self.close()
        p = self.profile
        client = paramiko.SSHClient()
        if self.known_hosts.exists():
            client.load_host_keys(str(self.known_hosts))
        client.set_missing_host_key_policy(_TrustPolicy(self))
        kw = dict(hostname=p.host, port=p.port, username=p.username, timeout=timeout, banner_timeout=timeout,
                  auth_timeout=timeout)
        try:
            try:
                client.connect(**kw, key_filename=p.key_path or None, allow_agent=True,
                               look_for_keys=not p.key_path)
            except paramiko.SSHException as first:
                # With no key and no agent at all paramiko raises a plain SSHException.
                if not (isinstance(first, paramiko.AuthenticationException)
                        or "No authentication methods" in str(first)):
                    raise
                pw = self.password_cb(f"{p.username}@{p.host}") if self.password_cb else None
                if pw is None:
                    raise AuthFailed("Authentication failed: no accepted key. Add your public key to the "
                                     f"target's ~{p.username}/.ssh/authorized_keys or pick a key file.") from first
                client.connect(**kw, password=pw, allow_agent=False, look_for_keys=False)
        except paramiko.BadHostKeyException as e:
            client.close()
            raise HostKeyChanged(f"The host key of {p.host} CHANGED. Refusing to connect "
                                 f"(possible impersonation, or the board was re-flashed). Remove it from "
                                 f"{self.known_hosts} if this is expected.") from e
        except paramiko.AuthenticationException as e:
            client.close()
            raise AuthFailed(f"Authentication failed for {p.username}@{p.host}.") from e
        except (HostKeyRejected, AuthFailed):
            client.close()
            raise
        except (TimeoutError, OSError, paramiko.SSHException) as e:
            client.close()
            raise SshError(f"Cannot connect to {p.host}:{p.port}: {e}") from e
        tr = client.get_transport()
        if tr:
            tr.set_keepalive(15)
        self._client = client

    def close(self) -> None:
        for obj in (self._sftp, self._client):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
        self._sftp = self._client = None
        self._home = None

    def _need(self) -> paramiko.SSHClient:
        if not self.connected:
            raise SshError("Not connected.")
        assert self._client is not None
        return self._client

    # ---- commands -------------------------------------------------------------------------------
    def run(self, argv: list[str], *, stdin: bytes | None = None, timeout: float = 60.0) -> RunResult:
        client = self._need()
        cmd = steps.join(argv)
        try:
            ch = client.get_transport().open_session(timeout=timeout)  # type: ignore[union-attr]
            ch.settimeout(timeout)
            ch.exec_command(cmd)
            if stdin is not None:
                ch.sendall(stdin)
            ch.shutdown_write()
            out, err = bytearray(), bytearray()
            while True:
                if ch.recv_ready():
                    out += ch.recv(65536)
                elif ch.recv_stderr_ready():
                    err += ch.recv_stderr(65536)
                elif ch.exit_status_ready():
                    while ch.recv_ready():
                        out += ch.recv(65536)
                    while ch.recv_stderr_ready():
                        err += ch.recv_stderr(65536)
                    break
                else:
                    threading.Event().wait(0.02)
            rc = ch.recv_exit_status()
            ch.close()
        except (TimeoutError, OSError, paramiko.SSHException) as e:
            raise SshError(f"Command failed to run ({argv[0]}): {e}") from e
        return RunResult(rc, out.decode("utf-8", "replace").strip(), err.decode("utf-8", "replace").strip())

    def start_stream(self, argv: list[str], on_line: Callable[[str], None],
                     on_end: Callable[[int | None], None] | None = None) -> Stream:
        client = self._need()
        ch = client.get_transport().open_session()  # type: ignore[union-attr]
        ch.set_combine_stderr(True)
        ch.exec_command(steps.join(argv))
        return Stream(ch, on_line, on_end)

    # ---- files ------------------------------------------------------------------------------------
    def _sftp_client(self) -> paramiko.SFTPClient:
        with self._lock:
            if self._sftp is None:
                self._sftp = self._need().open_sftp()
            return self._sftp

    def home(self) -> str:
        if self._home is None:
            self._home = self._sftp_client().normalize(".")
        return self._home

    def abspath(self, path: str) -> str:
        return path if path.startswith("/") else posixpath.join(self.home(), path)

    def put(self, local: str | Path, remote: str, progress: Callable[[int, int], None] | None = None) -> None:
        """Upload atomically: to <remote>.part, then rename. `progress(sent, total)` may raise Cancelled."""
        sftp = self._sftp_client()
        tmp = remote + ".part"
        try:
            sftp.put(str(local), tmp, callback=progress)
            try:
                sftp.posix_rename(tmp, remote)
            except OSError:
                sftp.rename(tmp, remote)
        except Cancelled:
            try:
                sftp.remove(tmp)
            except OSError:
                pass
            raise
        except (OSError, paramiko.SSHException) as e:
            raise SshError(f"Upload of {Path(local).name} to {remote} failed: {e}") from e

    def chmod(self, remote: str, mode: int) -> None:
        self._sftp_client().chmod(remote, mode)
