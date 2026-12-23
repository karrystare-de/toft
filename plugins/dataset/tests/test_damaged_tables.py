"""Lake tables whose files were changed outside toft, or that another program keeps: each
operation that reads them says what is wrong, for its own cause, and nothing of the file.

`FILES` and `LOGS` are the kinds of damage, and what each is answered with; `READS`,
`OF_THE_LOG` and `OF_NO_FILE` are the operations. Each kind is tried in every one of them, on
one table."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import deltalake
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_dataset
from toft.contracts import Status
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import act_before, inline_session, ok, tenant_cli

from .conftest import (
    as_json,
    contract,
    drop,
    error,
    lake_folder,
    orders,
    shown,
    with_ids,
    write,
)

FETCHES = ["fetch_one", "fetch_all", "fetch_many"]
MARK = "PLANTED"  # in the tables' rows, and in the names of their folders


def files(s: Session, table: str = "t") -> list[Path]:
    """The table's data files, the oldest first."""
    found = (lake_folder(s) / table).rglob("*.parquet")
    kept = [path for path in found if "_delta_log" not in path.parts]
    return sorted(kept, key=lambda path: path.stat().st_mtime_ns)


# -- the fault, as it was found ----------------------------------------------------------------


@pytest.fixture
def lost(s: Session) -> Session:
    """`s` with sales.t of two versions, the only file of the first one deleted."""
    ok(write(s, "sales.t", orders(2)))
    ok(write(s, "sales.t", orders(3)))
    files(s)[0].unlink()
    return s


@pytest.mark.parametrize("verb", FETCHES)
@pytest.mark.parametrize(("table", "version"), [("sales.t", 1), ("sales.t@1", 1), ("sales.t@0", 0)])
def test_a_fetch_of_a_table_whose_file_is_gone_says_so(lost, verb, table, version):
    e = error(lost.dispatch(f"dataset.{verb}", table=table))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == f"1 data file of sales.t (version {version}) is missing"
    assert "backup" in e.hint and "toft dataset history sales.t" in e.hint


@pytest.mark.parametrize("verb", ["fetch-one", "fetch-all", "fetch-many"])
def test_the_cli_says_so_too(capsys, monkeypatch, verb):
    cli = tenant_cli(capsys, monkeypatch, toft_dataset.MODULE)
    assert cli("storage", "create", "work/sales", "--kind", "lake")[0] == 0
    with inline_session("acme", modules=(toft_dataset.MODULE,)) as s:
        ok(write(s, "sales.t", orders(2)))
        ok(write(s, "sales.t", orders(3)))
        files(s)[0].unlink()
    for table, version in (("sales.t", 1), ("sales.t@0", 0)):
        code, out, err = cli("dataset", verb, table)
        assert code == 1 and f"1 data file of sales.t (version {version}) is missing" in out + err
        assert "TABLE_UNREADABLE" in out + err and "UNEXPECTED_ERROR" not in out + err


# -- the kinds of damage -----------------------------------------------------------------------


class Answer(NamedTuple):
    category: ErrorCategory
    said: str  # in the message
    advice: str  # in the hint


MISSING = Answer(ErrorCategory.EXTERNAL, "is missing", "backup")
RESIZED = Answer(ErrorCategory.EXTERNAL, "does not have the size its log says", "backup")
DAMAGED = Answer(ErrorCategory.EXTERNAL, "can't be read (", "backup")
LOCKED = Answer(ErrorCategory.RESOURCE, "held open by another program", "Close the program")
DENIED = Answer(ErrorCategory.PERMISSION, "you may not read", "toft storage show work/sales")
NO_LOG = Answer(ErrorCategory.EXTERNAL, "the Delta log of sales.t could not be read", "backup")

Undo = Callable[[], object] | None  # what lets go of a file again
Damage = Callable[[Path], Undo]
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes and locks")
NOT_ROOT = pytest.mark.skipif(
    sys.platform != "win32" and os.geteuid() == 0, reason="root may read every file"
)


def put(change: Callable[[bytes], bytes]) -> Damage:
    def damage(file: Path) -> None:
        file.write_bytes(change(file.read_bytes()))

    return damage


def folder_instead(file: Path) -> None:
    file.unlink()
    file.mkdir()


def a_page_zeroed(file: Path) -> None:
    page = pq.read_metadata(file).row_group(0).column(1).data_page_offset + 20
    data = file.read_bytes()
    file.write_bytes(data[:page] + b"\0" * 200 + data[page + 200 :])


def other_types(file: Path) -> None:
    """A Parquet file of its own, and its size in the log: lists where the log has texts."""
    was = file.stat().st_size
    pq.write_table(pa.table({"id": [MARK], "note": [[1]], "u": [[1]]}), file)
    (log,) = (file.parents[1] / "_delta_log").glob("*.json")
    text = log.read_text(encoding="utf-8")
    now = text.replace(f'"size":{was},', f'"size":{file.stat().st_size},')
    assert now != text
    log.write_text(now, encoding="utf-8")


def held(path: Path) -> Undo:
    """`path` open with no sharing, as Excel has a file it shows."""
    import _winapi

    a_folder_too = 0x02000000  # FILE_FLAG_BACKUP_SEMANTICS
    handle = _winapi.CreateFile(
        str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, a_folder_too, 0
    )
    return lambda: _winapi.CloseHandle(handle)


def a_part_locked(path: Path) -> Undo:
    """The first bytes of `path` locked by a program that lets others open it."""
    import msvcrt

    holder = path.open("r+b")
    msvcrt.locking(holder.fileno(), msvcrt.LK_NBLCK, 100)
    return holder.close


def denied(path: Path, rights: str = "(RD)") -> Undo:
    """`path` as a file or folder this user may not read. `rights`: what Windows denies."""
    if sys.platform != "win32":
        mode = path.stat().st_mode
        path.chmod(0)
        return lambda: path.chmod(mode)

    def icacls(*args: str) -> None:
        subprocess.run(["icacls", str(path), *args], check=True, capture_output=True)

    def undo() -> None:
        icacls("/remove:d", "*S-1-1-0")

    icacls("/deny", f"*S-1-1-0:{rights}")
    if path.is_dir():
        with contextlib.suppress(PermissionError):
            os.listdir(path)
            undo()
            pytest.skip("this user may list every folder, as an administrator's backup may")
    return undo


def table_denied(folder: Path) -> Undo:
    """The table's folder, which this user may not look into: not even whether a log is there."""
    return denied(folder, "(OI)(CI)(RD,RA)")


FILES: dict[str, tuple[Damage, Answer] | tuple[Damage, Answer, pytest.MarkDecorator]] = {
    "gone": (Path.unlink, MISSING),
    "its folder gone": (lambda file: shutil.rmtree(file.parent), MISSING),
    "a folder at its name": (folder_instead, MISSING),
    "cut at the footer": (put(lambda data: data[:-20]), RESIZED),
    "cut in the middle": (put(lambda data: data[: len(data) // 2]), RESIZED),
    "empty": (put(lambda data: b""), RESIZED),
    "longer": (put(lambda data: data + MARK.encode()), RESIZED),
    "zeros": (put(lambda data: b"\0" * len(data)), DAMAGED),
    "not Parquet": (put(lambda data: (MARK.encode() * len(data))[: len(data)]), DAMAGED),
    "a page zeroed": (a_page_zeroed, DAMAGED),
    "other types": (other_types, DAMAGED),
    "locked": (held, LOCKED, WINDOWS),
    "a part locked": (a_part_locked, LOCKED, WINDOWS),
    "not yours to read": (denied, DENIED, NOT_ROOT),
}


def entry(folder: Path) -> Path:
    """The log's entry of version 1, of three."""
    return folder / "_delta_log" / f"{1:020}.json"


def checkpoint(folder: Path) -> Path:
    deltalake.DeltaTable(str(folder)).create_checkpoint()
    (made,) = (folder / "_delta_log").glob("*.checkpoint.parquet")
    return made


NOISE = put(lambda data: MARK.encode())
LOGS: dict[str, tuple[Damage, Answer] | tuple[Damage, Answer, pytest.MarkDecorator]] = {
    "an entry gone": (lambda folder: entry(folder).unlink(), NO_LOG),
    "an entry not JSON": (lambda folder: NOISE(entry(folder)), NO_LOG),
    "an entry cut": (lambda folder: put(lambda data: data[:90])(entry(folder)), NO_LOG),
    "an entry of zeros": (lambda folder: put(lambda d: b"\0" * len(d))(entry(folder)), NO_LOG),
    "a folder for an entry": (lambda folder: folder_instead(entry(folder)), NO_LOG),
    "the checkpoint damaged": (lambda folder: NOISE(checkpoint(folder)), NO_LOG),
    "the checkpoint gone": (lambda folder: checkpoint(folder).unlink(), NO_LOG),
    "an entry locked": (lambda folder: held(entry(folder)), LOCKED, WINDOWS),
    "the checkpoint locked": (lambda folder: held(checkpoint(folder)), LOCKED, WINDOWS),
    "the log locked": (lambda folder: held(folder / "_delta_log"), LOCKED, WINDOWS),
    "an entry not yours": (lambda folder: denied(entry(folder)), DENIED, NOT_ROOT),
    "the log not yours": (lambda folder: denied(folder / "_delta_log"), DENIED, NOT_ROOT),
    "the table not yours": (table_denied, DENIED, NOT_ROOT),
}


def cases(kinds: dict[str, Any]) -> list[Any]:
    return [
        pytest.param(damage, answer, id=name, marks=marks)
        for name, (damage, answer, *marks) in kinds.items()
    ]


# -- the operations ----------------------------------------------------------------------------


def rows(n: int, first: int = 0) -> pa.Table:
    """Rows in partition `p`, with the mark in every text."""
    ids = range(first, first + n)
    return pa.table(
        {
            "id": pa.array(ids, pa.int64()),
            "note": [f"{MARK} {i % 7}" for i in ids],
            "u": [f"{MARK} {i * 7919}" for i in ids],
            "p": [MARK] * n,
        }
    )


def merge(s: Session, **more: Any) -> Any:
    return write(s, "sales.t", rows(1, first=3), mode="merge", keys=["id"], **more)


def by_name(verb: str, table: str = "sales.t", **more: Any) -> Callable[[Session], Any]:
    return lambda s: s.dispatch(f"dataset.{verb}", table=table, **more)


READS_ALL = [{"type": "sql", "sql": "SELECT * FROM data WHERE length(note) + length(u) + id < 0"}]
IN_T = [{"type": "relationship", "column": "note", "to": "sales.t", "to_column": "note"}]
READS: dict[str, Callable[[Session], Any]] = {
    **{verb: by_name(verb) for verb in FETCHES},
    "fetch @N": by_name("fetch_all", "sales.t@0"),
    "fetch into a table": by_name("fetch_all", to="sales.copy"),
    "stats": by_name("stats"),
    "check": by_name("check", rules=READS_ALL),
    "check another table by it": by_name("check", "sales.good", rules=IN_T),
    "reconcile": lambda s: s.dispatch(
        "dataset.reconcile", left="sales.good", right="sales.t", keys=["id"]
    ),
    "merge": merge,
}
OF_THE_LOG = READS | {
    "show": by_name("show"),
    "history": by_name("history"),
    "append": lambda s: write(s, "sales.t", rows(1)),
    "overwrite": lambda s: write(s, "sales.t", rows(1), mode="overwrite"),
    "dry run": lambda s: write(s, "sales.t", rows(1), dry_run=True),
}
OF_NO_FILE: dict[str, Callable[[Session], Any]] = {
    "annotate": by_name("annotate", note="ours"),
    "tables": lambda s: s.dispatch("dataset.tables"),
    "inspect_tables": lambda s: s.dispatch("dataset.inspect_tables", lake="sales"),
    "doctor": lambda s: s.dispatch("dataset.doctor", deep=True),
}


@pytest.fixture
def one_file(s: Session, capfd: pytest.CaptureFixture[str]) -> Iterator[Session]:
    """`s` with sales.good, and sales.t at version 0, in one file, in a folder named by a value.
    Whatever is done with them, the mark is then in nothing toft kept or printed."""
    ok(write(s, "sales.good", rows(1000)))
    folder = lake_folder(s)
    deltalake.write_deltalake(str(folder / "t"), rows(1000), partition_by=["p"])
    yield s
    out, err = capfd.readouterr()
    assert MARK not in out + err
    outside = [p for p in toft_home().rglob("*") if not p.is_relative_to(folder) and p.is_file()]
    kept = [p for p in outside if p.stat().st_size]  # not the session's lock, which is empty
    assert kept and [p for p in kept if MARK.encode() in p.read_bytes()] == []


@contextlib.contextmanager
def damaged(damage: Damage, path: Path) -> Iterator[None]:
    undo = damage(path)
    try:
        yield
    finally:
        if undo is not None:
            undo()


def says(name: str, res: Any, answer: Answer, folder: Path) -> None:
    """`res` failed with this answer, and with nothing of the file, its place or its rows."""
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", answer.category), (name, e)
    assert answer.said in e.message and "sales.t" in e.message, (name, e)
    assert answer.advice in e.hint and "to_file" not in e.hint, (name, e)
    said = as_json(res)
    for never in (MARK, "part-0", ".parquet", folder.name + os.sep, folder.parent.as_posix()):
        assert never not in said, (name, never)


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_what_reads_a_damaged_file_says_what_is_wrong(one_file, damage, answer):
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)
    with damaged(damage, file):
        for name, read in READS.items():
            says(name, read(s), answer, folder)
        ok(contract(s, "sales.t", rules=READS_ALL))
        says("an append's contract", write(s, "sales.t", rows(1)), answer, folder)
        says("a merge's contract", merge(s), answer, folder)
        ok(contract(s, "sales.t", clear=True))
        # what reads no data file goes on, and nothing above made a version
        for go_on in OF_NO_FILE.values():
            ok(go_on(s))
        assert shown(s, "sales.t")["version"] == 0
        assert ok(write(s, "sales.t", rows(1))).report["version"] == 1
        assert ok(write(s, "sales.t", rows(2), mode="overwrite")).report["version"] == 2
    assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 2


@pytest.mark.parametrize(("damage", "answer"), cases(LOGS))
def test_what_reads_a_damaged_log_says_what_is_wrong(one_file, damage, answer):
    s, folder = one_file, lake_folder(one_file)
    for _ in range(2):
        ok(write(s, "sales.t", rows(1)))
    with damaged(damage, folder / "t"):
        for name, read in OF_THE_LOG.items():
            says(name, read(s), answer, folder)
        for name, go_on in OF_NO_FILE.items():
            assert {e.code for e in go_on(s).errors} <= {"TABLE_UNREADABLE"}, name
        assert ok(s.dispatch("dataset.fetch_all", table="sales.good")).value.num_rows == 1000
        good = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.good"))
        (skipped,) = good.warnings
        assert skipped.code == "TABLE_SKIPPED" and "sales.t cannot be read" in skipped.message
    assert not list((folder / "t" / "_delta_log").glob(f"{3:020}.json"))


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_a_query_skips_the_table_or_says_what_is_wrong_with_it(one_file, damage, answer):
    """What a look at a file's name and size tells is known before the query runs."""
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)
    with damaged(damage, file):
        good = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.good"))
        res = s.dispatch("dataset.fetch_all", sql="SELECT note, u FROM sales.good JOIN sales.t t "
                         "USING (note, u)")  # fmt: skip
        if answer in (MISSING, RESIZED):
            (skipped,) = good.warnings
            assert skipped.code == "TABLE_SKIPPED" and "(TABLE_UNREADABLE)" in skipped.message
            assert error(res).code == "SQL_ERROR" and res.warnings == good.warnings
        else:
            assert good.warnings == ()
            says("sql", res, answer, folder)
    assert good.value.to_pylist() == [{"n": 1000}]


def test_a_query_that_is_at_fault_itself_blames_no_table(one_file):
    """DuckDB has one exception type for a failed scan and for a text that is no date."""
    e = error(
        one_file.dispatch("dataset.fetch_all", sql="SELECT strptime(note, '%Y') FROM sales.t")
    )
    assert e.code == "SQL_ERROR" and "InvalidInputException" in e.message
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE strptime(note, '%Y') IS NULL"}
    e = error(one_file.dispatch("dataset.check", table="sales.t", rules=[rule]))
    assert e.code == "SQL_ERROR" and "InvalidInputException" in e.message


@pytest.mark.parametrize("level", ["error", "warn"])
def test_a_contract_that_needs_another_table_names_that_one(one_file, level):
    s = one_file
    ok(contract(s, "sales.good", rules=[IN_T[0] | {"level": level}]))
    FILES["zeros"][0](files(s)[0])
    res = write(s, "sales.good", rows(1))
    if level == "warn":  # it never stops a write
        assert [w.code for w in ok(res).warnings] == ["CONTRACT_WARNING"], res.warnings
    else:
        says("a contract", res, DAMAGED, lake_folder(s))


# -- an older version, and the log's own story --------------------------------------------------


def three_versions(s: Session) -> Path:
    """sales.v at versions 0, 1 and 2, with a checkpoint at 2: its log's folder."""
    for _ in range(3):
        ok(write(s, "sales.v", orders(1)))
    checkpoint(lake_folder(s) / "v")
    return lake_folder(s) / "v" / "_delta_log"


def test_an_older_version_whose_log_entry_is_damaged_is_not_said_to_be_gone(s):
    log = three_versions(s)
    entry(log.parent).write_text(MARK, encoding="utf-8")
    assert ok(s.dispatch("dataset.fetch_all", table="sales.v")).value.num_rows == 3
    assert ok(s.dispatch("dataset.fetch_all", table="sales.v@0")).value.num_rows == 1
    for res in (
        s.dispatch("dataset.fetch_all", table="sales.v@1"),
        s.dispatch("dataset.history", table="sales.v"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert "the Delta log of sales.v could not be read" in e.message
        assert MARK not in as_json(res)


@pytest.mark.parametrize(
    ("gone", "said"), [(1, "its log entry is gone"), (0, "log entries before it are gone")]
)
def test_an_older_version_whose_log_entries_are_gone_says_which(s, gone, said):
    log = three_versions(s)
    (log / f"{gone:020}.json").unlink()
    e = error(s.dispatch("dataset.fetch_all", table="sales.v@1"))
    assert (e.code, e.category) == ("TABLE_VERSION_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert e.message == f"version 1 of sales.v cannot be read: {said}"


@WINDOWS
def test_an_older_version_whose_log_entry_is_locked_says_to_close_the_program(s):
    log = three_versions(s)
    with damaged(held, entry(log.parent)):
        for res in (
            s.dispatch("dataset.fetch_all", table="sales.v@1"),
            s.dispatch("dataset.history", table="sales.v"),
        ):
            e = error(res)
            assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.RESOURCE)
            assert e.message == "the Delta log of sales.v is held open by another program"


ODD = {
    "none of it": {},
    "no time": {"operation": "WRITE"},
    "a time past every year": {"operation": "WRITE", "timestamp": 10**18},
    "rows that are no number": {"operation": "WRITE", "operationMetrics": {"num_added_rows": MARK}},
    "metrics that are a list": {"operation": "WRITE", "operationMetrics": [MARK]},
}


@pytest.mark.parametrize("info", ODD.values(), ids=ODD)
def test_history_goes_on_past_an_entry_that_says_too_little(t, info):
    """Delta asks nothing of what a commit says of itself: another tool may leave all of it out."""
    log = lake_folder(t) / "orders" / "_delta_log" / f"{0:020}.json"
    kept = [
        line for line in log.read_text(encoding="utf-8").splitlines() if "commitInfo" not in line
    ]
    log.write_text("\n".join([json.dumps({"commitInfo": info}), *kept]), encoding="utf-8")
    ok(write(t, "sales.orders", orders(1)))
    res = ok(t.dispatch("dataset.history", table="sales.orders"))
    newest, oldest = res.report["versions"]
    assert (newest["version"], newest["rows"], oldest["version"]) == (1, 1, 0)
    assert oldest["rows"] is None and oldest["at"] is None and MARK not in as_json(res)


def test_a_table_with_a_feature_toft_cannot_read_says_so(s):
    """Another tool may turn on deletion vectors: rows they take away are still in the files."""
    folder = lake_folder(s) / "t"
    deltalake.write_deltalake(str(folder), orders(2))
    log = folder / "_delta_log" / f"{0:020}.json"
    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        if "protocol" in line:
            both = {"readerFeatures": ["deletionVectors"], "writerFeatures": ["deletionVectors"]}
            line["protocol"] = {"minReaderVersion": 3, "minWriterVersion": 7, **both}
    log.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    for read in ("fetch_one", "stats", "check"):
        e = error(READS[read](s))
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert "a feature of Delta that toft can't read" in e.message


WRITES = {name: OF_THE_LOG[name] for name in ("append", "overwrite", "merge", "dry run")}


@pytest.mark.parametrize("log", [True, False])
def test_a_file_in_the_place_of_a_table_is_no_table_and_none_is_made(s, log):
    """At the name of its folder, or of its log's. The drivers' errors for one differ by system."""
    ok(write(s, "sales.good", rows(1)))
    in_the_way = lake_folder(s) / "t"
    if log:
        in_the_way.mkdir()
        in_the_way /= "_delta_log"
    in_the_way.write_text(MARK, encoding="utf-8")
    was = in_the_lake(lake_folder(s))
    for name, read in OF_THE_LOG.items():
        res = read(s)
        e = error(res)
        if name in WRITES:
            assert (e.code, e.category) == ("TABLE_NOT_WRITTEN", ErrorCategory.EXTERNAL), name
            place = "Delta log" if log else "folder"
            assert e.message == f"sales.t was not written: a file has the name of its {place}"
            assert "toft storage show work/sales" in e.hint
        else:
            assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND), name
        assert MARK not in as_json(res)
    assert in_the_lake(lake_folder(s)) == was
    assert in_the_way.read_text(encoding="utf-8") == MARK


def test_a_log_with_nothing_in_it_is_a_table_of_no_version(s):
    """A first write that was killed leaves one, and the next write makes the table."""
    log = lake_folder(s) / "t" / "_delta_log"
    log.mkdir(parents=True)
    for name, read in OF_THE_LOG.items():
        if name not in WRITES:
            e = error(read(s))
            assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND), name
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "sales.t has no version: its Delta log is empty"
    assert "write" in e.hint and "backup" in e.hint and "Did you mean" not in e.hint
    for name, make in WRITES.items():
        res = ok(make(s))
        assert res.report["version"] == 0, name
        for entry_ in log.iterdir():
            entry_.unlink()


# -- files outside the table's folder ---------------------------------------------------------

OUTSIDE = {
    "..": lambda file: "../outside.parquet",
    "an escaped ..": lambda file: "%2E%2E/outside.parquet",
    "a backslash": lambda file: "..%5Coutside.parquet",
    "both": lambda file: "a/%2E%2E%5C%2E%2E%5Coutside.parquet",
    "a URL": lambda file: file.as_uri(),
    "a whole path": lambda file: file.as_posix(),
    "another computer": lambda file: "//localhost/outside.parquet",
}


@pytest.mark.parametrize("name", OUTSIDE.values(), ids=OUTSIDE)
def test_a_file_outside_the_table_s_folder_is_never_read_or_merged(s, name):
    """A log changed outside toft may name one. deltalake's merge would read some of these."""
    ok(write(s, "sales.good", rows(5)))
    ok(write(s, "sales.t", rows(5)))
    folder, (file,) = lake_folder(s), files(s)
    outside = folder / "outside.parquet"
    shutil.copy(file, outside)
    log = folder / "t" / "_delta_log" / f"{0:020}.json"
    text = log.read_text(encoding="utf-8")
    log.write_text(text.replace(file.name, name(outside)), encoding="utf-8")
    was = in_the_lake(folder), outside.read_bytes()
    for read in (*READS.values(), lambda s: merge(s, dry_run=True)):
        e = error(read(s))
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert (
            e.message
            == "the log of sales.t (version 0) names 1 data file outside the table's folder"
        )
    ok(contract(s, "sales.t", rules=READS_ALL))
    assert "outside the table's folder" in error(write(s, "sales.t", rows(1))).message
    assert (in_the_lake(folder), outside.read_bytes()) == was


def in_the_lake(folder: Path) -> list[Path]:
    """Every file and folder of the lake, but toft's locks."""
    return sorted(p for p in folder.rglob("*") if "toft.locks" not in p.relative_to(folder).parts)


# -- in the middle of a read or a write --------------------------------------------------------

BIG = 4_300_000  # numbers that weigh more than one scan reads (32 MiB), so each file has its own


@pytest.fixture
def big(s: Session) -> Session:
    """`s` with sales.t in six files, too big for a read to have opened them all at its start,
    and small on disk."""
    numbers = pa.table({"id": pa.nulls(BIG, pa.int64()).fill_null(0)})
    plain = deltalake.WriterProperties(
        compression="ZSTD",
        max_row_group_size=BIG,
        default_column_properties=deltalake.ColumnProperties(dictionary_enabled=False),
    )
    for _ in range(6):
        deltalake.write_deltalake(
            str(lake_folder(s) / "t"), numbers, mode="append", writer_properties=plain
        )
    return s


def ended(s: Session, first: Any) -> Any:
    """The last result of a cursor whose first batch is `first`, which is then no more."""
    res = first
    while res.status is Status.SUCCESS:
        res = s.next_batch(first.run_id)
    assert error(s.next_batch(first.run_id)).code == "CURSOR_NOT_FOUND"
    return res


def nothing_left(s: Session) -> bool:
    """Whether no temp scope is, of the session's or of a call's."""
    return not [p for p in toft_home().rglob("temp/scopes/*/*") if p.is_file()]


def test_a_file_that_goes_while_the_cursor_is_open_ends_it(big):
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, table="sales.t"))
    for file in files(big):
        file.unlink()
    e = error(ended(big, first))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == "6 data files of sales.t (version 5) are missing"
    assert nothing_left(big)
    drop(big, "sales.t")  # nor is a file still held open, which Windows would not move


def test_a_file_that_goes_before_a_query_gets_to_it_ends_its_cursor(big):
    """A scan of one table may have opened every file by its first batch. The second table's
    begins once the query is through with the first."""
    ok(write(big, "sales.last", rows(3)))
    query = "SELECT id FROM sales.t UNION ALL SELECT id FROM sales.last"
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, sql=query))
    files(big, "last")[0].unlink()
    e = error(ended(big, first))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == "1 data file of sales.last (version 0) is missing"
    assert nothing_left(big)
    drop(big, "sales.last")


def test_a_table_dropped_while_the_cursor_is_open_ends_it(big):
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, table="sales.t"))
    drop(big, "sales.t")
    e = error(ended(big, first))
    assert (e.code, e.category) == ("TABLE_GONE", ErrorCategory.CONFLICT)
    assert e.message == "sales.t was dropped while it was read"
    assert "toft dataset restore" in e.hint


BEGUN = {name: read for name, read in READS.items() if name not in ("merge", "fetch @N")}


@pytest.mark.parametrize("read", BEGUN.values(), ids=BEGUN)
def test_a_file_that_goes_once_a_read_has_begun_is_missing_too(one_file, monkeypatch, read):
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)

    # (of the calls that read sales.good first, it is gone before sales.t is looked at)
    act_before(monkeypatch, deltalake.DeltaTable, "to_pyarrow_dataset", file.unlink)
    says("a read", read(s), MISSING, folder)
    assert not (folder / "copy").exists() and nothing_left(s)


@pytest.mark.parametrize("ruled", [True, False])
def test_a_file_that_goes_as_a_merge_reads_it_leaves_the_table_as_it_was(
    one_file, monkeypatch, ruled
):
    s, folder = one_file, lake_folder(one_file)
    if ruled:
        ok(contract(s, "sales.t", rules=READS_ALL))
    (file,) = files(s)
    act_before(monkeypatch, deltalake.DeltaTable, "merge", file.unlink)
    says("a merge", merge(s), MISSING, folder)
    assert shown(s, "sales.t")["version"] == 0 and nothing_left(s)


def test_a_file_that_goes_as_a_merge_s_rows_are_read_is_missing_too(one_file):
    """They come from a source of the caller's, which may take its time."""
    s, folder = one_file, lake_folder(one_file)
    new = rows(1, first=3)

    def slowly() -> Iterator[pa.RecordBatch]:
        files(s)[0].unlink()
        yield from new.to_batches()

    source = pa.RecordBatchReader.from_batches(new.schema, slowly())
    says("a merge", write(s, "sales.t", source, mode="merge", keys=["id"]), MISSING, folder)
    assert shown(s, "sales.t")["version"] == 0 and nothing_left(s)


def test_a_fault_that_is_over_says_to_run_it_again(one_file, monkeypatch):
    """No look tells then what it was, so nothing is said to be damaged for good."""
    s = one_file
    (file,) = files(s)
    away = file.with_suffix(".away")

    def go() -> None:
        file.rename(away)
        act_before(monkeypatch, deltalake.DeltaTable, "get_add_actions", lambda: away.rename(file))

    act_before(monkeypatch, deltalake.DeltaTable, "to_pyarrow_dataset", go)
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message.startswith("a data file of sales.t (version 0) can't be read (")
    assert e.hint.startswith("Run it again.")
    ok(s.dispatch("dataset.fetch_all", table="sales.t"))


@NOT_ROOT
def test_a_failed_write_beside_an_entry_it_may_not_read_says_so(t, monkeypatch):
    """toft looks in the log then for a version the write made in spite of its error."""
    log = lake_folder(t) / "orders" / "_delta_log"
    undo: list[Undo] = []

    def broken(*args: Any, **kwargs: Any) -> None:
        theirs = log / f"{1:020}.json"
        theirs.write_text("{}", encoding="utf-8")
        undo.append(denied(theirs))
        raise deltalake.exceptions.DeltaError(MARK)

    monkeypatch.setattr(deltalake, "write_deltalake", broken)
    try:
        res = write(t, "sales.orders", orders(1))
    finally:
        undo[0]()
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.PERMISSION)
    assert MARK not in as_json(res)


# -- how many, and which -----------------------------------------------------------------------


def test_the_count_is_of_the_version_s_own_files(s):
    for day in range(4):  # a version and a file each
        ok(write(s, "sales.t", with_ids(day)))
    first, second, third, _ = files(s)
    first.unlink()
    second.unlink()
    third.write_bytes(b"")
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "2 data files of sales.t (version 3) are missing"  # the worst first
    e = error(s.dispatch("dataset.fetch_all", table="sales.t@0"))
    assert e.message == "1 data file of sales.t (version 0) is missing"
    ok(write(s, "sales.t", with_ids(9), mode="overwrite"))
    # only older versions have a damaged file now, and none of them is looked for
    assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 1
    assert ok(merge_ids(s, 9)).report["version"] == 5


def merge_ids(s: Session, *ids: int) -> Any:
    return write(s, "sales.t", with_ids(*ids), mode="merge", keys=["id"])


def test_many_damaged_files_are_counted(s):
    for day in range(3):
        ok(write(s, "sales.t", with_ids(day)))
    for file in files(s)[:2]:
        file.write_bytes(b"\0" * file.stat().st_size)
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message.startswith("2 data files of sales.t (version 2) can't be read (")
    for file in files(s)[:2]:
        file.write_bytes(b"")
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "2 data files of sales.t (version 2) do not have the size their log says"


def test_a_damaged_file_that_a_filter_leaves_out_is_not_read(s):
    """The log's word for each file's values leaves it out. A missing one is found all the same."""
    ok(write(s, "sales.t", rows(1)))
    ok(write(s, "sales.t", rows(1, first=1000)))
    old, _ = files(s)
    old.write_bytes(b"\0" * old.stat().st_size)
    new = ok(s.dispatch("dataset.fetch_all", sql="SELECT id FROM sales.t WHERE id > 500"))
    assert new.value.to_pylist() == [{"id": 1000}]
    e = error(s.dispatch("dataset.fetch_all", sql="SELECT id FROM sales.t"))
    assert e.code == "TABLE_UNREADABLE" and "sales.t (version 1)" in e.message


def test_what_is_not_seen(one_file):
    """The README says so: a file changed in place where nothing reads it, one that lacks a
    column, and a log whose newest entry is gone."""
    s = one_file
    (file,) = files(s)
    whole = file.read_bytes()
    file.write_bytes(b"\0" * len(whole))
    not_null = [{"type": "not_null", "column": "id"}]
    ok(s.dispatch("dataset.check", table="sales.t", rules=not_null))
    file.write_bytes(whole)

    ok(write(s, "sales.t", rows(1)))
    newest = files(s)[1]
    was = newest.stat().st_size
    pq.write_table(pa.table({"id": pa.array([7], pa.int64())}), newest)
    log = entry(lake_folder(s) / "t")
    text = log.read_text(encoding="utf-8")
    log.write_text(text.replace(f'"size":{was},', f'"size":{newest.stat().st_size},'), "utf-8")
    lacking = ok(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert None in lacking.value.column("note").to_pylist()

    log.unlink()
    assert shown(s, "sales.t")["version"] == 0


# -- what the hints say to run -----------------------------------------------------------------


def test_the_commands_a_hint_names_do_what_it_says(capsys, monkeypatch):
    cli = tenant_cli(capsys, monkeypatch, toft_dataset.MODULE)
    assert cli("storage", "create", "work/sales", "--kind", "lake")[0] == 0
    with inline_session("acme", modules=(toft_dataset.MODULE,)) as s:
        ok(write(s, "sales.t", orders(2)))
        ok(write(s, "sales.t", orders(3)))
        lake, newest = lake_folder(s), files(s)[1]
    newest.write_bytes(b"")
    code, out, err = cli("dataset", "fetch-all", "sales.t")
    assert code == 1
    assert "toft dataset history sales.t" in err and "toft dataset fetch-all sales.t@N" in err
    code, out, err = cli("dataset", "history", "sales.t")
    assert code == 0 and "WRITE" in out
    code, out, err = cli("dataset", "fetch-all", "sales.t@0")  # the older version is whole
    assert code == 0, err
    code, out, err = cli("storage", "show", "work/sales")
    assert code == 0 and lake.name in out + err
