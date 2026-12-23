"""The single window: target bar on top, deploy cards and steps in the middle, the two logs side by side below."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from zion_deploy import __version__
from zion_deploy.core.deploy import validate_local
from zion_deploy.core.logs import LogHub
from zion_deploy.core.profile import Profile, ProfileStore
from zion_deploy.core.serial_log import list_ports
from zion_deploy.ui.controller import Controller, Reply
from zion_deploy.ui.dialogs.profile_dialog import BAUDS, ProfileDialog
from zion_deploy.ui.dialogs.prompts import ConfirmDialog, PasswordDialog, StopDialog, TrustDialog
from zion_deploy.ui.theme import icons
from zion_deploy.ui.widgets.basic import Banner, Card, StatusPill, label
from zion_deploy.ui.widgets.file_picker import FilePicker
from zion_deploy.ui.widgets.log_pane import LogPane
from zion_deploy.ui.widgets.step_list import StepList


class MainWindow(QMainWindow):
    def __init__(self, store: ProfileStore, ctl: Controller, demo: bool = False):
        super().__init__()
        self.store, self.ctl, self.demo = store, ctl, demo
        self.profile = store.get(store.last_id) or (store.profiles[0] if store.profiles else None)
        if self.profile is None:
            self.profile = Profile(name="KV260")
            store.upsert(self.profile)
        self._loading = False
        self._deploy_after_connect = False
        self._ok_checks_text = ""

        self.setWindowTitle("Zion Deploy" + ("  —  demo (simulated target)" if demo else ""))
        self.setWindowIcon(icons.app_icon())
        self.resize(1260, 940)
        self.setMinimumSize(1040, 720)

        self._build_central()
        self._build_actions()
        self._build_menu()
        self.statusBar().showMessage("Choose the RPU firmware and the APU application, then press Deploy & Run.")

        c = self.ctl
        c.connection_changed.connect(self._on_connection)
        c.busy_changed.connect(self._on_busy)
        c.plan.connect(self._on_plan)
        c.step_changed.connect(self.steps.update_step)
        c.progress.connect(self._on_progress)
        c.note.connect(lambda t: self.statusBar().showMessage(t))
        c.deploy_finished.connect(self._on_finished)
        c.error.connect(self._on_error)
        c.stopped.connect(lambda t: self.statusBar().showMessage(f"Stopped: {t}"))
        c.confirm_request.connect(self._ask_confirm)
        c.trust_request.connect(self._ask_trust)
        c.password_request.connect(self._ask_password)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save_now)
        self._poll = QTimer(self)
        self._poll.setInterval(500)
        self._poll.timeout.connect(self._refresh_log_controls)
        self._poll.start()

        self._reload_profiles()
        self._bind(self.profile)
        self._refresh_state()

    # =============================================================================================== layout
    def _build_central(self) -> None:
        page = QWidget()
        page.setObjectName("page")
        self.setCentralWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_top_bar())

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_upper())
        split.addWidget(self._build_logs())
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([590, 320])
        root.addWidget(split, 1)

    def _build_top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("topBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(12)
        lay.addWidget(label("Target", "muted"))
        self.cmb = QComboBox()
        self.cmb.setMinimumWidth(260)
        self.cmb.setToolTip("The board to deploy to. Add and edit boards with Manage Targets.")
        lay.addWidget(self.cmb)
        self.btn_manage = QPushButton("Manage…")
        self.btn_manage.setIcon(icons.icon("settings", "#1D1D1F"))
        self.btn_manage.setIconSize(QSize(16, 16))
        lay.addWidget(self.btn_manage)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setIconSize(QSize(16, 16))
        lay.addWidget(self.btn_connect)
        self.pill = StatusPill()
        lay.addWidget(self.pill)
        lay.addStretch(1)
        self.btn_stop = QPushButton("Stop target…")
        self.btn_stop.setIcon(icons.icon("stop", "#D70015", "#A1A1A6"))
        self.btn_stop.setIconSize(QSize(16, 16))
        self.btn_stop.setProperty("role", "danger")
        lay.addWidget(self.btn_stop)
        self.btn_deploy = QPushButton("Deploy && Run")
        self.btn_deploy.setProperty("role", "primary")
        self.btn_deploy.setIconSize(QSize(16, 16))
        self.btn_deploy.setDefault(True)
        lay.addWidget(self.btn_deploy)

        self.cmb.activated.connect(self._profile_picked)
        self.btn_manage.clicked.connect(self.manage_targets)
        self.btn_connect.clicked.connect(self.toggle_connection)
        self.btn_stop.clicked.connect(self.stop_target)
        self.btn_deploy.clicked.connect(self.deploy_or_cancel)
        return bar

    def _build_upper(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("pageBody")
        scroll.setWidget(body)
        cols = QHBoxLayout(body)
        cols.setContentsMargins(16, 16, 16, 8)
        cols.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(self._card_rpu())
        left.addWidget(self._card_apu())
        left.addWidget(self._card_fpga())
        left.addStretch(1)
        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(self._card_run())
        right.addWidget(self._card_checks())
        right.addStretch(1)
        cols.addLayout(left, 5)
        cols.addLayout(right, 4)
        return scroll

    def _card_rpu(self) -> Card:
        card = Card("RPU firmware", "cpu", "Cortex-R5F · runs through remoteproc")
        self.rpu_pick = FilePicker("rpu", "Path of the RPU firmware (.elf) on this computer", "Choose the RPU firmware",
                                   "Firmware (*.elf);;All files (*)")
        self.chk_loader = QCheckBox("Also install as zion-rpu0.elf so zion-rpu-loader starts it at boot")
        card.body.addWidget(self.rpu_pick)
        card.body.addWidget(self.chk_loader)
        self.rpu_pick.changed.connect(self._edited)
        self.chk_loader.toggled.connect(self._edited)
        return card

    def _card_apu(self) -> Card:
        card = Card("APU application", "play", "Cortex-A53 · runs as a systemd unit")
        self.apu_pick = FilePicker("apu", "Path of the APU application on this computer", "Choose the APU application")
        self.apu_args = QLineEdit()
        self.apu_args.setProperty("mono", True)
        self.apu_args.setPlaceholderText("Arguments, e.g. --config /etc/zion/zion-apud.conf -v")
        self.chk_persist = QCheckBox("Keep it after a reboot (installs an enabled systemd unit)")
        card.body.addWidget(self.apu_pick)
        card.body.addWidget(self.apu_args)
        card.body.addWidget(self.chk_persist)
        self.apu_pick.changed.connect(self._edited)
        self.apu_args.textEdited.connect(self._edited)
        self.chk_persist.toggled.connect(self._edited)
        return card

    def _card_fpga(self) -> Card:
        card = Card("FPGA image", "cpu", "optional · loaded first with xmutil")
        self.chk_fpga = QCheckBox("Load an FPGA image before starting the cores")
        card.add_header_widget(self.chk_fpga)
        self.fpga_pick = FilePicker("fpga", "Folder with *.bit.bin, *.dtbo and shell.json", "Choose the FPGA app folder",
                                    directory=True)
        card.body.addWidget(self.fpga_pick)
        self.chk_fpga.toggled.connect(self._fpga_toggled)
        self.fpga_pick.changed.connect(self._edited)
        return card

    def _card_run(self) -> Card:
        card = Card("Deploy", "play")
        self.steps = StepList()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress_label = label("", "muted")
        self.banner = Banner()
        card.body.addWidget(self.banner)          # the verdict first: it is what you look for
        card.body.addWidget(self.steps)
        card.body.addWidget(self.progress)
        card.body.addWidget(self.progress_label)
        return card

    def _card_checks(self) -> Card:
        card = Card("Logs and checks", "search")
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.cmb_port = QComboBox()
        self.cmb_port.setEditable(True)
        self.cmb_port.setMinimumWidth(180)
        self.cmb_port.setToolTip("Serial port of the board's USB-UART. The RPU log is read here.")
        btn_scan = QPushButton()
        btn_scan.setProperty("role", "flat")
        btn_scan.setIcon(icons.icon("refresh", "#6E6E73"))
        btn_scan.setIconSize(QSize(16, 16))
        btn_scan.setFixedSize(28, 28)
        btn_scan.setToolTip("Rescan serial ports")
        self.cmb_baud = QComboBox()
        self.cmb_baud.addItems(BAUDS)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.cmb_port, 1)
        row.addWidget(btn_scan)
        row.addWidget(self.cmb_baud)
        form.addRow("RPU serial port", row)
        self.expect_rpu = QLineEdit()
        self.expect_rpu.setProperty("mono", True)
        self.expect_rpu.setPlaceholderText("Optional text or regex, e.g. link: up")
        self.expect_apu = QLineEdit()
        self.expect_apu.setProperty("mono", True)
        self.expect_apu.setPlaceholderText("Optional text or regex, e.g. started")
        self.verify_s = QSpinBox()
        self.verify_s.setRange(2, 300)
        self.verify_s.setSuffix(" s")
        self.verify_s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.verify_s.setFixedWidth(96)
        vrow = QHBoxLayout()
        vrow.addWidget(self.verify_s)
        vrow.addStretch(1)
        form.addRow("RPU log must show", self.expect_rpu)
        form.addRow("APU log must show", self.expect_apu)
        form.addRow("Wait up to", vrow)
        card.body.addLayout(form)
        card.body.addWidget(label("Deploy checks that the RPU core is running and the APU unit is active. "
                                  "Texts you enter here must also appear in the matching log.", "muted", wrap=True))
        self._scan_ports()
        btn_scan.clicked.connect(self._scan_ports)
        self.cmb_port.currentTextChanged.connect(self._edited)
        self.cmb_baud.currentTextChanged.connect(self._edited)
        self.expect_rpu.textEdited.connect(self._edited)
        self.expect_apu.textEdited.connect(self._edited)
        self.verify_s.valueChanged.connect(self._edited)
        return card

    def _build_logs(self) -> QWidget:
        host = QWidget()
        host.setObjectName("pageBody")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(16, 0, 16, 16)
        lay.setSpacing(8)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.rpu_log = LogPane("RPU log", self.ctl.hub[LogHub.RPU])
        self.apu_log = LogPane("APU log", self.ctl.hub[LogHub.APU])
        self.btn_serial = QPushButton("Open port")
        self.btn_serial.setProperty("role", "compact")
        self.btn_serial.setCheckable(True)
        self.btn_serial.setToolTip("Open or close the serial port without deploying")
        self.rpu_log.add_action(self.btn_serial)
        self.btn_journal = QPushButton("Follow")
        self.btn_journal.setProperty("role", "compact")
        self.btn_journal.setCheckable(True)
        self.btn_journal.setToolTip("Follow the APU unit's journal on the target without deploying")
        self.apu_log.add_action(self.btn_journal)
        split.addWidget(self.rpu_log)
        split.addWidget(self.apu_log)
        split.setSizes([1, 1])
        lay.addWidget(split)
        self.btn_serial.clicked.connect(self._toggle_serial)
        self.btn_journal.clicked.connect(self._toggle_journal)
        return host

    # =============================================================================================== actions & menu
    def _build_actions(self) -> None:
        def act(text, slot, shortcut=None, role=None, checkable=False):
            a = QAction(text, self)
            if shortcut is not None:
                a.setShortcut(shortcut)
            if role is not None:
                a.setMenuRole(role)
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            self.addAction(a)
            return a

        self.a_save = act("Save Target Settings", self._save_now, QKeySequence.StandardKey.Save)
        self.a_quit = act("Quit", self.close, QKeySequence.StandardKey.Quit, QAction.MenuRole.QuitRole)
        self.a_copy = act("Copy", lambda: self._route("copy"), QKeySequence.StandardKey.Copy)
        self.a_selall = act("Select All", lambda: self._route("selectAll"), QKeySequence.StandardKey.SelectAll)
        self.a_find = act("Find in Log", self._focus_filter, QKeySequence.StandardKey.Find)
        self.a_connect = act("Connect", self.toggle_connection, QKeySequence("Ctrl+K"))
        self.a_deploy = act("Deploy && Run", self.deploy_or_cancel, QKeySequence("Ctrl+R"))
        self.a_stop = act("Stop Target…", self.stop_target, QKeySequence("Ctrl+Shift+K"))
        self.a_manage = act("Manage Targets…", self.manage_targets, QKeySequence.StandardKey.Preferences,
                            QAction.MenuRole.PreferencesRole)
        self.a_clear = act("Clear Both Logs", self._clear_logs, QKeySequence("Ctrl+L"))
        self.a_about = act("About Zion Deploy", self._about, None, QAction.MenuRole.AboutRole)

    def _build_menu(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(self.a_save)
        m.addSeparator()
        m.addAction(self.a_quit)
        m = mb.addMenu("&Edit")
        m.addAction(self.a_copy)
        m.addAction(self.a_selall)
        m.addSeparator()
        m.addAction(self.a_find)
        m = mb.addMenu("&Target")
        m.addAction(self.a_connect)
        m.addAction(self.a_deploy)
        m.addAction(self.a_stop)
        m.addSeparator()
        m.addAction(self.a_manage)
        m = mb.addMenu("&View")
        m.addAction(self.a_clear)
        m = mb.addMenu("&Help")
        m.addAction(self.a_about)

    def _route(self, method: str) -> None:
        w = QApplication.focusWidget()
        fn = getattr(w, method, None)
        if callable(fn):
            fn()

    def _focus_filter(self) -> None:
        pane = self.apu_log if self.apu_log.isAncestorOf(QApplication.focusWidget() or self) else self.rpu_log
        pane.filter.setFocus()
        pane.filter.selectAll()

    def _clear_logs(self) -> None:
        self.rpu_log.clear()
        self.apu_log.clear()

    def _about(self) -> None:
        QMessageBox.about(self, "About Zion Deploy",
                          f"<b>Zion Deploy {__version__}</b><br>Copy, enable and run an RPU firmware and APU "
                          "application pair (and an optional FPGA image) on a Zion/Kria target.<br><br>"
                          "AGPL-3.0 licensed · Soccentric")

    # =============================================================================================== profile binding
    def _reload_profiles(self) -> None:
        self.cmb.blockSignals(True)
        self.cmb.clear()
        for p in self.store.profiles:
            self.cmb.addItem(p.label(), p.id)
        idx = self.cmb.findData(self.profile.id)
        self.cmb.setCurrentIndex(max(idx, 0))
        self.cmb.blockSignals(False)

    def _bind(self, p: Profile) -> None:
        self._loading = True
        self.profile = p
        self.rpu_pick.set_path(p.rpu_elf)
        self.apu_pick.set_path(p.apu_bin)
        self.apu_args.setText(p.apu_args)
        self.chk_loader.setChecked(p.rpu_loader_default)
        self.chk_persist.setChecked(p.apu_persistent)
        self.chk_fpga.setChecked(p.fpga_enabled)
        self.fpga_pick.set_path(p.fpga_dir)
        self.fpga_pick.setEnabled(p.fpga_enabled)
        self.cmb_port.setCurrentText(p.serial_port)
        self.cmb_baud.setCurrentText(str(p.baud))
        self.expect_rpu.setText(p.expect_rpu)
        self.expect_apu.setText(p.expect_apu)
        self.verify_s.setValue(p.verify_timeout_s)
        self._loading = False

    def _collect(self) -> Profile:
        p = self.profile
        p.rpu_elf, p.apu_bin = self.rpu_pick.path(), self.apu_pick.path()
        p.apu_args = self.apu_args.text()
        p.rpu_loader_default, p.apu_persistent = self.chk_loader.isChecked(), self.chk_persist.isChecked()
        p.fpga_enabled, p.fpga_dir = self.chk_fpga.isChecked(), self.fpga_pick.path()
        p.serial_port = self.cmb_port.currentText().split("  —  ")[0].strip()
        p.baud = int(self.cmb_baud.currentText() or 115200)
        p.expect_rpu, p.expect_apu = self.expect_rpu.text().strip(), self.expect_apu.text().strip()
        p.verify_timeout_s = self.verify_s.value()
        return p

    def _edited(self, *_a) -> None:
        if self._loading:
            return
        self._collect()
        self._save_timer.start()

    def _save_now(self) -> None:
        self._collect()
        self.store.upsert(self.profile)
        self.statusBar().showMessage("Target settings saved.", 2000)

    def _fpga_toggled(self, on: bool) -> None:
        self.fpga_pick.setEnabled(on)
        self._edited()

    def _profile_picked(self, index: int) -> None:
        pid = self.cmb.itemData(index)
        p = self.store.get(pid)
        if p is None or p.id == self.profile.id:
            return
        self._save_now()
        if self.ctl.connected:
            self.ctl.disconnect_now()
        self._bind(p)
        self.store.last_id = p.id
        self.store.save()
        self._on_connection("disconnected", "")

    def manage_targets(self) -> None:
        self._save_now()
        dlg = ProfileDialog(self.store, self.profile.id, self)
        if dlg.exec():
            chosen = self.store.get(dlg.selected_id) or (self.store.profiles[0] if self.store.profiles else None)
            if chosen is None:
                chosen = Profile(name="KV260")
                self.store.upsert(chosen)
            keep_files = self.profile
            if chosen.id == keep_files.id:  # the dialog edited connection fields of the profile in use
                chosen.rpu_elf, chosen.apu_bin = keep_files.rpu_elf, keep_files.apu_bin
            self._reload_profiles()
            self.cmb.setCurrentIndex(max(self.cmb.findData(chosen.id), 0))
            self._bind(chosen)
            self._scan_ports()

    def _scan_ports(self) -> None:
        cur = self.cmb_port.currentText()
        self.cmb_port.blockSignals(True)
        self.cmb_port.clear()
        for dev, desc in list_ports():
            self.cmb_port.addItem(f"{dev}  —  {desc}" if desc != dev else dev)
        self.cmb_port.setCurrentText(cur or self.profile.serial_port)
        self.cmb_port.blockSignals(False)

    # =============================================================================================== running things
    def toggle_connection(self) -> None:
        if self.ctl.connected:
            self.ctl.disconnect()
            return
        if self.ctl.busy:
            return
        p = self._collect()
        if not p.host.strip():
            self._show_error("No target address", "Open Manage Targets and enter the host name or IP address of the board.")
            return
        self.banner.hide()
        self.ctl.connect_to(p)

    def deploy_or_cancel(self) -> None:
        if self.ctl.busy:
            self.ctl.cancel()
            return
        p = self._collect()
        self._save_now()
        errs, warns = validate_local(p)
        if errs:
            self.steps.clear()
            self._show_error("Cannot deploy yet", "\n".join(errs))
            return
        self.banner.hide()
        self.progress.setValue(0)
        self.progress_label.setText("")
        if not self.ctl.connected:
            self._deploy_after_connect = True
            self.ctl.connect_to(p)
            return
        self.ctl.deploy(p)

    def stop_target(self) -> None:
        if not self.ctl.connected or self.ctl.busy:
            return
        res = StopDialog(self).exec()
        if res in (1, 2):
            self.ctl.stop_target(self._collect(), stop_rpu=(res == 2))

    def _toggle_serial(self) -> None:
        src = self.ctl.sources
        if src.serial.running:
            src.stop_serial()
        else:
            warn = src.start_serial(self._collect())
            if warn:
                self._show_error("RPU serial port", warn)
        self._refresh_log_controls()

    def _toggle_journal(self) -> None:
        src = self.ctl.sources
        if src.journal_running:
            src.stop_journal()
        elif self.ctl.connected and self.ctl.target is not None:
            try:
                src.start_journal(self.ctl.target, self._collect())
            except Exception as e:
                self._show_error("APU log", str(e))
        else:
            self._show_error("APU log", "Connect to the target first.")
        self._refresh_log_controls()

    # =============================================================================================== controller slots
    def _on_connection(self, state: str, detail: str) -> None:
        if state == "connected":
            self.pill.set_state("ok", f"Connected · {detail}")
            self.statusBar().showMessage(f"Connected to {detail}.")
            if self._deploy_after_connect:
                self._deploy_after_connect = False
                self.ctl.deploy(self._collect())
        elif state == "connecting":
            self.pill.set_state("busy", f"Connecting to {detail}…")
        else:
            self._deploy_after_connect = False
            self.pill.set_state("off", "Not connected")
        self._refresh_state()

    def _on_busy(self, busy: bool) -> None:
        self._refresh_state()

    def _refresh_state(self) -> None:
        connected, busy = self.ctl.connected, self.ctl.busy
        self.btn_connect.setText("Disconnect" if connected else "Connect")
        self.btn_connect.setIcon(icons.icon("unplug" if connected else "plug", "#1D1D1F"))
        self.btn_connect.setEnabled(not busy or connected)
        self.a_connect.setText("Disconnect" if connected else "Connect")
        self.btn_deploy.setText("Cancel" if busy and self._deploying() else "Deploy && Run")
        self.btn_deploy.setIcon(icons.icon("stop" if busy and self._deploying() else "play", "#FFFFFF", "#A1A1A6"))
        self.btn_deploy.setEnabled(True if busy else True)
        self.btn_stop.setEnabled(connected and not busy)
        self.a_stop.setEnabled(connected and not busy)
        for w in (self.cmb, self.btn_manage):
            w.setEnabled(not busy)

    def _deploying(self) -> bool:
        return self.ctl.busy and (self.ctl.connected or self._deploy_after_connect)

    def _on_plan(self, plan) -> None:
        self.steps.set_plan(plan)
        self.progress.setValue(0)

    def _on_progress(self, done: int, total: int, name: str) -> None:
        self.progress.setValue(int(1000 * done / max(total, 1)))
        self.progress_label.setText(f"Copying {name} · {done / 1024:.0f} of {total / 1024:.0f} KiB")

    def _on_finished(self, ok: bool, checks) -> None:
        self.progress_label.setText("")
        if ok:
            self.progress.setValue(1000)
            lines = "   ".join(f"✓ {c.label}" for c in checks)
            self.banner.show_message("ok", "Running on the target.  " + lines)
            self.statusBar().showMessage("Deploy finished: everything checked is running.")
        else:
            failed = [c for c in checks if not c.ok]
            bad = next((r for r in self.steps.rows.values() if r.status == "failed"), None)
            detail = bad.detail.text() if bad is not None else ""
            if failed:
                self.banner.show_message("error", "Started, but a check failed:  "
                                         + "   ".join(f"✗ {c.label} ({c.detail})" for c in failed))
            elif detail == "Cancelled":
                self.banner.show_message("warn", "Cancelled. Steps that already ran were not undone.")
            else:
                self.banner.show_message("error", "Deploy stopped: " + (detail or "see the steps above."))
            self.statusBar().showMessage("Deploy did not complete.")

    def _on_error(self, title: str, message: str) -> None:
        self._show_error(title, message)

    def _show_error(self, title: str, message: str) -> None:
        self.banner.show_message("error", f"{title}: {message}")
        self.statusBar().showMessage(title)

    def _ask_confirm(self, title: str, reasons, reply: Reply) -> None:
        reply.set(ConfirmDialog(title, list(reasons), "Replace and Run", self).exec() == 1)

    def _ask_trust(self, host: str, key_type: str, fingerprint: str, reply: Reply) -> None:
        reply.set(TrustDialog(host, key_type, fingerprint, self).exec() == 1)

    def _ask_password(self, who: str, reply: Reply) -> None:
        dlg = PasswordDialog(who, self)
        reply.set(dlg.password() if dlg.exec() == 1 else None)

    def _refresh_log_controls(self) -> None:
        src = self.ctl.sources
        ser = src.serial.running
        self.btn_serial.blockSignals(True)
        self.btn_serial.setChecked(ser)
        self.btn_serial.setText("Close port" if ser else "Open port")
        self.btn_serial.blockSignals(False)
        self.rpu_log.set_status(f"{src.serial.port}" if ser else "port closed")
        j = src.journal_running
        self.btn_journal.blockSignals(True)
        self.btn_journal.setChecked(j)
        self.btn_journal.setText("Stop following" if j else "Follow")
        self.btn_journal.blockSignals(False)
        self.apu_log.set_status("following the journal" if j else "not following")

    # =============================================================================================== lifecycle
    def closeEvent(self, event: QCloseEvent) -> None:
        self._save_now()
        self.ctl.shutdown()
        super().closeEvent(event)

