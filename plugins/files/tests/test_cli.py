"""`toft files ...`: DIR/NAME split for the reader, a file's format asked for in a terminal
when nothing says it, and a file written to a lake table with --to."""

from __future__ import annotations

import builtins
import json
import sys
from decimal import Decimal

import pytest

from toft.cli import main

from .files_helpers import ok, put


def tty(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)


@pytest.fixture
def landing(s):
    ok(s.dispatch("storage.create", scope="landing"))


def test_fetch_all_reads_dir_and_name_from_one_argument(s, cli, landing):
    put(s, "2026/12/orders.csv", "id,code\n1,007\n", scope="landing")
    code, out, err = cli("files", "fetch-all", "landing", "2026/12/orders.csv", "--json")
    assert code == 0, err
    result = json.loads(out)
    assert result["report"]["inputs"] == [{"path": "2026/12/orders.csv", "bytes": 14}]
    assert (result["report"]["input_count"], result["report"]["format"]) == (1, "csv")
    assert result["value"] == [{"id": 1, "code": "007"}]


def test_fetch_all_to_writes_the_file_into_a_lake_table(s, cli, landing):
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    put(s, "orders.csv", "id,amount\n1,1.50\n2,2.25\n", scope="landing")
    code, out, err = cli("files", "fetch-all", "landing", "orders.csv", "--to", "sales.orders")
    assert code == 0, out + err
    back = ok(s.dispatch("dataset.fetch_all", table="sales.orders")).value.sort_by("id")
    assert back.column("amount").to_pylist() == [Decimal("1.50"), Decimal("2.25")]
    written = ok(s.dispatch("dataset.show", table="sales.orders")).report
    assert written["rows"] == 2


@pytest.fixture
def offered(cli, capsys):
    """What Tab offers for the last of the words, in the session's tenant."""

    def call(*words: str) -> list[str]:
        assert main(["_complete", "--tenant", "t", *words]) == 0
        out, err = capsys.readouterr()
        assert err == ""
        return out.split()

    return call


def test_tab_completes_a_file_s_name_from_its_scope_and_no_outside_path(s, landing, offered):
    """NAME completes from the files in the scope typed before it, DIR/NAME as it is given;
    --outside gets no names, so the shell completes a path itself."""
    put(s, "2026/12/orders.csv", "id\n1\n", scope="landing")
    put(s, "notes.txt", "x\n", scope="landing")
    assert offered("files", "fetch-all", "landing", "") == ["2026/12/orders.csv", "notes.txt"]
    assert offered("files", "fetch-one", "landing", "2026/") == ["2026/12/orders.csv"]
    assert offered("files", "fetch-all", "--outside", "") == []


def test_tab_completes_a_name_under_the_dir_typed_before_it(s, landing, offered):
    """A name is a path under `dir`; `--dir` completes a folder at a time."""
    put(s, "2026/12/orders.csv", "id\n1\n", scope="landing")
    put(s, "notes.txt", "x\n", scope="landing")
    for op in ("fetch-all", "show", "unpack"):
        assert offered("files", op, "landing", "--dir", "") == ["2026/", "notes.txt"]
        assert offered("files", op, "landing", "--dir", "2026/") == ["2026/12/"]
        assert offered("files", op, "landing", "--dir", "2026", "") == ["12/orders.csv"]
        assert offered("files", op, "landing", "--dir", "2026/12/", "o") == ["orders.csv"]


def test_tab_completes_pack_s_dir_then_the_entries_in_it(s, landing, offered):
    """Every word of `names` is an entry of `dir`: a folder without its `/`, never a path into
    it, and never a name already typed. What Tab gives, pack takes."""
    put(s, "2026/12/orders.csv", "id\n1\n", scope="landing")
    put(s, "2026/a.csv", "id\n1\n", scope="landing")
    put(s, "notes.txt", "x\n", scope="landing")
    pack = ("files", "pack", "landing")
    assert offered(*pack, "") == ["2026/", "notes.txt"]
    assert offered(*pack, "2026/") == ["2026/12/", "2026/a.csv"]
    assert offered(*pack, ".", "") == ["2026", "notes.txt"]
    for top in ("2026", "2026/"):
        assert offered(*pack, top, "") == ["12", "a.csv"]
        assert offered(*pack, top, "12", "") == ["a.csv"]
        assert offered(*pack, top, "12/") == []
    assert offered("files", "pack", "nope", "") == []
    given = {"scope": "landing", "dir": "2026/", "names": ["12", "a.csv"]}
    assert ok(s.dispatch("files.pack", to_scope="landing", **given)).report["path"] == "2026.zip"


def test_a_pattern_s_format_is_asked_for_in_a_terminal(s, cli, monkeypatch):
    put(s, "x/data_1", "id\n1\n")
    put(s, "x/data_2", "id\n2\n")
    tty(monkeypatch)
    asked = []
    monkeypatch.setattr(builtins, "input", lambda p="": asked.append(p) or "csv")
    code, out, err = cli("files", "fetch-all", "raw", "x/data_*")
    assert code == 0, err
    assert len(asked) == 1 and asked[0].startswith("format")
    assert "1) csv" in out
    assert "cannot tell the format of the files x/data_* matches" in err


def test_a_format_is_not_asked_for_outside_a_terminal_or_with_json(s, cli, monkeypatch):
    put(s, "x/data_1", "id\n1\n")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail("prompted"))
    code, out, err = cli("files", "fetch-all", "raw", "x/data_*")
    assert code != 0 and "FORMAT_REQUIRED" in out + err and "format=" in out + err
    tty(monkeypatch)
    code, out, _ = cli("--json", "files", "fetch-all", "raw", "x/data_*")
    assert json.loads(out)["errors"][0]["code"] == "FORMAT_REQUIRED"


def test_a_single_file_s_format_is_asked_for_in_a_terminal(s, cli, monkeypatch):
    put(s, "x/export", "id\n1\n")
    tty(monkeypatch)
    asked = []
    monkeypatch.setattr(builtins, "input", lambda p="": asked.append(p) or "csv")
    code, out, err = cli("files", "fetch-all", "raw", "x/export")
    assert code == 0, err
    assert len(asked) == 1 and asked[0].startswith("format")


def test_no_answer_leaves_the_refusal_as_it_was(s, cli, monkeypatch):
    put(s, "x/export", "id\n1\n")
    tty(monkeypatch)
    monkeypatch.setattr(builtins, "input", lambda p="": "")
    code, out, err = cli("files", "fetch-all", "raw", "x/export")
    assert code != 0 and "FORMAT_REQUIRED" in out + err


def test_xml_options_pass_as_json(s, cli):
    """The README's form: --xml '{...}'."""
    put(s, "in/feed.xml", '<feed><day><order id="7"><amount>5.50</amount></order></day></feed>')
    options = {"records": "//order", "types": {"@id": "int64", "amount": "decimal128(10, 2)"}}
    code, out, err = cli(
        "files", "fetch-all", "raw", "in/feed.xml", "--xml", json.dumps(options), "--json"
    )
    assert code == 0, err
    result = json.loads(out)
    assert result["report"]["options"] == options and result["metrics"]["rows"] == 1
