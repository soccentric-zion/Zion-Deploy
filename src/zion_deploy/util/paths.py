"""Per-OS config locations. No Qt import so the core stays testable."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = "ZionDeploy"


def config_dir() -> Path:
    override = os.environ.get("ZION_DEPLOY_CONFIG_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_DIR
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_DIR
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "zion-deploy"
    base.mkdir(parents=True, exist_ok=True)
    return base
