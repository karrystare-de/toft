"""`inbox.undo` is all or nothing: a change is taken back whole, or refused before anything of it
is. What stops it all the same leaves a rest that the next try takes back."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_copy import carry_over
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft_inbox.catalog import CHANGES_KEPT, InboxCatalog

from .conftest import capture, ok, refused, waiting


def everything(s):
    """All there is: of each artifact what it is, its links and its place; of each task the rest."""
    found = ok(s.dispatch("artifacts.find", status="all", wide=True))["artifacts"]
    things = {
        one["id"]: (
            one["name"], one["kind"], one["status"], one["unsorted"], one["tags"],
            one["updated_at"],
            sorted(
                (link["direction"], link["type"], link["id"])
                for link in ok(s.dispatch("artifacts.linked", ids=[one["id"]]))["links"]
            ),
        )
        for one in found
    }  # fmt: skip
    tasks = {
        one["id"]: ok(s.dispatch("work.show", task=one["id"]))
        for one in found
        if one["type"] == "task"
    }
    return things, tasks


def three(s, kind="note", **more):
    return [capture(s, f"Load {n} failed\nbody", kind=kind, **more)["id"] for n in range(3)]


def tasks_named(s, name):
    found = ok(s.dispatch("work.list", status="all"))["tasks"]
    return next(one["id"] for one in found if one["title"].startswith(name))


def test_the_newest_is_the_one_made_last_though_the_clock_was_put_back(s):
    """A run's id has its time in front: those from when the clock was ahead are the greatest."""
    a_step = [{"once": "a-word"}]
    with InboxCatalog(toft_home() / "tenants/t/catalogs/inbox.sqlite") as catalog:
        for run_id in (*(f"Z{n:03}" for n in range(CHANGES_KEPT)), "A1", "A2"):
            catalog.keep(run_id, "inbox.capture", None, a_step, {})
        kept = [change.run_id for change in catalog.kept()]
        stopped = catalog.stopped("a-word")
    assert kept[:3] == ["A2", "A1", f"Z{CHANGES_KEPT - 1:03}"] and len(kept) == CHANGES_KEPT
    assert stopped is not None and stopped.run_id == "A2"


def _as_tasks(s):
    ok(s.dispatch("work.initiative_create", name="Oracle move", goal="Off 11g"))
    about = ok(s.dispatch("docs.new", title="Lock notes"))["id"]
    return s.dispatch(
        "inbox.sort", captures=three(s, about=about), as_="task", initiative="Oracle move"
    )


def _as_problems(s):
    return s.dispatch("inbox.sort", captures=three(s), as_="problem")


def _in_an_initiative(s):
    ok(s.dispatch("work.initiative_create", name="Oracle move", goal="Off 11g"))
    return s.dispatch("inbox.sort", captures=three(s), initiative="Oracle move")


def _deleted(s):
    return s.dispatch("inbox.delete", captures=three(s))


def _dropped(s):
    return s.dispatch("inbox.delete", captures=[*three(s), *three(s, kind="task")])


def _files_deleted(s, tmp_path):
    ids = []
    for n in range(3):
        (tmp_path / f"load {n}.txt").write_text(f"{n}", "utf-8")
        done = ok(s.dispatch("inbox.capture", file=str(tmp_path / f"load {n}.txt")))
        ids.append(done["id"])
    return s.dispatch("inbox.delete", captures=ids)


def _of_task(operation, **params):
    return lambda s, n: ok(s.dispatch(operation, **params(tasks_named(s, f"Load {n}"))))


def _doc(s, n):
    found = ok(s.dispatch("artifacts.find", type="document", status="all"))["artifacts"]
    return next(one["id"] for one in found if one["name"] == f"Load {n} failed")


CHANGES = {
    "a task has another title": (_as_tasks, lambda s, n: s.dispatch(
        "work.update", task=tasks_named(s, f"Load {n}"), title="Ask Anna"), "changed since"),
    "a task is done": (_as_tasks, lambda s, n: s.dispatch(
        "work.set_status", status="done", tasks=[tasks_named(s, f"Load {n}")]), "changed since"),
    "a task has a day": (_as_tasks, lambda s, n: s.dispatch(
        "work.update", task=tasks_named(s, f"Load {n}"), due="2027-02-01"), "changed since"),
    "a task has a tag": (_as_tasks, lambda s, n: s.dispatch(
        "artifacts.tag", id=tasks_named(s, f"Load {n}"), tags=["dwh"]), "changed since"),
    "a task is linked to more": (_as_tasks, lambda s, n: s.dispatch(
        "artifacts.link", source=tasks_named(s, f"Load {n}"), type="related_to",
        target=ok(s.dispatch("docs.new", title="Other"))["id"]), "changed since"),
    "a task is in no initiative": (_as_tasks, lambda s, n: s.dispatch(
        "work.initiative_unlink", initiative="Oracle move",
        things=[tasks_named(s, f"Load {n}")]), "a link that it made is gone"),
    "a note is out of the trash": (_as_tasks, lambda s, n: s.dispatch(
        "docs.restore", doc=_doc(s, n)), "not in the trash"),
    "one is of another kind": (_as_problems, lambda s, n: s.dispatch(
        "docs.set_kind", doc=_doc(s, n), kind="runbook"), "of another kind by now"),
    "one is in the trash": (_as_problems, lambda s, n: s.dispatch(
        "docs.delete", doc=_doc(s, n)), "in the trash"),
    "one is in no initiative": (_in_an_initiative, lambda s, n: s.dispatch(
        "work.initiative_unlink", initiative="Oracle move", things=[_doc(s, n)]),
        "a link that it made is gone"),
    "a deleted one is back": (_deleted, lambda s, n: s.dispatch(
        "docs.restore", doc=_doc(s, n)), "not in the trash"),
    "the title of a deleted one is taken": (_deleted, lambda s, n: s.dispatch(
        "docs.new", title=f"load {n} FAILED"), "has that title"),
    "a dropped task is open": (_dropped, lambda s, n: s.dispatch(
        "work.set_status", status="open", tasks=[tasks_named(s, f"Load {n}")]),
        "its status was changed again"),
}  # fmt: skip


@pytest.mark.parametrize("n", [0, 2], ids=["the first", "the last"])
@pytest.mark.parametrize("what", CHANGES)
def test_one_that_was_changed_since_leaves_all_as_they_are(s, what, n):
    act, change, why = CHANGES[what]
    done = ok(act(s))
    change(s, n).raise_for_error()
    before = everything(s)
    for _ in range(2):  # and the second try says the same
        said = refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
        assert why in said.message and "nothing was changed" in said.hint
        assert everything(s) == before


def test_a_file_that_is_back_leaves_the_others_in_the_trash(s, tmp_path):
    done = ok(_files_deleted(s, tmp_path))
    found = ok(s.dispatch("artifacts.find", type="library_file", status="all"))["artifacts"]
    ok(s.dispatch("docs.library_restore", file=found[1]["id"]))
    before = everything(s)
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert everything(s) == before


@pytest.mark.parametrize("act", [_as_tasks, _as_problems, _in_an_initiative, _deleted, _dropped])
def test_what_nobody_changed_comes_back_whole(s, act):
    done = ok(act(s))
    ok(s.dispatch("inbox.undo", run_id=done["undo"]))
    assert len(waiting(s)) == done["changed"]
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")


def test_one_of_ten_that_was_renamed(s):
    ids = [capture(s, f"Ask {n}")["id"] for n in range(10)]
    done = ok(s.dispatch("inbox.sort", captures=ids, as_="task"))
    ok(s.dispatch("work.update", task=tasks_named(s, "Ask 3"), title="Changed"))
    before = everything(s)
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert everything(s) == before and waiting(s) == []


def _refuses(monkeypatch, operation, at, code="NO"):
    """`operation` is refused when it is asked for the `at`th time, and after it."""
    real, calls = HandlerContext.dispatch, []

    def dispatch(self, op, *args, **params):
        if op == operation:
            calls.append(op)
            if len(calls) >= at:
                raise HandlerError(ErrorCategory.CONFLICT, code, "someone was faster", "Look.")
        return real(self, op, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    return lambda: monkeypatch.setattr(HandlerContext, "dispatch", real)


def test_one_that_is_refused_midway_says_what_was_done_and_the_next_try_does_the_rest(
    s, monkeypatch
):
    ids = three(s)
    before = everything(s)
    done = ok(s.dispatch("inbox.delete", captures=ids))
    again = _refuses(monkeypatch, "docs.restore", at=3)
    said = refused(s.dispatch("inbox.undo", run_id=done["undo"]), "UNDONE_IN_PART")
    assert "2 of 3 are as they were before" in said.message and "someone was faster" in said.message
    assert "nothing was changed" not in f"{said.message} {said.hint}"
    assert done["undo"] in said.hint and len(waiting(s)) == 2
    again()
    ok(s.dispatch("inbox.undo", run_id=done["undo"]))
    assert everything(s)[0].keys() == before[0].keys() and len(waiting(s)) == 3


def test_one_that_is_refused_at_its_first_step_says_that_nothing_was_changed(s, monkeypatch):
    done = ok(s.dispatch("inbox.delete", captures=three(s)))
    before = everything(s)
    _refuses(monkeypatch, "docs.restore", at=1)
    said = refused(s.dispatch("inbox.undo", run_id=done["undo"]), "NO")
    assert said.message == "someone was faster" and everything(s) == before


@pytest.mark.parametrize("act", [_as_tasks, _as_problems, _dropped])
@pytest.mark.parametrize("many", [1, 2, 4, 7])
@pytest.mark.parametrize("before_it", [True, False], ids=["before a step", "after a step"])
def test_an_undo_that_is_killed_goes_on_with_the_next_try(s, monkeypatch, act, many, before_it):
    """Killed right before or right after the operation that takes a step back, so also when that is
    not written down yet."""
    done = ok(act(s))
    real, calls = HandlerContext.dispatch, []
    backs = ("work.undo", "docs.restore", "docs.set_kind", "artifacts.relink")

    def dies(self, op, *args, **params):
        counts = op in backs and self.module == "inbox" and not params.get("look")
        if counts:
            calls.append(op)
        if counts and len(calls) == many and before_it:
            raise KeyboardInterrupt
        result = real(self, op, *args, **params)
        if counts and len(calls) == many:
            raise KeyboardInterrupt
        return result

    monkeypatch.setattr(HandlerContext, "dispatch", dies)
    try:
        s.dispatch("inbox.undo", run_id=done["undo"])
    except KeyboardInterrupt:
        monkeypatch.setattr(HandlerContext, "dispatch", real)
        ok(s.dispatch("inbox.undo", run_id=done["undo"]))
    assert len(waiting(s)) == done["changed"]
    tasks = ok(s.dispatch("artifacts.find", type="task", wide=True, status="all"))["artifacts"]
    assert all(one["unsorted"] for one in tasks)
    assert len(tasks) == (3 if act is _dropped else 0)


@pytest.mark.parametrize("changed", [(2,), (0, 1, 2)], ids=["the one it was at", "all"])
def test_an_undo_that_was_killed_does_not_skip_what_was_changed_after_it(s, monkeypatch, changed):
    done = ok(s.dispatch("inbox.sort", captures=three(s), as_="task"))
    real = HandlerContext.dispatch

    def dies(self, op, *args, **params):
        if op == "work.undo":
            raise KeyboardInterrupt
        return real(self, op, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dies)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("inbox.undo", run_id=done["undo"])
    monkeypatch.setattr(HandlerContext, "dispatch", real)
    for n in changed:
        ok(s.dispatch("work.update", task=tasks_named(s, f"Load {n}"), due="2027-02-01"))
    before = everything(s)
    refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert everything(s) == before


def test_a_restored_backup_keeps_no_undo_of_before_it(s):
    """What those changes left is not what the restored catalogs say. Through the module's own
    catalog, as a restore puts a copy in today's place (`toft.core.level_copy.carry_over`)."""
    done = ok(s.dispatch("inbox.sort", captures=three(s), as_="problem"))
    catalogs = toft_home() / "tenants/t/catalogs"
    staged = toft_home() / "staged"
    staged.mkdir()
    with InboxCatalog(catalogs / "inbox.sqlite") as today:
        today.execute("VACUUM INTO ?", (str(staged / "inbox.sqlite"),))
    today_s = capture(s, "After the backup")
    assert carry_over(staged, catalogs, {"inbox": InboxCatalog}) == []
    with InboxCatalog(staged / "inbox.sqlite") as restored:
        assert restored.change(done["undo"]) is None and restored.kept() == []
        assert restored.change(today_s["undo"]) is None


def test_what_is_deleted_for_good_leaves_the_inbox_and_its_undo_as_they_were(s, monkeypatch):
    """The trash is emptied while an Undo stands: that says so, and brings nothing back."""
    ids = three(s)
    done = ok(s.dispatch("inbox.delete", captures=ids[:2]))
    with monkeypatch.context() as m:
        m.setattr("toft_docs.clock.now", lambda: datetime.now(UTC) + timedelta(days=31))
        ok(s.dispatch("docs.gc"))
    gone = [one["id"] for one in ok(s.dispatch("artifacts.find", status="all"))["artifacts"]]
    assert gone == ids[2:]
    before = everything(s)
    error = refused(s.dispatch("inbox.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert error.hint and everything(s) == before and waiting(s) == ["Load 2 failed"]
