"""A pipeline that ran while its level was backed up: the backup has its run as `running`, in run
history and in the pipelines' own index, and a restore ends both as interrupted
(`PipelineCatalog.carry_over`)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.vault import portable

from .conftest import ok, real_session
from .running import Look, run
from .test_run_index import LAKE, past, write

PASSPHRASE = "a passphrase"


@pytest.fixture(autouse=True)
def _fast_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))


@pytest.fixture
def caught(lakes: Any) -> tuple[str, str]:
    """A backup made in the middle of a pipeline's run, and the run's id. The run ended well."""
    made: list[str] = []

    def back_up(folder: Path) -> None:
        with real_session() as other:
            made.append(ok(other.dispatch("backup.create", passphrase=PASSPHRASE))["name"])

    Look.act = back_up
    done = run(lakes, LAKE, write("sales.a"), ("look", {}), write("sales.b"))
    ok(done)
    lakes.close()
    return made[0], done.run_id


def index(run_id: str) -> tuple[str, str | None, str | None]:
    """The run's row in the pipelines' index: its status, its end and its error."""
    path = toft_home() / "tenants/t/catalogs/pipeline.sqlite"
    with closing(sqlite3.connect(path)) as con:
        return con.execute(
            "SELECT status, finished_at, error FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()


def test_a_run_the_backup_caught_is_interrupted_in_both_places(caught):
    name, run_id = caught
    assert index(run_id)[0] == "success"
    with real_session() as s:
        ok(s.dispatch("backup.restore", name=name, passphrase=PASSPHRASE))
        status, finished_at, error = index(run_id)
        assert status == "interrupted" and finished_at
        assert json.loads(error)["code"] == "INTERRUPTED"
        (kept,) = past(s)
        assert (kept["run_id"], kept["status"]) == (run_id, "interrupted")
        assert [w["table"] for w in kept["writes"]] == ["sales.a"]  # what it had done by then
        assert ok(s.dispatch("runs.show", run_id=run_id))["status"] == "interrupted"
        assert ok(s.dispatch("pipeline.list"))["pipelines"][0]["last_status"] == "interrupted"
        assert ok(s.dispatch("sessions.doctor")) is not None
        assert index(run_id) == (status, finished_at, error)  # ended once


def test_without_the_pipeline_plugin_its_index_goes_back_as_it_is_and_it_says_so(
    caught, monkeypatch
):
    name, run_id = caught
    left = tuple(m for m in modules.MODULES if m.name != "pipeline")
    monkeypatch.setattr(modules, "MODULES", left)
    with real_session() as s:
        result = s.dispatch("backup.restore", name=name, passphrase=PASSPHRASE)
        assert result.status is Status.SUCCESS
        (warning,) = result.warnings
        assert warning.code == "CATALOG_OF_NO_MODULE" and "pipeline" in warning.message
        assert "still ran" in warning.message
        assert index(run_id) == ("running", None, None)
        assert ok(s.dispatch("runs.show", run_id=run_id))["status"] == "interrupted"
