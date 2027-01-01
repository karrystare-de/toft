"""`dataset.doctor`, in main, and `dataset.inspect_tables`, which opens each table in a runtime
when the doctor is asked to (`deep=True`): the lakes' folders, then the notes and contracts and
the lake_table artifacts, each with its repair."""

from __future__ import annotations

import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import toft_dataset
from toft.artifacts import changes, owners, reads
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Dispatcher, NullRunStore, Outcome
from toft.dispatch._inline import InlineExecutor
from toft.dispatch.handler import Placement
from toft.runtimes.executor import RuntimeExecutor
from toft.tenants import MODULE as TENANTS
from toft.testing import act_before, clock_at, folder_link, inline_session, run_cli
from toft_dataset import manage, refs
from toft_dataset.catalog import DatasetCatalog
from toft_dataset.doctor.lakes import Finding, ReadLake, Seen, Trash
from toft_dataset.doctor.repair import apart
from toft_dataset.doctor.wording import in_trash as in_trash_note

from .conftest import (
    LINK_KINDS,
    MARK,
    UNIQUE,
    annotate,
    artifact_ids,
    as_json,
    contract,
    contract_rules,
    dataset_catalog,
    drop,
    error,
    history,
    lake_folder,
    lake_id,
    ok,
    orders,
    rows,
    shown,
    tables,
    write,
)
from .damage import FILES, LOGS, damaged

SENTINEL = "ROW-SENTINEL-77d1"
REPAIR = "toft dataset doctor --repair"


def doctor(s: Any, **params: Any) -> ExecutionResult:
    return ok(s.dispatch("dataset.doctor", **params))


def codes(res: ExecutionResult) -> list[str]:
    return sorted(w.code for w in res.warnings)


def found(res: ExecutionResult, code: str) -> list[Issue]:
    return [w for w in res.warnings if w.code == code]


def in_trash(res: ExecutionResult) -> list[tuple[str, str]]:
    """What the doctor notes of the lakes in the trash: each message, and its hint."""
    notes = ok(res).report.get("notes", [])
    return [(n["message"], n["hint"]) for n in notes if n["code"] == "LAKE_IN_TRASH"]


def lake_note(scope: str, lake: str, waits: str, trash_id: str) -> tuple[str, str]:
    return (
        f"lake {scope} (scope id {lake}) is in the trash, and {waits} for it",
        f"Nothing is wrong. To have them back, restore the lake: toft storage restore {trash_id}. "
        "Once the trash is emptied, the doctor lists what is left of it, to be removed.",
    )


def stored() -> list[tuple[str, str, str | None]]:
    """The dataset catalog's rows: (lake id, folder, trash id)."""
    with dataset_catalog() as cat:
        return [(*row.key, row.trash_id) for row in cat.entries()]


def note_of(s: Any, table: str = "sales.orders") -> str | None:
    return shown(s, table)["note"]


def empty_trash(s: Any) -> None:
    ok(s.dispatch("storage.gc", older_than="0m"))


def children(s: Any, res: ExecutionResult) -> list[dict[str, Any]]:
    return list(ok(s.dispatch("runs.show", run_id=res.run_id)).report["children"])


def table_folder(lake: Path, name: str) -> Path:
    """A folder with an empty Delta log: a table to main, which opens none."""
    (lake / name / "_delta_log").mkdir(parents=True)
    return lake / name


@pytest.fixture
def hr(s) -> Path:
    """A second lake, `hr` (work/hr), checked before `sales`; its folder."""
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake"))
    return lake_folder(s, "work/hr")


# -- the lake's folder ------------------------------------------------------------------


def test_doctor_reports_what_is_not_a_table(s):
    ok(write(s, "sales.orders", orders()))
    lake = lake_folder(s)
    (lake / "notes.txt").write_text("x", encoding="utf-8")
    (lake / "empty").mkdir()
    table_folder(lake, "broken")  # a table: only --deep opens it
    table_folder(lake, "Bad Name")
    (lake / "lake.toml").write_text('alias = "other"\n', encoding="utf-8")  # storage's to check
    res = doctor(s)
    assert codes(res) == ["BAD_TABLE_NAME", "STRAY_ENTRY", "STRAY_ENTRY"]
    assert res.report["lakes"] == [
        {"lake": "sales", "scope": "work/sales", "tables": 2, "opened": 0, "issues": 3}
    ]
    assert res.metrics == {"lakes": 1, "tables": 2, "issues": 3}
    (bad,) = found(res, "BAD_TABLE_NAME")
    assert bad.message == "'work/sales/Bad Name' holds a Delta table, but its name is no table name"
    assert "a-z, 0-9" in bad.hint and "by hand" in bad.hint
    stray = sorted(found(res, "STRAY_ENTRY"), key=lambda w: w.message)
    assert [w.message for w in stray] == [
        "'work/sales/empty' is not a Delta table: a lake holds only tables",
        "'work/sales/notes.txt' is not a Delta table: a lake holds only tables",
    ]
    assert "toft storage show work/sales" in stray[0].hint
    # folders are never repaired: the user decides what a stray folder is
    fixed = doctor(s, repair=True)
    assert codes(fixed) == codes(res) and fixed.report["repaired"] == []
    assert (lake / "notes.txt").is_file() and (lake / "empty").is_dir()


def test_doctor_quotes_the_names_users_made(s):
    """A name in a lake's folder is whatever its maker typed: a finding quotes it, so a
    newline or a trailing space can't change what the message says."""
    ok(write(s, "sales.orders", orders()))
    lake = lake_folder(s)
    (lake / "x y").mkdir()
    (stray,) = doctor(s).warnings
    assert stray.message.startswith("'work/sales/x y' is not a Delta table")
    try:
        (lake / "a\nb").mkdir()
    except OSError:  # Windows refuses the name; the quoting above is the same code
        pytest.skip("this platform refuses a newline in a file name")
    messages = [w.message for w in doctor(s).warnings]
    assert "'work/sales/a\\nb' is not a Delta table: a lake holds only tables" in messages
    assert not any("\n" in m for m in messages)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such file names")
def test_an_entry_toft_cannot_serve_is_that_entry_s_finding(s):
    """A name no scoped path takes (`a:b`) is stray for itself; the rest is checked."""
    ok(write(s, "sales.orders", orders()))
    table_folder(lake_folder(s), "a:b")
    res = doctor(s)
    assert codes(res) == ["STRAY_ENTRY"] and "'work/sales/a:b'" in res.warnings[0].message
    assert res.metrics["tables"] == 1


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_in_a_lake_is_its_own_finding_and_the_doctor_goes_on(s, hr, tmp_path, kind):
    """A link or junction, whether it leads out of the lake, to a table in it, or nowhere, is
    a finding that names it and not where it leads; every other check still runs. The note of
    a table a link stands for is no orphan: the table may be where the link leads."""
    for table in ("sales.orders", "sales.moved", "hr.staff"):
        ok(write(s, table, orders()))
    ok(annotate(s, "sales.moved", "kept"))
    lake = lake_folder(s)
    away = tmp_path / "away"
    (lake / "moved").rename(away)
    folder_link(lake / "moved", away, kind)
    folder_link(lake / "copy", lake / "orders", kind)
    (tmp_path / "missing").mkdir()  # a junction is made to a folder that is there
    folder_link(lake / "nowhere", tmp_path / "missing", kind)
    (tmp_path / "missing").rmdir()
    (hr / "notes.txt").write_text("x", encoding="utf-8")
    res = doctor(s)
    assert codes(res) == ["STRAY_ENTRY"] * 4
    links = sorted(w.message for w in res.warnings if "link" in w.message)
    assert links == [
        f"'work/sales/{name}' is a link: a lake holds only tables, each in its own folder"
        for name in ("copy", "moved", "nowhere")
    ]
    assert str(tmp_path) not in as_json(res)
    assert [(r["lake"], r["tables"]) for r in res.report["lakes"]] == [("hr", 1), ("sales", 1)]
    fixed = doctor(s, repair=True)
    assert codes(fixed) == codes(res) and fixed.report["repaired"] == []
    assert stored() == [(lake_id(s), "moved", None)] and (away / "_delta_log").is_dir()
    opened = doctor(s, deep=True)  # the runtime's pass too
    assert codes(opened) == codes(res) and opened.report["not_opened"] == 0


def test_doctor_lists_no_table_folder_s_contents(s, monkeypatch):
    """A table folder holds every Parquet file of every version: the folder check asks only
    whether it has a Delta log, a stray folder's like a table's."""
    ok(write(s, "sales.orders", orders()))
    lake = lake_folder(s)
    (lake / "half").mkdir()
    for name in ("a.parquet", "b.parquet"):
        (lake / "half" / name).write_bytes(b"")
    listed: list[str] = []

    def spying(real):
        def call(path=".", *args):
            listed.append(os.path.normcase(os.path.realpath(path)))
            return real(path, *args)

        return call

    monkeypatch.setattr(os, "listdir", spying(os.listdir))
    monkeypatch.setattr(os, "scandir", spying(os.scandir))
    (w,) = doctor(s).warnings
    assert w.code == "STRAY_ENTRY" and "half" in w.message
    seen = {name: os.path.normcase(os.path.realpath(lake / name)) for name in ("orders", "half")}
    assert not {*seen.values()} & {*listed}


def test_many_stray_entries_are_listed_as_a_few_and_a_count(s):
    lake = lake_folder(s)
    for n in range(60):
        (lake / f"part-{n:03}.csv").write_bytes(b"")
    res = doctor(s)
    assert codes(res) == ["STRAY_ENTRY"] * 21 and res.metrics["issues"] == 21
    assert "part-019.csv" in res.warnings[19].message
    assert res.warnings[20].message == (
        "40 more entries of 'work/sales' are not Delta tables: a lake holds only tables"
    )


def test_doctor_clean_lake(s):
    ok(write(s, "sales.orders", orders()))
    res = doctor(s, lake="sales")
    assert res.warnings == () and res.report["repaired"] == []
    assert res.report["lakes"] == [
        {"lake": "sales", "scope": "work/sales", "tables": 1, "opened": 0, "issues": 0}
    ]
    # main opened no table: the report counts them, and a note says how to open them
    assert res.report["not_opened"] == 1
    (note,) = res.report["notes"]
    assert note["code"] == "TABLES_NOT_OPENED" and "1 table" in note["message"]
    assert "toft dataset doctor --deep" in note["hint"]
    assert res.metrics == {"lakes": 1, "tables": 1, "issues": 0}


def test_a_tenant_with_no_lake_is_fine_and_gets_no_dataset_catalog():
    with inline_session(modules=(toft_dataset.MODULE,)) as s:
        res = doctor(s)
        assert res.warnings == () and res.report["lakes"] == [] and "notes" not in res.report
        assert not dataset_catalog().path.exists()


def test_doctor_ignores_os_litter_and_refuses_unknown_lake(s):
    ok(write(s, "sales.orders", orders()))
    lake = lake_folder(s)
    for name in (".DS_Store", "Thumbs.db", "desktop.ini"):
        (lake / name).write_bytes(b"x")
    assert (lake / "toft.locks" / "orders").is_dir()  # the table's locks, toft's own
    assert doctor(s).warnings == ()
    e = error(s.dispatch("dataset.doctor", lake="sale"))
    assert (e.code, e.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "Did you mean `sales`?" in e.hint


def test_lake_folder_missing_blocks_its_repairs(s, tmp_path):
    """A lake whose folder was moved away holds no table the doctor can see, but its notes
    and contracts are not orphans: the doctor says the folder is missing, and repairs
    nothing of that lake until it is back."""
    ok(write(s, "sales.orders", orders()))
    ok(annotate(s, "sales.orders", "kept"))
    ok(write(s, "sales.lines", orders()))
    drop(s, "sales.lines")
    empty_trash(s)  # its archived artifact's trash is gone
    lines = artifact_ids(s, "archived")["sales.lines"]
    lake, away = lake_folder(s), tmp_path / "away"
    lake.rename(away)
    res = doctor(s)
    assert codes(res) == ["ARTIFACT_TRASH_GONE", "CONTRACT_ORPHAN", "LAKE_FOLDER_MISSING"]
    (w,) = found(res, "LAKE_FOLDER_MISSING")
    assert w.message == "the folder of lake sales (work/sales) is missing"
    assert "toft storage show work/sales" in w.hint and "toft storage trash work/sales" in w.hint
    (orphan,) = found(res, "CONTRACT_ORPHAN")
    assert "LAKE_FOLDER_MISSING" in orphan.hint and REPAIR not in orphan.hint
    assert res.report["lakes"][0]["issues"] == 3
    fixed = doctor(s, repair=True)  # nothing of that lake: not even what its folder can't change
    assert codes(fixed) == codes(res) and fixed.report["repaired"] == []
    assert stored() == [(lake_id(s), "orders", None)]
    assert artifact_ids(s, "archived") == {"sales.lines": lines}
    away.rename(lake)
    assert codes(doctor(s)) == ["ARTIFACT_TRASH_GONE"] and note_of(s) == "kept"


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_lake_whose_folder_is_a_link_is_unreadable_and_the_others_are_checked(
    s, hr, tmp_path, kind
):
    """The whole lake moved elsewhere and linked: storage serves no path in it, so the lake is
    LAKE_UNREADABLE, and none of its notes is taken for an orphan and repaired."""
    ok(write(s, "sales.orders", orders()))
    ok(annotate(s, "sales.orders", "kept"))
    lake, away = lake_folder(s), tmp_path / "away"
    lake.rename(away)
    folder_link(lake, away, kind)
    (hr / "notes.txt").write_text("x", encoding="utf-8")
    fixed = doctor(s, repair=True)
    assert codes(fixed) == ["LAKE_UNREADABLE", "STRAY_ENTRY"]
    (w,) = found(fixed, "LAKE_UNREADABLE")
    assert w.message == (
        "the folder of lake sales (work/sales) cannot be read (PATH_OUTSIDE_SCOPE)"
    )
    assert str(tmp_path) not in as_json(fixed)
    assert fixed.report["repaired"] == [] and stored() == [(lake_id(s), "orders", None)]


@pytest.mark.parametrize("where", ["the lake's folder", "a table in it"])
def test_a_lake_folder_that_cannot_be_read_is_that_lakes_finding(s, hr, monkeypatch, where):
    """One lake whose folder toft can't list (or an entry it can't look into) is
    LAKE_UNREADABLE, by the error's type only, never repaired, and nothing of that lake is
    repaired while it lasts; the doctor goes on with the other lakes, and repairs theirs."""
    for table in ("sales.lines", "hr.staff"):
        ok(write(s, table, orders()))
        ok(annotate(s, table, "dropped"))
        drop(s, table)
    empty_trash(s)  # neither can come back: both repairable
    ok(write(s, "hr.people", orders()))
    ok(annotate(s, "hr.people", "kept"))
    (lake_folder(s) / "notes.txt").write_text("x", encoding="utf-8")
    denied = os.path.normcase(os.path.realpath(hr))
    if where == "a table in it":
        denied = os.path.normcase(os.path.realpath(hr / "people" / "_delta_log"))

    def denying(real):
        def call(path=".", *args, **kwargs):
            if os.path.normcase(os.fspath(path)) == denied:
                raise PermissionError(13, SENTINEL)
            return real(path, *args, **kwargs)

        return call

    looks = ("stat", "lstat") if where == "a table in it" else ("listdir", "scandir")
    for look in looks:
        monkeypatch.setattr(os, look, denying(getattr(os, look)))
    res = doctor(s)
    (w,) = found(res, "LAKE_UNREADABLE")
    assert "cannot be read (PermissionError)" in w.message and "work/hr" in w.message
    assert ("people" in w.message) == (where == "a table in it")
    assert "toft storage show work/hr" in w.hint and SENTINEL not in as_json(res)
    staff = [w for w in res.warnings if "hr.staff" in w.message]
    assert sorted(w.code for w in staff) == ["ARTIFACT_TRASH_GONE", "ENTRY_TRASH_GONE"]
    for w in staff:
        assert "(LAKE_UNREADABLE)" in w.hint and REPAIR not in w.hint, w.code
    fixed = doctor(s, repair=True)  # the other lake's are repaired
    assert sorted((r["code"], r["what"].split()[-1]) for r in fixed.report["repaired"]) == [
        ("ARTIFACT_TRASH_GONE", "(sales.lines)"),
        ("ENTRY_TRASH_GONE", "sales.lines"),
    ]
    assert (lake_id(s, "work/hr"), "people", None) in stored()


# -- deep: the tables opened in a runtime -----------------------------------------------


def test_doctor_starts_no_runtime_without_deep(main):
    """A real session whose runtimes make nothing: the plain doctor passes without one, and
    the deep one is INSPECT_SKIPPED once, whatever the number of lakes."""
    ok(main.dispatch("storage.create", scope="work/hr", kind="lake"))
    table_folder(lake_folder(main), "orders")
    table_folder(lake_folder(main, "work/hr"), "staff")
    (lake_folder(main) / "notes.txt").write_text("x", encoding="utf-8")
    res = doctor(main)
    assert codes(res) == ["STRAY_ENTRY"] and res.report["not_opened"] == 2
    assert [c["operation"].strip() for c in children(main, res)].count(
        "dataset.inspect_tables"
    ) == 0
    res = doctor(main, deep=True)
    assert codes(res) == ["INSPECT_SKIPPED", "STRAY_ENTRY"]
    (w,) = found(res, "INSPECT_SKIPPED")
    assert w.message == "the tables of lake(s) hr, sales were not opened (FEATURE_MISSING)"
    assert "toft runtimes" in w.hint and "toft dataset doctor --deep" in w.hint
    assert [row["opened"] for row in res.report["lakes"]] == [0, 0]
    assert res.report["not_opened"] == 2 and "notes" not in res.report  # the finding says it
    asked = [c["operation"].strip() for c in children(main, res)]
    assert asked.count("dataset.inspect_tables") == 1  # the first failure: no lake tries again


def test_doctor_opens_each_lake_s_tables_in_one_runtime_call(s, hr):
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.lines", orders(1)))
    res = doctor(s, deep=True)
    assert res.warnings == ()
    assert res.report["lakes"] == [
        {"lake": "hr", "scope": "work/hr", "tables": 0, "opened": 0, "issues": 0},
        {"lake": "sales", "scope": "work/sales", "tables": 2, "opened": 2, "issues": 0},
    ]
    assert res.report["not_opened"] == 0 and "notes" not in res.report
    (child,) = [
        c for c in children(s, res) if c["operation"].strip() == "dataset.inspect_tables"
    ]  # one per lake that has tables
    kept = ok(s.dispatch("runs.show", run_id=child["run_id"])).report
    assert kept["params"] == {"lake": "sales"}
    report = kept["result"]["report"]
    assert {k: report[k] for k in ("lake", "tables", "opened")} == {
        "lake": "sales",
        "tables": 2,
        "opened": 2,
    }


def test_bad_table_found_deep(s):
    ok(write(s, "sales.orders", orders()))
    lake = lake_folder(s)
    table_folder(lake, "broken")  # a log with no commit
    torn = table_folder(lake, "torn") / "_delta_log"
    (torn / "00000000000000000000.json").write_text(SENTINEL + "{not json", encoding="utf-8")
    plain = doctor(s)
    assert plain.warnings == () and plain.report["not_opened"] == 3
    res = doctor(s, deep=True)
    bad = sorted(found(res, "BAD_TABLE"), key=lambda w: w.message)
    assert [w.message.split(" (")[0] for w in bad] == [
        "sales.broken has no version: its Delta log is empty",
        "the Delta log of sales.torn could not be read",  # (the exception's type, no text of it)
    ]
    for w in bad:
        assert "backup" in w.hint and "toft dataset drop sales." in w.hint
    assert res.report["lakes"] == [
        {"lake": "sales", "scope": "work/sales", "tables": 3, "opened": 1, "issues": 2}
    ]
    assert SENTINEL not in as_json(res) + history(s)


def of_a_file(damage: Any) -> Any:
    """This damage of a data file, done to one of the table's."""
    return lambda folder: damage(next(p for p in folder.rglob("*.parquet") if "p=" in str(p)))


# (a table's folder that toft may not look into is LAKE_UNREADABLE, before any is opened)
SEEN = {name: kind for name, kind in LOGS.items() if name != "the table not yours"}
TOLD = {name: (damage, *marks) for name, (damage, _, *marks) in SEEN.items()} | {
    name: (of_a_file(FILES[name][0]),)
    for name in ("gone", "its folder gone", "a folder at its name", "empty", "longer")
}


@pytest.mark.parametrize(
    "damage", [pytest.param(d, id=name, marks=marks) for name, (d, *marks) in TOLD.items()]
)
def test_deep_says_of_a_table_what_a_read_of_it_says(one_file, damage):
    s, folder = one_file, lake_folder(one_file) / "t"
    for _ in range(2):
        ok(write(s, "sales.t", rows(1)))
    with damaged(damage, folder):
        e = error(s.dispatch("dataset.fetch_one", table="sales.t"))
        res = doctor(s, deep=True)
    (bad,) = [w for w in res.warnings if w.code != "ALIAS_ORPHAN"]
    assert (bad.code, bad.message) == ("BAD_TABLE", e.message) and bad.hint.startswith(e.hint)
    to_free = e.category in (ErrorCategory.RESOURCE, ErrorCategory.PERMISSION)
    assert ("toft dataset drop sales.t" in bad.hint) is not to_free  # it is whole, once it is
    assert res.report["lakes"][0]["opened"] == 1 and MARK not in as_json(res)


def two_lakes_with_tables(s: Any) -> None:
    """A table each in lakes hr (opened first) and sales."""
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "hr.staff", orders()))


def test_a_lake_that_cannot_be_listed_in_the_runtime_is_its_own_finding(s, hr, monkeypatch):
    """The runtime ran, but one lake's folder could not be listed there: that lake is
    INSPECT_FAILED (the error's type only), and the next lake is still opened."""
    two_lakes_with_tables(s)
    denied, real, times = os.path.normcase(os.path.realpath(hr)), os.scandir, []

    def scandir(path="."):
        if os.path.normcase(os.fspath(path)) == denied:
            times.append(1)
            if len(times) > 1:  # main listed it; the runtime can't
                raise PermissionError(13, SENTINEL)
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    res = doctor(s, deep=True)
    (w,) = res.warnings
    assert w.code == "INSPECT_FAILED"
    assert w.message == "the tables of lake hr were not opened (PermissionError)"
    assert "toft storage show work/hr" in w.hint and SENTINEL not in as_json(res) + history(s)
    assert [(r["lake"], r["opened"], r["issues"]) for r in res.report["lakes"]] == [
        ("hr", 0, 1),
        ("sales", 1, 0),
    ]


@pytest.mark.parametrize(
    ("code", "runtime", "stops"),
    [
        ("RUNTIME_CRASHED", "default", False),  # its worker ran: this lake's failure
        ("SPAWN_FAILED", "default", True),  # no worker could start in the runtime
        ("UV_FAILED", None, True),  # the runtime could not be made ready
    ],
)
def test_only_a_runtime_that_cannot_start_ends_the_deep_pass(
    s, hr, monkeypatch, code, runtime, stops
):
    two_lakes_with_tables(s)
    real, calls = InlineExecutor.execute, []

    def execute(self, call):
        calls.append(call.request.params.lake)
        if call.request.params.lake != "hr":
            return real(self, call)
        failed = Issue(code, "it failed", "Fix it like this.", ErrorCategory.EXTERNAL)
        placed = None if runtime is None else Placement(runtime=runtime)
        return Outcome(Status.FAILED, errors=(failed,), placement=placed)

    monkeypatch.setattr(InlineExecutor, "execute", execute)
    res = doctor(s, deep=True)
    (w,) = res.warnings
    opened = {r["lake"]: r["opened"] for r in res.report["lakes"]}
    if stops:
        assert calls == ["hr"] and w.code == "INSPECT_SKIPPED"
        assert w.message == f"the tables of lake(s) hr, sales were not opened ({code})"
        assert opened == {"hr": 0, "sales": 0}
    else:
        assert calls == ["hr", "sales"] and w.code == "INSPECT_FAILED"
        assert w.message == f"the tables of lake hr were not opened ({code})"
        assert w.hint.startswith("Fix it like this.") and "--deep --lake hr" in w.hint
        assert opened == {"hr": 0, "sales": 1}


# -- the dataset catalog ----------------------------------------------------------------


def busy(self, *args, **kwargs):
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the catalog is busy", "Wait.")


def test_contract_orphan(s, hr, monkeypatch):
    """A note or contract whose table is gone: a drop that could not mark it (it stayed
    live), or a lake that is gone. A lake in the trash may come back, so what is left of it is
    one note until the trash is emptied; then --repair removes it. A live one stays."""
    for table in ("sales.orders", "sales.lines", "hr.staff"):
        ok(write(s, table, orders()))
        ok(annotate(s, table, "kept"))
    sales, staff_lake = lake_id(s), lake_id(s, "work/hr")
    dropped_artifact = artifact_ids(s)["sales.orders"]
    with monkeypatch.context() as m:
        m.setattr(DatasetCatalog, "mark", busy)
        dropped = ok(s.dispatch("dataset.drop", table="sales.orders"))
        assert [w.code for w in dropped.warnings] == ["ENTRY_NOT_MARKED"]
    table_tid = dropped.report["trash_id"]
    tid = ok(s.dispatch("storage.trash", scope="work/hr")).report["trash_id"]  # the whole lake

    res = doctor(s)
    (orphan,) = res.warnings
    assert orphan.code == "CONTRACT_ORPHAN"
    assert orphan.message == "sales.orders has a note or contract, but no table"
    assert orphan.hint == (
        f"The table is in the trash: toft dataset restore {table_tid} brings it back to them. "
        f"Until then {REPAIR} puts them away with it."
    )
    # hr.staff's note, and its artifact, which is named after an alias that no lake has now
    waits = "the notes or contracts of 1 table and 1 artifact wait"
    assert in_trash(res) == [lake_note("work/hr", staff_lake, waits, tid)]
    staff = artifact_ids(s)["hr.staff"]
    rows = [(staff_lake, "staff", None), (sales, "lines", None), (sales, "orders", None)]
    assert sorted(stored()) == sorted(rows)  # listing changes nothing
    # a named lake lists its own only: the trashed lake's entry is no listed lake's
    only = doctor(s, lake="sales")
    assert [w.message for w in only.warnings] == [orphan.message] and in_trash(only) == []
    assert only.report["lakes"][0]["issues"] == 1

    fixed = doctor(s, repair=True)  # only what is of no lake in the trash
    assert fixed.warnings == () and in_trash(fixed) == in_trash(res)
    assert [(r["code"], r["what"], r["done"]) for r in fixed.report["repaired"]] == [
        ("CONTRACT_ORPHAN", "sales.orders", "put away")
    ]
    away = (sales, "orders", table_tid)
    assert sorted(stored(), key=str) == sorted([*rows[:2], away], key=str)
    assert artifact_ids(s)["hr.staff"] == staff

    empty_trash(s)  # the lake is gone for good now
    res = doctor(s)
    # the drop of sales.orders whose trash went with it left its archived artifact, and its note
    assert sorted(codes(res)) == [
        "ALIAS_ORPHAN", "ARTIFACT_TRASH_GONE", "CONTRACT_ORPHAN", "ENTRY_TRASH_GONE"
    ]  # fmt: skip
    (orphan,) = found(res, "CONTRACT_ORPHAN")
    assert orphan.message == (
        f"table staff of a lake that is gone (scope id {staff_lake}) has a note or contract"
    )
    assert orphan.hint == f"Its lake is gone for good (not in the trash): {REPAIR} removes them."
    (alias,) = found(res, "ALIAS_ORPHAN")
    assert alias.message == (
        f"artifact {staff} is named hr.staff, but no lake has the alias hr, and its lake "
        f"(scope id {staff_lake}) is gone"
    )
    assert alias.hint == f"Its lake is gone for good (not in the trash): {REPAIR} archives it."
    fixed = doctor(s, repair=True)
    assert fixed.warnings == ()
    assert sorted((r["code"], r["what"], r["done"]) for r in fixed.report["repaired"]) == [
        ("ALIAS_ORPHAN", f"{staff} (hr.staff)", "archived"),
        ("ARTIFACT_TRASH_GONE", f"{dropped_artifact} (sales.orders)", "removed"),
        ("CONTRACT_ORPHAN", f"staff (scope id {staff_lake})", "removed"),
        ("ENTRY_TRASH_GONE", "sales.orders", "removed"),
    ]
    assert fixed.metrics["repaired"] == 4 and fixed.metrics["issues"] == 4
    assert stored() == [(sales, "lines", None)] and note_of(s, "sales.lines") == "kept"
    assert doctor(s).warnings == ()


def test_a_lake_in_the_trash_keeps_its_notes_contracts_and_artifacts(s):
    """A trashed lake can be restored with its tables, so nothing is wrong: the doctor finds
    nothing, one note names the trash item to restore, the repair changes nothing of it, and after
    the restore the table has its note, contract and artifact."""
    ok(write(s, "sales.orders", orders()))
    ok(contract(s, rules=UNIQUE))
    ok(annotate(s, "sales.orders", "kept"))
    ok(write(s, "sales.lines", orders()))
    ok(annotate(s, "sales.lines", "dropped"))
    drop(s, "sales.lines")
    empty_trash(s)  # sales.lines can never come back
    artifact, sales = artifact_ids(s)["sales.orders"], lake_id(s)
    tid = ok(s.dispatch("storage.trash", scope="work/sales")).report["trash_id"]
    # a lake made and trashed since under its name is not mistaken for it
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    ok(s.dispatch("storage.trash", scope="work/sales"))
    res = doctor(s)
    assert res.warnings == () and res.metrics["issues"] == 0
    # both tables' notes and both artifacts; nothing waits for the lake made since: no note of it
    waits = "the notes or contracts of 2 tables and 2 artifacts wait"
    assert in_trash(res) == [lake_note("work/sales", sales, waits, tid)]
    fixed = doctor(s, repair=True)
    assert codes(fixed) == codes(res) and fixed.report["repaired"] == []
    assert [row[:2] for row in stored()] == [(sales, "lines"), (sales, "orders")]

    ok(s.dispatch("storage.restore", trash_id=tid))
    back = shown(s)
    assert (back["note"], back["contract"]["count"]) == ("kept", 1)
    assert back["artifact_id"] == artifact
    assert error(write(s, "sales.orders", orders(1))).code == "CONTRACT_FAILED"  # still kept
    # the lake is back: what its gone drop left is repaired now
    assert codes(doctor(s)) == ["ARTIFACT_TRASH_GONE", "ENTRY_TRASH_GONE"]
    assert len(doctor(s, repair=True).report["repaired"]) == 2
    assert doctor(s).warnings == ()


def test_two_lakes_of_one_name_in_the_trash_are_two_notes(s):
    made = []
    for named in (["sales.orders"], ["sales.orders", "sales.lines"]):
        for table in named:
            ok(write(s, table, orders()))
            ok(annotate(s, table, "kept"))
        tid = ok(s.dispatch("storage.trash", scope="work/sales")).report["trash_id"]
        made.append(tid)
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
    ok(s.dispatch("storage.trash", scope="work/sales"))  # nothing waits for the third
    res = doctor(s)
    assert res.warnings == ()
    first, second = in_trash(res)
    assert made[0] in first[1] and made[1] in second[1]
    assert "of 1 table" in first[0] and "of 2 tables" in second[0]


def test_what_waits_for_two_lakes_is_in_both_notes_and_a_table_counts_once():
    trash = Trash([
        {"trash_id": f"t-{one}", "scope": f"work/{one}", "scope_id": one, "path": None}
        for one in ("hr", "sales")
    ])  # fmt: skip

    def of(code: str, *lakes: str, fix: Any = lambda: "done") -> Finding:
        return Finding(Issue(code, "", ""), frozenset(lakes), "hr.staff", fix)

    both, twice = of("ALIAS_ORPHAN", "hr", "sales"), of("ENTRY_TRASH_GONE", "hr")
    contract, no_repair = of("CONTRACT_ORPHAN", "hr"), of("CONTRACT_TARGET_GONE", "hr", fix=None)
    left, waiting = apart([both, twice, contract, no_repair], [], trash)
    assert left == [no_repair]
    assert {lake.scope: found for lake, found in waiting.items()} == {
        "work/hr": [both, twice, contract], "work/sales": [both],
    }  # fmt: skip
    (staff, _) = (in_trash_note(lake, found)["message"] for lake, found in waiting.items())
    assert "the notes or contracts of 1 table and 1 artifact wait" in staff


def test_what_is_wrong_beside_a_lake_in_the_trash_is_a_finding_still(s, hr):
    """A live table's contract that names a table of the lake: each write is refused until it is
    set again. The damaged contract of the lake's own table is one again once the lake is back."""
    ok(write(s, "hr.staff", orders()))
    ok(contract(s, "hr.staff", rules=UNIQUE))
    ok(write(s, "sales.orders", orders()))
    rel = {"type": "relationship", "column": "id", "to": "hr.staff", "to_column": "id"}
    ok(contract(s, rules=[rel]))
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = 'x' WHERE folder = 'staff'", ())
    tid = ok(s.dispatch("storage.trash", scope="work/hr")).report["trash_id"]
    res = doctor(s)
    assert codes(res) == ["CONTRACT_TARGET_GONE"] and len(in_trash(res)) == 1
    assert codes(doctor(s, repair=True)) == ["CONTRACT_TARGET_GONE"]
    ok(s.dispatch("storage.restore", trash_id=tid))
    res = doctor(s)
    assert codes(res) == ["CONTRACT_UNREADABLE"] and in_trash(res) == []


def test_entry_trash_gone_repair_leaves_a_new_table_no_old_note_or_contract(s):
    """A dropped table's note and contract stay marked with its trash item. Once the trash
    is emptied, a new table of the name is ordinary: --repair removes the old ones, never
    gives them to the new table, and its hint says how to set them again."""
    ok(write(s, "sales.orders", orders()))
    ok(annotate(s, "sales.orders", "kept"))
    ok(contract(s, rules=UNIQUE))
    tid = drop(s)
    empty_trash(s)
    ok(write(s, "sales.orders", orders()))  # a new table of the name: its folder is there
    assert note_of(s) is None and stored() == [(lake_id(s), "orders", tid)]
    res = doctor(s)
    assert codes(res) == ["ARTIFACT_TRASH_GONE", "ENTRY_TRASH_GONE"]
    (w,) = found(res, "ENTRY_TRASH_GONE")
    assert w.message == (
        f"sales.orders keeps the note or contract of a dropped table whose trash item {tid} is gone"
    )
    assert w.hint == (
        f"{REPAIR} removes them. If the table was restored, set them again: toft dataset "
        "annotate sales.orders NOTE, and toft dataset contract sales.orders --rules-scope "
        "SCOPE --rules-file FILE."
    )
    fixed = doctor(s, repair=True)
    assert fixed.warnings == ()
    assert sorted((r["code"], r["done"]) for r in fixed.report["repaired"]) == [
        ("ARTIFACT_TRASH_GONE", "removed"),
        ("ENTRY_TRASH_GONE", "removed"),
    ]
    assert stored() == [] and note_of(s) is None
    ok(write(s, "sales.orders", orders()))  # duplicate ids: no old contract refuses them
    assert doctor(s).warnings == ()


@pytest.mark.parametrize("was", ["CONTRACT_ORPHAN", "ENTRY_TRASH_GONE"])
def test_a_repair_leaves_an_entry_that_changed_since_it_was_listed(s, monkeypatch, was):
    """Between the listing and the repair, another session makes the table again, and sets a
    note on it: that entry is no orphan and no dropped table's, and stays."""
    ok(write(s, "sales.orders", orders()))
    ok(annotate(s, "sales.orders", "old"))
    if was == "CONTRACT_ORPHAN":
        shutil.rmtree(lake_folder(s) / "orders")
    else:
        drop(s)
        empty_trash(s)
    real, meanwhile = reads.Find.on_handle, []

    def find(self, request):  # the doctor asks for the artifacts after it read the catalog
        if not meanwhile:
            meanwhile.append(1)
            ok(write(s, "sales.orders", orders()))
            if was == "ENTRY_TRASH_GONE":
                ok(annotate(s, "sales.orders", "new"))
        return real(self, request)

    monkeypatch.setattr(reads.Find, "on_handle", find)
    res = doctor(s, repair=True)
    assert {r["code"]: r["done"] for r in res.report["repaired"]}[was] == "left as it is"
    assert note_of(s) == ("old" if was == "CONTRACT_ORPHAN" else "new")


@pytest.mark.parametrize("how", ["set again", "cleared and set again"])
def test_a_repair_leaves_an_entry_that_was_set_again_in_the_moment_it_was_listed(
    s, monkeypatch, how
):
    """The table came back, got another note, and is gone once more: this orphan is not the one
    that was listed, though both were set at one time."""
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)):
        ok(write(s, "sales.orders", orders()))
        ok(annotate(s, "sales.orders", "old"))
        shutil.rmtree(lake_folder(s) / "orders")
        real, meanwhile = reads.Find.on_handle, []

        def find(self, request):  # the doctor asks for the artifacts after it read the catalog
            if not meanwhile:
                meanwhile.append(1)
                ok(write(s, "sales.orders", orders()))
                if how != "set again":
                    ok(annotate(s, "sales.orders", ""))
                ok(annotate(s, "sales.orders", "new"))
                shutil.rmtree(lake_folder(s) / "orders")
            return real(self, request)

        monkeypatch.setattr(reads.Find, "on_handle", find)
        res = doctor(s, repair=True)
    done = {r["code"]: r["done"] for r in res.report["repaired"]}
    assert done["CONTRACT_ORPHAN"] == "left as it is"
    ok(write(s, "sales.orders", orders()))
    assert note_of(s) == "new"


def test_contract_target_gone_after_alias_change(s, hr):
    """A relationship rule names its other table by alias: after that lake's alias changes,
    every write is refused until the contract is updated. The doctor says so, and never
    changes a contract."""
    two_lakes_with_tables(s)
    rel = {"type": "relationship", "column": "id", "to": "hr.staff", "to_column": "id"}
    ok(contract(s, rules=[rel]))
    assert doctor(s).warnings == ()
    ok(s.dispatch("storage.mark", scope="work/hr", alias="people"))
    res = doctor(s)
    (w,) = found(res, "CONTRACT_TARGET_GONE")
    assert "rule 1 (relationship) of sales.orders's contract names hr.staff" in w.message
    assert "toft dataset contract sales.orders --rules-scope SCOPE" in w.hint
    assert REPAIR not in w.hint
    fixed = doctor(s, repair=True)  # the artifact hr.staff is renamed; the contract stays
    assert [w.code for w in fixed.warnings] == ["CONTRACT_TARGET_GONE"]
    assert [r["code"] for r in fixed.report["repaired"]] == ["ALIAS_ORPHAN"]
    assert [r["to"] for r in contract_rules(s)] == ["hr.staff"]


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_contract_whose_target_became_a_link_is_a_finding(s, hr, tmp_path, kind):
    """Every write is refused then too: the finding names the rule's table and why."""
    two_lakes_with_tables(s)
    rel = {"type": "relationship", "column": "id", "to": "hr.staff", "to_column": "id"}
    ok(contract(s, rules=[rel]))
    (hr / "staff").rename(tmp_path / "staff")
    folder_link(hr / "staff", tmp_path / "staff", kind)
    res = doctor(s)
    assert codes(res) == ["CONTRACT_TARGET_GONE", "STRAY_ENTRY"]
    (w,) = found(res, "CONTRACT_TARGET_GONE")
    assert "sales.orders" in w.message and "(PATH_OUTSIDE_SCOPE)" in w.message
    assert error(write(s, "sales.orders", orders())).code == "PATH_OUTSIDE_SCOPE"


def test_contract_unreadable_is_a_finding_and_the_doctor_goes_on(s):
    """A contract the catalog can't read (its JSON damaged, or rules no write would store)
    is a finding on its table, never repaired; the other checks still run, and setting the
    contract again (or clearing it) puts it right."""
    for table in ("sales.orders", "sales.lines", "sales.goods"):
        ok(write(s, table, orders()))
        ok(contract(s, table, rules=UNIQUE))
    (lake_folder(s) / "notes.txt").write_text("x", encoding="utf-8")
    with dataset_catalog() as cat:
        damage = "UPDATE entries SET rules_json = ? WHERE folder = ?"
        cat.execute(damage, (SENTINEL + "[{not json", "orders"))
        cat.execute(damage, (f'{{"rules": [{{"type": "{SENTINEL}"}}]}}', "lines"))
        cat.execute(damage, ("null", "goods"))  # JSON, but no contract: never "none"
    res = doctor(s)
    assert codes(res) == ["CONTRACT_UNREADABLE"] * 3 + ["STRAY_ENTRY"]
    unreadable = sorted(found(res, "CONTRACT_UNREADABLE"), key=lambda w: w.message)
    assert [w.message for w in unreadable] == [
        "sales.goods's contract cannot be read (INVALID_RULES)",
        "sales.lines's contract cannot be read (INVALID_RULES)",
        "sales.orders's contract cannot be read (JSONDecodeError)",
    ]
    assert unreadable[2].hint == (
        "Set it again: toft dataset contract sales.orders --rules-scope SCOPE --rules-file "
        "FILE, or remove it: toft dataset contract sales.orders --clear."
    )
    fixed = doctor(s, repair=True)
    assert codes(fixed) == codes(res) and fixed.report["repaired"] == []
    assert SENTINEL not in as_json(res) + as_json(fixed) + history(s)
    ok(contract(s, rules=UNIQUE))
    ok(contract(s, "sales.lines", clear=True))
    ok(contract(s, "sales.goods", clear=True))
    assert codes(doctor(s)) == ["STRAY_ENTRY"]


# -- artifacts --------------------------------------------------------------------------


def test_entry_and_artifact_whose_trash_is_gone(s):
    """A dropped table's entry is marked and its artifact archived, both tied to its trash
    item; once the trash is emptied neither can come back: --repair removes both."""
    ok(write(s, "sales.orders", orders()))
    ok(annotate(s, "sales.orders", "kept"))
    artifact = artifact_ids(s)["sales.orders"]
    tid = drop(s)
    assert doctor(s).warnings == ()  # in the trash: restorable, nothing to say
    empty_trash(s)
    res = doctor(s)
    assert codes(res) == ["ARTIFACT_TRASH_GONE", "ENTRY_TRASH_GONE"]
    (entry,) = found(res, "ENTRY_TRASH_GONE")
    assert entry.hint.startswith(f"{REPAIR} removes them.")
    (art,) = found(res, "ARTIFACT_TRASH_GONE")
    assert art.message == (
        f"artifact {artifact} (sales.orders) of a dropped table is archived, but its trash "
        f"item {tid} is gone"
    )
    assert REPAIR in art.hint
    fixed = doctor(s, repair=True)
    assert fixed.warnings == ()
    assert sorted((r["code"], r["done"]) for r in fixed.report["repaired"]) == [
        ("ARTIFACT_TRASH_GONE", "removed"),
        ("ENTRY_TRASH_GONE", "removed"),
    ]
    assert stored() == [] and artifact_ids(s, "all") == {}
    ok(write(s, "sales.orders", orders(1)))  # a new table of the name inherits nothing
    assert note_of(s) is None and doctor(s).warnings == ()


def cut_short(s, monkeypatch, tid: str) -> None:
    """A restore that ends once the table is back: its artifact stays archived."""

    def busy(self, *_: Any) -> None:
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "busy", "Try again.")

    with monkeypatch.context() as patched:
        patched.setattr(changes.SetStatus, "run", busy)
        back = ok(s.dispatch("dataset.restore", trash_id=tid))
    assert [w.code for w in back.warnings] == ["ARTIFACT_MISSING"]


def test_the_artifact_of_a_table_that_is_back_is_made_active_and_never_removed(s, monkeypatch):
    """The doctor said that the table can't come back, and its repair removed the tags, the
    description and the links of one that was there."""
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    ok(s.dispatch("artifacts.tag", id=artifact, tags=["month-end"]))
    ok(s.dispatch("artifacts.describe", id=artifact, text="As the bank counts them"))
    cut_short(s, monkeypatch, drop(s))
    res = doctor(s)
    assert codes(res) == ["ARTIFACT_STILL_ARCHIVED"]
    (still,) = res.warnings
    assert still.message == f"table sales.orders is there, but its artifact {artifact} is archived"
    assert still.hint == f"A restore was cut short. {REPAIR} makes it active again."
    fixed = doctor(s, repair=True)
    assert fixed.warnings == ()
    assert [(r["code"], r["what"], r["done"]) for r in fixed.report["repaired"]] == [
        ("ARTIFACT_STILL_ARCHIVED", f"{artifact} (sales.orders)", "made active")
    ]
    assert artifact_ids(s, "all") == {"sales.orders": artifact} == artifact_ids(s)
    (row,) = ok(s.dispatch("artifacts.find", type="lake_table")).report["artifacts"]
    assert row["description"] == "As the bank counts them"
    tags = row["tags"].split(", ")
    assert "month-end" in tags and not any(tag.startswith("trash-") for tag in tags)
    assert doctor(s).warnings == ()


def test_the_old_artifact_of_a_table_with_a_new_one_is_removed(s, monkeypatch):
    """A write after such a restore registers the table anew: only one of the two can be its."""
    ok(write(s, "sales.orders", orders()))
    old = artifact_ids(s)["sales.orders"]
    cut_short(s, monkeypatch, drop(s))
    ok(write(s, "sales.orders", orders()))
    new = artifact_ids(s)["sales.orders"]
    assert new != old
    assert codes(doctor(s)) == ["ARTIFACT_TRASH_GONE"]
    assert codes(doctor(s, repair=True)) == [] and artifact_ids(s, "all") == {"sales.orders": new}


def test_of_two_dropped_artifacts_the_newest_is_the_table_s(s, monkeypatch):
    ids = []
    for _ in range(2):
        ok(write(s, "sales.orders", orders()))
        ids.append(artifact_ids(s)["sales.orders"])
        tid = drop(s)
        if len(ids) == 1:
            empty_trash(s)
    cut_short(s, monkeypatch, tid)
    assert codes(doctor(s)) == ["ARTIFACT_STILL_ARCHIVED", "ARTIFACT_TRASH_GONE"]
    assert codes(doctor(s, repair=True)) == []
    assert artifact_ids(s, "all") == {"sales.orders": ids[1]} == artifact_ids(s)


def test_an_artifact_is_left_while_its_table_can_t_be_told_or_changes(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    drop(s)
    empty_trash(s)
    real = refs.is_table

    def unclear(path: Any) -> bool:
        if path.name == "orders":
            raise PermissionError(13, "Access is denied")
        return real(path)

    with monkeypatch.context() as patched:
        patched.setattr(refs, "is_table", unclear)
        res = doctor(s, repair=True)
    assert codes(res) == ["ARTIFACT_TRASH_GONE"] and res.report["repaired"] == []
    assert (
        "sales.orders can't be read" in res.warnings[0].hint and REPAIR not in res.warnings[0].hint
    )
    look, looked = ReadLake.look_now, []

    def later(lake: ReadLake, name: str) -> Seen:
        looked.append(name)
        if looked.count("orders") == 2:  # the repair's look: a table is there by now
            table_folder(lake_folder(s), "orders")
        return look(lake, name)

    monkeypatch.setattr(ReadLake, "look_now", later)
    (did,) = doctor(s, repair=True).report["repaired"]
    assert did["done"] == "left as it is"
    assert artifact_ids(s, "archived") == {"sales.orders": artifact}


def test_a_table_that_goes_again_before_the_repair_leaves_its_artifact(s, monkeypatch, tmp_path):
    ok(write(s, "sales.orders", orders()))
    cut_short(s, monkeypatch, drop(s))
    folder = lake_folder(s) / "orders"
    act_before(monkeypatch, ReadLake, "look_now", lambda: folder.rename(tmp_path / "away"))
    (did,) = doctor(s, repair=True).report["repaired"]
    assert (did["code"], did["done"]) == ("ARTIFACT_STILL_ARCHIVED", "left as it is")
    assert artifact_ids(s) == {}


def test_an_artifact_another_drop_still_needs_is_kept(s):
    """An artifact tagged by two drops (its restore could not untag the first) belongs to
    the second while that trash item is there."""
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    first = drop(s)
    ok(s.dispatch("dataset.restore", trash_id=first))
    ok(s.dispatch("artifacts.tag", id=artifact, tags=[f"trash-{first}"]))  # the tag left
    drop(s)
    assert doctor(s).warnings == ()


def test_alias_change_renames_artifact_on_repair(s):
    """`storage mark --alias` leaves the tables' artifacts under the old alias. The doctor
    follows a tagged artifact's lake id, and an untagged one's folder name, and renames each
    to the new name."""
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.lines", orders()))
    ids = artifact_ids(s)
    old = f"lake-{lake_id(s)}"
    ok(s.dispatch("artifacts.untag", id=ids["sales.lines"], tags=[old]))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    assert [t["registered"] for t in tables(s)] == [False, False]
    res = doctor(s)
    assert codes(res) == ["ALIAS_ORPHAN", "ALIAS_ORPHAN"]
    (w,) = [w for w in res.warnings if "sales.orders" in w.message]
    assert w.message == (
        f"artifact {ids['sales.orders']} is named sales.orders, but no lake has the alias "
        "sales: its table is shop.orders"
    )
    assert w.hint == f"{REPAIR} renames it to shop.orders."
    assert res.report["lakes"][0]["issues"] == 2
    fixed = doctor(s, repair=True)
    assert sorted((r["what"], r["done"]) for r in fixed.report["repaired"]) == sorted(
        [
            (f"{ids['sales.lines']} (sales.lines)", "renamed to shop.lines"),
            (f"{ids['sales.orders']} (sales.orders)", "renamed to shop.orders"),
        ]
    )
    assert artifact_ids(s) == {"shop.orders": ids["sales.orders"], "shop.lines": ids["sales.lines"]}
    assert [t["registered"] for t in tables(s)] == [True, True]
    assert ok(write(s, "shop.orders", orders())).report["created"] is False
    assert doctor(s).warnings == ()


def test_tagged_alias_orphan_whose_table_is_gone_is_archived(s):
    """An artifact tagged with its lake, whose table was removed by hand: renaming it would
    name a table that is not there, so the repair archives it, and the message says the
    table is gone."""
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    shutil.rmtree(lake_folder(s) / "orders")
    (w,) = doctor(s).warnings
    assert w.code == "ALIAS_ORPHAN"
    assert w.message == (
        f"artifact {artifact} is named sales.orders, but no lake has the alias sales, and its "
        "lake shop holds no table orders"
    )
    assert w.hint == f"{REPAIR} archives it."
    fixed = doctor(s, repair=True)
    assert [(r["code"], r["done"]) for r in fixed.report["repaired"]] == [
        ("ALIAS_ORPHAN", "archived")
    ]
    assert artifact_ids(s) == {} and artifact_ids(s, "archived") == {"sales.orders": artifact}


def test_an_alias_orphan_whose_table_became_a_link_is_left(s, tmp_path):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    (lake_folder(s) / "orders").rename(tmp_path / "orders")
    folder_link(lake_folder(s) / "orders", tmp_path / "orders")
    fixed = doctor(s, repair=True)
    assert codes(fixed) == ["ALIAS_ORPHAN", "STRAY_ENTRY"] and fixed.report["repaired"] == []
    (w,) = found(fixed, "ALIAS_ORPHAN")
    assert "Until then the repair leaves this." in w.hint and "orders" in w.hint
    assert artifact_ids(s) == {"sales.orders": artifact}


def test_user_tags_shaped_like_toft_s_are_not_taken_for_them(s):
    """`trash-<id>` and `lake-<id>` are toft's only with an id after the dash: a user's
    `trash-later` does not make an archived artifact a dropped table's, and `lake-x` does
    not name a lake."""
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.lines", orders()))
    ids = artifact_ids(s)
    ok(s.dispatch("artifacts.set_status", id=ids["sales.lines"], status="archived"))
    ok(s.dispatch("artifacts.tag", id=ids["sales.lines"], tags=["trash-later"]))
    assert doctor(s).warnings == ()  # not a drop's: nothing to remove
    ok(s.dispatch("artifacts.untag", id=ids["sales.orders"], tags=[f"lake-{lake_id(s)}"]))
    ok(s.dispatch("artifacts.tag", id=ids["sales.orders"], tags=["lake-x"]))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    (w,) = doctor(s).warnings  # found by its folder name, as an untagged one is
    assert w.code == "ALIAS_ORPHAN" and w.hint == f"{REPAIR} renames it to shop.orders."


def test_alias_change_archives_when_name_taken(s):
    """A write under the new alias registered the table again: the old artifact is
    archived. After two changes, the newest of two left behind takes the name."""
    ok(write(s, "sales.orders", orders()))
    first = artifact_ids(s)["sales.orders"]
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    assert ok(write(s, "shop.orders", orders())).report["created"] is True
    second = artifact_ids(s)["shop.orders"]
    (w,) = doctor(s).warnings
    assert w.code == "ALIAS_ORPHAN" and "shop.orders has an active artifact" in w.hint
    ok(s.dispatch("storage.mark", scope="work/sales", alias="store"))
    res = doctor(s)
    by_id = {w.message.split()[1]: w for w in res.warnings}
    assert by_id[second].hint == f"{REPAIR} renames it to store.orders."
    assert "archives this one" in by_id[first].hint
    fixed = doctor(s, repair=True)
    assert sorted((r["what"], r["done"]) for r in fixed.report["repaired"]) == sorted(
        [
            (f"{first} (sales.orders)", "archived"),
            (f"{second} (shop.orders)", "renamed to store.orders"),
        ]
    )
    assert artifact_ids(s) == {"store.orders": second}
    assert artifact_ids(s, "archived") == {"sales.orders": first}
    assert doctor(s).warnings == ()


def test_ambiguous_alias_orphan_never_repaired(s, hr):
    """An untagged artifact whose alias is gone, and two lakes hold a table of its name:
    the doctor can't tell which is its own, says so, and leaves it."""
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "hr.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    ok(s.dispatch("artifacts.untag", id=artifact, tags=[f"lake-{lake_id(s)}"]))
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    res = doctor(s)
    (w,) = res.warnings
    assert w.code == "ALIAS_ORPHAN_AMBIGUOUS"
    assert w.message == (
        f"artifact {artifact} is named sales.orders, but no lake has the alias sales, and "
        "lakes hr, shop each hold a table orders"
    )
    assert f"toft artifacts set-status {artifact} archived" in w.hint
    assert [row["issues"] for row in res.report["lakes"]] == [1, 1]
    fixed = doctor(s, repair=True)
    assert [w.code for w in fixed.warnings] == ["ALIAS_ORPHAN_AMBIGUOUS"]
    assert fixed.report["repaired"] == [] and artifact_ids(s)["sales.orders"] == artifact


def test_a_repair_that_fails_is_reported_and_the_others_still_run(s, monkeypatch):
    """A repair's child dispatch that fails is REPAIR_FAILED (its code, and its hint), and
    the doctor goes on with the rest."""
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.lines", orders()))
    ok(annotate(s, "sales.lines", "kept"))
    ids = artifact_ids(s)
    shutil.rmtree(lake_folder(s) / "lines")
    ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))

    def taken(self, *args, **kwargs):
        raise HandlerError(ErrorCategory.CONFLICT, "NAME_TAKEN", SENTINEL, "Pick one.")

    monkeypatch.setattr(owners.Rename, "on_handle", taken)
    fixed = doctor(s, repair=True)
    (w,) = fixed.warnings
    assert w.code == "REPAIR_FAILED" and w.hint.startswith("Pick one.")
    assert w.message == (
        f"ALIAS_ORPHAN of {ids['sales.orders']} (sales.orders) was not repaired (NAME_TAKEN)"
    )
    assert sorted((r["code"], r["what"], r["done"]) for r in fixed.report["repaired"]) == [
        ("ALIAS_ORPHAN", f"{ids['sales.lines']} (sales.lines)", "archived"),
        ("CONTRACT_ORPHAN", "shop.lines", "removed"),
    ]
    assert fixed.metrics["repaired"] == 2 and stored() == []
    assert artifact_ids(s) == {"sales.orders": ids["sales.orders"]}  # left as it was


def test_doctor_list_cut_warns(s, monkeypatch):
    for name in ("a", "b", "c"):
        ok(write(s, f"sales.{name}", orders(1)))
    assert doctor(s).warnings == ()
    before = artifact_ids(s)
    monkeypatch.setattr(manage, "FIND_LIMIT", 2)
    (w,) = doctor(s).warnings
    assert w.code == "DOCTOR_LIST_CUT"
    assert w.message == "only the 2 newest active lake_table artifacts were tested"
    assert "toft artifacts find --type lake_table" in w.hint
    fixed = doctor(s, repair=True)  # the part it read is fine: nothing live changes
    assert [w.code for w in fixed.warnings] == ["DOCTOR_LIST_CUT"]
    assert fixed.report["repaired"] == [] and artifact_ids(s) == before


# -- who may repair, and who runs it ----------------------------------------------------


def test_repair_on_an_archived_tenant_is_refused():
    with inline_session("arch", modules=(toft_dataset.MODULE,)) as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(s, "sales.orders", orders()))
        ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        ok(tenants.dispatch("tenant.archive", name="arch"))
    with inline_session("arch", modules=(toft_dataset.MODULE,)) as s:
        assert codes(doctor(s)) == ["ALIAS_ORPHAN"]  # S0: an archived tenant still lists
        e = error(s.dispatch("dataset.doctor", repair=True))
        assert (e.code, e.category) == ("TENANT_ARCHIVED", ErrorCategory.PERMISSION)
        assert e.hint == "toft tenant unarchive arch"
        assert list(artifact_ids(s)) == ["sales.orders"]  # nothing changed


def test_personal_read_from_a_tenant_lists_and_never_repairs(s):
    with inline_session("personal", modules=(toft_dataset.MODULE,)) as personal:
        ok(personal.dispatch("storage.create", scope="work/mine", kind="lake"))
        ok(write(personal, "mine.orders", orders()))
        ok(annotate(personal, "mine.orders", "kept"))
        shutil.rmtree(lake_folder(personal, "work/mine") / "orders")
        assert codes(s.personal.dispatch("dataset.doctor")) == ["CONTRACT_ORPHAN"]
        e = error(s.personal.dispatch("dataset.doctor", repair=True))
        assert e.code == "PERSONAL_READ_ONLY"
        assert codes(doctor(personal)) == ["CONTRACT_ORPHAN"]


def test_toft_doctor_runs_the_dataset_s_offline(main, capsys, monkeypatch):
    """`toft doctor` runs every doctor with no params, in a real session: the dataset's stays
    in main, makes no runtime call, and finds what is to be found. It exits 5 before that too, as
    nothing backed this level up."""
    calls: list[str] = []

    def no_runtime(self, call):
        calls.append(call.request.operation)
        raise AssertionError("toft doctor made a runtime call")

    monkeypatch.setattr(RuntimeExecutor, "execute", no_runtime)
    lake = lake_folder(main)
    table_folder(lake, "orders")
    main.close()
    argv = ("--tenant", "t", "doctor")
    code, out, err = run_cli(argv, capsys, monkeypatch)
    assert "dataset.doctor: ok" in out and "TABLES_NOT_OPENED" in out, out + err
    assert code == 5 and out.count(": found") == 1 and "backup.doctor: found" in out, out
    (lake / "notes.txt").write_text("x", encoding="utf-8")
    code, out, err = run_cli(argv, capsys, monkeypatch)
    assert code == 5 and "dataset.doctor: found" in out and "STRAY_ENTRY" in out, out + err
    assert calls == []
