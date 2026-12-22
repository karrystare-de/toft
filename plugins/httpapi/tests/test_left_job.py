"""httpapi.download in a job whose kernel was killed: the next session moves the file into
place, from what the job left (`toft.testing.killed_mid_job`)."""

from __future__ import annotations

from toft.core.tenant import toft_home
from toft.testing import finish_left_jobs, killed_mid_job, ok

from .fakes import answer


def test_the_next_session_moves_the_file_a_killed_kernel_s_download_left(s, server, crm):
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    server.on("/base/files/report.csv", answer(b"id\n1\n"))
    run_id = killed_mid_job(
        s,
        "httpapi.download",
        profile=crm,
        path="/files/report.csv",
        to_scope="exports",
        to_dir="in",
    )
    written = toft_home() / "tenants/t/files/exports/in/report.csv"
    assert not written.exists()
    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [(f["to_name"], f["action"]) for f in done["files"]] == [("report.csv", "written")]
    assert written.read_bytes() == b"id\n1\n"
    assert len(server.sent) == 1  # nothing was asked of the API again
    assert list(toft_home().rglob("temp/scopes/*")) == []
