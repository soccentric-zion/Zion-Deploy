"""Host-side sanity checks of the files to deploy. Catches the classic mistake of picking a macOS or x86 binary."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

EM_ARM = 40
EM_AARCH64 = 183
_MACHINES = {3: "x86", 8: "MIPS", 20: "PowerPC", 40: "ARM", 62: "x86-64", 183: "AArch64", 243: "RISC-V"}


@dataclass
class ElfInfo:
    is_elf: bool
    bits: int = 0
    machine: int = 0
    little: bool = True

    def machine_name(self) -> str:
        return _MACHINES.get(self.machine, f"machine {self.machine}")


def read_elf(path: str | Path) -> ElfInfo:
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return ElfInfo(False)
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return ElfInfo(False)
    bits = 32 if head[4] == 1 else 64 if head[4] == 2 else 0
    little = head[5] != 2
    machine = struct.unpack("<H" if little else ">H", head[18:20])[0]
    return ElfInfo(True, bits, machine, little)


def check_rpu_elf(path: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the Cortex-R5F firmware image."""
    p = Path(path)
    if not p.is_file():
        return [f"RPU firmware not found: {path}"], []
    info = read_elf(p)
    if not info.is_elf:
        return [f"RPU firmware is not an ELF file: {p.name}"], []
    if info.machine != EM_ARM:
        return [], [f"RPU firmware is built for {info.machine_name()}, the Cortex-R5F needs 32-bit ARM."]
    return [], []


def check_apu_bin(path: str) -> tuple[list[str], list[str]]:
    p = Path(path)
    if not p.is_file():
        return [f"APU application not found: {path}"], []
    info = read_elf(p)
    if not info.is_elf:
        # scripts and other files are allowed: they just have to be executable on the target
        return [], [f"{p.name} is not an ELF binary; it must be executable (with a #! line) on the target."]
    if info.machine != EM_AARCH64:
        return [], [f"APU application is built for {info.machine_name()}, the Cortex-A53 needs AArch64."]
    return [], []


def check_fpga_dir(path: str) -> tuple[list[str], list[str]]:
    p = Path(path)
    if not p.is_dir():
        return [f"FPGA folder not found: {path}"], []
    names = [f.name for f in p.iterdir() if f.is_file()]
    errs = []
    if not any(n.endswith(".bit.bin") for n in names):
        errs.append("FPGA folder has no *.bit.bin bitstream.")
    if not any(n.endswith(".dtbo") for n in names):
        errs.append("FPGA folder has no *.dtbo device-tree overlay.")
    if "shell.json" not in names:
        errs.append("FPGA folder has no shell.json.")
    return errs, []
