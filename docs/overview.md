# Zion-Deploy

A desktop app (macOS, Windows, Linux) that copies an **RPU firmware** and an **APU application** from your computer to a
Kria KV260 / Zynq UltraScale+ board, enables and runs them **as a pair**, optionally loads an **FPGA image** first, and shows
the **RPU log** (from the board's UART) and the **APU log** (from the target) side by side so you can see that it runs.

![Zion Deploy after a successful deploy to the simulated target](../doc/screenshots/demo-deployed.png)

AGPL-3.0 licensed. Part of the [Zion](https://github.com/soccentric-zion) platform; the apps it deploys are typically
[Zion-RPU](https://github.com/soccentric-zion/Zion-RPU) and [Zion-APU](https://github.com/soccentric-zion/Zion-APU).

## What it does

1. **You point at files on your computer:** the RPU firmware (`.elf`), the APU application, and (optionally) an FPGA app folder
   (`*.bit.bin`, `*.dtbo`, `shell.json`). The app checks them first: it warns about a wrong architecture (for example a macOS
   or x86 binary) and refuses to continue unless **both** RPU and APU are chosen.
2. **Deploy & Run** connects over SSH, copies the files over SFTP, optionally loads the FPGA image with `xmutil`, starts the
   RPU through remoteproc, and starts the APU application as a systemd unit.
3. **Two live logs.** The RPU pane reads the board's USB-UART with a serial port on your computer. The APU pane follows the
   unit's `journalctl` on the target. Both have timestamps, severity colours, filter, pause, copy and save.
4. **It verifies.** The RPU core must be `running` and the APU unit `active`; optional "must show" texts must also appear in the
   matching log within a timeout. The result is a checklist, not a guess.
5. **Enable at boot (optional).** *Keep it after a reboot* installs an enabled systemd unit; *also install as zion-rpu0.elf* lets
   `zion-rpu-loader` start the firmware at boot.

It never replaces something that is running without asking: if the RPU core or the APU unit is already running, a dialog
names what will be stopped and you confirm.

## Try it without hardware

```bash
git clone https://github.com/soccentric-zion/Zion-Deploy && cd Zion-Deploy
make demo
```

`make demo` starts a simulated KV260 inside the app (an SSH/SFTP server with a scripted shell and a fake UART) and sample files.
Press **Deploy & Run** and watch every step and both logs. Your real targets and known hosts are not touched.

## Use it with a board

Requirements on the **target** are in [doc/target-setup.md](../doc/target-setup.md): SSH with your key, passwordless `sudo` for the
login user, the R5 remoteproc driver, `systemd`, and (for FPGA) `xmutil`. On your computer you need the board's UART cable for
the RPU log (a serial port; on Linux your user must be in the `dialout` group).

```bash
make run          # or run the packaged app from dist/ (see below)
```

1. **Manage…** → *New*: host or IP, user, key (empty = ssh-agent / `~/.ssh`), serial port.
2. Choose the RPU firmware and the APU application (drag a file onto the field or *Choose…*).
3. *Deploy & Run*. The first connection asks you to trust the board's host key (fingerprint shown); a changed key is refused.
4. Read the checklist and the two logs. *Stop target…* stops the APU unit, and the RPU core if you choose to.

Passwords are asked for only when no key works, are used for that connection only and are never stored. Target profiles store
paths and names, no secrets.

## Build, test, package

```bash
make check        # ruff + pyflakes + all tests (headless)
make package      # standalone app for THIS OS into dist/  (run on macOS, Windows/Git Bash, Linux)
```

Tests run without hardware and without a display: core unit tests, SSH/SFTP integration against the in-process fake target,
full deploy scenarios (pair rule, confirmation, failures, cancel, FPGA, persistence), and a headless UI test of the real window.
`ZION_DEPLOY_SHOTS=<dir> pytest tests/test_ui_smoke.py` also saves a screenshot of every screen.

## Layout

```
src/zion_deploy/
  core/       profile, command builders (steps.py), SshTarget, Deployer, serial + journal log sources   (no Qt)
  ui/         theme (macOS light), widgets, dialogs, controller (worker threads), main window
  devtools/   fake_target.py (simulated KV260), demo.py
tests/        unit, integration (fake target) and headless UI tests
doc/          architecture, target setup
```

## Status and limits

- **Verified:** everything above against the fake target, on Linux; the packaged Linux build starts. CI builds and tests on
  Linux, macOS and Windows.
- **Not verified:** a real KV260. The command sequence (remoteproc sysfs, `systemd-run`, `xmutil`) follows the documented interfaces
  of those tools but has only been run against the simulator. Expect to adjust `remoteproc` path or sudo setup on the first
  real board.
- The RPU log only works if the firmware prints to the UART you connected.
- Only one target connection at a time; one RPU core (`remoteproc0`) per profile.

## Contributing

See the organisation's [contributing guide](https://github.com/soccentric-zion/.github/blob/main/CONTRIBUTING.md).

## License

Dual licensed.

- **AGPL-3.0-only:** free for personal use, education, research and prototyping. You can also ship it if you publish your source as the [AGPL](../LICENSE) requires.
- **Production license:** for products that keep their source closed, contact info@soccentric.com.

Third-party code in this repository keeps its own license.
