"""A job that has ended and waits for a session of its environment: what it made is in its temp
scope alone, which no backup copies. So a backup says that it is not there, and no restore takes
the level away under it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.session import TenantCommands
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog
from toft.storage import temp
from toft.storage.catalog import StorageCatalog

from .conftest import PASSPHRASE, back_up, failed, level, ok, restore, session


@pytest.fixture(params=["its end not taken", "its end taken, and not told"])
def job(request, filled) -> JobRecord:
    """A job of the environment dev, its worker and its main gone, its files not in place. Its main
    may have been killed as it told of the end: the rest is still to be told."""
    tenant, dead, gone = TenantContext.at(toft_home(), "t"), new_id(), "a start long gone"
    with StorageCatalog.for_tenant(tenant) as catalog:
        made, scoped = temp.create(catalog, tenant, "a job", dead, "runtimes")
    scoped.joinpath("result.txt").write_text("what it made", encoding="utf-8")
    waits = JobRecord(
        ticket_id=new_id(),
        run_id=new_id(),
        operation="echo.crunch",
        session=dead,
        started_by=dead,
        tenant="t",
        environment="dev",
        runtime="default",
        installed="",
        temp_scope=made["scope"],
        temp_folder=made["path"],
        grants="{}",
        ends_with_main=False,
        pid=os.getpid(),
        process_started=gone,
        job_object=None,
        main_pid=os.getpid(),
        main_started=gone,
        status=JobStatus.RUNNING,
        started_at="2026-12-24T08:00:00+00:00",
    )
    with SessionsCatalog.for_tenant(tenant) as catalog:
        catalog.job_started(waits)
        if "not taken" in request.param:
            return waits
        taken = catalog.job_ended(waits.ticket_id, JobStatus.DONE)
    assert taken is not None
    return taken


def still_waits(job: JobRecord) -> bool:
    with SessionsCatalog.for_tenant(TenantContext.at(toft_home(), "t")) as catalog:
        (row,) = catalog.untold_jobs()
    return row == job and (Path(job.temp_folder) / "result.txt").exists()


def test_a_backup_names_the_job_whose_files_it_has_not(filled, job):
    for params in ({"dry_run": True}, {"passphrase": PASSPHRASE}):
        result = filled.dispatch("backup.create", **params)
        assert result.report["whole"] is False
        (warning,) = result.warnings
        assert warning.code == "BACKUP_LEFT_OUT"
        assert job.run_id in warning.message and "echo.crunch" in warning.message
        assert "environment dev" in warning.message and "session" in warning.hint
    assert result.status is Status.PARTIAL
    (listed,) = ok(filled.dispatch("backup.list"))["backups"]
    assert (listed["whole"], listed["left_out"]) == (False, 1)
    assert still_waits(job)


def test_no_restore_takes_the_level_away_under_it(filled, job):
    name = filled.dispatch("backup.create", passphrase=PASSPHRASE).report["name"]
    refused = failed(restore(filled, name, incomplete=True), "LEVEL_IN_USE")
    assert job.run_id in refused.message and "--environment" in refused.hint
    assert still_waits(job) and not (level() / "replaced").exists()
    would = restore(filled, name, dry_run=True)
    assert [w.code for w in would.warnings] == ["LEVEL_IN_USE", "BACKUP_LEFT_OUT"]


def test_an_archived_tenant_s_job_waits_and_no_backup_of_it_is_made(filled, job):
    filled.close()
    with TenantCommands() as tenants:
        assert tenants.dispatch("tenant.archive", name="t").ok
        with session() as s:
            failed(s.dispatch("backup.create", passphrase=PASSPHRASE), "TENANT_ARCHIVED")
        assert still_waits(job)
        ok(tenants.dispatch("tenant.unarchive", name="t"))
    with session() as s:
        assert s.dispatch("backup.create", passphrase=PASSPHRASE).status is Status.PARTIAL


def test_a_level_with_no_job_that_waits_is_whole(filled):
    name = back_up(filled)
    assert ok(filled.dispatch("backup.list"))["backups"][0]["whole"] is True
    ok(restore(filled, name))
