"""A database call made again (`runs.rerun`, a preset): its bind values, and a token in its SQL,
are kept nowhere and asked for again; a call that runs as a job is made again as one."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from toft.core.tenant import toft_home
from toft.testing import failed, finish_left_jobs, killed_mid_job, ok

from .test_no_leak import run_rows, text_of

BOUND = "bound-9c2e-value"
NOTED = "SELECT id FROM orders WHERE note = :note"


def kept(value: str) -> list[str]:
    """The files under TOFT_HOME that hold `value` (the session's lock can't be read)."""
    files = [p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock"]
    assert files
    return [p.name for p in files if value.encode() in p.read_bytes()]


@pytest.fixture
def orders(app_db) -> Path:
    with sqlite3.connect(app_db) as conn:
        conn.executemany("INSERT INTO orders (id, note) VALUES (?, ?)", [(1, BOUND), (2, "b")])
    conn.close()
    return app_db


def test_bind_values_are_given_again_and_kept_nowhere(s, local, orders, capfd):
    call = {"profile": local, "sql": NOTED}
    first = ok(s.dispatch("db.fetch_all", **call, binds={"note": BOUND}))
    missing = s.dispatch("runs.rerun", run_id=first.run_id)
    assert "`binds` (bind values" in failed(missing, "MISSING_PARAMS").message
    again = ok(s.dispatch("runs.rerun", run_id=first.run_id, params={"binds": {"note": BOUND}}))
    assert again.value.column("id").to_pylist() == [1]
    assert again.report["rerun_of"] == first.run_id
    shown = ok(s.dispatch("runs.show", run_id=again.report["new_run"])).report
    assert (shown["operation"], shown["parent_run_id"]) == ("db.fetch_all", None)
    assert shown["rerun_of"] == first.run_id and shown["params"]["binds"] == "<redacted>"

    given = {**call, "binds": {"note": BOUND}}
    saved = ok(s.dispatch("runs.preset_save", name="noted", operation="db.fetch_all", params=given))
    assert saved.report["asks_for"] == ["binds"]
    failed(s.dispatch("runs.preset_run", name="noted"), "MISSING_PARAMS")
    ran = ok(s.dispatch("runs.preset_run", name="noted", params={"binds": {"note": "b"}}))
    assert ran.value.column("id").to_pylist() == [2]
    told = "".join(map(text_of, (first, missing, again, saved, ran)))
    told += run_rows(s) + "".join(capfd.readouterr())
    assert BOUND not in told and kept(BOUND) == []


def test_sql_a_token_was_taken_out_of_is_not_run_as_it_was_kept(s, local, orders):
    token = "ghp_" + "a1B2" * 9
    sql = f"SELECT id FROM orders WHERE note <> '{token}'"
    first = ok(s.dispatch("db.fetch_all", profile=local, sql=sql))
    missing = s.dispatch("runs.rerun", run_id=first.run_id)
    assert "`sql` (run history took out" in failed(missing, "MISSING_PARAMS").message
    marked = ok(s.dispatch("runs.show", run_id=first.run_id)).report["params"]["sql"]
    failed(s.dispatch("runs.rerun", run_id=first.run_id, params={"sql": marked}), "MISSING_PARAMS")
    ok(s.dispatch("runs.rerun", run_id=first.run_id, params={"sql": sql}))
    assert kept(token) == []


def test_a_download_whose_kernel_was_killed_is_made_again(s, local, orders):
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    first = killed_mid_job(
        s, "db.download", profile=local, sql="SELECT id FROM orders", format="csv",
        to_scope="exports", to_name="orders_{date}.csv", if_exists="overwrite",
    )  # fmt: skip
    finish_left_jobs(s)
    written = toft_home() / f"tenants/t/files/exports/orders_{time.strftime('%Y-%m-%d')}.csv"
    written.unlink()
    # its files would be replaced: it asks first, as the operation does
    failed(s.dispatch("runs.rerun", run_id=first), "CONFIRM_REQUIRED")
    assert not written.exists()
    ok(s.dispatch("runs.rerun", run_id=first, confirm=True))
    assert written.read_bytes() == b'"id"\n1\n2\n'
