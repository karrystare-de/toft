"""mail.download in a job whose kernel was killed: the next session moves the attachments into
place, from what the job left (`toft.testing.killed_mid_job`)."""

from __future__ import annotations

from toft.core.tenant import toft_home
from toft.testing import finish_left_jobs, killed_mid_job

from .world import File, Mail


def test_the_next_session_moves_the_attachments_a_killed_kernel_s_download_left(
    s, server, ann, raw
):
    server.world.add(Mail("Report", [File("a.pdf", b"one"), File("b.pdf", b"two")]))
    run_id = killed_mid_job(s, "mail.download", profile=ann, to_scope=raw, to_dir="in")
    folder = toft_home() / "tenants/t/files/raw/in"
    assert not folder.exists() or not list(folder.iterdir())
    asked = len(server.asked)
    (done,) = finish_left_jobs(s)
    assert (done["run_id"], done["status"]) == (run_id, "success")
    assert [f["action"] for f in done["files"]] == ["written", "written"]
    assert sorted(f.read_bytes() for f in folder.iterdir()) == [b"one", b"two"]
    assert len(server.asked) == asked  # nothing was asked of the mail server again
    assert list(toft_home().rglob("temp/scopes/*")) == []
