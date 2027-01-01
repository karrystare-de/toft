"""kit list filters, several bundles, verify, cache, doctor, README files, the build stamp
and --self-test."""

from __future__ import annotations

import json
import tomllib
import zipfile

import pytest

from kit_samples import write_sample_tool
from toft_kit import __version__, api
from toft_kit.cli import main
from toft_kit.errors import InvalidInput
from tool_harness import load_path


def _bundle(make_kit, tmp_path, **files):
    kit = make_kit(files=files or None)
    out = tmp_path / "dist"
    api.bundle_kit(kit.name, kits_dir=kit.parent, out_dir=out)
    return kit, out / f"{kit.name}-slim.zip"


def test_list_filters_by_tag_and_engine(make_kit, tmp_path):
    make_kit("a", kit={"tags": ["database", "sql"], "engine": "pg"})
    make_kit("b", kit={"tags": ["messaging"], "engine": "kafka"})
    kits_dir = tmp_path / "tools"
    names = lambda **kw: [kit["name"] for kit in api.list_kits(kits_dir=kits_dir, **kw)["kits"]]  # noqa: E731
    assert names(tag="SQL") == ["a"] and names(engine="kafka") == ["b"] and names() == ["a", "b"]


def test_readme_ships_and_shows(make_kit, tmp_path):
    kit, path = _bundle(make_kit, tmp_path, **{"README.md": "# Demo\n"})
    with zipfile.ZipFile(path) as z:
        assert "demo/README.md" in z.namelist()
    data = api.show_kit("demo", kits_dir=kit.parent, file="README.md")
    assert data["content"] == "# Demo\n" and "README.md" in data["files"]


def test_zip_has_sha256_file_and_build_stamp(make_kit, tmp_path):
    _, path = _bundle(make_kit, tmp_path)
    sums = path.with_name(path.name + ".sha256").read_text(encoding="utf-8").split()
    from toft_kit.bundle import sha256_file

    assert sums == [sha256_file(path), path.name]
    with zipfile.ZipFile(path) as z:
        meta = tomllib.loads(z.read("demo/pyproject.toml").decode())
    assert meta["tool"]["kit"]["build"]["mode"] == "slim"
    assert meta["tool"]["kit"]["script"] == "demo.py"  # the original table is intact


def test_bom_cannot_hide_a_real_value(make_kit, tmp_path):
    kit = make_kit()
    (kit / ".env").write_bytes("﻿DEMO_VALUE=real-secret\n".encode())
    with pytest.raises(InvalidInput) as err:
        api.bundle_kit("demo", kits_dir=kit.parent, out_dir=tmp_path / "d")
    assert err.value.code == "ENV_NOT_PLACEHOLDER"


def test_unreadable_env_line_is_refused(make_kit, tmp_path):
    kit = make_kit()
    (kit / ".env").write_text("DEMO_VALUE=<value>\npassword: hunter2\n", encoding="utf-8")
    with pytest.raises(InvalidInput) as err:
        api.bundle_kit("demo", kits_dir=kit.parent, out_dir=tmp_path / "d")
    assert err.value.code == "ENV_NOT_UNDERSTOOD" and "2" in err.value.message


@pytest.mark.parametrize("line", ["# DEMO_VALUE=hunter2", "DEMO_VALUE=<value>  # hunter2"])
def test_a_value_in_a_comment_of_env_is_in_no_zip(make_kit, tmp_path, line):
    kit = make_kit()
    (kit / ".env").write_text(f"DEMO_VALUE=\n{line}\n", encoding="utf-8")
    with pytest.raises(InvalidInput) as err:
        api.bundle_kit("demo", kits_dir=kit.parent, out_dir=tmp_path / "d")
    assert err.value.code == "ENV_NOT_PLACEHOLDER" and "line 2" in err.value.message
    assert "hunter2" not in err.value.message + err.value.hint and not (tmp_path / "d").exists()


def test_a_utf_16_env_is_in_no_zip(make_kit, tmp_path):
    """What Notepad saves as "Unicode": its values can't be looked over."""
    kit = make_kit()
    (kit / ".env").write_bytes("DEMO_VALUE=\n".encode("utf-16"))
    for call in (
        lambda: api.bundle_kit("demo", kits_dir=kit.parent, out_dir=tmp_path / "d"),
        lambda: api.show_kit("demo", kits_dir=kit.parent),
    ):
        with pytest.raises(InvalidInput) as err:
            call()
        assert err.value.code == "ENV_NOT_UTF8" and "demo/.env" in err.value.message


def test_bundle_several_and_all(make_kit, tmp_path, capsys):
    make_kit("a")
    make_kit("b")
    kits = str(tmp_path / "tools")
    out = str(tmp_path / "out")
    assert main(["--kits-dir", kits, "bundle", "a", "nope", "--out", out]) == 1
    captured = capsys.readouterr()
    assert "1 written, 1 failed" in captured.out and "UNKNOWN_KIT" in captured.err
    assert main(["--json", "--kits-dir", kits, "bundle", "--all", "--out", out, "--force"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert sorted(r["kit"] for r in data["results"]) == ["a", "b"] and data["errors"] == []


def test_verify_ok_then_stale_then_tampered(make_kit, tmp_path):
    kit, path = _bundle(make_kit, tmp_path)
    data = api.verify_zip(path, kits_dir=kit.parent)
    assert data["ok"] and data["checksum_ok"] is True and data["stale"] is False
    assert (data["kit"], data["mode"], data["target"]) == ("demo", "slim", None)
    assert data["kit_version"] == __version__
    (kit / "demo.py").write_text("print('changed')\n", encoding="utf-8")
    data = api.verify_zip(path, kits_dir=kit.parent)
    assert not data["ok"] and data["stale"] and data["changed_files"] == ["demo.py"]
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("demo/extra.txt", "x")
    assert api.verify_zip(path, kits_dir=kit.parent)["checksum_ok"] is False


def test_verify_flags_real_values_and_foreign_zips(tmp_path):
    path = tmp_path / "x.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("t/.env", "T_PASSWORD=hunter2\n")
        z.comment = b"kit:t mode=slim target=- commit=- dirty=false kit=0.1.0"
    data = api.verify_zip(path, kits_dir=tmp_path)
    assert not data["ok"] and "T_PASSWORD" in data["problems"][0]
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("a.txt", "a")
    with pytest.raises(InvalidInput) as err:
        api.verify_zip(other)
    assert err.value.code == "NOT_A_KIT_ZIP" and "kit bundle" in err.value.message


def test_verify_reads_env_as_the_bundle_does(tmp_path):
    """A quoted placeholder and one in a trailing comment are fine; a line the script would skip is
    not, since a value there shipped unchecked."""
    path = tmp_path / "x.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("t/.env", 'T_HOST="<host>"\nT_PORT=  # <port>\nT_PASSWORD hunter2\n')
        z.comment = b"kit:t mode=slim target=- commit=- dirty=false kit=0.1.0"
    data = api.verify_zip(path, kits_dir=tmp_path)
    assert data["problems"] == [".env line 3 is not KEY=VALUE or a comment"]
    assert "hunter2" not in str(data)


def test_verify_cli_exit_codes(make_kit, tmp_path, capsys):
    kit, path = _bundle(make_kit, tmp_path)
    assert main(["--kits-dir", str(kit.parent), "verify", str(path)]) == 0
    assert "same as the source" in capsys.readouterr().out
    (kit / "demo.py").write_text("print('changed')\n", encoding="utf-8")
    assert main(["--kits-dir", str(kit.parent), "verify", str(path)]) == 1


def test_cache_list_and_clean(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TOFT_KIT_CACHE", str(tmp_path))
    (tmp_path / "wheels" / "x").mkdir(parents=True)
    (tmp_path / "wheels" / "x" / "a.whl").write_bytes(b"12345")
    info = api.cache_info()
    assert info["bytes"] == 5 and [p for p in info["parts"] if p["name"] == "wheels"][0][
        "entries"
    ] == ["x"]
    assert main(["cache", "clean", "--what", "wheels"]) == 0
    assert "removed wheels" in capsys.readouterr().out
    assert not (tmp_path / "wheels").exists()
    with pytest.raises(InvalidInput):
        api.cache_clean("everything")


def test_doctor_offline(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TOFT_KIT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("HTTPS_PROXY", "http://u:pw123@proxy:3128")
    data = api.doctor(network=False)
    names = {c["name"]: c for c in data["checks"]}
    assert {"uv", "git", "cache", "proxy", "kits"} <= set(names)
    assert names["cache"]["status"] == "ok" and "pw123" not in names["proxy"]["detail"]
    main(["doctor", "--offline"])
    assert "[ok] cache" in capsys.readouterr().out


def _sample_with_drivers(tmp_path, *drivers, dependencies=()):
    """The sample tool, loading ``drivers`` with require_driver and declaring
    ``dependencies``."""
    folder = write_sample_tool(tmp_path / "tools")
    script = folder / "demo.py"
    loads = "\n".join(f'    require_driver("{d}", "demo.py")' for d in drivers)
    text = script.read_text(encoding="utf-8").replace(
        "\ndef main(", f"\ndef load_drivers() -> None:\n{loads}\n\n\ndef main("
    )
    script.write_text(text, encoding="utf-8", newline="\n")
    pyproject = folder / "pyproject.toml"
    deps = ", ".join(f'"{d}"' for d in dependencies)
    text = pyproject.read_text(encoding="utf-8").replace(
        "dependencies = []", f"dependencies = [{deps}]"
    )
    pyproject.write_text(text, encoding="utf-8", newline="\n")
    return load_path(f"kit_selftest_{tmp_path.name}", script)


def test_self_test_imports_only_the_drivers_the_check_uses(tmp_path, capsys):
    kit = _sample_with_drivers(
        tmp_path, "sqlite3", "psutil", "not_a_dependency_xyz", dependencies=["psutil>=6,<8"]
    )
    assert kit._driver_imports(set()) == ["sqlite3"]
    # an optional driver no dependency provides (installed with --with) is left out
    assert kit._driver_imports({"psutil"}) == ["sqlite3", "psutil"]
    assert kit.main(["--self-test"], environ={}) == 0
    out = capsys.readouterr().out
    assert "package: psutil" in out and "psutil loads" in out and "sqlite3 loads" in out


def test_self_test_without_a_dependency_installed_exits_4(tmp_path, capsys):
    kit = _sample_with_drivers(tmp_path, "sqlite3", dependencies=["no-such-dist-xyz>=1,<2"])
    assert kit.main(["--self-test", "--json"], environ={}) == 4
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "DRIVER_MISSING"
