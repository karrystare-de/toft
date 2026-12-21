"""A path main's storage.path answered while planning, used by a job in a real worker: the
ticket carries it as data (`AnsweredPath`), and the worker's path keeps the scope folder's
real place as storage found it, so a link that replaced the folder since is refused."""

from __future__ import annotations

import os

from toft.contracts import Answer, AnsweredPath, Call, Status

PARAMS = {"scope": "work", "relative": "out", "write": True}


def _ticket(make_ticket, folder):
    placed = AnsweredPath(
        scope="work",
        folder=str(folder),
        root=os.path.realpath(folder),
        relative="out",
        writable=True,
    )
    answer = Answer(Call("probe", "storage.path", PARAMS), {"scope": "work"}, path=placed)
    return make_ticket("probe.write_path", {}, answers=(answer,))


def test_a_worker_writes_through_the_path_main_answered(start_worker, make_ticket, tmp_path):
    folder = tmp_path / "files" / "work"
    (folder / "out").mkdir(parents=True)
    result = start_worker().run(_ticket(make_ticket, folder))
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert (folder / "out" / "a.txt").read_text(encoding="utf-8") == "from the worker"


def test_a_worker_refuses_the_path_when_its_scope_folder_became_a_link_after_the_plan(
    start_worker, make_ticket, tmp_path, link, link_kind
):
    folder = tmp_path / "files" / "work"
    (folder / "out").mkdir(parents=True)
    ticket = _ticket(make_ticket, folder)  # planned while the folder was real
    outside = tmp_path / "elsewhere"
    (outside / "out").mkdir(parents=True)
    folder.rename(tmp_path / "files" / "moved")
    link(folder, outside, link_kind)
    result = start_worker().run(ticket)
    assert result.outcome.status is Status.FAILED
    assert [e.code for e in result.outcome.errors] == ["PATH_OUTSIDE_SCOPE"]
    assert list((outside / "out").iterdir()) == []
