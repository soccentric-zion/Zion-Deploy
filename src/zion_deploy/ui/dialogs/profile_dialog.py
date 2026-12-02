"""Manage targets: a list on the left, the selected target's settings on the right. Works on copies and writes to the
store only on Done."""
from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from zion_deploy.core.profile import Profile, ProfileStore, validate_profile_fields
from zion_deploy.core.serial_log import list_ports
from zion_deploy.ui.theme import icons
from zion_deploy.ui.widgets.basic import label

BAUDS = ["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"]


class ProfileDialog(QDialog):
    def __init__(self, store: ProfileStore, current_id: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Targets")
        self.setMinimumSize(900, 720)
        self.store = store
        self.items = [copy.deepcopy(p) for p in store.profiles]
        self._loading = False
        self.selected_id = current_id

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 16)
        root.setSpacing(16)
        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.list = QListWidget()
        self.list.setFixedWidth(220)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_new = QPushButton("New")
        self.btn_dup = QPushButton("Duplicate")
        self.btn_del = QPushButton("Delete")
        self.btn_del.setProperty("role", "danger")
        for b in (self.btn_new, self.btn_dup, self.btn_del):
            row.addWidget(b)
        left.addLayout(row)
        body.addLayout(left)

        form_host = QWidget()
        form = QFormLayout(form_host)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.name = QLineEdit()
        self.host = QLineEdit()
        self.host.setPlaceholderText("IP address or host name of the board")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.port.setFixedWidth(96)
        self.user = QLineEdit()
        self.key = QLineEdit()
        self.key.setPlaceholderText("Empty: use ssh-agent and the keys in ~/.ssh")
        key_btn = QPushButton("Choose…")
        key_btn.setIcon(icons.icon("folder", "#1D1D1F"))
        key_btn.setIconSize(QSize(16, 16))
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        key_row.addWidget(key_btn)
        self.sudo = QCheckBox("Use passwordless sudo for privileged commands")
        self.stage = QLineEdit()
        self.stage.setPlaceholderText("zion-deploy  (relative to the login home)")
        self.rp = QLineEdit()
        self.fwdir = QLineEdit()
        self.serial = QComboBox()
        self.serial.setEditable(True)
        self.serial.setMinimumWidth(220)
        refresh = QPushButton()
        refresh.setProperty("role", "flat")
        refresh.setIcon(icons.icon("refresh", "#6E6E73"))
        refresh.setIconSize(QSize(16, 16))
        refresh.setFixedSize(28, 28)
        refresh.setToolTip("Rescan serial ports")
        self.baud = QComboBox()
        self.baud.addItems(BAUDS)
        ser_row = QHBoxLayout()
        ser_row.setSpacing(8)
        ser_row.addWidget(self.serial, 1)
        ser_row.addWidget(refresh)
        ser_row.addWidget(self.baud)
        self.fwname = QLineEdit()
        self.fwname.setPlaceholderText("Empty: the file's own name")
        self.unit = QLineEdit()
        self.fpga_app = QLineEdit()
        self.fpga_app.setPlaceholderText("Empty: the folder's name")

        form.addRow("Name", self.name)
        form.addRow("Host", self.host)
        form.addRow("SSH port", self._left(self.port))
        form.addRow("User", self.user)
        form.addRow("SSH key", key_row)
        form.addRow("", self.sudo)
        form.addRow("Staging folder", self.stage)
        form.addRow("remoteproc", self.rp)
        form.addRow("Firmware folder", self.fwdir)
        form.addRow("RPU serial port", ser_row)
        form.addRow("Firmware name", self.fwname)
        form.addRow("APU unit name", self.unit)
        form.addRow("FPGA app name", self.fpga_app)
        right = QVBoxLayout()
        right.addWidget(form_host)
        self.problem = label("", "hint-error", wrap=True)
        right.addWidget(self.problem)
        right.addStretch(1)
        body.addLayout(right, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        done = QPushButton("Done")
        done.setProperty("role", "primary")
        done.setDefault(True)
        foot.addWidget(done)
        root.addLayout(foot)

        self._fields = [self.name, self.host, self.user, self.key, self.stage, self.rp, self.fwdir, self.fwname,
                        self.unit, self.fpga_app]
        for w in self._fields:
            w.textEdited.connect(self._store)
        self.port.valueChanged.connect(self._store)
        self.sudo.toggled.connect(self._store)
        self.serial.currentTextChanged.connect(self._store)
        self.baud.currentTextChanged.connect(self._store)
        key_btn.clicked.connect(self._pick_key)
        refresh.clicked.connect(self._scan_ports)
        self.btn_new.clicked.connect(self._new)
        self.btn_dup.clicked.connect(self._dup)
        self.btn_del.clicked.connect(self._delete)
        done.clicked.connect(self._done)
        self.list.currentRowChanged.connect(self._select)

        self._scan_ports()
        self._reload_list(select_id=current_id)

    @staticmethod
    def _left(w: QWidget) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        lay.addStretch(1)
        return host

    # ---- list -------------------------------------------------------------------------------------------------
    def _reload_list(self, select_id: str = "") -> None:
        self._loading = True
        self.list.clear()
        for p in self.items:
            self.list.addItem(p.name or "(unnamed)")
        self._loading = False
        idx = next((i for i, p in enumerate(self.items) if p.id == select_id), 0 if self.items else -1)
        self.list.setCurrentRow(idx)
        self._select(idx)

    def _cur(self) -> Profile | None:
        r = self.list.currentRow()
        return self.items[r] if 0 <= r < len(self.items) else None

    def _select(self, row: int) -> None:
        p = self._cur()
        form_on = p is not None
        for w in self._fields + [self.port, self.sudo, self.serial, self.baud]:
            w.setEnabled(form_on)
        self.btn_dup.setEnabled(form_on)
        self.btn_del.setEnabled(form_on)
        if p is None:
            return
        self._loading = True
        self.selected_id = p.id
        self.name.setText(p.name)
        self.host.setText(p.host)
        self.port.setValue(p.port)
        self.user.setText(p.username)
        self.key.setText(p.key_path)
        self.sudo.setChecked(p.use_sudo)
        self.stage.setText(p.remote_dir)
        self.rp.setText(p.remoteproc_path)
        self.fwdir.setText(p.firmware_dir)
        self.serial.setCurrentText(p.serial_port)
        self.baud.setCurrentText(str(p.baud))
        self.fwname.setText(p.rpu_fw_name)
        self.unit.setText(p.apu_unit)
        self.fpga_app.setText(p.fpga_app)
        self._loading = False
        self._validate()

    def _store(self, *_a) -> None:
        p = self._cur()
        if p is None or self._loading:
            return
        p.name, p.host, p.port = self.name.text().strip(), self.host.text().strip(), self.port.value()
        p.username, p.key_path, p.use_sudo = self.user.text().strip(), self.key.text().strip(), self.sudo.isChecked()
        p.remote_dir = self.stage.text().strip() or "zion-deploy"
        p.remoteproc_path = self.rp.text().strip() or "/sys/class/remoteproc/remoteproc0"
        p.firmware_dir = self.fwdir.text().strip() or "/lib/firmware"
        p.serial_port = self._port_device(self.serial.currentText())
        p.baud = int(self.baud.currentText() or 115200)
        p.rpu_fw_name, p.apu_unit = self.fwname.text().strip(), self.unit.text().strip()
        p.fpga_app = self.fpga_app.text().strip()
        row = self.list.currentRow()
        it = self.list.item(row)
        if it:
            it.setText(p.name or "(unnamed)")
        self._validate()

    def _validate(self) -> None:
        p = self._cur()
        errs = [e for e in validate_profile_fields(p) if "Firmware name" not in e or p.rpu_fw_name] if p else []
        self.problem.setText(errs[0] if errs else "")

    # ---- actions ------------------------------------------------------------------------------------------------
    def _new(self) -> None:
        p = Profile(name=f"KV260 {len(self.items) + 1}")
        self.items.append(p)
        self._reload_list(select_id=p.id)
        self.host.setFocus()

    def _dup(self) -> None:
        p = self._cur()
        if p is None:
            return
        q = copy.deepcopy(p)
        q.id = Profile().id
        q.name = p.name + " copy"
        self.items.append(q)
        self._reload_list(select_id=q.id)

    def _delete(self) -> None:
        p = self._cur()
        if p is None:
            return
        self.items = [x for x in self.items if x.id != p.id]
        self._reload_list()

    def _pick_key(self) -> None:
        start = self.key.text() or str(Path.home() / ".ssh")
        path, _ = QFileDialog.getOpenFileName(self, "Choose the private SSH key", start)
        if path:
            self.key.setText(path)
            self._store()

    def _scan_ports(self) -> None:
        cur = self.serial.currentText()
        self.serial.blockSignals(True)
        self.serial.clear()
        for dev, desc in list_ports():
            self.serial.addItem(f"{dev}  —  {desc}" if desc != dev else dev, dev)
        self.serial.setCurrentText(cur)
        self.serial.blockSignals(False)

    @staticmethod
    def _port_device(text: str) -> str:
        return text.split("  —  ")[0].strip()

    def _done(self) -> None:
        self._store()
        bad = next((p for p in self.items if validate_profile_fields(p) and p.host), None)
        if bad is not None:
            self.list.setCurrentRow(self.items.index(bad))
            return
        ids = {p.id for p in self.items}
        for old in list(self.store.profiles):
            if old.id not in ids:
                self.store.remove(old.id)
        for p in self.items:
            self.store.upsert(p)
        if self.selected_id and self.selected_id in ids:
            self.store.last_id = self.selected_id
            self.store.save()
        self.accept()
