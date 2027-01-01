"""What each catalog takes over from today's when a restore puts a backup's copy in its place
(`Catalog.carry_over`): the rows about `temp/` and about processes, which a restore leaves as
they are."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.core import level_copy
from toft.core.processes import own_start
from toft.runs.catalog import RunCatalog, RunRow, status_of
from toft.sessions.catalog import SessionsCatalog
from toft.storage.catalog import StorageCatalog
from toft_dataset.catalog import DatasetCatalog, Key
from toft_work.catalog import Left, WorkCatalog

AT = "2026-12-20T08:05:00+00:00"
GONE = 2**22 + 1  # no process has this pid


def storage(path: Path, *, scope: str, temp: str, trash: str) -> StorageCatalog:
    catalog = StorageCatalog(path)
    for name, kind in ((scope, "folder"), (temp, "temp")):
        catalog.execute(
            "INSERT INTO scopes (id, name, kind, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (name, name, kind, AT, AT),
        )
    catalog.execute(
        "INSERT INTO trash (id, scope, kind, deleted_at) VALUES (?, 'raw', 'file', ?)", (trash, AT)
    )
    return catalog


def test_the_trash_and_the_temp_scopes_stay_today_s(tmp_path):
    then = storage(tmp_path / "then.sqlite", scope="old", temp="tmp-then", trash="t-then")
    now = storage(tmp_path / "now.sqlite", scope="new", temp="tmp-now", trash="t-now")
    with then, now:
        then.carry_over(now)
        assert [s.name for s in then.scopes()] == ["old"]  # the scopes are the backup's
        assert [t.name for t in then.temps()] == ["tmp-now"]
        assert [t.id for t in then.trash_items()] == ["t-now"]


def test_a_storage_catalog_with_none_before_it_stays_as_it_was(tmp_path):
    with storage(tmp_path / "then.sqlite", scope="old", temp="x", trash="t-then") as then:
        then.carry_over(None)
        assert [t.id for t in then.trash_items()] == ["t-then"]


def test_of_the_trash_and_the_temp_scopes_what_is_still_there_stays(tmp_path):
    """With no catalog of today's, a backup's rows about `temp/` are all there is to go by."""
    with storage(tmp_path / "then.sqlite", scope="old", temp="tmp-then", trash="t-then") as then:
        for there in ("trash/t-then", "scopes/tmp-then"):
            (tmp_path / "temp" / there).mkdir(parents=True)
        then.forget_gone(tmp_path / "temp")
        assert [t.id for t in then.trash_items()] == ["t-then"]
        assert [t.name for t in then.temps()] == ["tmp-then"]
        then.forget_gone(tmp_path / "another")
        assert then.trash_items() == [] and then.temps() == []
        assert [s.name for s in then.scopes()] == ["old"]


def test_the_note_of_a_dropped_table_goes_with_it(tmp_path):
    with DatasetCatalog(tmp_path / "then.sqlite") as then:
        for folder, trash_id in (("orders", None), ("there", "t-there"), ("gone", "t-gone")):
            then.execute(
                "INSERT INTO entries (lake_id, folder, note, rules_json, updated_at, trash_id) "
                "VALUES ('sales', ?, '', '[]', ?, ?)",
                (folder, AT, trash_id),
            )
        (tmp_path / "temp/trash/t-there").mkdir(parents=True)
        then.forget_gone(tmp_path / "temp")
        assert [stored.key.folder for stored in then.entries()] == ["orders", "there"]


def sessions(path: Path, status: str, *extra: str, job: str) -> SessionsCatalog:
    catalog = SessionsCatalog(path)
    for token in ("both", *extra):
        catalog.execute(
            "INSERT INTO sessions (token, tenant, pid, opened_at, expires_at, status) "
            "VALUES (?, 'acme', 1, ?, ?, ?)",
            (token, AT, AT, status),
        )
    catalog.execute(
        "INSERT INTO jobs VALUES (?, 'r', 'db.fetch_all', 'both', 'x', 'acme', NULL, 'default', "
        "'', 's', 'f', '{}', 0, 1, 'x', NULL, 1, 'x', 'done', ?, NULL, 0, 0)",
        (job, AT),
    )
    catalog.execute("INSERT INTO job_effects VALUES (?, 1, 'done')", (job,))
    return catalog


def ids(catalog, table: str, column: str) -> list[str]:
    return [r[column] for r in catalog.query(f"SELECT {column} FROM {table} ORDER BY 1")]


def test_today_s_sessions_and_jobs_stay_as_they_are(tmp_path):
    then = sessions(tmp_path / "then.sqlite", "open", "older", job="job-then")
    now = sessions(tmp_path / "now.sqlite", "closed", "mine", job="job-now")
    with then, now:
        then.carry_over(now)
        assert ids(then, "sessions", "token") == ["both", "mine", "older"]
        assert then.record("both").status == "closed"  # it was open when the backup was made
        assert (
            ids(then, "jobs", "ticket_id") == ids(then, "job_effects", "ticket_id") == ["job-now"]
        )
        # its end is still to be told, by whichever session comes next
        assert [job.ticket_id for job in then.untold_jobs()] == ["job-now"]


def test_a_job_of_the_backup_never_runs_on(tmp_path):
    """On another machine, say: there is no sessions catalog, and its pid means nothing."""
    with sessions(tmp_path / "then.sqlite", "open", job="job-then") as then:
        then.carry_over(None)
        assert then.untold_jobs() == [] and ids(then, "sessions", "token") == ["both"]


def runs(path: Path, *rows: tuple[str, str, int, str | None]) -> RunCatalog:
    catalog = RunCatalog(path)
    for run_id, status, pid, started in rows:
        catalog.execute(
            "INSERT INTO runs (id, operation, module, safety_tier, level, status, pid, "
            "process_started, started_at, params_json) VALUES (?, 'backup.create', 'backup', "
            "'S1', 'tenant', ?, ?, ?, ?, '{}')",
            (run_id, status, pid, started, AT),
        )
    return catalog


MINE = (os.getpid(), own_start())


@pytest.mark.parametrize("process", [(GONE, "then"), MINE], ids=["its process gone", "still there"])
def test_a_run_the_backup_caught_running_is_cut_short(tmp_path, process):
    """The backup's own run, always: a console that made it may run still, with that pid."""
    then = runs(tmp_path / "then.sqlite", ("create", "running", *process), ("ok", "success", *MINE))
    now = runs(tmp_path / "now.sqlite", ("create", "success", *process))
    with then, now:
        then.carry_over(now)
        cut, done = then.query("SELECT * FROM runs ORDER BY id", row=RunRow)
        assert (status_of(cut), status_of(done)) == ("interrupted", "success")
        assert "still running when the backup" in cut.result_json


def test_a_run_that_ended_with_its_session_keeps_that_end(tmp_path):
    with runs(tmp_path / "then.sqlite", ("cut", "running", GONE, "then")) as then:
        then.execute("UPDATE runs SET finished_at = ?, result_json = 'its own'", (AT,))
        then.carry_over(None)
        (run,) = then.query("SELECT * FROM runs", row=RunRow)
        assert (run.finished_at, run.result_json) == (AT, "its own")


def test_this_process_s_runs_go_on_in_the_new_history(tmp_path):
    """And no other's: an earlier process left a run `running` under the pid this one has now,
    in this toft or in one that kept no start."""
    pid, started = MINE
    then = runs(tmp_path / "then.sqlite")
    now = runs(
        tmp_path / "now.sqlite",
        ("restore", "running", pid, started),
        ("unknown", "running", pid, ""),  # its start could not be told
        ("reused", "running", pid, "an earlier process's start"),
        ("older", "running", pid, None),
        ("gone", "running", GONE, "then"),
        ("since", "success", pid, started),
    )
    with then, now:
        then.carry_over(now)
        assert ids(then, "runs", "id") == ["restore", "unknown"]


def test_a_backup_of_a_toft_that_kept_no_start_of_a_run_s_process(tmp_path):
    """Its history is migrated as it is restored; its running runs are cut short all the same,
    though a process with their pid runs."""

    class Before(RunCatalog):
        MIGRATIONS = RunCatalog.MIGRATIONS[:4]

    with Before(tmp_path / "stage/runs.sqlite") as old:
        old.execute(
            "INSERT INTO runs (id, operation, module, safety_tier, level, status, pid, "
            "started_at, params_json) VALUES ('old', 'backup.create', 'backup', 'S1', 'tenant', "
            "'running', ?, ?, '{}')",
            (os.getpid(), AT),
        )
    runs(tmp_path / "today/runs.sqlite", ("restore", "running", *MINE)).close()
    classes = {"runs": RunCatalog}
    level_copy.migrate_catalogs(tmp_path / "stage", classes)
    assert level_copy.carry_over(tmp_path / "stage", tmp_path / "today", classes) == []
    with RunCatalog(tmp_path / "stage/runs.sqlite") as stage:
        old, restore = stage.query("SELECT * FROM runs ORDER BY id", row=RunRow)
        assert (status_of(old), old.process_started) == ("interrupted", None)
        assert status_of(restore) == "running"


# -- a change that can be undone, and one that stopped halfway ----------------------------------


@pytest.mark.parametrize("cls", [ArtifactCatalog, WorkCatalog])
def test_no_change_made_before_a_restore_can_be_undone_after_it(tmp_path, cls):
    """What one replaced may be a secret typed by mistake, and is kept for an hour: no backup
    brings it back."""
    with cls(tmp_path / "then.sqlite") as then, cls(tmp_path / "now.sqlite") as now:
        for catalog, run in ((then, "run-then"), (now, "run-now")):
            columns = "run_id, operation, made_at, what"
            values = f"'{run}', 'x.change', '{AT}', '{{}}'"
            if cls is ArtifactCatalog:
                columns, values = f"{columns}, artifact", f"{values}, 'a'"
            catalog.execute(f"INSERT INTO changes ({columns}) VALUES ({values})")
        then.carry_over(now)
        assert ids(then, "changes", "run_id") == []
        assert ids(now, "changes", "run_id") == ["run-now"]  # the level as it was keeps its own
        now.carry_over(None)
        assert ids(now, "changes", "run_id") == []


def test_a_change_of_tasks_that_a_backup_caught_halfway_is_still_to_be_ended(tmp_path):
    """Its other half is in the artifacts catalog of the same moment; today's half-done one has
    its other half in the level as it was."""
    with (
        WorkCatalog(tmp_path / "then.sqlite") as then,
        WorkCatalog(tmp_path / "now.sqlite") as now,
    ):
        then.begin("run-then", AT, Left(making=["Made halfway"]))
        now.begin("run-now", AT, Left(making=["Today's"]))
        then.carry_over(now)
        assert [row.run_id for row in then.begun()] == ["run-then"]


# -- a table that lies in the trash ---------------------------------------------------------------


def entry(catalog: DatasetCatalog, folder: str, note: str, *, trash: str | None = None) -> None:
    catalog.set_note(Key("lake", folder), note, AT)
    if trash is not None:
        catalog.mark(Key("lake", folder), trash)


def notes(catalog: DatasetCatalog) -> dict[str, tuple[str | None, str | None]]:
    return {row.key.folder: (row.entry.note, row.trash_id) for row in catalog.entries()}


def test_the_notes_and_contracts_of_dropped_tables_are_today_s_as_the_trash_is(tmp_path):
    with (
        DatasetCatalog(tmp_path / "then.sqlite") as then,
        DatasetCatalog(tmp_path / "now.sqlite") as now,
    ):
        entry(then, "live", "of the backup")
        entry(then, "emptied", "gone from the trash since", trash="t-then")
        entry(then, "dropped", "live in the backup")
        entry(now, "live", "of today")
        entry(now, "dropped", "as it was dropped", trash="t-1")
        entry(now, "late", "made and dropped since", trash="t-2")
        then.carry_over(now)
        assert notes(then) == {
            "live": ("of the backup", None),
            # a live table's own stay its own, though one of its name lies in the trash
            "dropped": ("live in the backup", None),
            "late": ("made and dropped since", "t-2"),
        }


def test_dropped_tables_stay_when_today_s_catalog_can_t_be_read(tmp_path):
    with DatasetCatalog(tmp_path / "then.sqlite") as then:
        entry(then, "dropped", "noted", trash="t-then")
        then.carry_over(None)
        assert notes(then) == {"dropped": ("noted", "t-then")}
