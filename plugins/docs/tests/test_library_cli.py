"""`toft docs library-...` as it is typed, and `s.docs.library_...` as a notebook calls it."""

from __future__ import annotations

import inspect
import json

import pytest

from .conftest import ok
from .library import PDF, PNG


@pytest.fixture
def pdf(tmp_path):
    file = tmp_path / "Number types.pdf"
    file.write_bytes(PDF)
    return file


def report(done) -> dict:
    code, out, err = done
    assert code == 0, err
    return json.loads(out)["report"]


def test_a_file_is_added_by_its_path_alone(cli, pdf):
    said = report(cli("docs", "library-add", str(pdf), "--tags", "oracle,types", "--json"))
    assert (said["title"], said["added"]) == ("Number types.pdf", True)
    assert said["embed"] == "![[Number types.pdf]]"
    shown = report(cli("docs", "library-show", "number types.pdf", "--json"))
    assert (shown["tags"], shown["bytes"]) == (["oracle", "types"], len(PDF))
    assert pdf.exists()


def test_what_is_printed_reads_well(cli, pdf):
    code, out, err = cli("docs", "library-add", str(pdf), "--title", "Types", "--source", "Ana")
    assert (code, err) == (0, "") and "title: Types" in out and "![[Types]]" in out
    code, out, _ = cli("docs", "library-list")
    header, line = out.splitlines()[:2]
    assert header.split()[:4] == ["title", "kind", "type", "size"]
    assert line.startswith("Types") and "Ana" in line
    code, _, err = cli("docs", "library-show", "Tipes")
    assert code == 3 and "Did you mean `Types`?" in err


def test_a_missing_file_param_is_asked_for_in_a_terminal(cli, monkeypatch, pdf):
    monkeypatch.setattr("builtins.input", lambda label: str(pdf) if "file" in label else "")
    code, out, err = cli("docs", "library-add", tty=True)
    assert code == 0, err
    assert "title: Number types.pdf" in out
    code, _, err = cli("docs", "library-add")
    assert code == 2 and "FILE" in err


def test_a_title_completes_and_the_help_says_what_each_does(cli, pdf, capsys):
    cli("docs", "library-add", str(pdf), "--title", "Types")
    _, out, _ = cli("_complete", "--tenant", "acme", "docs", "library-show", "")
    assert "Types" in out.splitlines()
    with pytest.raises(SystemExit):
        cli("docs", "library-add", "--help")
    out = " ".join(capsys.readouterr().out.split())
    assert "--confirm" in out and "--dry-run" in out and "copy" in out and "move" in out


@pytest.mark.parametrize(
    ("args", "code", "says"),
    [
        (("library-add", "nowhere.pdf"), "FILE_NOT_FOUND", ""),
        (("library-show", "Nobody"), "LIBRARY_FILE_NOT_FOUND", "library-list"),
        (("library-rename", "Types", "Board"), "LIBRARY_FILE_EXISTS", "title"),
        (("library-restore", "Types"), "LIBRARY_FILE_NOT_TRASHED", ""),
        (("library-put-back", "Types", "FILE"), "LIBRARY_FILE_NOT_MISSING", ""),
    ],
)
def test_every_refusal_says_what_to_do(cli, pdf, tmp_path, args, code, says):
    board = tmp_path / "board.png"
    board.write_bytes(PNG)
    cli("docs", "library-add", str(pdf), "--title", "Types")
    cli("docs", "library-add", str(board), "--title", "Board")
    args = [str(pdf) if arg == "FILE" else arg for arg in args]
    exit_code, out, err = cli("docs", *args, "--json")
    error = json.loads(out)["errors"][0]
    assert exit_code != 0 and error["code"] == code
    assert error["hint"] and says in error["hint"]


def test_a_notebook_sees_the_params_and_gets_the_report(s, pdf):
    params = inspect.signature(s.docs.library_add).parameters
    assert {"file", "title", "source", "tags", "mode", "confirm", "dry_run"} <= set(params)
    made = s.docs.library_add(file=str(pdf), tags=["oracle"])
    assert made["title"] == "Number types.pdf"
    assert [one["title"] for one in s.docs.library_list()] == ["Number types.pdf"]
    assert ok(s.dispatch("docs.library_show", file=made["id"]))["size"] == f"{len(PDF)} B"
