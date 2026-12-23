"""What each catalog takes over from today's when a restore puts a backup's copy in its place
(`Catalog.carry_over`): the rows about `temp/` and about processes, which a restore leaves as
they are."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.runs.catalog import RunCatalog, status_of
from toft.sessions.catalog import SessionsCatalog
from toft.storage.catalog import StorageCatalog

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
        "'', 's', 'f', '{}', 0, 1, 'x', NULL, 1, 'x', 'running', ?, NULL, 0)",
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


def test_a_job_of_the_backup_never_runs_on(tmp_path):
    """On another machine, say: there is no sessions catalog, and its pid means nothing."""
    with sessions(tmp_path / "then.sqlite", "open", job="job-then") as then:
        then.carry_over(None)
        assert then.running_jobs() == [] and ids(then, "sessions", "token") == ["both"]


def runs(path: Path, *rows: tuple[str, str, int]) -> RunCatalog:
    catalog = RunCatalog(path)
    for run_id, status, pid in rows:
        catalog.execute(
            "INSERT INTO runs (id, operation, module, safety_tier, level, status, pid, "
            "started_at, params_json) VALUES (?, 'backup.create', 'backup', 'S1', 'tenant', "
            "?, ?, ?, '{}')",
            (run_id, status, pid, AT),
        )
    return catalog


@pytest.mark.parametrize("pid", [GONE, os.getpid()], ids=["its process gone", "still there"])
def test_a_run_the_backup_caught_running_is_cut_short(tmp_path, pid):
    """The backup's own run, always: a console that made it may run still, with that pid."""
    then = runs(tmp_path / "then.sqlite", ("create", "running", pid), ("done", "success", pid))
    now = runs(tmp_path / "now.sqlite", ("create", "success", pid))
    with then, now:
        then.carry_over(now)
        cut, done = then.query("SELECT * FROM runs ORDER BY id", row=_row)
        assert (status_of(cut), status_of(done)) == ("interrupted", "success")
        assert "still running when the backup" in cut.result_json


def test_this_process_s_runs_go_on_in_the_new_history(tmp_path):
    then = runs(tmp_path / "then.sqlite")
    now = runs(
        tmp_path / "now.sqlite",
        ("restore", "running", os.getpid()),
        ("gone", "running", GONE),
        ("since", "success", os.getpid()),
    )
    with then, now:
        then.carry_over(now)
        assert ids(then, "runs", "id") == ["restore"]


def _row(**columns):
    from toft.runs.catalog import RunRow

    return RunRow(**columns)
