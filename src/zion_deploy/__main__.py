"""Entry point: `zion-deploy` or `python -m zion_deploy`  (`--demo` runs against a simulated target)."""
from __future__ import annotations

import argparse
import sys

from zion_deploy import __version__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zion-deploy", description="Deploy an RPU firmware + APU application pair to a Zion/Kria target.")
    ap.add_argument("--demo", action="store_true", help="run against a built-in simulated target (no hardware)")
    ap.add_argument("--version", action="version", version=f"zion-deploy {__version__}")
    args = ap.parse_args(argv)

    demo = None
    if args.demo:
        from zion_deploy.devtools.demo import (
            start_demo,  # sets ZION_DEPLOY_CONFIG_DIR before anything reads it
        )
        demo = start_demo()

    from PySide6.QtWidgets import QApplication

    from zion_deploy.core.profile import ProfileStore
    from zion_deploy.ui.app import apply_theme
    from zion_deploy.ui.controller import Controller
    from zion_deploy.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Zion Deploy")
    app.setOrganizationName("Soccentric")
    app.setApplicationVersion(__version__)
    apply_theme(app)
    store = demo.store if demo else ProfileStore()
    ctl = Controller(store, serial_opener=demo.serial_opener if demo else None)
    win = MainWindow(store, ctl, demo=bool(demo))
    win.show()
    rc = app.exec()
    if demo:
        demo.close()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
