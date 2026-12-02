"""Target profiles. A profile holds paths and settings, never a secret: only the *path* of an SSH key."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from zion_deploy.util.paths import config_dir

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")


def is_safe_name(name: str) -> bool:
    """File and unit names that are installed on the target: no path separators, spaces or shell characters."""
    return bool(_SAFE_NAME.match(name))


@dataclass
class Profile:
    name: str = "KV260"
    host: str = ""
    port: int = 22
    username: str = "zion"
    key_path: str = ""                       # empty = ssh-agent and the default keys in ~/.ssh
    use_sudo: bool = True                    # run privileged commands as `sudo -n ...` (passwordless sudo)
    remote_dir: str = "zion-deploy"          # staging directory; relative = inside the login home
    remoteproc_path: str = "/sys/class/remoteproc/remoteproc0"
    firmware_dir: str = "/lib/firmware"

    serial_port: str = ""                    # host serial port for the RPU UART log
    baud: int = 115200

    rpu_elf: str = ""                        # host path of the Cortex-R5F ELF
    rpu_fw_name: str = ""                    # name on the target; empty = the file's own name
    rpu_loader_default: bool = False         # also install as zion-rpu0.elf for zion-rpu-loader (boot-time)

    apu_bin: str = ""                        # host path of the AArch64 application
    apu_args: str = ""
    apu_unit: str = "zion-deploy-apu"
    apu_persistent: bool = False             # install an enabled systemd unit instead of a transient one

    fpga_enabled: bool = False
    fpga_dir: str = ""                       # host folder: *.bit.bin, *.dtbo, shell.json
    fpga_app: str = ""                       # app name on the target; empty = folder name

    expect_rpu: str = ""                     # regex that must appear in the RPU log
    expect_apu: str = ""                     # regex that must appear in the APU log
    verify_timeout_s: int = 20

    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def label(self) -> str:
        return f"{self.name}  ({self.username}@{self.host or '?'}:{self.port})"

    # derived names ---------------------------------------------------------------------------
    def fw_name(self) -> str:
        return self.rpu_fw_name or (Path(self.rpu_elf).name if self.rpu_elf else "")

    def apu_name(self) -> str:
        return Path(self.apu_bin).name if self.apu_bin else ""

    def fpga_app_name(self) -> str:
        return self.fpga_app or (Path(self.fpga_dir).name if self.fpga_dir else "")


class ProfileStore:
    def __init__(self, path: Path | None = None):
        self.path = path or (config_dir() / "profiles.json")
        self.profiles: list[Profile] = []
        self.last_id = ""
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.profiles, self.last_id = [], ""
            return
        known = {f.name for f in fields(Profile)}
        self.profiles = []
        for d in raw.get("profiles", []):
            if isinstance(d, dict):  # unknown keys from a newer version are ignored, missing ones defaulted
                self.profiles.append(Profile(**{k: v for k, v in d.items() if k in known}))
        self.last_id = raw.get("last_id", "")

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"last_id": self.last_id, "profiles": [asdict(p) for p in self.profiles]},
                                  indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, pid: str) -> Profile | None:
        return next((p for p in self.profiles if p.id == pid), None)

    def upsert(self, prof: Profile) -> None:
        for i, p in enumerate(self.profiles):
            if p.id == prof.id:
                self.profiles[i] = prof
                break
        else:
            self.profiles.append(prof)
        self.last_id = prof.id
        self.save()

    def remove(self, pid: str) -> None:
        self.profiles = [p for p in self.profiles if p.id != pid]
        if self.last_id == pid:
            self.last_id = self.profiles[0].id if self.profiles else ""
        self.save()


def validate_profile_fields(p: Profile) -> list[str]:
    """Problems that make the profile unusable regardless of the files chosen."""
    errs = []
    if not p.host.strip():
        errs.append("Target host is empty.")
    if not 1 <= p.port <= 65535:
        errs.append("SSH port must be 1-65535.")
    if not p.username.strip():
        errs.append("User name is empty.")
    if p.fw_name() and not is_safe_name(p.fw_name()):
        errs.append(f"Firmware name '{p.fw_name()}' has characters that are not allowed "
                    "(letters, digits, . _ + - only).")
    if p.apu_name() and not is_safe_name(p.apu_name()):
        errs.append(f"APU file name '{p.apu_name()}' has characters that are not allowed.")
    if not is_safe_name(p.apu_unit):
        errs.append(f"Unit name '{p.apu_unit}' is not valid (letters, digits, . _ + - only).")
    if p.fpga_enabled and p.fpga_app_name() and not is_safe_name(p.fpga_app_name()):
        errs.append(f"FPGA app name '{p.fpga_app_name()}' is not valid.")
    for label, rx in (("RPU", p.expect_rpu), ("APU", p.expect_apu)):
        if rx:
            try:
                re.compile(rx)
            except re.error as e:
                errs.append(f"{label} expected-text pattern is not a valid regular expression: {e}")
    return errs
