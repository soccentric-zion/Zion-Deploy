# Zion-Deploy

## Overview

Zion-Deploy is a PySide6 desktop app (macOS, Windows, Linux) that copies an RPU firmware and an APU application to a Kria KV260 / Zynq UltraScale+ board, runs them as a pair, and shows both logs.

## How it fits

![How Zion-Deploy fits in](docs/diagrams/system.drawio.svg)

It deploys over SSH/SFTP to the board; the applications are typically those built from Zion-APU and Zion-RPU.

## Getting started

See [Getting started](docs/getting-started.md).

Background and reference: [docs/overview.md](docs/overview.md).

## License

Dual licensed: AGPL-3.0-only (see [LICENSE](LICENSE)), or a production license for closed-source products (contact info@soccentric.com). Third-party code keeps its own license.
