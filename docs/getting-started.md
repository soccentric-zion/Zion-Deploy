# Getting started with Zion-Deploy

## Prerequisites

- Python and Make.
- For a real board: SSH with your key, passwordless `sudo`, the R5 remoteproc driver, `systemd`, `xmutil` for FPGA images, and the board's UART cable.

## Build

```bash
make build     # standalone app in dist/
```

## Run

```bash
make demo   # built-in simulated target, no hardware
make run    # against a real target
```

## Test

```bash
make test
make check   # lint and tests
```

## Troubleshooting

- On Linux your user must be in the `dialout` group to read the board's serial port.
- A changed SSH host key is refused.
- The README refers to `doc/target-setup.md`, which is not in the repository.
