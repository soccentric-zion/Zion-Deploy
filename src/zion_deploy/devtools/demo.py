"""`zion-deploy --demo`: a simulated KV260 (in-process SSH server + fake UART) and ready-to-use sample files, so every
screen of the app can be tried without hardware. Nothing here touches your real profiles or known hosts."""
from __future__ import annotations

import os
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

import paramiko

from zion_deploy.core.profile import Profile, ProfileStore
from zion_deploy.devtools.fake_target import FakeTarget


def _elf(machine: int, bits: int, size: int) -> bytes:
    ident = b"\x7fELF" + bytes([1 if bits == 32 else 2, 1, 1]) + b"\x00" * 9
    return ident + struct.pack("<HH", 2, machine) + b"\x00" * size


@dataclass
class Demo:
    target: FakeTarget
    store: ProfileStore
    serial_opener: object
    tmp: Path

    def close(self) -> None:
        self.target.close()


def start_demo() -> Demo:
    tmp = Path(tempfile.mkdtemp(prefix="zion-deploy-demo-"))
    os.environ["ZION_DEPLOY_CONFIG_DIR"] = str(tmp / "config")
    (tmp / "config").mkdir()
    key = tmp / "id_demo"
    paramiko.RSAKey.generate(2048).write_private_key_file(str(key))
    (tmp / "zion-link-rpu.elf").write_bytes(_elf(40, 32, 48_000))
    (tmp / "zion-apud").write_bytes(_elf(183, 64, 600_000))
    fpga = tmp / "kv260-demo"
    fpga.mkdir()
    (fpga / "kv260-demo.bit.bin").write_bytes(b"\x00" * 400_000)
    (fpga / "kv260-demo.dtbo").write_bytes(b"\x00" * 800)
    (fpga / "shell.json").write_text('{"shell_type": "XRT_FLAT"}')

    target = FakeTarget().__enter__()
    store = ProfileStore(tmp / "profiles.json")
    store.upsert(Profile(
        name="Simulated KV260", host="127.0.0.1", port=target.port, username="zion", key_path=str(key),
        rpu_elf=str(tmp / "zion-link-rpu.elf"), apu_bin=str(tmp / "zion-apud"), apu_args="--transport rpmsg -v",
        fpga_dir=str(fpga), serial_port="DEMO-UART", expect_rpu="link: up", expect_apu="Heartbeat from RPU",
        verify_timeout_s=10))
    return Demo(target, store, lambda port, baud: target.dev.serial, tmp)
