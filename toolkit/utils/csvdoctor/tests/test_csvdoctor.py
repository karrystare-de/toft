from __future__ import annotations

import csv

import pytest

from tool_harness import load_util, run_util

cd = load_util("csvdoctor")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(cd, "DEFAULT_ENV", tmp_path / "none")


def write(tmp_path, data: bytes, name="data.csv"):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_clean_utf8_file_is_ok(tmp_path, capsys):
    path = write(tmp_path, b'id,name\n1,An\n2,"B, C"\n')
    code, data, _ = run_util(cd, [str(path)], capsys=capsys)
    assert code == 0
    r = data["result"]
    assert r["encoding"] == "utf-8" and r["bom"] is False and r["delimiter"] == ","
    assert r["rows"] == 2 and r["columns"] == ["id", "name"] and r["broken"] == []


def test_bom_semicolon_crlf_and_cp1252(tmp_path, capsys):
    path = write(tmp_path, "id;tên\r\n1;Café\r\n".encode("utf-8-sig"))
    code, data, _ = run_util(cd, [str(path)], capsys=capsys)
    assert code == 0
    r = data["result"]
    assert r["bom"] is True and r["encoding"] == "utf-8" and r["delimiter"] == ";"
    assert r["line_endings"] == {"crlf": 2, "lf": 0, "cr": 0} and r["columns"] == ["id", "tên"]
    legacy = write(tmp_path, "id,name\n1,Café\n".encode("cp1252"), "old.csv")
    code, data, _ = run_util(cd, [str(legacy)], capsys=capsys)
    assert code == 0 and data["result"]["encoding"] == "cp1252"
    assert any("not UTF-8" in w for w in data["warnings"])


def test_utf16_bom(tmp_path, capsys):
    path = write(tmp_path, "a\tb\n1\t2\n".encode("utf-16"))
    code, data, _ = run_util(cd, [str(path)], capsys=capsys)
    assert code == 0 and data["result"]["encoding"] == "utf-16"
    assert data["result"]["delimiter"] == "\t"


def test_broken_rows_nul_and_mixed_endings_exit_1(tmp_path, capsys):
    path = write(tmp_path, b"id,name,city\n1,An,HN\r\n2,Binh\n3,C\x00uong,HCM,extra\n4,D,DN\n")
    code, data, _ = run_util(cd, [str(path)], capsys=capsys)
    assert code == 1 and data["error"]["code"] == "PROBLEMS_FOUND"
    r = data["result"]
    assert [(b["line"], b["fields"]) for b in r["broken"]] == [(3, 2), (4, 4)]
    assert r["nul_bytes"] == 1 and r["line_endings"]["crlf"] == 1 and r["line_endings"]["lf"] == 4


def test_fix_writes_clean_copy_and_rejects(tmp_path, capsys):
    raw = "id;name;;name\r\n1;Café;x;y\r\n2;broken\r\n".encode("cp1252")
    path = write(tmp_path, raw)
    code, data, _ = run_util(cd, [str(path), "--fix"], capsys=capsys)
    assert code == 0
    fixed = tmp_path / "data.fixed.csv"
    rejects = tmp_path / "data.rejects.csv"
    assert data["result"]["fixed"] == str(fixed) and data["result"]["rejected"] == 1
    assert fixed.read_bytes() == "id;name;column_3;name_2\n1;Café;x;y\n".encode()
    with rejects.open(encoding="utf-8", newline="") as handle:
        assert list(csv.reader(handle)) == [["line", "fields", "row"], ["3", "2", "2;broken"]]
    code, data, _ = run_util(cd, [str(path), "--fix"], capsys=capsys)
    assert code == 2 and data["error"]["code"] == "EXISTS"
    code, data, _ = run_util(cd, [str(path), "--fix", "--force", "--bom"], capsys=capsys)
    assert code == 0 and fixed.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        ([], "MISSING_INPUT"),
        (["missing.csv"], "FILE_NOT_FOUND"),
        (["--encoding", "nope", "x"], "BAD_SETTING"),
    ],
)
def test_input_errors(argv, error, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "x").write_text("a\n", "utf-8")
    code, data, _ = run_util(cd, argv, capsys=capsys)
    assert code == 2 and data["error"]["code"] == error


def test_empty_file(tmp_path, capsys):
    code, data, _ = run_util(cd, [str(write(tmp_path, b""))], capsys=capsys)
    assert code == 2 and data["error"]["code"] == "EMPTY_FILE"


def test_process_called_directly(tmp_path, capsys):
    """The importable interface: no .env, no command line and nothing printed; the caller
    names the folder the repaired copy goes to."""
    path = write(tmp_path, b"id,name\n1,An\n2\n")
    with pytest.raises(cd.UtilError) as failed:
        cd.process(cd.Config(), cd.Params(file=path))
    assert failed.value.code == "PROBLEMS_FOUND" and failed.value.result["broken_total"] == 1
    with pytest.raises(cd.UtilError) as failed:
        cd.process(cd.Config(), cd.Params(file=path, fix=True))
    assert failed.value.code == "MISSING_INPUT"
    out = tmp_path / "clean"
    out.mkdir()
    found = cd.process(cd.Config(show=0), cd.Params(file=path, fix=True, out=out))
    assert found["fixed"] == str(out / "data.fixed.csv") and found["rejected"] == 1
    assert found["broken"] == [] and found["warnings"] == []
    assert (out / "data.fixed.csv").read_bytes() == b"id,name\n1,An\n"
    assert capsys.readouterr() == ("", "")
