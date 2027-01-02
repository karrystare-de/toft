from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from toft_kit.cli import main

TOOLKIT_DIR = Path(__file__).resolve().parents[1]


def _from(kit) -> list[str]:
    """The flag that reads kits from the folder ``kit`` lives in."""
    return ["--kits-dir", str(kit.path.parent)]


def test_list_in_this_checkout(capsys, monkeypatch):
    monkeypatch.chdir(TOOLKIT_DIR)
    assert main(["--json", "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"] == {
        "path": str(TOOLKIT_DIR / "tools"),
        "origin": "checkout",
        "utils": str(TOOLKIT_DIR / "utils"),
    }
    assert data["problems"] == []
    assert main(["list"]) == 0
    assert f"(from {TOOLKIT_DIR / 'tools'}, checkout)" in capsys.readouterr().err


def test_list_into_a_file_on_a_windows_code_page(monkeypatch):
    # Redirected output on Windows uses the ANSI code page (cp1252), which cannot hold the
    # Vietnamese in numwords' summary: the list switches its streams to UTF-8 first.
    monkeypatch.chdir(TOOLKIT_DIR)
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert main(["list", "--kind", "utility"]) == 0
    sys.stdout.flush()
    assert "một triệu" in raw.getvalue().decode("utf-8")


def test_list_human_and_json(oracle_kit, capsys):
    assert main([*_from(oracle_kit), "list"]) == 0
    assert re.search(
        r"^oracle\s+tool\s+oracle\s+Log in to Oracle\.$", capsys.readouterr().out, re.M
    )
    assert main(["--json", *_from(oracle_kit), "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [k["name"] for k in data["kits"]] == ["oracle"]
    assert data["source"]["origin"] == "override"


def test_list_of_an_empty_folder_says_so(tmp_path, capsys):
    assert main(["--kits-dir", str(tmp_path), "list"]) == 0
    assert "no kits found" in capsys.readouterr().out


def test_show_lists_env_keys_without_values(oracle_kit, capsys):
    assert main(["--json", *_from(oracle_kit), "show", "oracle"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "ORACLE_PASSWORD" in [e["key"] for e in data["env"]]
    assert all(set(e) == {"key", "comment"} for e in data["env"])
    assert data["run"]["slim"] == "uv run oracle.py"
    assert data["run"]["package"] == {"linux": "./run.sh", "windows": r".\run.cmd"}


def test_show_human(oracle_kit, capsys):
    assert main([*_from(oracle_kit), "show", "oracle"]) == 0
    out = capsys.readouterr().out
    assert "Oracle connection probe" in out and "ORACLE_USER" in out and "./run.sh" in out


def test_show_file(oracle_kit, capsys):
    assert main([*_from(oracle_kit), "show", "oracle", "--file", "oracle.py"]) == 0
    assert "def load_env" in capsys.readouterr().out


def test_bundle_slim_into_cwd_dist(oracle_kit, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main([*_from(oracle_kit), "bundle", "oracle"]) == 0
    assert (tmp_path / "dist" / "oracle-slim.zip").is_file()
    assert "uv run oracle.py" in capsys.readouterr().out


def test_bundle_json(oracle_kit, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--json", *_from(oracle_kit), "bundle", "oracle", "--out", "out"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["path"] == str(tmp_path / "out" / "oracle-slim.zip") and data["files"] == 4
    assert data["kit"] == "oracle" and data["mode"] == "slim"


@pytest.mark.parametrize(
    "argv,code,exit_code",
    [
        (["bundle", "nope"], "UNKNOWN_KIT", 2),
        (["show", "oracle", "--file", "x"], "UNKNOWN_FILE", 2),
        (["bundle", "oracle", "--with-client"], "CLIENT_NOT_ALLOWED", 2),
    ],
)
def test_errors_map_to_exit_codes(oracle_kit, argv, code, exit_code, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--json", *_from(oracle_kit), *argv]) == exit_code
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == code and error["hint"]


@pytest.mark.parametrize(
    "argv",
    [
        ["bundle", "oracle", "--mode", "fat"],
        ["bundle", "oracle", "--target", "mac"],
        ["cache", "clean", "--what", "everything"],
    ],
)
def test_options_with_fixed_values_offer_them(oracle_kit, argv, capsys):
    """argparse refuses the value and lists the choices, and shell completion can offer them."""
    with pytest.raises(SystemExit) as stop:
        main([*_from(oracle_kit), *argv])
    assert stop.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_human_error_on_stderr(oracle_kit, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main([*_from(oracle_kit), "bundle", "nope"]) == 2
    err = capsys.readouterr().err
    assert "kit: error: UNKNOWN_KIT: no kit named 'nope'" in err
    assert "hint: Run `kit list` to see the kits." in err


def test_an_unknown_kit_suggests_close_names(oracle_kit, capsys):
    assert main([*_from(oracle_kit), "show", "oracel"]) == 2
    assert "  hint: Did you mean `oracle`?" in capsys.readouterr().err
    assert main(["--json", *_from(oracle_kit), "show", "oracel"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == {
        "code": "UNKNOWN_KIT",
        "message": "no kit named 'oracel'",
        "hint": "Did you mean `oracle`?",
    }


@pytest.mark.parametrize("argv", [["list"], ["show", "oracle"], ["doctor", "--offline"]])
def test_json_goes_before_or_after_the_command(oracle_kit, argv, capsys):
    assert main(["--json", *_from(oracle_kit), *argv]) in (0, 1)
    before = json.loads(capsys.readouterr().out)
    assert main([*_from(oracle_kit), *argv, "--json"]) in (0, 1)
    after = json.loads(capsys.readouterr().out)
    assert before.keys() == after.keys()
    assert main([*_from(oracle_kit), *argv]) in (0, 1)
    with pytest.raises(json.JSONDecodeError):
        json.loads(capsys.readouterr().out)


def test_bundle_twice_without_force_exit_2(oracle_kit, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main([*_from(oracle_kit), "bundle", "oracle"]) == 0
    assert main([*_from(oracle_kit), "bundle", "oracle"]) == 2
    assert "EXISTS" in capsys.readouterr().err
    assert main([*_from(oracle_kit), "bundle", "oracle", "--force"]) == 0


def test_kits_dir_override(make_kit, tmp_path, capsys):
    make_kit(name="demo")
    assert main(["--json", "--kits-dir", str(tmp_path / "tools"), "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [k["name"] for k in data["kits"]] == ["demo"]
    assert data["source"]["origin"] == "override"


def test_no_command_prints_help_exit_2(capsys):
    assert main([]) == 2
    assert "bundle" in capsys.readouterr().err


def test_installed_entry_point_runs():
    out = subprocess.run(
        ["uv", "run", "-q", "kit", "--json", "list"],
        cwd=TOOLKIT_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    data = json.loads(out.stdout)
    assert data["source"]["origin"] == "checkout" and data["problems"] == []


def test_list_reports_broken_kits_without_failing(make_kit, tmp_path, capsys):
    make_kit(name="good")
    make_kit(name="bad", files={"notes.txt": "x"})
    assert main(["--json", "--kits-dir", str(tmp_path / "tools"), "list"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [k["name"] for k in data["kits"]] == ["good"]
    assert data["problems"][0]["code"] == "BAD_KIT"
    assert "unexpected: notes.txt" in data["problems"][0]["message"]
    assert main(["--kits-dir", str(tmp_path / "tools"), "list"]) == 0
    assert "warning: BAD_KIT" in capsys.readouterr().err


def test_show_reports_provenance(oracle_kit, capsys):
    assert main(["--json", *_from(oracle_kit), "show", "oracle"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data["provenance"]) == {"commit", "dirty"}
    assert main([*_from(oracle_kit), "show", "oracle"]) == 0
    assert "from: " in capsys.readouterr().out


def _mixed(make_kit, tmp_path):
    make_kit(name="demo")
    make_kit(name="gizmo", kit={"kind": "utility", "shape": "oneshot"})
    return tmp_path / "tools"


def test_list_kind_filter(make_kit, tmp_path, capsys):
    folder = _mixed(make_kit, tmp_path)
    assert main(["--json", "--kits-dir", str(folder), "list", "--kind", "utility"]) == 0
    kits = json.loads(capsys.readouterr().out)["kits"]
    assert [(k["name"], k["kind"], k["shape"]) for k in kits] == [("gizmo", "utility", "oneshot")]


def test_list_tag_and_engine_filters(make_kit, tmp_path, capsys):
    make_kit("a", kit={"tags": ["database"], "engine": "pg"})
    make_kit("b", kit={"tags": ["messaging"], "engine": "kafka"})
    folder = str(tmp_path / "tools")
    for flags, names in ((["--tag", "database"], ["a"]), (["--engine", "kafka"], ["b"])):
        assert main(["--json", "--kits-dir", folder, "list", *flags]) == 0
        assert [k["name"] for k in json.loads(capsys.readouterr().out)["kits"]] == names


def test_list_table_has_kind_column(make_kit, tmp_path, capsys):
    folder = _mixed(make_kit, tmp_path)
    assert main(["--kits-dir", str(folder), "list"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"^demo\s+tool\s", out, re.M) and re.search(r"^gizmo\s+utility\s", out, re.M)


def test_bundle_all_kind_filter(make_kit, tmp_path, capsys, monkeypatch):
    folder = _mixed(make_kit, tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["--kits-dir", str(folder), "bundle", "--all", "--kind", "tool"]) == 0
    assert sorted(p.name for p in (tmp_path / "dist").glob("*.zip")) == ["demo-slim.zip"]


def test_kind_without_all_is_refused(oracle_kit, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main([*_from(oracle_kit), "bundle", "oracle", "--kind", "tool"]) == 2
    assert "BAD_KIND" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["list"],
        ["show", "oracle"],
        ["bundle", "oracle"],
        ["cache", "list"],
        ["doctor", "--offline"],
    ],
)
def test_every_command_prints_json(oracle_kit, argv, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    main(["--json", *_from(oracle_kit), *argv])
    assert isinstance(json.loads(capsys.readouterr().out), dict)
