from __future__ import annotations

import csv
import json

import pytest

from tool_harness import load_util, run_util

sf = load_util("splitfile")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(sf, "DEFAULT_ENV", tmp_path / "none")


def make(tmp_path, rows=10, encoding="utf-8"):
    path = tmp_path / "big.csv"
    lines = ["id,branch,note"] + [f'{i},B{i % 3},"line {i}"' for i in range(rows)]
    path.write_bytes(("\n".join(lines) + "\n").encode(encoding))
    return path


def read(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_by_rows(tmp_path, capsys):
    path = make(tmp_path)
    code, data, _ = run_util(sf, [str(path), "--rows", "4"], {}, capsys)
    assert code == 0, data
    parts = tmp_path / "big_parts"
    assert [p["rows"] for p in data["result"]["parts"]] == [4, 4, 2]
    assert sorted(p.name for p in parts.iterdir()) == [
        "big_0001.csv", "big_0002.csv", "big_0003.csv"]  # fmt: skip
    for part in parts.iterdir():
        assert read(part)[0] == ["id", "branch", "note"]
    assert read(parts / "big_0003.csv")[1:] == [["8", "B2", "line 8"], ["9", "B0", "line 9"]]
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_by_size(tmp_path, capsys):
    path = make(tmp_path, 2000)
    code, data, _ = run_util(sf, [str(path), "--size", "0.01"], {}, capsys)
    assert code == 0, data
    parts = data["result"]["parts"]
    assert len(parts) > 2 and sum(p["rows"] for p in parts) == 2000
    for part in (tmp_path / "big_parts").iterdir():
        assert part.stat().st_size <= 10_000 + 100  # one header over the limit at most


def test_by_column_with_unsafe_values(tmp_path, capsys):
    path = tmp_path / "t.csv"
    # Bytes, so Windows does not turn the quoted line break into \r\n before the test runs.
    path.write_bytes(b'id,branch\n1,a/b\n2,a_b\n3,\n4,"../x"\n5,a/b\n6,"multi\nline"\n')
    out = tmp_path / "out"
    code, data, _ = run_util(sf, [str(path), "--by", "branch", "--out-dir", str(out)], {}, capsys)
    assert code == 0, data
    names = {p["file"]: p["rows"] for p in data["result"]["parts"]}
    assert names == {"t_a_b.csv": 2, "t_a_b~2.csv": 1, "t__empty.csv": 1, "t_x.csv": 1,
                     "t_multi_line.csv": 1}  # fmt: skip
    assert {p.name for p in out.iterdir()} == set(names)
    assert read(out / "t_multi_line.csv")[1] == ["6", "multi\nline"]


def test_values_that_differ_only_in_case_get_a_file_each(tmp_path):
    """Windows and macOS take `t_A.csv` and `t_a.csv` for one file."""
    path = tmp_path / "t.csv"
    path.write_text("k,n\nA,1\na,2\nÉ,3\né,4\nA,5\n", encoding="utf-8")
    sf.process(sf.Config(), sf.Params(file=path, by="k", out_dir=tmp_path / "p"))
    files = {f.name: f.read_text(encoding="utf-8") for f in (tmp_path / "p").iterdir()}
    assert files == {
        "t_A.csv": "k,n\nA,1\nA,5\n",
        "t_a~2.csv": "k,n\na,2\n",
        "t_É.csv": "k,n\nÉ,3\n",
        "t_é~2.csv": "k,n\né,4\n",
    }


def test_max_files_and_bad_settings(tmp_path, capsys):
    path = make(tmp_path)
    argv = [str(path), "--by", "id", "--max-files", "3"]
    code, data, _ = run_util(sf, argv, {}, capsys)
    assert code == 2 and data["error"]["code"] == "TOO_MANY_FILES"
    assert not (tmp_path / "big_parts").exists()
    assert [p.name for p in tmp_path.iterdir()] == ["big.csv"]
    for bad in (["--rows", "1", "--size", "1"], [], ["--rows", "0"], ["--size", "-1"]):
        code, data, _ = run_util(sf, [str(path), *bad], {}, capsys)
        assert code == 2 and data["error"]["code"] == "BAD_SETTING", bad
    code, data, _ = run_util(sf, [str(path), "--rows", "5", "--encoding", "zzz"], {}, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_ENCODING"
    assert "'zzz'" in data["error"]["message"] and "cp1252" in data["error"]["hint"]
    code, data, _ = run_util(sf, [str(path), "--by", "nope"], {}, capsys)
    assert data["error"]["code"] == "NO_COLUMN" and "branch" in data["error"]["message"]


def test_existing_folder_needs_force(tmp_path, capsys):
    path = make(tmp_path)
    (tmp_path / "big_parts").mkdir()
    (tmp_path / "big_parts" / "keep.txt").write_text("x", encoding="utf-8")
    code, data, _ = run_util(sf, [str(path), "--rows", "5"], {}, capsys)
    assert code == 2 and data["error"]["code"] == "OUTPUT_EXISTS"
    assert run_util(sf, [str(path), "--rows", "5", "--force"], {}, capsys)[0] == 0
    assert len(list((tmp_path / "big_parts").iterdir())) == 3


def test_cp1258_and_tab(tmp_path, capsys):
    path = tmp_path / "v.txt"
    path.write_bytes("id\tten\n1\tNẵng\n".encode("cp1258"))
    argv = [str(path), "--rows", "5", "--delimiter", "tab", "--encoding", "cp1258"]
    code, data, _ = run_util(sf, argv, {}, capsys)
    assert code == 0, data
    text = (tmp_path / "v_parts" / "v_0001.csv").read_bytes().decode("cp1258")
    assert text == "id\tten\n1\tNẵng\n"


def test_no_file_or_a_missing_one_exits_2(tmp_path, capsys):
    code, data, _ = run_util(sf, ["--rows", "2"], {}, capsys)
    assert code == 2 and data["error"]["code"] == "MISSING_INPUT"
    assert "SPLITFILE_FILE" in data["error"]["hint"]
    code, data, _ = run_util(sf, [str(tmp_path / "nope.csv"), "--rows", "2"], {}, capsys)
    assert code == 2 and data["error"]["code"] == "FILE_NOT_FOUND"


def test_a_field_longer_than_the_csv_module_default_is_kept(tmp_path, capsys):
    """Python's csv module stops at a 128 KiB field; a long text or JSON cell is data."""
    path = tmp_path / "wide.csv"
    long = "x" * 300_000
    path.write_text(f"id,note\n1,{long}\n2,short\n", encoding="utf-8")
    code, data, _ = run_util(sf, [str(path), "--rows", "1"], {}, capsys)
    assert code == 0, data
    assert read(tmp_path / "wide_parts" / "wide_0001.csv")[1] == ["1", long]


def test_process_called_directly(tmp_path, capsys):
    """The importable interface: the caller names the folder for the parts; nothing is
    printed."""
    path = make(tmp_path, rows=5)
    out = tmp_path / "parts"
    found = sf.process(sf.Config(), sf.Params(file=path, rows=2, out_dir=out))
    assert [p["rows"] for p in found["parts"]] == [2, 2, 1] and found["out_dir"] == str(out)
    assert sorted(p.name for p in out.iterdir()) == ["big_0001.csv", "big_0002.csv", "big_0003.csv"]
    with pytest.raises(sf.UtilError) as failed:
        sf.process(sf.Config(), sf.Params(file=path, rows=2, out_dir=out))
    assert failed.value.code == "OUTPUT_EXISTS" and failed.value.hint == "Add `force` (--force)."
    assert capsys.readouterr() == ("", "")


# What main printed for the same runs (the review's comparison cases): the kit interface keeps it.
def test_no_file_says_what_it_always_said(capsys):
    assert sf.main([], {}) == 2
    assert capsys.readouterr().err == (
        "error: MISSING_INPUT: Name the CSV file.\n"
        "hint: uv run splitfile.py <file> --rows N, or set SPLITFILE_FILE.\n"
    )


def test_max_files_on_the_command_line_has_no_range_and_beats_the_setting(tmp_path, capsys):
    path = make(tmp_path)
    argv = ["--json", str(path), "--rows", "4", "--max-files"]
    assert sf.main([*argv, "9999"], {}) == 0
    assert len(json.loads(capsys.readouterr().out)["result"]["parts"]) == 3
    assert sf.main([*argv, "0", "--force"], {"SPLITFILE_MAX_FILES": "200"}) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "TOO_MANY_FILES"


def test_settings_keep_their_ranges_after_a_missing_file(tmp_path, capsys):
    path = make(tmp_path)
    assert sf.main([str(tmp_path / "nope.csv")], {"SPLITFILE_SIZE": "abc"}) == 2
    assert capsys.readouterr().err.startswith(
        f"error: FILE_NOT_FOUND: {tmp_path / 'nope.csv'} does not exist.\n"
        "hint: Check the path, or SPLITFILE_FILE.\n"
    )
    assert sf.main([str(path)], {"SPLITFILE_ROWS": "-5"}) == 2
    assert capsys.readouterr().err.startswith(
        "error: BAD_SETTING: SPLITFILE_ROWS must be a whole number from 0 to 2147483648.\n"
    )


def test_too_many_parts_names_the_field_and_its_flag(tmp_path):
    path = make(tmp_path)
    with pytest.raises(sf.UtilError) as failed:
        sf.process(sf.Config(), sf.Params(file=path, by="id", max_files=2, out_dir=tmp_path / "p"))
    assert failed.value.hint == "Raise `max_files` (--max-files), or split by a coarser column."
