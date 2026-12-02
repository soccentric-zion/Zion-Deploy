"""Live log sources for one target: the RPU UART (host serial port) and the APU journal (over SSH)."""
from __future__ import annotations

from zion_deploy.core import steps
from zion_deploy.core.logs import LogHub
from zion_deploy.core.profile import Profile
from zion_deploy.core.serial_log import SerialLog, SerialOpenError
from zion_deploy.core.ssh import SshTarget, Stream


class LogSources:
    def __init__(self, hub: LogHub, serial_opener=None):
        self.hub = hub
        self.serial = SerialLog(hub[LogHub.RPU], opener=serial_opener)
        self._journal: Stream | None = None

    # RPU ---------------------------------------------------------------------------------------
    def start_serial(self, profile: Profile) -> str | None:
        """Returns None on success or a message explaining why the RPU log is unavailable."""
        if not profile.serial_port:
            return "No serial port selected: the RPU log will stay empty."
        try:
            self.serial.start(profile.serial_port, profile.baud)
        except SerialOpenError as e:
            return str(e)
        return None

    def stop_serial(self) -> None:
        self.serial.stop()

    # APU ---------------------------------------------------------------------------------------
    @property
    def journal_running(self) -> bool:
        return self._journal is not None

    def start_journal(self, target: SshTarget, profile: Profile) -> None:
        self.stop_journal()
        ch = self.hub[LogHub.APU]

        def ended(rc):
            ch.append(f"-- journal follow ended (rc={rc}) --", system=True)
            self._journal = None

        self._journal = target.start_stream(steps.journal_follow(profile.apu_unit, profile.use_sudo),
                                            ch.append, ended)
        ch.append(f"-- following journal of {profile.apu_unit}.service on {profile.host} --", system=True)

    def stop_journal(self) -> None:
        j, self._journal = self._journal, None
        if j is not None:
            j.stop()
            self.hub[LogHub.APU].append("-- journal follow stopped --", system=True)

    def stop_all(self) -> None:
        self.stop_serial()
        self.stop_journal()
