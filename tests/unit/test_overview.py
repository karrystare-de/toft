"""`toft tenant overview`, over levels that have something of everything: what it counts, that no
word of a tenant comes out with it, and that asking leaves every level as it was."""

from __future__ import annotations

import contextlib
import json
import logging
import re
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.cli.main import main
from toft.core.level_swap import JOURNAL, RESTORE
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Daily, Held
from toft.modules import MODULES
from toft.session import Session, TenantCommands
from toft.testing import add_profile

from .test_reads_only import contents

WORD = "zanzibar"  # stands in the name of everything that acme has
TODAY = "date('now', 'localtime')"
# modules with a catalog that tell nothing by themselves, each with why
TELL_NOTHING = {
    "artifacts": "each artifact is a thing of another module's, which counts it",
    "sessions": "what a session did is in its runs",
    "inbox": "what it captures are documents and tasks; its own rows are Undo's",
    "day": "its page is made of what the others hold; its own rows are what was seen, which "
    "weeks were finished, and Undo's",
    "parcel": "what a parcel brought are other modules' things; its own rows are Undo's",
    "db": "the names of a server's tables, a tenant's alone: nothing outside it may hold one",
}


def fill(s: Session, folder: Path) -> None:
    """One of each thing there is, named with the word."""

    def do(operation: str, *value: Any, **params: Any) -> Any:
        return s.dispatch(operation, *value, **params).raise_for_error()

    do("storage.create", scope=WORD, kind="folder")
    do("storage.create", scope=f"{WORD}_lake", kind="lake")
    do("storage.create", scope=f"work/{WORD}", kind="project")
    (TenantContext.at(toft_home(), "acme").files_root / WORD / f"{WORD}.csv").write_text(WORD)
    do("dataset.write", pa.table({"id": [1, 2]}), table=f"{WORD}_lake.{WORD}")
    do("query.save", name=WORD, sql=f"SELECT '{WORD}'", engine="sqlite")
    add_profile(s, WORD, "sqlite", settings={"path": str(folder / f"{WORD}.db")})
    step = {"op": "lake", "args": {"table": f"{WORD}_lake.{WORD}"}}
    do("pipeline.save", document={"schema_version": 1, "name": WORD, "steps": [step]})
    assert not s.dispatch("pipeline.run", name="no_such").ok
    do("lookups.set", name=WORD, data={WORD: WORD})
    doc = do("docs.new", title=WORD, text=WORD, tags=[WORD]).artifacts[0]
    do("docs.save", doc=doc, text=f"{WORD} again")
    do("docs.daily")
    do("work.create", title=WORD, due="2026-01-02")
    done = do("work.create", title=f"{WORD} done").artifacts[0]
    do("work.set_status", tasks=[done], status="done")
    do("work.initiative_create", name=WORD, goal=WORD)
    do("schedule.create", title=WORD, day="2099-12-24", at="14:30", description=WORD)
    do("inbox.capture", text=WORD)
    kept = TenantContext.at(toft_home(), "acme").catalog_path("runtimes")
    with closing(sqlite3.connect(kept)) as db, db:
        db.execute(
            "INSERT INTO runtimes (name, scope, status, made_by, created_at)"
            f" VALUES ('{WORD}', 'runtimes/{WORD}', 'ready', 'manual', '2026-12-01')"
        )


@pytest.fixture
def levels(tmp_path) -> Iterator[TenantCommands]:
    with TenantCommands() as commands:
        for name in ("acme", "globex"):
            commands.dispatch("tenant.create", name=name).raise_for_error()
        with Session("acme", opened_by="script") as s:
            s.dispatch("runtimes.list").raise_for_error()
            fill(s, tmp_path)
        yield commands


def by_name(report: Any) -> dict[str, dict[str, Any]]:
    return {level["name"]: level for level in report["levels"]}


def trend(report: Any, level: str) -> list[dict[str, Any]]:
    return [line for line in report["trends"] if line["level"] == level]


def numbers(line: dict[str, Any]) -> dict[str, Any]:
    """What a line of `levels` or `trends` says in numbers."""
    words = {"name", "status", "last_active", "created_at", "archived_at", "size"}
    return {key: n for key, n in line.items() if key not in words | {"level", "by", "begins"}}


def test_every_module_that_keeps_records_tells_or_says_why_not():
    silent = {m.name for m in MODULES if m.catalog is not None and m.tally is None}
    assert silent == TELL_NOTHING.keys()


def test_a_top_level_call_of_a_tally_is_refused(levels):
    asked = {"since": "2026-12-01", "until": "2026-12-02"}
    with Session("acme", opened_by="script") as s:
        for module in MODULES:
            if module.tally is None:
                continue
            for call in (s.dispatch, s.read):
                assert call(module.tally.operation, **asked).errors[0].code == "CHILD_ONLY"


def test_it_counts_what_each_level_holds(levels):
    found = levels.read("tenant.overview", sizes=True, by=["day"]).raise_for_error()
    assert found.warnings == () and found.report["unread"] == []
    told = by_name(found.report)
    assert list(told) == ["personal", "acme", "globex"]
    held = numbers(told["acme"])
    assert {name: n for name, n in held.items() if "bytes" not in name} == {
        "documents": 3, "tasks": 2, "open_tasks": 1, "projects": 1, "lake_tables": 1,
        "runtimes": 1, "scopes": held["scopes"], "profiles": 1, "queries": 1, "pipelines": 1,
        "lookups": 1, "entries": 1, "unread_folders": 0,
    }  # fmt: skip
    assert held["bytes"] > held["lake_bytes"] > 0 and held["scopes"] >= 3
    assert told["acme"]["size"].endswith("KiB")
    (today,) = trend(found.report, "acme")  # it was made today
    assert today["by"] == "day" and today["begins"] == found.report["until"]
    assert today["runs"] > 10 and today["failed"] == 1 and today["job_seconds"] == 0
    assert (today["done"], today["open"], today["late"]) == (1, 1, 1)
    assert (today["created"], today["changed"]) == (3, 1)
    assert today["meeting_seconds"] == today["block_seconds"] == 0  # it is not over yet
    assert today["lake_size"] == today["lake_growth"] > 0
    assert found.report["at"] >= told["acme"]["last_active"] > told["acme"]["created_at"]
    assert set(numbers(told["globex"]).values()) == {0} and told["globex"]["last_active"] is None
    (nothing,) = trend(found.report, "globex")
    assert {n for name, n in numbers(nothing).items() if name != "runs"} == {0}
    by_itself = {Daily.CHANGED_BY_WEEK, Daily.CHANGED_BY_MONTH}  # `changed`, by week and by month
    assert set(held) == {str(one) for one in Held}
    assert set(numbers(today)) == {*map(str, set(Daily) - by_itself)}


def test_what_is_archived_is_not_counted(levels):
    kinds = ("queries", "pipelines", "profiles", "documents")
    before = by_name(levels.read("tenant.overview", name="acme").raise_for_error().report)["acme"]
    with Session("acme", opened_by="script") as s:
        for kind in ("query", "pipeline", "document"):
            found = s.dispatch("artifacts.find", type=kind).raise_for_error().report["artifacts"]
            for one in found:
                done = s.dispatch("artifacts.set_status", id=one["id"], status="archived")
                done.raise_for_error()
        s.dispatch("vault.archive", name=WORD).raise_for_error()
    after = by_name(levels.read("tenant.overview", name="acme").raise_for_error().report)["acme"]
    assert min(before[kind] for kind in kinds) >= 1
    assert [after[kind] for kind in kinds] == [0, 0, 0, 0]


def test_what_takes_long_is_left_out_until_it_is_asked_for(levels):
    report = levels.read("tenant.overview", name="acme").raise_for_error().report
    ((acme,), (week,)) = (report["levels"], report["trends"])
    assert not {"bytes", "size", "lake_bytes", "unread_folders"} & set(acme)
    assert not {"lake_size", "lake_growth"} & set(week) and week["by"] == "week"


def test_no_word_of_a_tenant_comes_out(levels, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    runs = "SELECT count(*) FROM runs"
    counted = {name: one_of(name, "runs", runs) for name in ("acme", "globex")}
    before = contents()
    result = levels.read("tenant.overview", sizes=True).raise_for_error()
    assert WORD not in repr(result) + json.dumps(result.to_dict())
    for how in ([], ["--sizes"], ["acme", "--sizes"], ["--json"], ["acme", "--json", "--sizes"]):
        assert main(["tenant", "overview", *how]) == 0
    shown = capsys.readouterr()
    assert "acme" in shown.out and WORD not in shown.out + shown.err + caplog.text
    # nothing was written for it, no run of it is kept, and no level says it was active
    assert contents() == before
    assert {name: one_of(name, "runs", runs) for name in counted} == counted


def one_of(level: str, module: str, sql: str) -> int:
    path = TenantContext.at(toft_home(), level).catalog_path(module)
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchone()[0]


def damage(path: Path) -> None:
    path.write_bytes(WORD.encode() * 1000)


def of_a_newer_toft(path: Path) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 999")


def of_an_older_toft(path: Path) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 1")


@pytest.mark.parametrize(
    ("spoil", "code", "way"),
    [
        (damage, "CATALOG_CORRUPT", "toft --tenant acme doctor"),
        (of_a_newer_toft, "CATALOG_TOO_NEW", "upgrade toft"),
        (of_an_older_toft, "CATALOG_OUTDATED", "toft --tenant acme doctor"),
    ],
)
def test_a_catalog_that_can_t_be_read_costs_its_own_numbers_alone(
    levels, spoil: Callable[[Path], None], code, way, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    path = TenantContext.at(toft_home(), "acme").catalog_path("docs")
    spoil(path)
    before = path.read_bytes()
    found = levels.read("tenant.overview").raise_for_error()
    assert found.report["unread"] == [{"level": "acme", "module": "docs", "code": code}]
    acme = by_name(found.report)["acme"]
    ((week,), (other,)) = (trend(found.report, name) for name in ("acme", "globex"))
    assert acme["documents"] is None and week["created"] is None and other["created"] == 0
    assert acme["tasks"] == 2 and week["done"] == 1 and acme["last_active"]
    (warning,) = found.warnings
    assert warning.code == "LEVEL_NOT_COUNTED" and f"acme could be read ({code})" in warning.message
    assert way in str(warning.hint)
    shown = capsys.readouterr()
    assert WORD not in repr(found) + shown.out + shown.err + caplog.text
    assert path.read_bytes() == before  # not even an older one is brought up to date


def test_a_schedule_that_can_t_be_read_is_not_known_and_one_that_was_never_made_is_empty(levels):
    catalogs = {
        name: TenantContext.at(toft_home(), name).catalog_path("schedule")
        for name in ("acme", "globex")
    }
    damage(catalogs["acme"])
    assert not catalogs["globex"].exists()
    found = levels.read("tenant.overview", sizes=True).raise_for_error().report
    told = by_name(found)
    unread = [{"level": "acme", "module": "schedule", "code": "CATALOG_CORRUPT"}]
    assert found["unread"] == unread
    assert (told["acme"]["entries"], told["globex"]["entries"]) == (None, 0)
    ((acme,), (globex,)) = (trend(found, name) for name in ("acme", "globex"))
    for hours in ("meeting_seconds", "block_seconds"):
        assert (acme[hours], globex[hours]) == (None, 0)
    assert told["acme"]["documents"] == 3 and acme["done"] == 1 and told["acme"]["bytes"] > 0
    week = levels.read("tenant.week").raise_for_error().report
    assert week["unread"] == unread and week["busy"] == []
    assert not catalogs["globex"].exists()  # a look makes none


@pytest.mark.parametrize(
    ("module", "sql"),
    [
        ("work", "UPDATE tasks SET due = ?"),
        ("work", "UPDATE tasks SET status = 'done', closed_at = ?"),
        ("docs", "UPDATE versions SET saved_at = ?"),
        ("runs", "UPDATE runs SET started_at = ?"),
        ("runs", "UPDATE runs SET runtime = 'x', status = 'success', finished_at = ?"),
        ("schedule", f"UPDATE entries SET start = {TODAY} || 'T' || ?, last = {TODAY}"),
        ("schedule", f"UPDATE entries SET start = {TODAY} || 'T00:00', last = {TODAY}, zone = ?"),
        ("schedule", f"UPDATE entries SET start = {TODAY} || 'T00:00', last = NULL, repeat = ?"),
        ("lake", ""),
    ],
)
def test_a_word_where_a_time_belongs_does_not_come_out(levels, capsys, caplog, module, sql):
    """Python names the text that it could not read in what it raises."""
    caplog.set_level(logging.DEBUG)
    there = TenantContext.at(toft_home(), "acme")
    if module == "lake":
        (log,) = there.files_root.glob("**/_delta_log/*.json")
        log.write_text(json.dumps({"add": {"path": WORD, "size": WORD}}) + "\n", "utf-8")
    else:
        with closing(sqlite3.connect(there.catalog_path(module))) as db, db:
            db.execute("PRAGMA ignore_check_constraints = ON")
            assert db.execute(sql, (WORD,)).rowcount
    for how in (
        ["overview", "acme", "--sizes"], ["overview", "--sizes", "--json"],
        ["week"], ["week", "--json"],
    ):  # fmt: skip
        main(["tenant", *how])
    shown = capsys.readouterr()
    assert "acme" in shown.out and WORD not in shown.out + shown.err + caplog.text
    result = levels.read("tenant.overview", sizes=True).raise_for_error()
    assert WORD not in repr(result) + json.dumps(result.to_dict())


def test_a_lake_whose_folder_is_gone_is_told_with_the_reason_and_not_as_an_empty_one(levels):
    lake = TenantContext.at(toft_home(), "acme").files_root / f"{WORD}_lake"
    lake.rename(lake.with_name("elsewhere"))
    found = levels.read("tenant.overview", sizes=True).raise_for_error()
    acme, (week,) = by_name(found.report)["acme"], trend(found.report, "acme")
    assert (acme["lake_tables"], acme["lake_bytes"]) == (None, None)
    assert (week["lake_size"], week["lake_growth"]) == (None, None)
    assert acme["bytes"] > 0 and acme["unread_folders"] == 1
    assert {(row["level"], row["module"], row["code"]) for row in found.report["unread"]} == {
        ("acme", "storage", "SCOPE_FOLDER_MISSING"), ("acme", "dataset", "LAKE_FOLDER_MISSING"),
    }  # fmt: skip
    assert found.warnings and WORD not in repr(found)
    assert by_name(found.report)["globex"]["lake_tables"] == 0


def test_a_level_whose_catalogs_are_all_locked_holds_up_no_other(levels):
    """A database viewer or a backup program locks them for readers too."""
    catalogs = [*(toft_home() / "tenants" / "acme" / "catalogs").glob("*.sqlite")]
    with contextlib.ExitStack() as stack:
        for path in catalogs:
            con = stack.enter_context(closing(sqlite3.connect(path, isolation_level=None)))
            con.execute("PRAGMA locking_mode = EXCLUSIVE")
            con.execute("BEGIN EXCLUSIVE")
        began = time.monotonic()
        found = levels.read("tenant.overview").raise_for_error()
        assert time.monotonic() - began < 5  # which is how long one of them alone is waited for
        week = levels.read("tenant.week").raise_for_error()
    assert {(row["level"], row["code"]) for row in found.report["unread"]} == {
        ("acme", "CATALOG_BUSY")
    }
    told = by_name(found.report)
    assert set(numbers(told["acme"]).values()) == {None} and told["globex"]["documents"] == 0
    assert [(row["level"], row["code"]) for row in week.report["unread"]] == [
        ("acme", "CATALOG_BUSY")
    ]
    again = levels.read("tenant.overview").raise_for_error()
    assert again.report["unread"] == [] and by_name(again.report)["acme"]["documents"] == 3


def test_a_level_that_is_restored_or_gone_keeps_no_other_from_being_told(levels, monkeypatch):
    home = toft_home()
    journal = home / "tenants" / "acme" / RESTORE / JOURNAL
    journal.parent.mkdir(exist_ok=True)
    journal.write_text("{}")
    (home / "tenants" / "globex").rename(home / "elsewhere")
    monkeypatch.setattr("toft.core.level_swap.WAIT_S", 60.0)  # nobody waits for a restore
    found = levels.read("tenant.overview").raise_for_error()
    told = by_name(found.report)
    assert told["personal"]["documents"] == 0
    assert found.report["unread"] == [
        {"level": "acme", "module": None, "code": "LEVEL_BEING_RESTORED"},
        {"level": "globex", "module": None, "code": "LEVEL_MISSING"},
    ]
    for name in ("acme", "globex"):
        assert set(numbers(told[name]).values()) == {None} and told[name]["last_active"] is None
        (week,) = trend(found.report, name)
        assert set(numbers(week).values()) == {None}
    assert [w.code for w in found.warnings] == ["LEVEL_NOT_COUNTED"] * 2
    assert "when the restore has ended" in str(found.warnings[0].hint)
    assert "toft tenant show globex" in str(found.warnings[1].hint)
    assert "--tenant globex" not in str(found.warnings[1].hint)  # that would make an empty one
    assert journal.read_text() == "{}"  # a look settles no restore


def test_the_way_out_of_what_an_older_toft_wrote_brings_all_of_it_up_to_date(levels, monkeypatch):
    """One module has no doctor, and the others' doctors say nothing of it."""
    there = TenantContext.at(toft_home(), "acme")
    old = [m for m in MODULES if m.tally and m.catalog and len(m.catalog.MIGRATIONS) > 1]
    for module in old:
        path = there.catalog_path(module.name)
        for end in ("", "-wal", "-shm"):
            path.with_name(path.name + end).unlink(missing_ok=True)
        with monkeypatch.context() as patch:
            patch.setattr(module.catalog, "MIGRATIONS", module.catalog.MIGRATIONS[:-1])
            with module.catalog.for_tenant(there):
                pass
    found = levels.read("tenant.overview", name="acme").raise_for_error()
    # the lakes are read through storage's catalog
    assert {row["module"] for row in found.report["unread"]} == {m.name for m in old} | {"dataset"}
    assert {"pipeline", "runs"} <= {module.name for module in old}
    (warning,) = found.warnings
    for command in re.split(": toft | and toft ", str(warning.hint))[1:]:
        main(command.split())
    again = levels.read("tenant.overview", name="acme").raise_for_error()
    assert again.report["unread"] == [] and again.warnings == ()


def test_a_level_that_was_restored_in_a_new_home_has_the_weeks_of_what_it_holds(levels):
    """The list here has it since the day it was restored: what it holds is older."""
    weeks_ago = (datetime.now(UTC) - timedelta(weeks=3)).isoformat(timespec="milliseconds")
    assert len(trend(levels.read("tenant.overview").raise_for_error().report, "acme")) == 1
    path = TenantContext.at(toft_home(), "acme").catalog_path("runs")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE runs SET started_at = '{weeks_ago}', finished_at = '{weeks_ago}'")
    report = levels.read("tenant.overview").raise_for_error().report
    first, *_, last = trend(report, "acme")
    assert len(trend(report, "acme")) == 4 and first["runs"] > 10 and last["runs"] == 0
    assert len(trend(report, "globex")) == 1


def test_as_much_is_late_as_today_says(levels):
    """Of a level's own tasks, whose day has passed: those that wait for somebody are to chase."""
    with Session("acme", opened_by="script") as s:
        long_ago = {"due": "2026-01-05"}
        whole = s.dispatch("work.create", title="Whole", **long_ago).raise_for_error().artifacts[0]
        s.dispatch("work.create", title="Part", parent=whole, **long_ago).raise_for_error()
        s.dispatch("work.create", title="Asked", **long_ago).raise_for_error()
        s.dispatch("work.set_status", tasks=["Asked"], status="waiting").raise_for_error()
        put_away = s.dispatch("work.create", title="Away", **long_ago).raise_for_error()
        s.dispatch("artifacts.set_status", id=put_away.artifacts[0], status="archived")
        told = s.dispatch("day.show", parts=["tasks"], own=True).raise_for_error().report["tasks"]
    now = trend(levels.read("tenant.overview").raise_for_error().report, "acme")[-1]
    assert (told["late"], told["to_chase"]) == (3, 1) and now["late"] == told["late"]


def test_counting_prints_logs_and_warns_of_nothing(levels, capfd, caplog, recwarn):
    """What a module of toft's says besides its numbers would come out where the global view is
    looked at: nothing holds it back (`toft.tenants.gate`)."""
    caplog.set_level(logging.DEBUG)
    of_acme = TenantContext.at(toft_home(), "acme")
    for spoil in (lambda: None, lambda: damage(of_acme.catalog_path("docs"))):
        spoil()
        levels.read("tenant.overview", sizes=True).raise_for_error()
        levels.read("tenant.week").raise_for_error()
    out, err = capfd.readouterr()
    assert (out, err) == ("", "") and not [one for one in caplog.records if one.name[:4] == "toft"]
    assert not recwarn.list


def test_a_level_has_trends_from_when_it_was_made_until_it_was_archived(levels):
    now = datetime.now(UTC)
    ago = {n: (now - timedelta(weeks=n)).isoformat(timespec="seconds") for n in (2, 5)}
    with closing(sqlite3.connect(toft_home() / "tenants.sqlite")) as db, db:
        db.execute(f"UPDATE tenants SET created_at = '{ago[5]}'")
        db.execute(
            f"UPDATE tenants SET status = 'archived', archived_at = '{ago[2]}' WHERE name = 'acme'"
        )
    report = levels.read("tenant.overview").raise_for_error().report
    assert len(trend(report, "globex")) == 6
    assert len(trend(report, "acme")) == 4  # its weeks end with the one it was archived in
    acme = by_name(report)["acme"]
    assert acme["documents"] == 3 and acme["status"] == "archived"


def test_while_toft_tenant_is_set_only_its_tenant_and_personal_are_told(levels, monkeypatch):
    monkeypatch.setenv("TOFT_TENANT", "globex")
    found = levels.read("tenant.overview").raise_for_error()
    assert list(by_name(found.report)) == ["personal", "globex"]
    (error,) = levels.read("tenant.overview", name="acme").errors
    assert error.code == "TENANT_LOCKED"


@pytest.mark.parametrize("operation", ["tenant.overview", "tenant.week"])
def test_a_session_in_a_tenant_asks_no_level(levels, operation):
    runs = "SELECT count(*) FROM runs"
    with Session("acme", opened_by="script") as s:
        before = one_of("acme", "runs", runs)
        (error,) = s.dispatch(operation).errors
        assert error.code == "TENANT_COMMAND_IN_TENANT"
    assert one_of("acme", "runs", runs) == before


def test_a_name_there_is_not_is_refused_with_the_close_one(levels):
    (error,) = levels.read("tenant.overview", name="acmee").errors
    assert error.code == "TENANT_NOT_FOUND" and "acme" in str(error.hint)
