"""Small themed modal dialogs: trust a host key, ask for a password, confirm a replacement, choose what to stop."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from zion_deploy.ui.widgets.basic import label


class _Base(QDialog):
    def __init__(self, title: str, parent: QWidget | None, width: int = 460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(width)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(24, 24, 24, 16)
        self.root.setSpacing(12)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)

    def add_button(self, text: str, result: int, primary: bool = False, danger: bool = False) -> QPushButton:
        b = QPushButton(text)
        if primary:
            b.setProperty("role", "primary")
            b.setDefault(True)
        if danger:
            b.setProperty("role", "danger")
        b.clicked.connect(lambda: self.done(result))
        self.buttons.addWidget(b)
        return b

    def finish(self) -> None:
        row = QHBoxLayout()
        row.addStretch(1)
        row.addLayout(self.buttons)
        self.root.addSpacing(8)
        self.root.addLayout(row)


class TrustDialog(_Base):
    def __init__(self, host: str, key_type: str, fingerprint: str, parent=None):
        super().__init__("Trust this device?", parent, 520)
        self.root.addWidget(label("Trust this device?", "title"))
        self.root.addWidget(label(f"This is the first connection to {host}. Check that the fingerprint matches "
                                  "the device before you continue.", wrap=True))
        fp = QLabel(f"{key_type}\n{fingerprint}")
        fp.setProperty("mono", True)
        fp.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fp.setWordWrap(True)
        fp.setStyleSheet("QLabel { font-family: Menlo, Consolas, 'DejaVu Sans Mono', monospace; font-size: 12px; }")
        self.root.addWidget(fp)
        self.add_button("Cancel", 0)
        self.add_button("Trust and Connect", 1, primary=True)
        self.finish()


class PasswordDialog(_Base):
    def __init__(self, who: str, parent=None):
        super().__init__("Password", parent, 420)
        self.root.addWidget(label("Password needed", "title"))
        self.root.addWidget(label(f"No SSH key was accepted for {who}. The password is used for this connection "
                                  "only and is never saved.", wrap=True))
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText("Password")
        self.root.addWidget(self.edit)
        self.add_button("Cancel", 0)
        ok = self.add_button("Connect", 1, primary=True)
        self.edit.returnPressed.connect(ok.click)
        self.finish()

    def password(self) -> str:
        return self.edit.text()


class ConfirmDialog(_Base):
    def __init__(self, title: str, reasons: list[str], action: str, parent=None):
        super().__init__(title, parent, 520)
        self.root.addWidget(label(title, "title"))
        for r in reasons:
            lb = label("•  " + r, wrap=True)
            self.root.addWidget(lb)
        self.add_button("Cancel", 0)
        self.add_button(action, 1, primary=True)
        self.finish()


class StopDialog(_Base):
    """Result codes: 0 cancel, 1 stop the APU application only, 2 stop the APU application and the RPU core."""

    def __init__(self, parent=None):
        super().__init__("Stop on the target", parent, 520)
        self.root.addWidget(label("Stop what is running?", "title"))
        self.root.addWidget(label("The APU application is a systemd unit and is stopped first. Stopping the RPU "
                                  "core halts its real-time work.", wrap=True))
        self.add_button("Cancel", 0)
        self.add_button("Stop APU only", 1)
        self.add_button("Stop APU and RPU", 2, primary=True)
        self.finish()
