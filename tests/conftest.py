import os
import struct
import sys
from pathlib import Path

import paramiko
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from zion_deploy.core.logs import LogHub  # noqa: E402
from zion_deploy.core.profile import Profile  # noqa: E402
from zion_deploy.core.session import LogSources  # noqa: E402
from zion_deploy.core.ssh import SshTarget  # noqa: E402
from zion_deploy.devtools.fake_target import FakeTarget  # noqa: E402


def elf_bytes(machine: int, bits: int = 64, payload: int = 64) -> bytes:
    ident = b"\x7fELF" + bytes([1 if bits == 32 else 2, 1, 1]) + b"\x00" * 9
    return ident + struct.pack("<HH", 2, machine) + b"\x00" * payload


@pytest.fixture(autouse=True)
def _config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ZION_DEPLOY_CONFIG_DIR", str(tmp_path / "cfg"))


@pytest.fixture(scope="session", autouse=True)
def _qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def fake():
    with FakeTarget() as t:
        yield t


@pytest.fixture
def key_file(tmp_path):
    k = paramiko.RSAKey.generate(2048)
    p = tmp_path / "id_test"
    k.write_private_key_file(str(p))
    return str(p)


@pytest.fixture
def files(tmp_path):
    """Host-side files to deploy: R5 ELF, AArch64 app, FPGA folder."""
    rpu = tmp_path / "zion-link-rpu.elf"
    rpu.write_bytes(elf_bytes(40, 32, 2000))
    apu = tmp_path / "zion-apud"
    apu.write_bytes(elf_bytes(183, 64, 5000))
    fpga = tmp_path / "kv260-demo"
    fpga.mkdir()
    (fpga / "kv260-demo.bit.bin").write_bytes(b"BIT" * 100)
    (fpga / "kv260-demo.dtbo").write_bytes(b"DTBO" * 10)
    (fpga / "shell.json").write_text('{"shell_type": "XRT_FLAT"}')
    return {"rpu": str(rpu), "apu": str(apu), "fpga": str(fpga)}


@pytest.fixture
def profile(fake, key_file, files):
    return Profile(name="fake", host="127.0.0.1", port=fake.port, username="zion", key_path=key_file,
                   rpu_elf=files["rpu"], apu_bin=files["apu"], serial_port="FAKE0", verify_timeout_s=5)


@pytest.fixture
def target(profile, tmp_path):
    t = SshTarget(profile, trust_cb=lambda h, kt, fp: True, known_hosts=tmp_path / "known_hosts")
    t.connect()
    yield t
    t.close()


@pytest.fixture
def hub_sources(fake):
    hub = LogHub()
    src = LogSources(hub, serial_opener=lambda port, baud: fake.dev.serial)
    yield hub, src
    src.stop_all()
