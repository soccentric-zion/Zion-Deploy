import threading

from conftest import elf_bytes

from zion_deploy.core.deploy import Check, Deployer, Events, Status
from zion_deploy.core.logs import LogHub


class Rec(Events):
    def __init__(self, answer=True):
        self.steps, self.notes, self.confirms, self.progress_calls = {}, [], [], []
        self.answer, self.result = answer, None

    def step(self, info):
        self.steps[info.id] = (info.status, info.detail)

    def note(self, text):
        self.notes.append(text)

    def progress(self, done, total, label):
        self.progress_calls.append((done, total, label))

    def confirm(self, title, reasons):
        self.confirms.append(reasons)
        return self.answer

    def finished(self, ok, checks):
        self.result = (ok, checks)


def make(profile, target, hub_sources, answer=True, cancel=None):
    hub, src = hub_sources
    ev = Rec(answer)
    return Deployer(profile, target, hub, src, ev, cancel=cancel, poll_s=0.05), ev, hub


def status_of(ev, sid):
    return ev.steps[sid][0]


def test_full_deploy_runs_pair_and_verifies(profile, target, hub_sources, fake):
    profile.expect_rpu, profile.expect_apu = r"link: up", r"Heartbeat from RPU"
    d, ev, hub = make(profile, target, hub_sources)
    assert d.run() is True
    ok, checks = ev.result
    assert ok and all(c.ok for c in checks) and len(checks) == 4
    dev = fake.dev
    assert dev.rp_state == "running" and dev.rp_firmware == "zion-link-rpu.elf"
    assert dev.exists("/lib/firmware/zion-link-rpu.elf")
    assert dev.units["zion-deploy-apu"] == "active"
    assert dev.unit_cmd["zion-deploy-apu"][0] == "/home/zion/zion-deploy/zion-apud"
    assert [status_of(ev, s) for s in ("validate", "preflight", "upload", "logs", "rpu", "apu", "verify")] == [Status.OK] * 7
    assert any("RPU (UART)" in n for n in ev.notes)
    # both logs really received the target's output
    assert any("Cortex-R5F" in ln.text for ln in hub[LogHub.RPU].snapshot())
    assert any("zion-apud started" in ln.text for ln in hub[LogHub.APU].snapshot())
    assert ev.progress_calls[-1][0] == ev.progress_calls[-1][1]


def test_command_order_logs_open_before_cores_start(profile, target, hub_sources, fake):
    d, ev, _ = make(profile, target, hub_sources)
    d.run()
    cmds = [" ".join(c) for c in fake.dev.commands]
    i_journal = next(i for i, c in enumerate(cmds) if "journalctl" in c and "-f" in c)
    i_rpu_start = next(i for i, c in enumerate(cmds) if c.startswith("sudo -n tee") and c.endswith("/state"))
    i_apu = next(i for i, c in enumerate(cmds) if "systemd-run" in c)
    assert i_journal < i_rpu_start < i_apu               # journal followed first, RPU before APU


def test_pair_is_required(profile, target, hub_sources):
    profile.apu_bin = ""
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    assert status_of(ev, "validate") == Status.FAILED and "pair" in ev.steps["validate"][1]
    assert status_of(ev, "preflight") == Status.SKIPPED
    profile.apu_bin, profile.rpu_elf = "/x/app", ""
    d2, ev2, _ = make(profile, target, hub_sources)
    d2.run()
    assert "RPU firmware" in ev2.steps["validate"][1]


def test_wrong_architecture_warns_but_continues(profile, target, hub_sources, files):
    from pathlib import Path
    Path(files["apu"]).write_bytes(elf_bytes(62, 64))     # an x86-64 binary picked by mistake
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is True
    assert status_of(ev, "validate") == Status.WARN and "x86-64" in ev.steps["validate"][1]


def test_nothing_is_touched_when_validation_fails(profile, target, hub_sources, fake):
    profile.rpu_elf = "/does/not/exist.elf"
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    assert fake.dev.commands == []                         # not even a probe reached the target


def test_replacing_running_firmware_needs_confirmation(profile, target, hub_sources, fake):
    dev = fake.dev
    dev.rp_state, dev.rp_firmware = "running", "old.elf"
    dev.units["zion-deploy-apu"] = "active"
    d, ev, _ = make(profile, target, hub_sources, answer=False)
    assert d.run() is False
    assert len(ev.confirms) == 1 and any("old.elf" in r for r in ev.confirms[0])
    assert any("zion-deploy-apu" in r for r in ev.confirms[0])
    assert dev.rp_state == "running" and dev.rp_firmware == "old.elf"      # untouched
    assert not any(c[:3] == ["sudo", "-n", "tee"] for c in dev.commands)    # nothing written
    assert status_of(ev, "upload") == Status.SKIPPED


def test_confirmed_replacement_stops_then_restarts(profile, target, hub_sources, fake):
    dev = fake.dev
    dev.rp_state, dev.rp_firmware = "running", "old.elf"
    dev.units["zion-deploy-apu"] = "active"
    d, ev, _ = make(profile, target, hub_sources, answer=True)
    assert d.run() is True
    assert dev.rp_firmware == "zion-link-rpu.elf" and dev.rp_state == "running"


def test_sudo_requiring_password_fails_early(profile, target, hub_sources, fake):
    fake.dev.sudo_ok = False
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    assert status_of(ev, "preflight") == Status.FAILED and "sudo" in ev.steps["preflight"][1]
    assert status_of(ev, "upload") == Status.SKIPPED


def test_target_without_remoteproc(profile, target, hub_sources, fake):
    fake.dev.have_remoteproc = False
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False and "remoteproc" in ev.steps["preflight"][1]


def test_rpu_that_crashes_is_reported_and_apu_not_started(profile, target, hub_sources, fake, files):
    from pathlib import Path
    bad = Path(files["rpu"]).with_name("bad-fw.elf")
    bad.write_bytes(elf_bytes(40, 32))
    profile.rpu_elf = str(bad)
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    assert status_of(ev, "rpu") == Status.FAILED and "crashed" in ev.steps["rpu"][1]
    assert status_of(ev, "apu") == Status.SKIPPED and "zion-deploy-apu" not in fake.dev.units


def test_apu_that_exits_immediately_shows_its_last_output(profile, target, hub_sources, fake, files):
    from pathlib import Path
    crash = Path(files["apu"]).with_name("crashy-app")
    crash.write_bytes(elf_bytes(183, 64))
    profile.apu_bin = str(crash)
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    assert status_of(ev, "apu") == Status.FAILED and "exited with status 1" in ev.steps["apu"][1]


def test_expected_text_missing_fails_verify(profile, target, hub_sources):
    profile.expect_apu, profile.verify_timeout_s = r"THIS NEVER APPEARS", 1
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False
    ok, checks = ev.result
    assert not ok and [c.ok for c in checks] == [True, True, False]
    assert "not seen within" in checks[2].detail


def test_serial_unavailable_is_a_warning_and_rpu_check_fails(profile, target, fake, hub_sources):
    hub = LogHub()
    from zion_deploy.core.session import LogSources
    src = LogSources(hub, serial_opener=lambda p, b: (_ for _ in ()).throw(PermissionError("Permission denied")))
    profile.expect_rpu = "link"
    ev = Rec()
    d = Deployer(profile, target, hub, src, ev, poll_s=0.05)
    assert d.run() is False
    assert status_of(ev, "logs") == Status.WARN and "dialout" in ev.steps["logs"][1]
    assert status_of(ev, "rpu") == Status.OK
    assert [c.ok for c in ev.result[1]] == [True, True, False]
    src.stop_all()


def test_no_serial_port_chosen_is_a_warning(profile, target, hub_sources):
    profile.serial_port = ""
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is True
    assert status_of(ev, "logs") == Status.WARN


def test_fpga_image_is_installed_and_loaded(profile, target, hub_sources, fake, files):
    profile.fpga_enabled, profile.fpga_dir = True, files["fpga"]
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is True
    dev = fake.dev
    assert dev.xm_loaded == "kv260-demo"
    for n in ("kv260-demo.bit.bin", "kv260-demo.dtbo", "shell.json"):
        assert dev.exists(f"/lib/firmware/xilinx/kv260-demo/{n}")
    verbs = [c[3] for c in dev.commands if c[:3] == ["sudo", "-n", "xmutil"]]
    assert verbs == ["unloadapp", "loadapp"]
    assert "Accelerator loaded" in ev.steps["fpga"][1]


def test_fpga_folder_must_be_complete(profile, target, hub_sources, tmp_path):
    empty = tmp_path / "emptyfpga"
    empty.mkdir()
    profile.fpga_enabled, profile.fpga_dir = True, str(empty)
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False and "bit.bin" in ev.steps["validate"][1]


def test_fpga_needs_xmutil(profile, target, hub_sources, fake, files):
    fake.dev.have_xmutil = False
    profile.fpga_enabled, profile.fpga_dir = True, files["fpga"]
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is False and "xmutil" in ev.steps["preflight"][1]


def test_persistent_install_enables_unit_and_loader_default(profile, target, hub_sources, fake):
    profile.apu_persistent = True
    profile.rpu_loader_default = True
    profile.apu_args = '--config "/etc/my app.conf" -v'
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is True
    dev = fake.dev
    assert dev.exists("/opt/zion-deploy/zion-apud")
    unit = dev.unit_files["zion-deploy-apu"]
    assert 'ExecStart=/opt/zion-deploy/zion-apud --config "/etc/my app.conf" -v' in unit and "WantedBy" in unit
    assert dev.exists("/lib/firmware/zion-rpu0.elf")
    assert "enabled at boot" in ev.steps["apu"][1]


def test_cancel_during_upload_stops_cleanly(profile, target, hub_sources, fake, files):
    from pathlib import Path
    Path(files["apu"]).write_bytes(elf_bytes(183, 64, 3_000_000))
    cancel = threading.Event()
    d, ev, _ = make(profile, target, hub_sources, cancel=cancel)
    orig = ev.progress

    def progress(done, total, label):
        orig(done, total, label)
        if done > 200_000:
            cancel.set()

    ev.progress = progress
    assert d.run() is False
    assert status_of(ev, "upload") == Status.FAILED and "Cancelled" in ev.steps["upload"][1]
    assert status_of(ev, "rpu") == Status.SKIPPED and fake.dev.rp_state == "offline"
    assert not fake.dev.exists("/home/zion/zion-deploy/zion-apud.part")


def test_stop_stops_apu_and_optionally_rpu(profile, target, hub_sources, fake):
    d, ev, _ = make(profile, target, hub_sources)
    assert d.run() is True
    done = d.stop(stop_rpu=False)
    assert fake.dev.units["zion-deploy-apu"] == "inactive" and fake.dev.rp_state == "running" and len(done) == 1
    done = d.stop(stop_rpu=True)
    assert fake.dev.rp_state == "offline" and "RPU offline" in done
    assert d.stop(stop_rpu=True) == []                    # nothing left to stop


def test_second_deploy_over_a_first_one(profile, target, hub_sources, fake):
    d, ev, _ = make(profile, target, hub_sources, answer=True)
    assert d.run() is True
    d2, ev2, _ = make(profile, target, hub_sources, answer=True)
    assert d2.run() is True and len(ev2.confirms) == 1     # it noticed the first deploy and asked


def test_check_dataclass():
    assert Check("a", True).detail == ""
