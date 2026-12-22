"""db.download in a job whose kernel was killed: the next session moves the file into place,
from what the job left (`toft.testing.killed_mid_job`)."""

from __future__ import annotations

import sqlite3

from toft.core.tenant import toft_home
from toft.testing import finish_left_jobs, killed_mid_job, ok


def test_the_next_session_moves_the_file_a_killed_kernel_s_download_left(s, local, app_db):
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    with sqlite3.connect(app_db) as conn:
        conn.execute("INSERT INTO orders (id, amount) VALUES (1, 1.5)")
    conn.close()
    run_id = killed_mid_job(
        s, "db.download", profile=local, sql="SELECT id FROM orders", format="csv",
        to_scope="exports", to_dir="db", to_name="orders.csv",
    )  # fmt: skip
    app_db.unlink()  # so nothing can be read from the database again
    written = toft_home() / "tenants/t/files/exports/db/orders.csv"
    assert not written.exists()
    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [(f["to_name"], f["action"]) for f in done["files"]] == [("orders.csv", "written")]
    assert written.read_bytes() == b'"id"\n1\n'
    assert list(toft_home().rglob("temp/scopes/*")) == []
