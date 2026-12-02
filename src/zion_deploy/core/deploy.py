"""The deploy engine: validate -> connect state -> preflight -> upload -> (FPGA) -> logs -> RPU -> APU -> verify.

Qt-free. All blocking work happens on the calling thread (the UI runs a Deployer on a worker thread) and
results are reported through an Events object. The target is any object with the SshTarget interface."""
from __future__ import annotations

import posixpath
import shlex
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from zion_deploy.core import elfcheck, steps
from zion_deploy.core.logs import LogHub
from zion_deploy.core.profile import Profile, validate_profile_fields
from zion_deploy.core.session import LogSources
from zion_deploy.core.ssh import Cancelled, SshError


class Status(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    OK = "ok"
    WARN = "warn"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class StepInfo:
    id: str
    title: str
    status: Status = Status.PENDING
    detail: str = ""


@dataclass
class Check:
    label: str
    ok: bool
    detail: str = ""


class DeployError(Exception):
    pass


class Events:
    """Override what you need. The defaults are safe: nothing is confirmed, nothing is printed."""

    def step(self, info: StepInfo) -> None: ...
    def progress(self, done: int, total: int, label: str) -> None: ...
    def note(self, text: str) -> None: ...
    def confirm(self, title: str, reasons: list[str]) -> bool:
        return False
    def finished(self, ok: bool, checks: list[Check]) -> None: ...


RPU_RUNNING_STATES = {"running", "suspended", "crashed", "attached"}


@dataclass
class _Ctx:
    stage: str = ""
    rpu_stage: str = ""
    apu_stage: str = ""
    fpga_files: list[tuple[Path, str]] = field(default_factory=list)
    rpu_mark: int = 0
    apu_mark: int = 0
    serial_ok: bool = False


def validate_local(p: Profile) -> tuple[list[str], list[str]]:
    """(errors, warnings) about the profile and the files on this computer. Touches no network."""
    errs, warns = validate_profile_fields(p), []
    if not p.rpu_elf:
        errs.append("Choose the RPU firmware (ELF). RPU and APU are always deployed as a pair.")
    else:
        e, w = elfcheck.check_rpu_elf(p.rpu_elf)
        errs += e
        warns += w
    if not p.apu_bin:
        errs.append("Choose the APU application. RPU and APU are always deployed as a pair.")
    else:
        e, w = elfcheck.check_apu_bin(p.apu_bin)
        errs += e
        warns += w
    if p.fpga_enabled:
        if not p.fpga_dir:
            errs.append("FPGA image is enabled but no folder is chosen.")
        else:
            e, w = elfcheck.check_fpga_dir(p.fpga_dir)
            errs += e
            warns += w
    return errs, warns


class Deployer:
    def __init__(self, profile: Profile, target, hub: LogHub, sources: LogSources, events: Events,
                 cancel: threading.Event | None = None, poll_s: float = 0.3):
        self.p = profile
        self.t = target
        self.hub = hub
        self.sources = sources
        self.ev = events
        self.cancel = cancel or threading.Event()
        self.poll_s = poll_s
        self.ctx = _Ctx()
        self.steps: list[StepInfo] = []

    # ---- helpers -----------------------------------------------------------------------------------
    @property
    def rp(self) -> str:
        return self.p.remoteproc_path

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def _sh(self, argv, *, stdin: bytes | None = None, check: bool = True, what: str = "", timeout: float = 60):
        self._check_cancel()
        r = self.t.run(argv, stdin=stdin, timeout=timeout)
        if check and r.rc != 0:
            msg = (r.err or r.out or f"exit code {r.rc}").splitlines()
            raise DeployError(f"{what or steps.join(argv)} failed: {msg[-1] if msg else r.rc}")
        return r

    def _rp_state(self) -> str:
        r = self.t.run(steps.rp_read(self.rp, "state"))
        return r.out.strip() if r.rc == 0 else "unknown"

    def _wait_state(self, want: set[str], timeout: float) -> str:
        end = time.monotonic() + timeout
        st = self._rp_state()
        while st not in want and time.monotonic() < end:
            self._check_cancel()
            time.sleep(self.poll_s)
            st = self._rp_state()
        return st

    def _unit_state(self) -> str:
        return self.t.run(steps.unit_active(self.p.apu_unit)).out.strip() or "unknown"

    def _set(self, step: StepInfo, status: Status, detail: str = "") -> None:
        step.status, step.detail = status, detail
        self.ev.step(step)

    # ---- planning ------------------------------------------------------------------------------------
    def plan(self) -> list[StepInfo]:
        s = [StepInfo("validate", "Check files on this computer"),
             StepInfo("preflight", "Check the target"),
             StepInfo("upload", "Copy files to the target")]
        if self.p.fpga_enabled:
            s.append(StepInfo("fpga", "Load FPGA image"))
        s += [StepInfo("logs", "Open the two logs"),
              StepInfo("rpu", "Start RPU firmware (Cortex-R5F)"),
              StepInfo("apu", "Start APU application"),
              StepInfo("verify", "Verify it runs")]
        self.steps = s
        return s

    # ---- local validation (no network) ------------------------------------------------------------------
    def validate_local(self) -> tuple[list[str], list[str]]:
        return validate_local(self.p)

    # ---- the run ------------------------------------------------------------------------------------------
    def run(self) -> bool:
        checks: list[Check] = []
        ok = False
        plan = self.plan()
        for s in plan:
            self.ev.step(s)
        try:
            for s, fn in zip(plan, self._functions(), strict=True):
                self._check_cancel()
                self._set(s, Status.RUNNING)
                try:
                    res = fn()
                except Cancelled:
                    self._set(s, Status.FAILED, "Cancelled")
                    raise
                except (DeployError, SshError) as e:
                    self._set(s, Status.FAILED, str(e))
                    raise DeployError(str(e)) from e
                if s.id == "verify":
                    checks = res
                    bad = [c for c in checks if not c.ok]
                    self._set(s, Status.OK if not bad else Status.FAILED,
                              "All checks passed" if not bad else f"{len(bad)} check(s) failed")
                    ok = not bad
                elif isinstance(res, tuple):
                    self._set(s, Status.WARN, res[1])
                else:
                    self._set(s, Status.OK, res or "")
        except Cancelled:
            self.ev.note("Cancelled.")
        except DeployError as e:
            self.ev.note(f"Stopped: {e}")
        except Exception as e:  # unexpected: never leave the UI waiting
            self.ev.note(f"Unexpected error: {type(e).__name__}: {e}")
        for s in self.steps:
            if s.status in (Status.PENDING, Status.RUNNING):
                self._set(s, Status.SKIPPED if s.status == Status.PENDING else Status.FAILED, s.detail)
        self.ev.finished(ok, checks)
        return ok

    def _functions(self):
        fns = [self._validate, self._preflight, self._upload]
        if self.p.fpga_enabled:
            fns.append(self._fpga)
        fns += [self._logs, self._rpu, self._apu, self._verify]
        return fns

    # ---- steps ---------------------------------------------------------------------------------------------
    def _validate(self):
        errs, warns = self.validate_local()
        if errs:
            raise DeployError(" ".join(errs))
        for w in warns:
            self.ev.note(f"Warning: {w}")
        return ("", " ".join(warns)) if warns else "Files look right"

    def _preflight(self):
        p = self.p
        r = self._sh(steps.uname(), what="Reading the target OS")
        if not r.out.startswith("Linux"):
            raise DeployError(f"The target reports '{r.out}', expected Linux.")
        self._sh(steps.test_dir(self.rp), what=f"Looking for remoteproc at {self.rp} (is this a Zynq UltraScale+ "
                 "with the R5 remoteproc driver?)")
        self._sh(steps.sudo_check(p.use_sudo), what="sudo")
        reasons = []
        st = self._rp_state()
        if st in RPU_RUNNING_STATES:
            fw = self.t.run(steps.rp_read(self.rp, "firmware")).out.strip()
            reasons.append(f"The RPU core is {st}" + (f" with '{fw}'" if fw else "") + " and will be stopped.")
        us = self._unit_state()
        if us in ("active", "activating"):
            reasons.append(f"The unit {p.apu_unit}.service is {us} and will be restarted with the new application.")
        if p.fpga_enabled and self.t.run(steps.have_command("xmutil")).rc != 0:
            raise DeployError("FPGA image requested but 'xmutil' is not installed on the target.")
        if reasons and not self.ev.confirm("Replace what is running on the target?", reasons):
            raise Cancelled()
        self.ctx.stage = self.t.abspath(p.remote_dir)
        return f"{r.out}; RPU {st}; unit {us}"

    def _upload(self):
        p, c = self.p, self.ctx
        self._sh(steps.mkdir(c.stage), what=f"Creating {c.stage}")
        c.rpu_stage = posixpath.join(c.stage, p.fw_name())
        c.apu_stage = posixpath.join(c.stage, p.apu_name())
        items: list[tuple[Path, str, int]] = [(Path(p.rpu_elf), c.rpu_stage, 0o644),
                                              (Path(p.apu_bin), c.apu_stage, 0o755)]
        if p.fpga_enabled:
            fdir = posixpath.join(c.stage, "fpga", p.fpga_app_name())
            self._sh(steps.mkdir(fdir), what=f"Creating {fdir}")
            for f in sorted(Path(p.fpga_dir).iterdir()):
                if f.is_file():
                    dst = posixpath.join(fdir, f.name)
                    items.append((f, dst, 0o644))
                    c.fpga_files.append((f, dst))
        total = sum(f.stat().st_size for f, _, _ in items) or 1
        done = 0
        for local, remote, mode in items:
            base = done

            def cb(sent, _t, base=base, name=local.name):
                self._check_cancel()
                self.ev.progress(base + sent, total, name)

            self.t.put(local, remote, cb)
            self.t.chmod(remote, mode)
            done += local.stat().st_size
            self.ev.progress(done, total, local.name)
        return f"{len(items)} file(s), {total / 1024:.0f} KiB to {c.stage}"

    def _fpga(self):
        p, c = self.p, self.ctx
        app = p.fpga_app_name()
        dst_dir = posixpath.join("/lib/firmware/xilinx", app)
        self.t.run(steps.xmutil(["unloadapp"], p.use_sudo))          # nothing loaded is fine
        for local, staged in c.fpga_files:
            self._sh(steps.install_file(staged, posixpath.join(dst_dir, local.name), "0644", p.use_sudo),
                     what=f"Installing {local.name}")
        r = self._sh(steps.xmutil(["loadapp", app], p.use_sudo), what=f"xmutil loadapp {app}", timeout=120)
        return (r.out.splitlines() or [f"Loaded {app}"])[-1]

    def _logs(self):
        warn = self.sources.start_serial(self.p)
        self.ctx.serial_ok = warn is None
        self.sources.start_journal(self.t, self.p)
        if warn:
            self.hub[LogHub.RPU].append(f"-- {warn} --", system=True)
            return ("", warn)
        return f"RPU log on {self.p.serial_port}; APU log from the journal"

    def _rpu(self):
        p, c = self.p, self.ctx
        st = self._rp_state()
        if st in RPU_RUNNING_STATES:
            self._sh(steps.rp_write(self.rp, "state", p.use_sudo), stdin=b"stop\n", what="Stopping the RPU")
            st = self._wait_state({"offline"}, 10)
            if st != "offline":
                raise DeployError(f"The RPU did not stop (state '{st}').")
        dst = posixpath.join(p.firmware_dir, p.fw_name())
        self._sh(steps.install_file(c.rpu_stage, dst, "0644", p.use_sudo), what=f"Installing {p.fw_name()}")
        if p.rpu_loader_default:
            self._sh(steps.install_file(c.rpu_stage, posixpath.join(p.firmware_dir, "zion-rpu0.elf"), "0644",
                                        p.use_sudo), what="Installing zion-rpu0.elf for zion-rpu-loader")
        self._sh(steps.rp_write(self.rp, "firmware", p.use_sudo), stdin=(p.fw_name() + "\n").encode(),
                 what="Selecting the firmware")
        c.rpu_mark = self.hub[LogHub.RPU].mark()
        self._sh(steps.rp_write(self.rp, "state", p.use_sudo), stdin=b"start\n", what="Starting the RPU")
        st = self._wait_state({"running", "crashed"}, 10)
        if st != "running":
            raise DeployError(f"The RPU did not reach 'running' (state '{st}'). Check the RPU log.")
        return f"{p.fw_name()} running" + (" (also installed as zion-rpu0.elf)" if p.rpu_loader_default else "")

    def _apu(self):
        p, c = self.p, self.ctx
        self.t.run(steps.unit_stop(p.apu_unit, p.use_sudo))             # may not exist yet
        self.t.run(steps.unit_reset_failed(p.apu_unit, p.use_sudo))
        args = shlex.split(p.apu_args, posix=True) if p.apu_args.strip() else []
        c.apu_mark = self.hub[LogHub.APU].mark()
        if p.apu_persistent:
            binary = posixpath.join("/opt/zion-deploy", p.apu_name())
            self._sh(steps.install_file(c.apu_stage, binary, "0755", p.use_sudo), what="Installing the application")
            text = steps.persistent_unit_text(p.apu_unit, binary, args, "/opt/zion-deploy")
            self._sh(steps.unit_file_write(p.apu_unit, p.use_sudo), stdin=text.encode(), what="Writing the unit file")
            self._sh(steps.daemon_reload(p.use_sudo), what="systemctl daemon-reload")
            self._sh(steps.unit_enable_now(p.apu_unit, p.use_sudo), what="Enabling the unit")
        else:
            self._sh(steps.systemd_run(p.apu_unit, c.stage, [c.apu_stage] + args, p.use_sudo),
                     what="Starting the application")
        end = time.monotonic() + 8
        st = self._unit_state()
        while st == "activating" and time.monotonic() < end:
            self._check_cancel()
            time.sleep(self.poll_s)
            st = self._unit_state()
        if st != "active":
            tail = self.t.run(steps.journal_tail(p.apu_unit, p.use_sudo)).out.splitlines()
            raise DeployError(f"{p.apu_unit}.service is '{st}' right after start."
                              + (f" Last output: {tail[-1]}" if tail else ""))
        return (f"{p.apu_unit}.service active" + (" and enabled at boot" if p.apu_persistent else " (until reboot)"))

    def _verify(self) -> list[Check]:
        p, c = self.p, self.ctx
        checks = [Check("RPU core is running", self._rp_state() == "running", f"state: {self._rp_state()}"),
                  Check("APU application is active", self._unit_state() == "active", f"unit: {self._unit_state()}")]
        for label, ch, pat, mark in (("RPU log", LogHub.RPU, p.expect_rpu, c.rpu_mark),
                                     ("APU log", LogHub.APU, p.expect_apu, c.apu_mark)):
            if not pat:
                continue
            if ch == LogHub.RPU and not c.serial_ok:
                checks.append(Check(f"{label} shows /{pat}/", False, "serial port not open"))
                continue
            hit = self.hub[ch].wait_for(pat, p.verify_timeout_s, since=mark, cancelled=self.cancel.is_set)
            checks.append(Check(f"{label} shows /{pat}/", hit is not None,
                                hit.text[:100] if hit else f"not seen within {p.verify_timeout_s} s"))
        self._check_cancel()
        for ch in (LogHub.RPU, LogHub.APU):
            n = sum(1 for ln in self.hub[ch].snapshot() if ln.index >= (c.rpu_mark if ch == LogHub.RPU else c.apu_mark)
                    and not ln.system)
            self.ev.note(f"{self.hub[ch].name}: {n} line(s) since start")
        return checks

    # ---- stop --------------------------------------------------------------------------------------------------
    def stop(self, stop_rpu: bool) -> list[str]:
        """Stop the APU unit and (when asked) the RPU core. Returns what was done."""
        p, done = self.p, []
        us = self._unit_state()
        if us in ("active", "activating"):
            self._sh(steps.unit_stop(p.apu_unit, p.use_sudo), what="Stopping the application")
            done.append(f"stopped {p.apu_unit}.service")
        if stop_rpu and self._rp_state() in RPU_RUNNING_STATES:
            self._sh(steps.rp_write(self.rp, "state", p.use_sudo), stdin=b"stop\n", what="Stopping the RPU")
            st = self._wait_state({"offline"}, 10)
            done.append(f"RPU {st}")
        return done
