import threading

import pytest

from zion_deploy.core.ssh import AuthFailed, Cancelled, HostKeyChanged, HostKeyRejected, SshError, SshTarget
from zion_deploy.devtools.fake_target import FakeTarget


def test_connect_run_and_stdin(target, fake):
    assert target.run(["uname", "-sm"]).out == "Linux aarch64"
    r = target.run(["tee", "/sys/class/remoteproc/remoteproc0/firmware"], stdin=b"a.elf\n")
    assert r.ok and fake.dev.rp_firmware == "a.elf"
    r = target.run(["nonexistent-cmd"])
    assert r.rc == 127 and "not found" in r.err


def test_hostile_argument_is_not_interpreted(target, fake):
    nasty = "x; touch /tmp/pwned $(id) `id`"
    target.run(["mkdir", "-p", f"/tmp/{nasty}"])
    assert fake.dev.commands[-1] == ["mkdir", "-p", f"/tmp/{nasty}"]     # arrived as ONE argument


def test_home_and_abspath(target):
    assert target.home() == "/home/zion"
    assert target.abspath("zion-deploy") == "/home/zion/zion-deploy"
    assert target.abspath("/opt/x") == "/opt/x"


def test_put_is_atomic_and_reports_progress(target, fake, tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"z" * 300_000)
    seen = []
    target.put(f, "/home/zion/up/big.bin", lambda s, t: seen.append((s, t)))
    assert fake.dev.read("/home/zion/up/big.bin") == b"z" * 300_000
    assert seen and seen[-1] == (300_000, 300_000)
    assert not fake.dev.exists("/home/zion/up/big.bin.part")


def test_put_cancel_leaves_no_partial_file(target, fake, tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"z" * 600_000)

    def cb(sent, total):
        if sent > 100_000:
            raise Cancelled()

    with pytest.raises(Cancelled):
        target.put(f, "/home/zion/big.bin", cb)
    assert not fake.dev.exists("/home/zion/big.bin") and not fake.dev.exists("/home/zion/big.bin.part")


def test_stream_delivers_lines_and_stops(target, fake):
    lines = []
    got = threading.Event()

    def on_line(ln):
        lines.append(ln)
        got.set()

    s = target.start_stream(["journalctl", "-u", "u.service", "-f", "-n", "0", "-o", "cat"], on_line)
    import time
    time.sleep(0.3)
    fake.dev.emit_journal("u", "hello from unit")
    assert got.wait(3) and lines == ["hello from unit"]
    s.stop()


def test_first_connection_asks_to_trust_and_remembers(profile, fake, tmp_path):
    asked = []
    kh = tmp_path / "kh"
    t = SshTarget(profile, trust_cb=lambda h, kt, fp: asked.append((h, kt, fp)) or True, known_hosts=kh)
    t.connect()
    t.close()
    assert len(asked) == 1 and asked[0][2] == fake.fingerprint_sha256()
    t2 = SshTarget(profile, trust_cb=lambda *a: asked.append("again") or True, known_hosts=kh)
    t2.connect()
    t2.close()
    assert len(asked) == 1                           # known now: not asked again


def test_untrusted_host_is_refused(profile, tmp_path):
    t = SshTarget(profile, trust_cb=lambda *a: False, known_hosts=tmp_path / "kh")
    with pytest.raises(HostKeyRejected):
        t.connect()
    assert not t.connected


def test_changed_host_key_is_refused(profile, fake, tmp_path):
    kh = tmp_path / "kh"
    t = SshTarget(profile, trust_cb=lambda *a: True, known_hosts=kh)
    t.connect()
    t.close()
    import paramiko
    with FakeTarget(host_key=paramiko.RSAKey.generate(2048)) as other:                       # a different key answering on the same host:port
        profile.port = other.port
        # copy the stored entry so it applies to the new port too
        stored = kh.read_text().replace(f"[127.0.0.1]:{fake.port}", f"[127.0.0.1]:{other.port}")
        kh.write_text(stored)
        t2 = SshTarget(profile, trust_cb=lambda *a: True, known_hosts=kh)
        with pytest.raises(HostKeyChanged):
            t2.connect()


def test_password_fallback_when_keys_fail(profile, fake, tmp_path):
    fake.dev.password = "s3cret"
    asked = []
    profile.key_path = ""
    t = SshTarget(profile, trust_cb=lambda *a: True, known_hosts=tmp_path / "kh",
                  password_cb=lambda who: asked.append(who) or "s3cret")
    t.connect()
    assert t.run(["true"]).ok and asked == ["zion@127.0.0.1"]
    t.close()


def test_wrong_password_and_no_callback(profile, fake, tmp_path):
    fake.dev.password = "s3cret"
    profile.key_path = ""
    with pytest.raises(AuthFailed):
        SshTarget(profile, trust_cb=lambda *a: True, known_hosts=tmp_path / "kh",
                  password_cb=lambda who: "wrong").connect()
    with pytest.raises(AuthFailed):
        SshTarget(profile, trust_cb=lambda *a: True, known_hosts=tmp_path / "kh2").connect()


def test_unreachable_host_gives_readable_error(profile, tmp_path):
    profile.port = 1
    with pytest.raises(SshError) as e:
        SshTarget(profile, trust_cb=lambda *a: True, known_hosts=tmp_path / "kh").connect(timeout=2)
    assert "Cannot connect" in str(e.value)


def test_commands_fail_cleanly_when_not_connected(profile):
    with pytest.raises(SshError):
        SshTarget(profile).run(["true"])
