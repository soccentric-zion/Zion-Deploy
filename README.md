# Zion-Deploy

Desktop app that copies an RPU firmware and a Linux program to an AMD Kria KV260, starts both and checks that they run.

It is for developers who work on the real-time (RPU) and Linux (APU) parts together and want to test a new build without making a new image. The files usually come from [Zion-RPU](https://github.com/soccentric-zion/Zion-RPU) and [Zion-APU](https://github.com/soccentric-zion/Zion-APU).

## Features

- Upload an RPU firmware file and an APU program over SSH
- Optionally load an FPGA design first
- Start the RPU through remoteproc and the APU program as a systemd service
- Show the RPU serial log and the APU log side by side
- Save board settings as profiles
- Demo mode that needs no board

## Status

Version 0.1.0. The tests use a simulated board. Deployment to a **real KV260 has not been verified**.

## Requirements

On the PC:

- Python 3.10 or newer and GNU Make
- Optionally, a serial connection to see the RPU log

On the board:

- Linux with SSH, systemd and remoteproc support
- A user that can run `sudo` without a password prompt
- `xmutil`, if you load an FPGA design

## Quick start

```bash
git clone https://github.com/soccentric-zion/Zion-Deploy.git
cd Zion-Deploy
make demo      # try the app with a simulated board
make run       # start the app
```

To deploy:

1. Create a profile with the address and user of the board.
2. Connect, and check the host key that the app shows the first time.
3. Choose the RPU `.elf` file and the APU program.
4. Optionally choose a folder with the FPGA design.
5. Deploy, and wait for the check to finish.

## Configuration

Profile defaults:

| Setting | Default |
|---|---|
| SSH port | 22 |
| User | `zion` |
| Folder on the board | `zion-deploy` |
| RPU control | `/sys/class/remoteproc/remoteproc0` |
| Firmware folder | `/lib/firmware` |
| Service name | `zion-deploy-apu` |
| Serial speed | 115200 baud |
| Check timeout | 20 seconds |

An FPGA folder must contain a `.bit.bin` file, a `.dtbo` file and `shell.json`.

Profiles are stored in `~/.config/zion-deploy` on Linux; set `ZION_DEPLOY_CONFIG_DIR` to use another folder. Passwords are not stored. If the host key of a board changes, the app refuses to connect.

## Commands

| Command | Purpose |
|---|---|
| `make run` | Start the app |
| `make demo` | Start it with a simulated board |
| `make build` | Build a standalone app in `dist/` |
| `make test` | Run the tests |
| `make lint` | Check the code |
| `make check` | Run the checks and tests |
| `make docker-test` | Run the tests in Docker |
| `make clean`, `make distclean` | Delete build output |
| `make help` | List all targets |

## Testing

`make test` runs without a display or a board.

## Repository layout

| Path | Contents |
|---|---|
| `src/zion_deploy/` | The app |
| `tests/` | Tests |
| `docker/` | Build and test container |
| `docs/` | Guides and the system diagram |

## How it fits

![How Zion-Deploy fits in](docs/diagrams/system.drawio.svg)

It deploys over SSH and SFTP to the board. The applications are typically those built from Zion-APU and Zion-RPU.

## Documentation

- [Getting started](docs/getting-started.md)
- [Overview](docs/overview.md)
- [Changelog](CHANGELOG.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md), not in a public issue.

## License

Dual licensed: AGPL-3.0-only ([LICENSE](LICENSE)) or a [proprietary license](LICENSE-PROPRIETARY.md). Third-party code keeps its own license.
