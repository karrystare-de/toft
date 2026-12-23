"""A level backed up, changed and restored: it is as it was, its secrets too."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from hashlib import sha256

import pyarrow as pa

from .conftest import (
    PASSPHRASE,
    SECRET,
    back_up,
    failed,
    level,
    ok,
    place,
    restore,
    tree,
    write,
)


def test_the_level_is_as_it_was_its_secrets_back(filled, secrets):
    before, kept = tree(level() / "files"), dict(secrets.entries)
    profile = ok(filled.dispatch("vault.show", name="erp"))
    name = back_up(filled)
    # a catalog changed, a secret deleted, files made, changed and gone
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    ok(filled.dispatch("vault.archive", name="erp"))
    write("files/raw/one.txt", b"changed")
    write("files/raw/new.txt", b"new")
    (level() / "files/raw/deep/two.txt").unlink()
    assert secrets.entries == {}
    report = ok(restore(filled, name))
    assert (report["name"], report["secrets"], report["catalogs"] > 3) == (name, 1, True)
    assert tree(level() / "files") == before
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert ok(filled.dispatch("vault.show", name="erp")) == profile  # its ids too
    assert secrets.entries == kept and SECRET in kept.values()


def test_the_level_as_it_was_before_is_kept_and_restores_too(filled, secrets):
    name = back_up(filled)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    write("files/raw/new.txt", b"made since")
    aside = ok(restore(filled, name))["replaced_level"]
    listed = {b["name"]: b for b in ok(filled.dispatch("backup.list"))["backups"]}
    assert set(listed) == {name, aside}
    assert (listed[aside]["replaced"], listed[name]["replaced"]) == (True, False)
    secrets.entries.clear()
    ok(restore(filled, aside, PASSPHRASE))  # the secrets of that level have this passphrase
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "USD"
    assert (level() / "files/raw/new.txt").read_bytes() == b"made since"
    assert SECRET in secrets.entries.values()


def test_a_restore_is_in_the_history_it_brings_back(filled):
    name = back_up(filled)
    done = restore(filled, name)
    ok(done)
    runs = ok(filled.dispatch("runs.list", limit=50))["runs"]
    by_id = {r["run_id"]: r for r in runs}
    assert by_id[done.run_id]["status"] == "success"
    made = [r for r in runs if r["operation"] == "backup.create"]
    assert [r["status"] for r in made] == ["interrupted"]  # the backup caught itself running


def test_tasks_come_back_as_they_were_and_no_later_change_can_be_undone(filled):
    """One that repeats, its subtask, and the next one that is made when it is done."""

    def make(title: str, **more) -> str:
        return filled.dispatch("work.create", title=title, **more).raise_for_error().artifacts[0]

    def tasks() -> dict[str, dict]:
        """Each task, whole, by its id."""
        listed = ok(filled.dispatch("work.list", status="all"))["tasks"]
        return {t["id"]: ok(filled.dispatch("work.show", task=t["id"])) for t in listed}

    task = make("Load raw", due="2027-01-04", repeat="weekly", description="from the mail")
    subtask = make("Ask for it", parent=task)
    noted = filled.dispatch("work.update", task=subtask, description="by phone").raise_for_error()
    before = tasks()
    name = back_up(filled)
    done = filled.dispatch("work.set_status", status="done", tasks=[task]).raise_for_error()
    ok(filled.dispatch("work.update", task=subtask, title="Asked"))
    later = make("Made later")
    assert len(tasks()) == 3  # the next one, and the one made later
    ok(restore(filled, name))
    assert tasks() == before and task in before and later not in before
    for run in (noted, done):  # one the backup knew, and one of the level as it was
        failed(filled.dispatch("work.undo", run_id=run.run_id), "CHANGE_NOT_FOUND")
    assert filled.dispatch("work.doctor").warnings == ()
    # and it goes on from there: done once more, it makes its next one
    ok(filled.dispatch("work.set_status", status="done", tasks=[task]))
    assert len(tasks()) == 2


def test_a_backup_of_an_older_toft_is_brought_up_as_it_is_restored(filled):
    """Its run history has no index by operation, and its queries' revisions say nothing of what
    each changed: both came with the console's Queries screen."""
    query = {"name": "orders", "engine": "sqlite"}
    ok(filled.dispatch("query.save", sql="SELECT 1", **query))
    name = back_up(filled)
    ok(filled.dispatch("query.save", sql="SELECT 2", **query))
    older = {
        "runs": ["DROP INDEX runs_by_operation"],
        "query": [
            f"ALTER TABLE revisions DROP COLUMN {c}" for c in ("added", "removed", "changed")
        ],
    }
    manifest = json.loads((place() / name / "backup.json").read_bytes())
    versions = {}
    for catalog in manifest["catalogs"]:
        if (steps := older.get(catalog["name"])) is not None:
            versions[catalog["name"]] = catalog["version"]
            path = place() / name / "catalogs" / f"{catalog['name']}.sqlite"
            with closing(sqlite3.connect(path)) as con, con:
                for step in steps:
                    con.execute(step)
                con.execute(f"PRAGMA user_version = {catalog['version'] - 1}")
            catalog |= {
                "version": catalog["version"] - 1,
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
    (place() / name / "backup.json").write_text(json.dumps(manifest), "utf-8")
    ok(restore(filled, name))
    assert ok(filled.dispatch("query.show", name="orders"))["sql"] == "SELECT 1"
    saved = ok(filled.dispatch("query.save", sql="SELECT 1\nFROM t", **query))
    assert saved["rev"] == 2
    assert set(versions) == set(older)
    for catalog, version in versions.items():
        with closing(sqlite3.connect(level() / "catalogs" / f"{catalog}.sqlite")) as con:
            assert con.execute("PRAGMA user_version").fetchone() == (version,)
            if catalog == "runs":
                found = con.execute("SELECT name FROM sqlite_schema WHERE type = 'index'")
                assert ("runs_by_operation",) in found.fetchall()


def test_a_table_dropped_since_comes_out_of_the_trash_with_its_note_and_contract(s):
    """The trash is no part of a restore, so what other catalogs know of it isn't either."""
    rows = pa.table({"id": pa.array([1, 2], pa.int64())})
    none = pa.table({"id": pa.array([None], pa.int64())})
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    name = back_up(s)
    ok(s.dispatch("dataset.write", rows, table="sales.late"))
    ok(s.dispatch("dataset.annotate", table="sales.late", note="made late"))
    rules = [{"type": "not_null", "column": "id"}]
    ok(s.dispatch("dataset.contract", table="sales.late", rules=rules))
    trashed = ok(s.dispatch("dataset.drop", table="sales.late"))["trash_id"]
    ok(restore(s, name))
    ok(s.dispatch("dataset.restore", trash_id=trashed))
    shown = ok(s.dispatch("dataset.show", table="sales.late"))
    assert shown["note"] == "made late" and shown["contract"]
    refused = s.dispatch("dataset.write", none, table="sales.late", mode="append")
    assert not refused.ok, refused.report
