"""`toft doctor` from end to end: a finding of every doctor is planted, `toft doctor` names it with
the command that mends it, that command is typed as it stands there, and the finding is gone. What
each doctor finds and what it leaves is told by the tests of its own module."""

from __future__ import annotations

import ast
import inspect
import json
import os
import re
import shlex
import shutil
import sqlite3
import stat
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from toft.console.screens.fixes import fixes_in
from toft.core.ids import new_id
from toft.dispatch import Handler, is_doctor
from toft.modules import MODULES
from toft.runs import doctor as runs_doctor
from toft.session import operations

from .level import ROOT, Place

LONG_AGO = "2026-01-02T03:04:05+00:00"
type Made = dict[str, str]
"""What a hint says of a thing that was planted: what stands for {name} in its command."""


@dataclass(frozen=True)
class Plant:
    """A finding `code`: `plant` puts it there, and `mends` are the commands that its hint has,
    `{name}` standing for what `plant` gives back or what the level has. A command with FILE or
    KEY=VALUE in it is typed with `instead` of that, as a person would. `then`: the findings that
    those commands leave, each with what is to be done about it. A `note` is no finding: with one
    alone toft doctor exits 0."""

    code: str
    plant: Callable[[Place], Made | None]
    mends: tuple[str, ...]
    instead: tuple[str, str] = ("", "")
    then: tuple[str, ...] = ()
    note: bool = False


def catalog(at: Place, name: str, level: str = "acme") -> Path:
    return at.folder / "toft_home" / "tenants" / level / "catalogs" / f"{name}.sqlite"


def files(at: Place) -> Path:
    return at.folder / "toft_home" / "tenants" / "acme" / "files"


def row(at: Place, name: str, sql: str, *given: Any, level: str = "acme") -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(catalog(at, name, level), autocommit=True)) as con:
        return con.execute(sql, given).fetchall()


def rows(name: str, *statements: str, level: str = "acme") -> Callable[[Place], Made]:
    """Run `statements` in a catalog of the level. `:new` is an id that nothing has, `:old` a time
    long ago, and `:thing` the id that the level has for it."""

    def plant(at: Place) -> Made:
        given = {**{k: v for k, v in at.ids.items() if isinstance(v, str)}, "new": new_id()}
        with closing(sqlite3.connect(catalog(at, name, level), autocommit=True)) as con:
            con.execute("PRAGMA ignore_check_constraints = ON")  # as a damaged file has it
            for sql in statements:
                con.execute(sql, given | {"old": LONG_AGO})
        return {"new": given["new"]}

    return plant


def outdated(name: str) -> Callable[[Place], None]:
    """Personal's catalog `name` as an older toft made it: without the last migration."""
    its = next(m.catalog for m in MODULES if m.catalog is not None and name == m.catalog.NAME)

    def plant(at: Place) -> None:
        for file in catalog(at, name, "personal").parent.glob(f"{name}.sqlite*"):
            file.unlink()
        with closing(sqlite3.connect(catalog(at, name, "personal"), autocommit=True)) as con:
            for migration in its.MIGRATIONS[:-1]:
                con.executescript(migration)
            con.execute(f"PRAGMA user_version = {len(its.MIGRATIONS) - 1}")

    return plant


# a column of an artifact, to make another one like it
_LIKE = (
    "id, type, module, name, name_key, made_in, tags, status, unsorted, created_at, updated_at, "
    "shared_name"
)


def artifact_like(of: str, name: str) -> str:
    """Another artifact like `of`, long ago, with nothing of its module's behind it."""
    return (
        f"INSERT INTO artifacts ({_LIKE}) SELECT :new, type, module, '{name}', '{name}', made_in, "
        f"'[]', 'active', 0, :old, :old, shared_name FROM artifacts WHERE id = :{of}"
    )


def unlink(relative: str) -> Callable[[Place], None]:
    return lambda at: (files(at) / relative).unlink()


def write(relative: str, text: str) -> Callable[[Place], None]:
    return lambda at: (files(at) / relative).write_text(text, "utf-8") and None


def library_file(at: Place, thing: str) -> Path:
    ((stored,),) = row(at, "docs", "SELECT stored FROM library_files WHERE id = ?", at.ids[thing])
    return files(at) / "library" / "files" / stored


def missing_file(at: Place) -> Made:
    library_file(at, "missing_file").unlink()
    return {"copy": str(at.folder / "missing.txt")}


def next_revision(at: Place) -> None:
    (files(at) / "query" / at.ids["query"] / "2.sql").write_text("SELECT 2", "utf-8")


def left_backup(at: Place) -> None:
    (made,) = (at.folder / "toft_backups").rglob(at.ids["backup"])
    (made.parent / ".making-acme-2026-12-01T0801" / "files").mkdir(parents=True)


def half_parcel(at: Place) -> Made:
    run = new_id()
    (Path(at.ids["parcels"]) / f".{run}.toft-part").write_bytes(b"half")
    sql = "INSERT INTO exports VALUES (?, ?, ?, ?)"
    row(at, "parcel", sql, run, at.ids["parcels"], f".{run}.toft-part", LONG_AGO)
    return {"new": run}


def lost_secret(at: Place) -> None:
    ((id_,),) = row(at, "vault", "SELECT id FROM profiles WHERE name = 'crm'")
    for key in [key for key in at.secrets.entries if id_ in str(key)]:
        del at.secrets.entries[key]


def without_ruff(at: Place) -> None:
    file = files(at) / "work" / "fx" / "pyproject.toml"
    text = file.read_text("utf-8")
    assert "[tool.ruff]" in text
    file.write_text(re.sub(r"(?ms)^\[tool\.ruff.*?(?=^\[(?!tool\.ruff)|\Z)", "", text), "utf-8")


def pipeline_of_a_query(at: Place) -> Made:
    """A pipeline that reads a saved query, which is put away since."""
    at.call("query.save", name="put_by", sql="SELECT 1 AS id", engine="sqlite").raise_for_error()
    source = {"op": "source", "args": {"profile": "app", "saved_query": "put_by"}}
    kept = {"op": "write", "inputs": ["s1"], "args": {"table": "sales.put_by"}}
    document = {"schema_version": 1, "name": "of_a_query", "steps": [source, kept]}
    at.call("pipeline.save", document=document).raise_for_error()
    id_ = at.call("query.show", name="put_by").raise_for_error().report["id"]
    at.call("artifacts.set_status", id=id_, status="archived").raise_for_error()
    return {"put_by": id_}


def large_history(at: Place) -> None:
    """Runs of long ago, as many as a doctor here calls large: 3 MB, not 256."""
    at.patch.setattr(runs_doctor, "LARGE", 2 * 1024 * 1024)
    kept = json.dumps({"schema_version": 1, "report": {"text": "x" * 1000}})
    row(at, "runs", "WITH RECURSIVE n(i) AS "
        "(SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000) "
        "INSERT INTO runs (id, operation, module, safety_tier, tenant, level, status, started_at, "
        "finished_at, params_json, result_json) SELECT printf('01A%023d', i), 'storage.list', "
        "'storage', 'S0', 'acme', 'tenant', 'success', ?, ?, '{}', ? FROM n",
        LONG_AGO, LONG_AGO, kept)  # fmt: skip


ARTIFACTS = "toft artifacts doctor --repair"
DOCS = "toft docs doctor --repair"
WORK = "toft work doctor --repair"
SCHEDULE = "toft schedule doctor --repair"
QUERY = "toft query doctor --repair"
RUNS = "toft runs doctor --repair"


def a_table_artifact(name: str, status: str, tag: str) -> Callable[[Place], None]:
    """An artifact of a table that is not there, with a tag of `tag` and an id nothing has."""

    def plant(at: Place) -> None:
        because = "chosen" if status == "archived" else None
        row(at, "artifacts", f"INSERT INTO artifacts ({_LIKE}, archived_because) SELECT ?, type, "
            "module, ?, ?, made_in, ?, ?, 0, ?, ?, shared_name, ? FROM artifacts "
            "WHERE type = 'lake_table' LIMIT 1", new_id(), name, name,
            json.dumps([tag + new_id()]), status, LONG_AGO, LONG_AGO, because)  # fmt: skip

    return plant


def restored_in_part(at: Place) -> None:
    """A table that is there, with its only artifact archived by a drop of long ago."""
    row(at, "artifacts", "UPDATE artifacts SET status = 'archived', archived_because = 'chosen', "
        "tags = ? WHERE type = 'lake_table' AND name = 'sales.orders'",
        json.dumps(["trash-" + new_id()]))  # fmt: skip


def without_pipelines(at: Place) -> None:
    """Else each that reads the lake is a finding too, as it can't run."""
    for one in at.call("pipeline.list").raise_for_error().report["pipelines"]:
        away = at.call("artifacts.set_status", id=one["id"], status="archived")
        away.raise_for_error()


def folder_gone(at: Place) -> None:
    without_pipelines(at)
    shutil.rmtree(files(at) / "sales")


def trashed_lake(at: Place) -> Made:
    without_pipelines(at)
    away = at.call("storage.trash", scope="sales").raise_for_error()
    return {"lake_trash": str(away.report["trash_id"])}


def no_backup(at: Place) -> None:
    no_backups_folder(at)
    (at.folder / "toft_backups").mkdir()


def no_backups_folder(at: Place) -> None:
    for each in (at.folder / "toft_backups").rglob("*"):
        if each.is_file():  # Git's objects are read-only, and Windows removes no such file
            each.chmod(stat.S_IREAD | stat.S_IWRITE)
    shutil.rmtree(at.folder / "toft_backups")


def library_files(at: Place) -> None:
    """One whose artifact is gone, one that something changed, and one that is in no list."""
    for name in ("unregistered", "changed"):
        file = at.folder / f"{name}.txt"
        file.write_text(name, "utf-8")
        at.call("docs.library_add", file=str(file)).raise_for_error()
    row(at, "artifacts", "DELETE FROM artifacts WHERE name = 'unregistered.txt'")
    ((stored,),) = row(at, "docs", "SELECT stored FROM library_files WHERE name = 'changed.txt'")
    kept = files(at) / "library" / "files"
    os.chmod(kept / stored, stat.S_IREAD | stat.S_IWRITE)
    (kept / stored).write_text("something else", "utf-8")
    found = kept / new_id() / "found.txt"
    found.parent.mkdir()
    found.write_text("found", "utf-8")
    os.utime(found.parent, (0, 0))


def changed_query(at: Place) -> Made:
    ((id_, engine),) = row(at, "query", "SELECT id, engine FROM queries LIMIT 1")
    ((name,),) = row(at, "artifacts", "SELECT name FROM artifacts WHERE id = ?", id_)
    saved, kept = files(at) / "query" / id_ / "1.sql", at.folder / "a_copy.sql"
    shutil.copyfile(saved, kept)
    os.chmod(saved, stat.S_IWRITE)
    saved.write_text("SELECT 'another'", "utf-8")
    return {"copy": str(kept), "query_name": name, "engine": engine}


def refused_value(at: Place) -> None:
    row(at, "vault", "UPDATE profiles SET connector = ? WHERE name = 'app'", '{"greting": "yo"}')


def runtime_like(name: str, **other: Any) -> Callable[[Place], None]:
    """Another runtime like `dev`, in the catalog alone, with `other` in its columns."""

    def plant(at: Place) -> None:
        with closing(sqlite3.connect(catalog(at, "runtimes"), autocommit=True)) as con:
            con.row_factory = sqlite3.Row
            its = dict(con.execute("SELECT * FROM runtimes WHERE name = 'dev'").fetchone())
            its |= {"name": name, "scope": f"runtimes/{name}"} | other
            marks = ", ".join("?" * len(its))
            sql = f"INSERT INTO runtimes ({', '.join(its)}) VALUES ({marks})"
            con.execute(sql, [*its.values()])

    return plant


# the plants of a doctor: more than one round of a module's, where one plant stands in the way of
# another (a round is called MODULE: WHAT)
PLANTS: dict[str, tuple[Plant, ...]] = {
    "backup: none": (
        Plant("BACKUP_OLD", no_backup, ("toft --tenant acme backup create",)),
    ),
    "backup: no folder": (
        Plant("BACKUPS_NOT_THERE", no_backups_folder, ("toft backup create",)),
    ),
    "dataset: what is gone": (
        Plant("ENTRY_TRASH_GONE",
              rows("dataset", "INSERT INTO entries (lake_id, folder, note, updated_at, trash_id) "
                              "SELECT lake_id, 'went', 'A note.', :old, :new FROM entries"),
              ("toft dataset doctor --repair",)),
    ),
    "dataset: a contract": (
        Plant("CONTRACT_UNREADABLE",
              rows("dataset", "INSERT INTO entries (lake_id, folder, rules_json, updated_at) "
                              "SELECT lake_id, 'orders', 'x', :old FROM entries WHERE true "
                              "ON CONFLICT DO UPDATE SET rules_json = 'x'"),
              ("toft dataset contract sales.orders --clear",)),
    ),
    "dataset: its artifacts": (
        Plant("ARTIFACT_TRASH_GONE", a_table_artifact("sales.went", "archived", "trash-"),
              ("toft dataset doctor --repair",)),
        Plant("ALIAS_ORPHAN", a_table_artifact("nowhere.went", "active", "lake-"),
              ("toft dataset doctor --repair",)),
        Plant("ARTIFACT_STILL_ARCHIVED", restored_in_part, ("toft dataset doctor --repair",)),
    ),
    "dataset: a lake in the trash": (
        Plant("LAKE_IN_TRASH", trashed_lake, ("toft storage restore {lake_trash}",), note=True),
    ),
    "dataset: its folder": (
        Plant("LAKE_FOLDER_MISSING", folder_gone,
              ("toft storage trash sales",)),
    ),
    "docs: the library": (
        Plant("DOCUMENTS_PAST_RESTORING",
              rows("docs", "UPDATE documents SET trashed_at = :old WHERE trashed_at IS NOT NULL"),
              ("toft docs gc",), note=True),
        Plant("LIBRARY_FILES_PAST_RESTORING",
              rows("docs", "UPDATE library_files SET trashed_at = :old "
                           "WHERE trashed_at IS NOT NULL"),
              ("toft docs gc",), note=True),
        Plant("LIBRARY_FILE_UNLISTED", library_files, (DOCS,)),
        Plant("LIBRARY_FILE_UNREGISTERED", lambda at: None, (DOCS,)),
        Plant("LIBRARY_FILE_CHANGED", lambda at: None, (DOCS,)),
    ),
    "query: a file": (
        Plant("QUERY_CORRUPT", changed_query,
              ("toft query save {query_name} --file FILE --engine {engine}",), ("FILE", "{copy}")),
    ),
    "runtimes: not needed": (
        Plant("RUNTIME_HALF_REMOVED",
              runtime_like("half", status="broken", last_error_code="REMOVING"),
              ("toft runtimes remove half",)),
        Plant("RUNTIME_EXPIRED", runtime_like("old", expires_at=LONG_AGO), ("toft runtimes gc",)),
        Plant("RUNTIME_UNUSED", runtime_like("auto-1", made_by="auto", last_used_at=LONG_AGO),
              ("toft runtimes gc",)),
    ),
    "runtimes: older": (
        Plant("RUNTIME_STALE",
              rows("runtimes", "UPDATE runtimes SET toft_version = '0.0.1' WHERE name = 'dev'"),
              ("toft runtimes reset dev",)),
    ),
    "vault: its values": (
        Plant("PROFILE_CONNECTOR_INVALID", refused_value,
              ("toft vault edit app --connector KEY=VALUE",), ("KEY=VALUE", "greting=null")),
    ),
    "vault: its settings": (
        Plant("SETTINGS_INVALID",
              rows("vault", "UPDATE profiles SET settings = json_set(settings, '$.usr', 'x', "
                            "'$.zone', 7) WHERE name = 'app'"),
              ("toft vault edit app --settings usr=null --settings zone=null",)),
    ),
    "vault: a setting of another kind": (
        Plant("SETTINGS_INVALID",
              rows("vault", "UPDATE profiles SET settings = json_set(settings, '$.path', 2026) "
                            "WHERE name = 'app'"),
              ("toft vault edit app --settings path=VALUE",), ("VALUE", "C:/data/app.db")),
    ),
    "vault: its artifact": (
        Plant("PROFILE_ARTIFACT_MISSING",
              rows("artifacts", "DELETE FROM artifacts WHERE name = 'app'"),
              ("toft vault archive app", "toft vault add app --platform sqlite"),
              # a terminal asks for the file then (`tests/unit/vault/test_asks.py`)
              instead=("--platform sqlite", "--platform sqlite --settings path=C:/data/app.db"),
              then=("NAMES_LEFT",)),
    ),
    "work: initiatives": (
        Plant("INITIATIVE_UNFINISHED", rows("artifacts", artifact_like("initiative", "half")),
              (WORK,)),
        Plant("INITIATIVE_UNREGISTERED",
              rows("artifacts", "DELETE FROM artifacts WHERE id = :initiative"), (WORK,)),
    ),
    "artifacts": (
        Plant("ARTIFACT_MISSING", rows("artifacts", "DELETE FROM artifacts WHERE name = 'raw'"),
              (ARTIFACTS,)),
        Plant("ARTIFACT_STALE",
              rows("artifacts", "UPDATE artifacts SET classification = 'public' "
                                "WHERE name = 'exports'"),
              (ARTIFACTS,)),
        Plant("ARTIFACT_INACTIVE",
              rows("artifacts", "UPDATE artifacts SET status = 'archived', "
                                "archived_because = 'gone' WHERE name = 'work/fx'"),
              (ARTIFACTS,)),
        Plant("ARTIFACT_ORPHANED",
              rows("artifacts", f"INSERT INTO artifacts ({_LIKE}) SELECT :new, type, module, "
                                "'gone', 'gone', made_in, '[]', 'active', 0, :old, :old, "
                                "shared_name FROM artifacts WHERE name = 'exports'"),
              ("toft artifacts set_status {new} archived",)),
        Plant("ARTIFACT_SUPERSEDER_GONE",
              rows("artifacts", "UPDATE artifacts SET status = 'superseded', "
                                "superseded_by = :new WHERE id = :decision"),
              (ARTIFACTS,)),
        Plant("ARTIFACT_LINKS_BROKEN",
              rows("artifacts", "UPDATE links SET target = :new WHERE id = :link"),
              ("toft artifacts unlink {link}",)),
        Plant("SEARCH_INDEX_STALE",
              rows("artifacts", "DELETE FROM artifacts_words_data"),
              (ARTIFACTS,)),
        Plant("CATALOG_OUTDATED", outdated("artifacts"),
              ("toft --tenant personal artifacts doctor",)),
    ),
    "backup": (
        Plant("BACKUP_LEFTOVER", left_backup, ("toft backup prune",)),
    ),
    "dataset": (
        Plant("CONTRACT_ORPHAN",
              rows("dataset", "INSERT INTO entries (lake_id, folder, note, updated_at) SELECT "
                              "lake_id, 'never', 'A note.', :old FROM entries"),
              ("toft dataset doctor --repair",)),
    ),
    "db": (
        Plant("NAMES_LEFT", rows("db", "UPDATE lists SET profile = :new"),
              ("toft db doctor --repair",)),
    ),
    "docs": (
        Plant("DOCUMENT_UNFINISHED", rows("artifacts", artifact_like("ticked", "half")), (DOCS,)),
        Plant("DOCUMENT_UNREGISTERED",
              rows("artifacts", "DELETE FROM artifacts WHERE id = :decision"), (DOCS,)),
        Plant("DOCUMENT_DAMAGED",
              rows("docs", "UPDATE documents SET fields = 'x' WHERE id = :asked"), (DOCS,)),
        Plant("DOCUMENT_TRASH_STALE",
              rows("artifacts", "UPDATE artifacts SET status = 'active' "
                                "WHERE id = :deleted_document"), (DOCS,)),
        Plant("DOCUMENT_MENTIONS_STALE",
              rows("docs", "INSERT INTO mentions (document_id, target, name_key) "
                           "VALUES (:ticked, :document, 'x')"), (DOCS,)),
        Plant("SEARCH_INDEX_STALE",
              rows("docs", "INSERT INTO documents_words (documents_words) VALUES ('delete-all')"),
              (DOCS,)),
        Plant("LIBRARY_FILE_UNFINISHED",
              rows("artifacts", artifact_like("missing_file", "half a file")), (DOCS,)),
        Plant("LIBRARY_FILE_TRASH_STALE",
              rows("artifacts", "UPDATE artifacts SET status = 'active' "
                                "WHERE id = :deleted_file"), (DOCS,)),
        Plant("LIBRARY_FILE_MISSING", missing_file,
              ("toft docs library-put-back {missing_file} FILE",), ("FILE", "{copy}")),
        Plant("CATALOG_OUTDATED", outdated("docs"), ("toft --tenant personal docs list",)),
    ),
    "lookups": (
        Plant("SEARCH_INDEX_STALE",
              rows("lookups", "DELETE FROM lookups_words_data"),
              ("toft lookups doctor --repair",)),
        Plant("CATALOG_OUTDATED", outdated("lookups"),
              ("toft --tenant personal lookups doctor",)),
    ),
    "parcel": (
        Plant("PARCEL_HALF_WRITTEN", half_parcel, ("toft parcel doctor --repair",)),
        Plant("PARCEL_HALF_TAKEN",
              rows("parcel", "INSERT INTO takes VALUES (:new, :new, :old, 'begun')"),
              ("toft parcel doctor --repair",)),
    ),
    "query": (
        Plant("REVISION_NOT_LISTED", next_revision, (QUERY,)),
        Plant("SEARCH_INDEX_STALE",
              rows("query", "DELETE FROM query_words_data"),
              (QUERY,)),
        Plant("CATALOG_OUTDATED", outdated("query"), ("toft --tenant personal query list",)),
        Plant("VALUES_LEFT",
              rows("query", "INSERT INTO queries (id, engine, latest, created_at, updated_at) "
                   "VALUES (:new, 'sqlite', 1, :old, :old)",
                   "INSERT INTO binds (query_id, key, place, name, never_kept, value) "
                   "VALUES (:new, 'day', 0, 'day', 0, '1')"),
              (QUERY,)),
    ),
    "runtimes": (
        Plant("RUNTIME_BROKEN",
              rows("runtimes", "UPDATE runtimes SET status = 'broken', "
                               "last_error_code = 'ENV_BUILD_FAILED' WHERE name = 'dev'"),
              ("toft runtimes reset dev",)),
    ),
    "pipeline": (
        Plant("PIPELINE_CANT_RUN", pipeline_of_a_query,
              ("toft artifacts set_status {put_by} active",)),
    ),
    "runs": (
        Plant("RUNS_INTERRUPTED",
              rows("runs", "UPDATE runs SET status = 'running', finished_at = NULL, pid = 4000000, "
                           "result_json = NULL, session_id = :new WHERE id = :run"), (RUNS,)),
        Plant("RUNS_LOG_ORPHANED",
              rows("runs", "INSERT INTO logs VALUES (:new, 'a line', 6, 0, :old)"), (RUNS,)),
        Plant("RUNS_INDEX_STALE",
              rows("runs", "INSERT INTO touched VALUES (:new, :old, :failed)"), (RUNS,)),
        Plant("CATALOG_OUTDATED", outdated("runs"), ("toft --tenant personal runs presets",)),
    ),
    "runs: a large one": (
        Plant("RUNS_HISTORY_LARGE", large_history, ("toft runs gc",)),
    ),
    "schedule": (
        Plant("CATALOG_OUTDATED", outdated("schedule"), ("toft --tenant personal schedule list",)),
        Plant("ENTRY_UNFINISHED", rows("artifacts", artifact_like("meeting", "half an entry")),
              ("toft artifacts set-status {new} archived",)),
        Plant("ENTRY_UNREGISTERED",
              rows("artifacts", "DELETE FROM artifacts WHERE id = :entry"), (SCHEDULE,)),
        Plant("ENTRY_DAMAGED",
              rows("schedule", "UPDATE entries SET repeat = 'x' WHERE id = :meeting"),
              (SCHEDULE, "toft schedule update {meeting} --repeat weekly")),
    ),
    "storage": (
        Plant("LAKE_TOML_DRIFT", unlink("sales/lake.toml"),
              ("toft storage mark sales --alias sales",)),
        Plant("PROJECT_TEMPLATE_GAPS", without_ruff,
              ("toft storage project_update work/fx",)),
    ),
    "storage: a scope's folder": (
        Plant("SCOPE_FOLDER_MISSING", lambda at: shutil.rmtree(files(at) / "exports"),
              ("toft storage trash exports",)),
    ),
    "vault": (
        Plant("SECRET_UNAVAILABLE", lost_secret,
              ("toft vault edit crm --secret -",)),
    ),
    "work": (
        Plant("TASK_UNFINISHED", rows("artifacts", artifact_like("todo", "half a task")), (WORK,)),
        Plant("TASK_UNREGISTERED",
              rows("artifacts", "DELETE FROM artifacts WHERE id = :task"), (WORK,)),
        Plant("TASK_DAMAGED", rows("work", "UPDATE tasks SET repeat = 'x' WHERE id = :todo"),
              (WORK, "toft work update {todo} --repeat weekly")),
        Plant("CATALOG_OUTDATED", outdated("work"), ("toft --tenant personal work list",)),
    ),
}  # fmt: skip


type Found = dict[str, list[tuple[str, str]]]


def look(at: Place, capsys: Any) -> tuple[int, Found, Found]:
    """`toft doctor`: its exit code, and by the doctor what it finds and what it notes, each as its
    code and its hint."""
    capsys.readouterr()  # what planting them said
    code, out, err = at.toft("--tenant", "acme", "doctor", capsys=capsys)
    assert not err, err
    found: Found = {}
    noted: Found = {}
    its, module = found, ""
    for line in out.splitlines():
        if named := re.match(r"(\w+)\.doctor: (\w+)$", line):
            module = named[1]
        elif told := re.match(r"  (warning|error|note) ([A-Z_]+): ", line):
            its = noted if told[1] == "note" else found
            its.setdefault(module, []).append((told[2], ""))
        elif line.startswith("  hint: ") and its[module][-1][1] == "":
            its[module][-1] = (its[module][-1][0], line.removeprefix("  hint: "))
    return code, found, noted


@pytest.fixture
def well(place, monkeypatch) -> Place:
    """A level that `toft doctor` finds nothing in, with its own runtimes module."""
    at = place("runtimes.doctor")
    monkeypatch.setattr("toft.cli.prompts._hidden", lambda label: "a new secret")
    back = {"file": at.ids["missing_file"], "path": str(at.folder / "missing.txt")}
    at.call("docs.library_put_back", **back).raise_for_error()
    # its pipeline `daily` stands for one that fails: it reads a lake that is not there
    step = {"op": "lake", "args": {"table": "sales.orders"}}
    kept = {"op": "write", "inputs": ["s1"], "args": {"table": "sales.daily"}}
    document = {"schema_version": 1, "name": "daily", "steps": [step, kept]}
    at.call("pipeline.save", document=document).raise_for_error()
    return at


def words_of(command: str) -> list[str]:
    """What a command says, whichever way it is spelled: the console names its level in each, and
    has the flags first."""
    words = re.split(r"[\s='\"]+", command.replace("_", "-"))
    return sorted(word for word in words if word not in ("--tenant", "acme", ""))


@pytest.mark.parametrize("which", PLANTS)
def test_what_it_finds_is_mended_by_the_command_it_names(which, well, capsys):
    module, at = which.partition(":")[0], well
    assert look(at, capsys)[:2] == (0, {})
    given = {**at.ids}
    for plant in PLANTS[which]:
        given |= plant.plant(at) or {}
        given[f"new {plant.code}"] = given.get("new", "")
    code, found, noted = look(at, capsys)
    noted_here, found_here = dict(noted.get(module, [])), dict(found.get(module, []))
    notes = {plant.code for plant in PLANTS[which] if plant.note}
    findings = {plant.code for plant in PLANTS[which]} - notes
    assert notes <= noted_here.keys() and findings <= found_here.keys(), (found, noted)
    assert code == (5 if findings else 0) and bool(found) == bool(findings), found
    hints = noted_here | found_here
    # a repair says what only a person can mend, and exits 5 while it is there: so that goes first
    for plant in sorted(PLANTS[which], key=lambda one: "--repair" in one.mends[0]):
        its = given | {"new": given[f"new {plant.code}"]}
        for mend in plant.mends:
            command = mend.format(**its)
            said = hints[plant.code]
            if "--tenant" not in command:  # then it is the level that was looked at
                command = command.replace("toft ", "toft --tenant acme ", 1)
            assert command in said
            on_a_screen = said.replace("toft --tenant acme ", "toft ")  # which names the level
            offered = fixes_in(on_a_screen, operations(), "acme", None)
            assert words_of(command) in [words_of(str(fix.command)) for fix in offered], offered
            typed = command.replace(plant.instead[0], plant.instead[1].format(**its), 1)
            words = shlex.split(typed.replace("\\", "/"))[1:]
            ended, out, err = at.toft(*words, capsys=capsys, tty=True)
            assert ended == 0, (command, out, err)
    code, found, noted = look(at, capsys)
    then = [one for plant in PLANTS[which] for one in plant.then]
    assert [one for ones in found.values() for one, _ in ones] == then
    assert code == (5 if then else 0)
    assert not {one for one, _ in noted.get(module, [])} & {plant.code for plant in PLANTS[which]}


BY_HAND = "its hint is something to do by hand, in a folder or in another program"
NOTE = "a note: nothing is wrong, and toft doctor exits 0 with it"
BY_ITSELF = "it goes when the session ends: its hint says so"
DEEP = "only toft dataset doctor --deep opens the tables, in a runtime"
NO_FINDING = "an error's code that the doctor asks for, and none of its own"
# each other code that a doctor has: why no command of it is typed here, and the test that plants it
STORAGE, DATASET = "tests/unit/storage/test_doctor.py", "plugins/dataset/tests/test_doctor.py"
NOT_TYPED = {
    "artifacts": {"LEVEL_MISSING": (BY_HAND, "tests/unit/console/test_levels.py")},
    "backup": {"BACKUP_SAME_DISK": (BY_HAND, "plugins/backup/tests/test_old.py")},
    "dataset": {
        **dict.fromkeys(("ALIAS_ORPHAN_AMBIGUOUS", "CONTRACT_TARGET_GONE", "DOCTOR_LIST_CUT",
                         "REPAIR_FAILED"),
                        ("it is yours to say which, by the names in its hint", DATASET)),
        **dict.fromkeys(("BAD_TABLE_NAME", "LAKE_UNREADABLE", "STRAY_ENTRY"), (BY_HAND, DATASET)),
        "LOCKS_BLOCKED": (BY_HAND, "plugins/dataset/tests/test_table_locks.py"),
        **dict.fromkeys(("BAD_TABLE", "INSPECT_FAILED", "INSPECT_SKIPPED"), (DEEP, DATASET)),
        "DAY_OUT_OF_RANGE": (DEEP, "plugins/dataset/tests/test_far_days.py"),
        **dict.fromkeys(("PATH_OUTSIDE_SCOPE", "PATH_TOO_LONG", "RUNTIME_NOT_BUILT",
                         "SPAWN_FAILED", "TABLE_IS_LINK"), (NO_FINDING, None)),
        "TABLES_NOT_OPENED": (NOTE, DATASET),
    },
    "docs": {
        "DOCUMENT_RENAME_UNFINISHED": ("a rename that was stopped, its repair with it",
                                       "plugins/docs/tests/test_rename.py"),
        "DOCUMENT_TEXT_UNSAVED": (BY_HAND, "plugins/docs/tests/test_edit.py"),
        "DOCUMENT_UNREADABLE": ("a damaged page of the file: a backup has it",
                                "plugins/docs/tests/test_mentions.py"),
        "START_UNFINISHED": ("a start that was stopped, its repair with it",
                             "plugins/docs/tests/test_start_stopped.py"),
        "START_LEFT": ("what its repair says of a start that it ended: no finding of its own",
                       "plugins/docs/tests/test_start_stopped.py"),
        "TEMPLATE_UNFINISHED": ("a save that was stopped, its repair with it",
                                "plugins/docs/tests/test_own_templates.py"),
    },
    "lookups": {"LEVEL_MISSING": (BY_HAND, "tests/unit/console/test_levels.py")},
    "parcel": {"HALF_FILE_NOT_SEEN": (NOTE, "plugins/parcel/tests/test_doctor.py")},
    "notebook": {
        "NOTEBOOK_IN_ARCHIVED_TENANT": ("a JupyterLab that runs: its command is typed there",
                                        "tests/unit/notebook/test_doctor.py"),
        "PACKAGE_DRIFT": (BY_HAND, "tests/unit/notebook/test_doctor.py"),
        "NOT_A_CHECKOUT": (NOTE, "tests/unit/notebook/test_doctor.py"),
        "VSCODE_NOT_INSTALLED": (NOTE, "tests/unit/notebook/test_doctor.py"),
    },
    "pipeline": {
        "FILE_NOT_FOUND": (NO_FINDING, None),
        "PIPELINE_FIELDS_IGNORED": (BY_HAND, "plugins/pipeline/tests/test_doctor.py"),
    },
    "query": {"DRAFT_LEFT": (NOTE, "plugins/query/tests/test_doctor.py")},
    "runs": {"RUN_GOES_ON": (NOTE, "tests/unit/runs/test_doctor.py")},
    "runtimes": {
        "RUNTIMES_NOT_STARTED": (NOTE, "tests/unit/runtimes/test_doctor.py"),
        "RUNTIME_DAMAGED": ("a venv with its packages", "tests/unit/runtimes/test_doctor.py"),
        "RUNTIME_UNPINNED": ("a package from the network", "tests/unit/runtimes/test_doctor.py"),
        "STORE_LARGE": ("2 GiB of packages", "tests/unit/runtimes/test_doctor.py"),
        "UNEXPECTED_ERROR": (NO_FINDING, None),
    },
    "schedule": {"ZONE_UNKNOWN": (BY_HAND, "plugins/schedule/tests/test_doctor.py")},
    "sessions": dict.fromkeys(("SESSION_FINISHED", "SESSION_IDLE", "SESSION_WOULD_FINISH"),
                              (NOTE, "tests/unit/sessions/test_finish.py")),
    "storage": {
        "ENV_FILE_IN_GIT": ("git's own words, which no form takes, then a secret to change",
                            "tests/unit/storage/test_env_files.py"),
        "TEMP_BACKLOG": (BY_ITSELF, STORAGE),
        "LAKE_FOLDER_MOVED": ("a folder to move back: " + BY_HAND, STORAGE),
        **dict.fromkeys(("LAKE_TOML_LINKED", "TEMP_LINKED", "PATH_OUTSIDE_SCOPE"),
                        ("a link that leads elsewhere: " + BY_HAND, STORAGE)),
        "TEMP_READ_ONLY_LINK": (BY_HAND, "tests/unit/storage/test_temp.py"),
        "TEMP_DISCARD_FAILED": (BY_HAND, "tests/unit/storage/test_temp.py"),
        **dict.fromkeys(("TEMP_ACCESS_DENIED", "TEMP_BAD_NAME", "TEMP_BUSY",
                         "TEMP_LEFTOVER", "TEMP_NOT_REMOVED"), (BY_HAND, STORAGE)),
    },
    "toolkit": {
        "KIT_EXTRAS_STALE": ("a script of the checkout", "plugins/toolkit/tests/test_catalog.py"),
        "NOT_REACHED": ("a kit's network, for a script to test: no finding of toft doctor's",
                        "plugins/toolkit/tests/test_catalog.py"),
        "GIT_MISSING": (NOTE, "plugins/toolkit/tests/test_catalog.py"),
    },
    "vault": {
        "NO_SECRET": (NOTE, "tests/unit/vault/test_doctor.py"),
        "SECRET_STORE_UNUSABLE": (BY_HAND, "tests/unit/vault/test_doctor.py"),
    },
}  # fmt: skip
CODE = re.compile(r"[A-Z]+(_[A-Z]+)+")


def said(node: ast.AST, names: Mapping[str, Any]) -> Iterator[str]:
    """The codes that a piece of source has, but for those it raises, or asks an error for."""
    apart: set[int] = set()
    for one in ast.walk(node):
        raises = isinstance(one, ast.Call) and getattr(one.func, "id", "") == "HandlerError"
        if raises or isinstance(one, ast.Compare):
            apart |= {id(part) for part in ast.walk(one)}
    for one in ast.walk(node):
        word = one.value if isinstance(one, ast.Constant) else None
        if isinstance(one, ast.Name):
            word = names.get(one.id)
        if id(one) not in apart and isinstance(word, str) and CODE.fullmatch(word):
            yield str(word)


def codes_of(doctor: type[Handler]) -> set[str]:
    """What `doctor` can find: the codes in its help, which has those that it passes on too, in its
    class, in its module's files that are named after a doctor or its problems, and in each
    `Finding` and `DoctorNote` that is made elsewhere there."""
    its = Path(inspect.getfile(doctor))
    package = its.parent
    while package.parent.name not in ("src", "toft"):
        package = package.parent
    found = {code[0] for code in re.finditer(rf"\b{CODE.pattern}\b", doctor.__doc__ or "")}
    for file in package.rglob("*.py"):
        inside = file.relative_to(package)
        if "types" in inside.parts:
            continue
        loaded = (m for m in list(sys.modules.values()) if getattr(m, "__file__", None))
        names = next((vars(m) for m in loaded if Path(str(m.__file__)) == file), {})
        tree = ast.parse(file.read_text("utf-8"))
        if "doctor" in inside.as_posix() or "problems" in inside.name:
            found |= set(said(tree, names))
        for one in ast.walk(tree):
            if isinstance(one, ast.ClassDef) and file == its and one.name == doctor.__name__:
                found |= set(said(one, names))
            elif isinstance(one, ast.Call) and getattr(one.func, "id", "") in FINDINGS:
                given = [*one.args[:2], *(k.value for k in one.keywords if k.arg == "code")]
                found |= {code for part in given for code in said(part, names)}
    return found


FINDINGS = ("Finding", "DoctorNote")


@pytest.mark.parametrize("doctor", [h for m in MODULES for h in m.handlers if is_doctor(h)],
                         ids=lambda doctor: doctor.module)  # fmt: skip
def test_each_code_of_a_doctor_is_planted_here_or_says_why_not(doctor):
    """A new finding goes into PLANTS, with the command that its hint names; or into NOT_TYPED."""
    planted = {p.code for which, plants in PLANTS.items() for p in plants
               if which.partition(":")[0] == doctor.module}  # fmt: skip
    not_typed = NOT_TYPED.get(doctor.module, {})
    assert codes_of(doctor) - planted == not_typed.keys()
    for code, (_, file) in not_typed.items():
        assert file is None or code in (ROOT / file).read_text("utf-8"), file


def test_a_toolkit_without_its_package_is_found_with_what_a_person_does_by_hand(
    well, monkeypatch, capsys
):
    """No command of toft's mends it, so it has no plant. The notebook's own finding is seen so in
    tests/unit/notebook/test_doctor.py, and the doctor of sessions only ever has notes."""
    monkeypatch.setitem(sys.modules, "toft_kit", None)
    monkeypatch.setitem(sys.modules, "toft_kit.api", None)
    code, found, _ = look(well, capsys)
    ((missing, hint),) = found["toolkit"]
    assert (code, found.keys(), missing) == (5, {"toolkit"}, "TOOLKIT_MISSING")
    assert "uv sync" in hint
