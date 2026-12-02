"""Glue between the Qt-free core and the widgets. Everything that can block (connect, deploy, stop) runs on a worker
thread; results come back as Qt signals. Questions the worker must ask the user (trust this host key? replace what
is running?) cross to the GUI thread with a Reply object the worker waits on."""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

from zion_deploy.core.deploy import Check, Deployer, Events, StepInfo
from zion_deploy.core.logs import LogHub
from zion_deploy.core.profile import Profile, ProfileStore
from zion_deploy.core.session import LogSources
from zion_deploy.core.ssh import Cancelled, SshError, SshTarget


class Reply:
    """One answer from the GUI thread to a waiting worker."""

    def __init__(self):
        self._ev = threading.Event()
        self.value: Any = None

    def set(self, value: Any) -> None:
        self.value = value
        self._ev.set()

    def wait(self, cancel: threading.Event | None = None) -> Any:
        while not self._ev.wait(0.1):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
        return self.value


class _Bridge(Events):
    def __init__(self, ctl: Controller):
        self.c = ctl

    def step(self, info: StepInfo) -> None:
        self.c.step_changed.emit(info.id, info.title, info.status.value, info.detail)

    def progress(self, done: int, total: int, label: str) -> None:
        self.c.progress.emit(done, total, label)

    def note(self, text: str) -> None:
        self.c.note.emit(text)

    def confirm(self, title: str, reasons: list[str]) -> bool:
        r = Reply()
        self.c.confirm_request.emit(title, reasons, r)
        try:
            return bool(r.wait(self.c.cancel_event))
        except Cancelled:
            return False

    def finished(self, ok: bool, checks: list[Check]) -> None:
        self.c.deploy_finished.emit(ok, checks)


class Controller(QObject):
    # connection
    connection_changed = Signal(str, str)               # state: disconnected|connecting|connected, detail
    trust_request = Signal(str, str, str, object)       # host, key type, fingerprint, Reply
    password_request = Signal(str, object)              # "user@host", Reply
    confirm_request = Signal(str, object, object)       # title, reasons, Reply
    # deploy
    plan = Signal(object)                               # list[(id, title)]
    step_changed = Signal(str, str, str, str)           # id, title, status, detail
    progress = Signal(int, int, str)
    note = Signal(str)
    deploy_finished = Signal(bool, object)
    busy_changed = Signal(bool)
    error = Signal(str, str)                            # title, message
    stopped = Signal(str)

    def __init__(self, store: ProfileStore, hub: LogHub | None = None, serial_opener=None,
                 auto_trust: bool = False, parent=None):
        super().__init__(parent)
        self.store = store
        self.hub = hub or LogHub()
        self.sources = LogSources(self.hub, serial_opener=serial_opener)
        self.target: SshTarget | None = None
        self.auto_trust = auto_trust
        self.cancel_event = threading.Event()
        self._busy = False
        self._thread: threading.Thread | None = None

    # ---- state ---------------------------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def connected(self) -> bool:
        return self.target is not None and self.target.connected

    def _set_busy(self, b: bool) -> None:
        self._busy = b
        self.busy_changed.emit(b)

    def _spawn(self, fn: Callable[[], None], name: str) -> None:
        if self._busy:
            return
        self.cancel_event.clear()
        self._set_busy(True)

        def run():
            try:
                fn()
            except RuntimeError:
                return  # a Qt object was deleted underneath us: the application is closing
            except Exception as e:  # last resort: a worker must never die silently
                try:
                    self.error.emit("Unexpected error", f"{type(e).__name__}: {e}")
                except RuntimeError:
                    return
            try:
                self._set_busy(False)
            except RuntimeError:
                pass

        self._thread = threading.Thread(target=run, name=name, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self.cancel_event.set()

    # ---- connection ----------------------------------------------------------------------------------
    def _trust(self, host: str, kt: str, fp: str) -> bool:
        if self.auto_trust:
            return True
        r = Reply()
        self.trust_request.emit(host, kt, fp, r)
        try:
            return bool(r.wait(self.cancel_event))
        except Cancelled:
            return False

    def _password(self, who: str) -> str | None:
        r = Reply()
        self.password_request.emit(who, r)
        try:
            return r.wait(self.cancel_event)
        except Cancelled:
            return None

    def connect_to(self, profile: Profile) -> None:
        def work():
            self.connection_changed.emit("connecting", profile.host)
            self.disconnect_now()
            t = SshTarget(profile, trust_cb=self._trust, password_cb=self._password)
            try:
                t.connect()
            except SshError as e:
                self.connection_changed.emit("disconnected", "")
                self.error.emit("Cannot connect", str(e))
                return
            self.target = t
            self.connection_changed.emit("connected", f"{profile.username}@{profile.host}")

        self._spawn(work, "connect")

    def disconnect_now(self) -> None:
        self.sources.stop_journal()
        if self.target is not None:
            self.target.close()
            self.target = None

    def disconnect(self) -> None:
        def work():
            self.disconnect_now()
            self.connection_changed.emit("disconnected", "")

        if self._busy:
            self.cancel()
            return
        self._spawn(work, "disconnect")

    # ---- deploy / stop ---------------------------------------------------------------------------------
    def deploy(self, profile: Profile) -> None:
        if not self.connected:
            self.error.emit("Not connected", "Connect to the target first.")
            return

        def work():
            assert self.target is not None
            self.target.profile = profile
            d = Deployer(profile, self.target, self.hub, self.sources, _Bridge(self), cancel=self.cancel_event)
            self.plan.emit([(s.id, s.title) for s in d.plan()])
            d.run()

        self._spawn(work, "deploy")

    def stop_target(self, profile: Profile, stop_rpu: bool) -> None:
        if not self.connected:
            return

        def work():
            assert self.target is not None
            self.target.profile = profile
            d = Deployer(profile, self.target, self.hub, self.sources, Events(), cancel=self.cancel_event)
            try:
                done = d.stop(stop_rpu)
            except Exception as e:
                self.error.emit("Stop failed", str(e))
                return
            self.stopped.emit(", ".join(done) if done else "Nothing was running.")

        self._spawn(work, "stop")

    def shutdown(self) -> None:
        self.cancel()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=5)
        self.sources.stop_all()
        if self.target is not None:
            self.target.close()
            self.target = None
