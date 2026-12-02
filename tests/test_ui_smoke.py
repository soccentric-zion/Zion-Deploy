"""Headless UI tests: the real window against the fake target. Set ZION_DEPLOY_SHOTS=<dir> to also save a screenshot
of every screen and dialog (for the zoomed visual review)."""
import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from zion_deploy.core.logs import LogHub
from zion_deploy.core.profile import ProfileStore
from zion_deploy.ui.app import apply_theme
from zion_deploy.ui.controller import Controller
from zion_deploy.ui.dialogs.profile_dialog import ProfileDialog
from zion_deploy.ui.dialogs.prompts import ConfirmDialog, PasswordDialog, StopDialog, TrustDialog
from zion_deploy.ui.main_window import MainWindow

SHOTS = os.environ.get("ZION_DEPLOY_SHOTS")


def shot(widget, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        QApplication.processEvents()
        widget.grab().save(str(Path(SHOTS) / f"{name}.png"))


@pytest.fixture
def win(qtbot, profile, fake, tmp_path):
    apply_theme(QApplication.instance())
    store = ProfileStore(tmp_path / "profiles.json")
    store.upsert(profile)
    ctl = Controller(store, serial_opener=lambda p, b: fake.dev.serial, auto_trust=True)
    w = MainWindow(store, ctl)
    qtbot.addWidget(w)
    w.show()
    qtbot.waitExposed(w)
    yield w
    ctl.shutdown()


def click(qtbot, btn: QPushButton):
    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)


def test_idle_window(win):
    shot(win, "01-idle")
    assert win.btn_deploy.text() == "Deploy && Run" and win.btn_deploy.isEnabled()
    assert not win.btn_stop.isEnabled() and win.btn_connect.text() == "Connect"
    assert win.pill.text.text() == "Not connected"
    assert win.rpu_pick.path().endswith("zion-link-rpu.elf")
    win.rpu_pick._refresh()
    assert "ARM" in win.rpu_pick.hint.text() and win.rpu_pick.hint.property("role") == "hint-ok"
    win.apu_pick._refresh()
    assert "AArch64" in win.apu_pick.hint.text()


def test_deploy_and_run_end_to_end(qtbot, win, fake):
    win.expect_rpu.setText("link: up")
    win.expect_apu.setText("Heartbeat from RPU")
    click(qtbot, win.btn_deploy)                       # not connected: it connects first, then deploys
    qtbot.waitUntil(lambda: win.banner.isVisible() and win.banner.property("kind") in ("ok", "error"), timeout=30000)
    shot(win, "02-deployed")
    assert win.banner.property("kind") == "ok", win.banner.text.text()
    assert all(r.status == "ok" for r in win.steps.rows.values()), {k: r.status for k, r in win.steps.rows.items()}
    assert win.pill.text.text().startswith("Connected")
    assert fake.dev.rp_state == "running" and fake.dev.units["zion-deploy-apu"] == "active"
    qtbot.waitUntil(lambda: "Cortex-R5F" in win.rpu_log.view.toPlainText(), timeout=5000)
    qtbot.waitUntil(lambda: "zion-apud started" in win.apu_log.view.toPlainText(), timeout=5000)
    assert win.btn_stop.isEnabled() and win.btn_deploy.text() == "Deploy && Run"


def test_failed_check_is_shown(qtbot, win):
    win.expect_apu.setText("WILL NEVER APPEAR")
    win.verify_s.setValue(2)
    click(qtbot, win.btn_deploy)
    qtbot.waitUntil(lambda: win.banner.isVisible() and win.banner.property("kind") == "error", timeout=30000)
    shot(win, "03-check-failed")
    assert "WILL NEVER APPEAR" in win.banner.text.text()


def test_missing_pair_blocks_without_connecting(qtbot, win, fake):
    win.apu_pick.set_path("")
    click(qtbot, win.btn_deploy)
    assert win.banner.isVisible() and "APU application" in win.banner.text.text()
    assert not win.ctl.connected and fake.dev.commands == []
    shot(win, "04-pair-required")


def test_replace_running_asks_and_decline_leaves_it(qtbot, win, fake, monkeypatch):
    fake.dev.rp_state, fake.dev.rp_firmware = "running", "old.elf"
    asked = []
    monkeypatch.setattr(ConfirmDialog, "exec", lambda self: asked.append(True) or 0)
    click(qtbot, win.btn_deploy)
    qtbot.waitUntil(lambda: bool(asked) and not win.ctl.busy, timeout=30000)
    assert fake.dev.rp_firmware == "old.elf" and fake.dev.rp_state == "running"


def test_stop_dialog_paths(qtbot, win, fake, monkeypatch):
    click(qtbot, win.btn_deploy)
    qtbot.waitUntil(lambda: win.banner.isVisible() and not win.ctl.busy, timeout=30000)
    monkeypatch.setattr(StopDialog, "exec", lambda self: 1)
    qtbot.waitUntil(win.btn_stop.isEnabled, timeout=10000)
    click(qtbot, win.btn_stop)
    qtbot.waitUntil(lambda: fake.dev.units["zion-deploy-apu"] == "inactive", timeout=10000)
    assert fake.dev.rp_state == "running"
    monkeypatch.setattr(StopDialog, "exec", lambda self: 2)
    qtbot.waitUntil(win.btn_stop.isEnabled, timeout=10000)
    click(qtbot, win.btn_stop)
    qtbot.waitUntil(lambda: fake.dev.rp_state == "offline", timeout=10000)


def test_connect_disconnect_buttons(qtbot, win):
    click(qtbot, win.btn_connect)
    qtbot.waitUntil(lambda: win.btn_connect.text() == "Disconnect" and win.btn_stop.isEnabled(), timeout=15000)
    assert win.ctl.connected
    click(qtbot, win.btn_connect)
    qtbot.waitUntil(lambda: win.btn_connect.text() == "Connect", timeout=10000)
    assert not win.ctl.connected and not win.btn_stop.isEnabled()


def test_log_pane_controls(qtbot, win, tmp_path, monkeypatch):
    ch = win.ctl.hub[LogHub.APU]
    for i in range(30):
        ch.append(f"line {i} {'ERROR boom' if i == 7 else 'ok'}")
    qtbot.waitUntil(lambda: "line 29" in win.apu_log.view.toPlainText(), timeout=3000)
    shot(win, "05-logs")
    win.apu_log.filter.setText("boom")
    assert win.apu_log.view.toPlainText().count("line") == 1
    win.apu_log.filter.clear()
    win.apu_log.btn_pause.click()
    ch.append("while paused")
    qtbot.wait(200)
    assert "while paused" not in win.apu_log.view.toPlainText()
    win.apu_log.btn_pause.click()
    qtbot.waitUntil(lambda: "while paused" in win.apu_log.view.toPlainText(), timeout=3000)
    win.apu_log.chk_time.setChecked(False)
    assert ":" not in win.apu_log.view.toPlainText().splitlines()[0][:9]
    win.apu_log.copy_all()
    assert "while paused" in QApplication.clipboard().text()
    out = tmp_path / "saved.txt"
    monkeypatch.setattr("zion_deploy.ui.widgets.log_pane.QFileDialog.getSaveFileName", lambda *a, **k: (str(out), ""))
    win.apu_log.save()
    assert "line 7 ERROR boom" in out.read_text()
    win.apu_log.btn_clear.click()
    assert win.apu_log.view.toPlainText() == "" and ch.snapshot() == []


def test_serial_open_close_without_deploy(qtbot, win):
    click(qtbot, win.btn_serial)
    qtbot.waitUntil(lambda: win.ctl.sources.serial.running, timeout=3000)
    win._refresh_log_controls()
    assert win.btn_serial.text() == "Close port"
    click(qtbot, win.btn_serial)
    qtbot.waitUntil(lambda: not win.ctl.sources.serial.running, timeout=3000)


def test_dialogs_render(qtbot, win, tmp_path):
    for i, dlg in enumerate([TrustDialog("10.0.0.7", "ssh-ed25519", "SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"),
                             PasswordDialog("zion@10.0.0.7"),
                             ConfirmDialog("Replace what is running on the target?",
                                           ["The RPU core is running with 'old.elf' and will be stopped.",
                                            "The unit zion-deploy-apu.service is active and will be restarted."],
                                           "Replace and Run"),
                             StopDialog(), ProfileDialog(win.store, win.profile.id)]):
        qtbot.addWidget(dlg)
        dlg.show()
        qtbot.waitExposed(dlg)
        shot(dlg, f"10-dialog-{i}")
        dlg.close()


def test_profile_dialog_edit_and_save(qtbot, win):
    dlg = ProfileDialog(win.store, win.profile.id)
    qtbot.addWidget(dlg)
    dlg.host.setText("10.1.2.3")
    dlg.host.textEdited.emit("10.1.2.3")
    dlg.btn_new.click()
    assert dlg.list.count() == 2
    dlg.name.setText("Second board")
    dlg.name.textEdited.emit("Second board")
    dlg.host.setText("10.1.2.4")
    dlg.host.textEdited.emit("10.1.2.4")
    dlg.unit.setText("bad unit!")
    dlg.unit.textEdited.emit("bad unit!")
    assert "Unit name" in dlg.problem.text()
    dlg.unit.setText("good-unit")
    dlg.unit.textEdited.emit("good-unit")
    dlg._done()
    assert [p.host for p in win.store.profiles] == ["10.1.2.3", "10.1.2.4"]
    assert win.store.profiles[1].apu_unit == "good-unit"


def test_menu_actions_are_wired_and_shortcuts_unique(win):
    seen = {}
    for a in win.actions():
        sc = a.shortcut().toString()
        if sc:
            assert sc not in seen, f"duplicate shortcut {sc}: {a.text()} / {seen[sc]}"
            seen[sc] = a.text()
    assert win.menuBar().actions()
    win.a_clear.trigger()


def test_window_state_after_manage_targets_rename(win):
    win._reload_profiles()
    assert win.cmb.count() == 1 and "fake" in win.cmb.itemText(0)
