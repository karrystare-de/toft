"""The repository's own kits that have the interface, each through the Dispatcher on files with
faults in them. `pdftools` needs packages main lacks: tests/e2e/test_toolkit_e2e.py runs it."""

from __future__ import annotations

import json
import socket
import threading

import pytest

from toft.session import Session
from toft.testing import add_profile, inline_session

from .toolkit_helpers import error, folder, history, left_nothing, ok, put, tree

PASSPHRASE = "marker-PASSPHRASE-hunter2"


@pytest.fixture
def s():
    with inline_session() as session:
        for scope in ("raw", "work"):
            ok(session.dispatch("storage.create", scope=scope))
        yield session


def test_csvdoctor_reports_and_writes_a_repaired_copy_when_a_scope_is_named(s):
    put(s, "a.csv", "id;name\n1;Tuấn\n2\n3;x;y\n")
    looked = s.dispatch("toolkit.csvdoctor", scope="raw", name="a.csv")
    assert (looked.status, looked.errors[0].code) == ("partial", "PROBLEMS_FOUND")
    assert looked.report["broken_total"] == 2 and tree(folder(s, "work")) == {}
    fixed = ok(s.dispatch("toolkit.csvdoctor", scope="raw", name="a.csv", to_scope="work"))
    assert fixed.report["fixed"] == "work:a.fixed.csv"
    assert "Tuấn" in tree(folder(s, "work"))["a.fixed.csv"]
    left_nothing(s, "Tuấn")


@pytest.mark.parametrize("kit", ["csvdoctor", "splitfile", "fixedwidth"])
def test_an_empty_file_leaves_no_temp_scope(s, kit):
    put(s, "empty.csv", "")
    put(s, "layout.csv", "name,start,length,type,format\nid,1,3,int,\n")
    given = {
        "splitfile": {"rows": 10, "to_scope": "work"},
        "fixedwidth": {"layout": "raw:layout.csv", "to_scope": "work", "to_name": "x.csv"},
    }.get(kit, {})
    res = s.dispatch(f"toolkit.{kit}", scope="raw", name="empty.csv", **given)
    assert all(e.code != "KIT_FAILED" and e.hint for e in res.errors), res.errors
    left_nothing(s)


def test_splitfile_writes_its_parts_into_the_folder(s):
    put(s, "big.csv", "id,v\n" + "".join(f"{i},{i * 2}\n" for i in range(250)))
    res = ok(
        s.dispatch(
            "toolkit.splitfile", scope="raw", name="big.csv", rows=100, to_scope="work", to_dir="p"
        )
    )
    assert res.report["file_count"] == 3
    parts = tree(folder(s, "work"))
    assert sorted(parts) == ["p/big_0001.csv", "p/big_0002.csv", "p/big_0003.csv"]
    assert all(text.startswith("id,v") for text in parts.values())


def test_what_a_env_file_may_not_say_an_argument_may(s):
    """The two kits' ranges are their .env's: more than 5000 parts, more than 1000 lines."""
    put(s, "big.csv", "id,v\n" + "".join(f"{i % 3},{i}\n" for i in range(9)))
    more = {"by": "id", "max_files": 6000, "to_scope": "work", "to_dir": "p"}
    assert ok(s.dispatch("toolkit.splitfile", scope="raw", name="big.csv", **more))
    put(s, "fw.txt", "junk\n" * 1001 + "001\n")
    put(s, "layout.csv", "name,start,length,type,format\nid,1,3,int,\n")
    to = {"layout": "raw:layout.csv", "to_scope": "work", "to_name": "fw.csv"}
    ok(s.dispatch("toolkit.fixedwidth", scope="raw", name="fw.txt", skip=1001, **to))
    assert tree(folder(s, "work"))["fw.csv"].split() == ["id", "1"]


def test_jsonflatten_and_xmltable_write_a_table(s):
    put(s, "n.json", '[{"a": 1, "b": {"c": NaN}}, {"a": null, "b": null}]')
    put(s, "x.xml", "<r><i id='1'><n>a</n></i><i id='2'/></r>")
    to = {"to_scope": "work", "to_name": "{stem}.csv"}
    ok(s.dispatch("toolkit.jsonflatten", scope="raw", name="n.json", **to))
    ok(s.dispatch("toolkit.xmltable", scope="raw", name="x.xml", row="i", **to))
    made = tree(folder(s, "work"))
    assert sorted(made) == ["n.csv", "x.csv"]
    assert made["x.csv"].splitlines()[0] == "@id,n"


def test_fixedwidth_reads_its_layout_from_a_scope_and_writes_parquet(s):
    put(s, "fw.txt", "001ALICE     20240101\n002BOB       20240102\n")
    put(
        s,
        "in/layout.csv",
        "name,start,length,type,format\nid,1,3,int,\nname,4,10,text,\nday,14,8,date,%Y%m%d\n",
    )
    given = {"scope": "raw", "name": "fw.txt", "layout": "raw:in/layout.csv", "to_scope": "work"}
    res = ok(s.dispatch("toolkit.fixedwidth", **given, to_name="{stem}.parquet"))
    assert (res.report["rows"], res.report["output"]) == (2, "work:fw.parquet")
    assert (folder(s, "work") / "fw.parquet").read_bytes()[:4] == b"PAR1"


def test_filecrypt_takes_its_passphrase_from_a_profile_and_nothing_keeps_it(s):
    put(s, "n.json", '{"a": "PLAIN-MARKER"}')
    given = {"mode": "encrypt", "scope": "raw", "name": "n.json", "to_scope": "work"}
    refused = error(s.dispatch("toolkit.filecrypt", **given), "NO_PASSPHRASE")
    assert "profile=NAME" in refused.hint
    add_profile(s, "key", "filecrypt", secret=PASSPHRASE)
    locked = ok(s.dispatch("toolkit.filecrypt", **given, profile="key"))
    sealed = (folder(s, "work") / "n.json.kfc").read_bytes()
    assert b"PLAIN-MARKER" not in sealed
    back = ok(
        s.dispatch(
            "toolkit.filecrypt",
            mode="decrypt",
            scope="work",
            name="n.json.kfc",
            to_scope="work",
            to_dir="back",
            profile="key",
        )
    )
    assert tree(folder(s, "work") / "back") == {"n.json": '{"a": "PLAIN-MARKER"}'}
    for res in (locked, back):
        assert PASSPHRASE not in repr(res)
    left_nothing(s, PASSPHRASE, "PLAIN-MARKER")


def test_regextests_sample_lines_are_not_kept(s):
    res = ok(s.dispatch("toolkit.regextest", pattern="([0-9]+)", lines=["LINE-MARKER 12", "x"]))
    assert res.report["matched"] == 1
    assert "LINE-MARKER" not in history(s)


@pytest.mark.parametrize("line", ["null", '["a","b"]', "none"])
def test_a_regextest_line_is_the_text_that_was_typed(cli, line):
    code, out, err = cli("toolkit", "regextest", ".+", line, "--json")
    assert code == 0, err
    report = json.loads(out)["report"]
    assert (report["lines"], [r["text"] for r in report["results"]]) == (1, [line])


def test_splitfile_names_an_encoding_python_has_not(s):
    put(s, "a.csv", "id\n1\n2\n")
    given = {"scope": "raw", "name": "a.csv", "rows": 1, "to_scope": "work"}
    e = error(s.dispatch("toolkit.splitfile", **given, encoding="zzz"), "BAD_ENCODING")
    assert "encoding" in e.message and "--rows" not in e.message


def test_netpath_times_a_port_of_this_machine(s):
    with socket.create_server(("127.0.0.1", 0)) as server:
        given = {"port": server.getsockname()[1], "count": 1, "no_trace": True, "no_mtu": True}
        res = s.dispatch("toolkit.netpath", target="127.0.0.1", **given)
    assert res.report["tcp"]["received"] == 1, res.errors  # `ping` may be missing here


def test_pdftools_runs_as_a_job_and_its_dry_run_says_what_it_would_write(s):
    put(s, "a.pdf", "%PDF-1.4")
    given = {"action": "text", "inputs": ["raw:a.pdf"], "to_scope": "work", "to_name": "a.txt"}
    shown = ok(s.dispatch("toolkit.show", name="pdftools")).report
    assert (shown["runs_in"], shown["feature"]) == ("runtime", "toolkit[pdftools]")
    planned = ok(s.dispatch("toolkit.pdftools", **given, dry_run=True)).report
    assert planned["would_write"] == [{"to_scope": "work", "to_dir": "", "to_name": "a.txt"}]


def test_two_calls_at_once_keep_their_files_apart(s):
    """A kit's script is loaded once, whichever call is first, and each has its own scope."""
    for n in range(4):
        put(s, f"f{n}.json", f'[{{"a": {n}}}]')
    found: list[object] = []

    def call(n: int) -> None:
        with Session("t") as other:
            given = {"scope": "raw", "name": f"f{n}.json", "to_scope": "work"}
            found.append(other.dispatch("toolkit.jsonflatten", **given, to_name="{stem}.csv"))

    threads = [threading.Thread(target=call, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    for res in found:
        ok(res)
    made = tree(folder(s, "work"))
    assert {name: text.split()[-1] for name, text in made.items()} == {
        f"f{n}.csv": str(n) for n in range(4)
    }
    left_nothing(s)
