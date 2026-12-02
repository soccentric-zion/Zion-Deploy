import json
import shlex

from conftest import elf_bytes

from zion_deploy.core import elfcheck, steps
from zion_deploy.core.profile import Profile, ProfileStore, is_safe_name, validate_profile_fields


def test_store_roundtrip_and_no_secrets(tmp_path):
    st = ProfileStore(tmp_path / "p.json")
    p = Profile(name="lab", host="10.0.0.5", key_path="/home/me/.ssh/id_ed25519")
    st.upsert(p)
    again = ProfileStore(tmp_path / "p.json")
    assert again.profiles[0].host == "10.0.0.5" and again.last_id == p.id
    text = (tmp_path / "p.json").read_text().lower()
    assert "password" not in text and "passphrase" not in text


def test_store_ignores_unknown_and_defaults_missing(tmp_path):
    (tmp_path / "p.json").write_text(json.dumps({"profiles": [{"name": "x", "host": "h", "future_field": 1}]}))
    st = ProfileStore(tmp_path / "p.json")
    assert st.profiles[0].name == "x" and st.profiles[0].port == 22


def test_store_survives_corrupt_file(tmp_path):
    (tmp_path / "p.json").write_text("{not json")
    assert ProfileStore(tmp_path / "p.json").profiles == []


def test_remove_moves_last_id(tmp_path):
    st = ProfileStore(tmp_path / "p.json")
    a, b = Profile(name="a", host="a"), Profile(name="b", host="b")
    st.upsert(a)
    st.upsert(b)
    st.remove(b.id)
    assert st.last_id == a.id and [p.name for p in st.profiles] == ["a"]


def test_safe_names():
    assert is_safe_name("zion-link-rpu.elf") and is_safe_name("a_b+c-1.2")
    for bad in ("", "a b", "a/b", "../x", "x;rm", "$(x)", ".hidden", "a" * 80, "ü"):
        assert not is_safe_name(bad), bad


def test_validate_profile_fields():
    p = Profile(host="h", rpu_elf="/x/bad name.elf", apu_bin="/x/ok", expect_rpu="(")
    errs = " ".join(validate_profile_fields(p))
    assert "Firmware name" in errs and "regular expression" in errs
    assert validate_profile_fields(Profile(host="h", rpu_elf="/x/a.elf", apu_bin="/x/b")) == []
    assert "host is empty" in " ".join(validate_profile_fields(Profile()))


def test_elfcheck(tmp_path):
    arm, a64, x86, txt = (tmp_path / n for n in ("arm", "a64", "x86", "txt"))
    arm.write_bytes(elf_bytes(40, 32))
    a64.write_bytes(elf_bytes(183, 64))
    x86.write_bytes(elf_bytes(62, 64))
    txt.write_text("hello")
    assert elfcheck.check_rpu_elf(str(arm)) == ([], [])
    assert "ARM" in elfcheck.check_rpu_elf(str(a64))[1][0]
    assert "not an ELF" in elfcheck.check_rpu_elf(str(txt))[0][0]
    assert "not found" in elfcheck.check_rpu_elf(str(tmp_path / "nope"))[0][0]
    assert elfcheck.check_apu_bin(str(a64)) == ([], [])
    assert "x86-64" in elfcheck.check_apu_bin(str(x86))[1][0]
    assert elfcheck.check_apu_bin(str(txt))[0] == []          # a script is allowed, with a warning
    assert elfcheck.check_apu_bin(str(txt))[1]
    big = tmp_path / "be"
    big.write_bytes(b"\x7fELF\x02\x02\x01" + b"\x00" * 9 + b"\x00\x02\x00\xb7" + b"\x00" * 40)
    assert elfcheck.read_elf(big).machine == 183 and not elfcheck.read_elf(big).little


def test_fpga_dir_check(tmp_path):
    d = tmp_path / "f"
    d.mkdir()
    errs, _ = elfcheck.check_fpga_dir(str(d))
    assert len(errs) == 3
    (d / "a.bit.bin").write_text("x")
    (d / "a.dtbo").write_text("x")
    (d / "shell.json").write_text("{}")
    assert elfcheck.check_fpga_dir(str(d)) == ([], [])
    assert elfcheck.check_fpga_dir(str(tmp_path / "none"))[0]


def test_commands_are_argv_and_quote_hostile_names():
    argv = steps.install_file("/stage/my fw;rm -rf x.elf", "/lib/firmware/a'b.elf", "0644", True)
    line = steps.join(argv)
    assert shlex.split(line) == argv                      # round-trips exactly: nothing is interpreted
    assert argv[:2] == ["sudo", "-n"]
    assert steps.sudo(["true"], False) == ["true"]


def test_rp_write_has_no_shell_redirection():
    argv = steps.rp_write("/sys/class/remoteproc/remoteproc0", "state", True)
    assert argv == ["sudo", "-n", "tee", "/sys/class/remoteproc/remoteproc0/state"]
    assert ">" not in steps.join(argv)


def test_persistent_unit_text_quotes_arguments():
    t = steps.persistent_unit_text("u", "/opt/zion-deploy/app", ["--name", "two words", 'q"uote'], "/opt/zion-deploy")
    exec_line = next(ln for ln in t.splitlines() if ln.startswith("ExecStart="))
    assert '"two words"' in exec_line and '"q\\"uote"' in exec_line
    assert "WantedBy=multi-user.target" in t


def test_systemd_run_keeps_args_separate():
    argv = steps.systemd_run("u", "/w", ["/bin/app", "--x", "a b"], True)
    assert argv[-3:] == ["/bin/app", "--x", "a b"] and "--unit=u" in argv
