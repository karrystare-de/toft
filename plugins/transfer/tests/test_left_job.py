"""transfer.download in a job whose kernel was killed: the next session moves every file into
place, from what the job left (`toft.testing.killed_mid_job`)."""

from __future__ import annotations

from toft.core.tenant import toft_home
from toft.testing import finish_left_jobs, killed_mid_job


def test_the_next_session_moves_the_files_a_killed_kernel_s_download_left(s, server, bank, out):
    server.files = {"out/orders_1.csv": b"id\n1\n", "out/orders_2.csv": b"id\n2\n"}
    run_id = killed_mid_job(
        s, "transfer.download", profile=bank, dir="out", name="orders_*.csv", to_scope=out
    )
    exports = toft_home() / "tenants/t/files/exports"
    assert [p for p in exports.rglob("*") if p.is_file()] == []
    connected = len(server.steps("open"))
    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [(f["to_name"], f["action"]) for f in done["files"]] == [
        ("orders_1.csv", "written"),
        ("orders_2.csv", "written"),
    ]
    assert {p.name: p.read_bytes() for p in exports.iterdir()} == {
        "orders_1.csv": b"id\n1\n",
        "orders_2.csv": b"id\n2\n",
    }
    assert len(server.steps("open")) == connected  # the server was not asked again
    assert list(toft_home().rglob("temp/scopes/*")) == []
