"""Remote command builders. Every command is an argv list; nothing here ever builds a shell string from
user text. The SSH layer joins an argv with shlex.quote, so a file name with a space or a quote is safe.

The set of commands is deliberately small and fixed (it is also what the fake target understands)."""
from __future__ import annotations

import posixpath
import shlex


def sudo(argv: list[str], use_sudo: bool) -> list[str]:
    return (["sudo", "-n"] + argv) if use_sudo else list(argv)


def join(argv: list[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)


# ---- probes (no privileges needed) ------------------------------------------------------------
def uname() -> list[str]:
    return ["uname", "-sm"]


def test_dir(path: str) -> list[str]:
    return ["test", "-d", path]


def sudo_check(use_sudo: bool) -> list[str]:
    return sudo(["true"], use_sudo)


def rp_read(rp: str, attr: str) -> list[str]:
    return ["cat", posixpath.join(rp, attr)]


def unit_active(unit: str) -> list[str]:
    return ["systemctl", "is-active", f"{unit}.service"]


def have_command(name: str) -> list[str]:
    return ["which", name]


def mkdir(path: str) -> list[str]:
    return ["mkdir", "-p", path]


# ---- RPU (remoteproc) ----------------------------------------------------------------------------
def rp_write(rp: str, attr: str, use_sudo: bool) -> list[str]:
    """Write stdin into a remoteproc sysfs attribute (no shell redirection: tee reads stdin)."""
    return sudo(["tee", posixpath.join(rp, attr)], use_sudo)


def install_file(src: str, dst: str, mode: str, use_sudo: bool) -> list[str]:
    return sudo(["install", "-D", "-m", mode, src, dst], use_sudo)


# ---- APU (systemd) --------------------------------------------------------------------------------
def unit_stop(unit: str, use_sudo: bool) -> list[str]:
    return sudo(["systemctl", "stop", f"{unit}.service"], use_sudo)


def unit_reset_failed(unit: str, use_sudo: bool) -> list[str]:
    return sudo(["systemctl", "reset-failed", f"{unit}.service"], use_sudo)


def systemd_run(unit: str, workdir: str, argv: list[str], use_sudo: bool) -> list[str]:
    return sudo(["systemd-run", f"--unit={unit}", "--description=Zion-Deploy APU application",
                 "--property=Restart=no", f"--property=WorkingDirectory={workdir}"] + argv, use_sudo)


def unit_file_write(unit: str, use_sudo: bool) -> list[str]:
    return sudo(["tee", f"/etc/systemd/system/{unit}.service"], use_sudo)


def daemon_reload(use_sudo: bool) -> list[str]:
    return sudo(["systemctl", "daemon-reload"], use_sudo)


def unit_enable_now(unit: str, use_sudo: bool) -> list[str]:
    return sudo(["systemctl", "enable", "--now", f"{unit}.service"], use_sudo)


def unit_disable(unit: str, use_sudo: bool) -> list[str]:
    return sudo(["systemctl", "disable", "--now", f"{unit}.service"], use_sudo)


def journal_tail(unit: str, use_sudo: bool, n: int = 15) -> list[str]:
    return sudo(["journalctl", "-u", f"{unit}.service", "-n", str(n), "-o", "cat", "--no-pager"], use_sudo)


def journal_follow(unit: str, use_sudo: bool) -> list[str]:
    # -n 0: only new lines; -o cat: message text only (the app adds its own timestamps)
    return sudo(["journalctl", "-u", f"{unit}.service", "-f", "-n", "0", "-o", "cat", "--no-pager"], use_sudo)


def persistent_unit_text(unit: str, binary: str, args: list[str], workdir: str) -> str:
    def q(s: str) -> str:  # systemd ExecStart quoting
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"' if (not s or any(c in s for c in ' \t"\\')) else s
    exec_line = " ".join([q(binary)] + [q(a) for a in args])
    return (f"[Unit]\nDescription=Zion-Deploy APU application ({unit})\nAfter=network.target\n\n"
            f"[Service]\nExecStart={exec_line}\nWorkingDirectory={workdir}\nRestart=on-failure\n\n"
            "[Install]\nWantedBy=multi-user.target\n")


# ---- FPGA (xmutil / dfx-mgr) -----------------------------------------------------------------------
def xmutil(sub: list[str], use_sudo: bool) -> list[str]:
    return sudo(["xmutil"] + sub, use_sudo)
