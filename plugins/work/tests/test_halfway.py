"""A change that stops between its two catalogs, killed or by Ctrl-C: it is made or it is not, and
what a kill leaves, `work.doctor --repair` ends or takes back. So the tasks are always as they are
with no kill: as before the change, or as after it."""

from __future__ import annotations

import itertools
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import toft_work
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import act_before, inline_session
from toft_work.catalog import WorkCatalog
from toft_work.halfway import Making
from toft_work.initiatives import Initiatives
from toft_work.tasks import Tasks

from .conftest import (
    MAKER,
    initiative,
    initiatives,
    killed_linking,
    link,
    listed,
    new,
    ok,
    refused,
    rows,
    start,
    titles,
    undoable,
)


def state(s: Session) -> tuple[Any, ...]:
    """The tasks there are, with all that a person sees of each, the initiatives with what their
    pages list, the artifacts, what waits in the inbox, and the changes that Undo is offered for."""
    tasks = [
        (one["title"], one["status"], one["due"], one["part_of"], one["tags"], one["repeats"])
        for one in listed(s, status="all", subtasks=True)
    ]
    larger = [
        (one["name"], one["goal"], one["status"], one["start"], one["end"],
         sorted(task["title"] for task in initiative(s, one["id"])["tasks"]))
        for one in initiatives(s)
    ]  # fmt: skip
    found = ok(s.dispatch("artifacts.find", status="all", wide=True))["artifacts"]
    kept = sorted((one["type"], one["name"], one["tags"], one["links"]) for one in found)
    waiting = ok(s.dispatch("artifacts.find", unsorted=True))["artifacts"]
    offered = [one["operation"] for one in undoable(s)]
    waits = sorted(one["name"] for one in waiting)
    return sorted(tasks, key=str), sorted(larger), kept, waits, offered


@contextmanager
def at_each_step(monkeypatch: pytest.MonkeyPatch, act: Callable[[], None]) -> Iterator[None]:
    """Run `act` after each step of a call: one is what may have changed one of the level's two
    catalogs, a call of another module or a transaction of this one."""

    def stepping(real: Callable[..., Any]) -> Callable[..., Any]:
        def step(*args: Any, **kwargs: Any) -> Any:
            result = real(*args, **kwargs)
            act()
            return result

        return step

    real = WorkCatalog.transaction

    @contextmanager
    def transaction(catalog: WorkCatalog) -> Iterator[None]:
        with real(catalog):
            yield
        act()

    with monkeypatch.context() as patch:
        patch.setattr(WorkCatalog, "transaction", transaction)
        patch.setattr(HandlerContext, "dispatch", stepping(HandlerContext.dispatch))
        yield


class Homes:
    """Copies of the home, as a kill leaves it."""

    def __init__(self, to: Path) -> None:
        self.to, self.kept, self.seen = to, list[Path](), set[bytes]()

    def keep(self) -> None:
        """Another one, when what the level's two catalogs hold is no longer as in the last."""
        folder = toft_home() / "tenants" / "t" / "catalogs"
        files = [folder / f"{name}.sqlite{end}" for name in ("work", "artifacts")
                 for end in ("", "-wal")]  # fmt: skip
        held = b"|".join(file.read_bytes() if file.exists() else b"" for file in files)
        if held not in self.seen:
            self.seen.add(held)
            self.kept.append(self.to / str(len(self.kept)))
            shutil.copytree(toft_home(), self.kept[-1], ignore=shutil.ignore_patterns("*-shm"))


@contextmanager
def session_in(monkeypatch: pytest.MonkeyPatch, home: Path) -> Iterator[Session]:
    monkeypatch.setenv("TOFT_HOME", str(home))
    with inline_session(modules=(toft_work.MODULE, MAKER)) as s:
        yield s


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_work.MODULE, MAKER)) as session:
        yield session


def repaired(s: Session, clock: Any) -> tuple[Any, ...]:
    """The state, once repair has run two minutes later and finds nothing any more."""
    was, clock.at = clock.at, datetime.now(UTC).astimezone() + timedelta(minutes=2)
    mended = s.dispatch("work.doctor", repair=True)
    assert ok(mended) and mended.warnings == ()  # nobody changed anything since
    assert ok(s.dispatch("work.doctor"))["findings"] == []
    clock.at = was
    return state(s)


def weekly(s: Session) -> str:
    """A task that comes back each week, with a tag, a link and a subtask."""
    task = new(s, "Weekly", due="2026-12-21", repeat="weekly", description="Words")
    new(s, "Kid", parent=task, due="2026-12-22")
    ok(s.dispatch("artifacts.tag", id=task, tags=["ops"]))
    ok(s.dispatch("artifacts.link", source=task, type="references", target=new(s, "Its page")))
    return task


def a_create(s: Session) -> tuple[str, dict[str, Any]]:
    new(s, "Weekly")  # one of the same title is there already
    return "work.create", {"title": "Weekly", "due": "2026-12-30", "description": "Words"}


def a_line(s: Session) -> tuple[str, dict[str, Any]]:
    return "work.add", {"line": "Load erp fri #ops", "parent": new(s, "Weekly")}


def a_done(s: Session) -> tuple[str, dict[str, Any]]:
    return "work.set_status", {"status": "done", "tasks": [weekly(s)]}


def a_renaming(s: Session) -> tuple[str, dict[str, Any]]:
    return "work.update", {"task": weekly(s), "title": "Renamed", "due": "2027-01-01"}


def a_task_of_one(s: Session) -> tuple[str, dict[str, Any]]:
    return "work.create", {"title": "Load erp", "initiative": start(s, "Billing")}


def of_a_project(s: Session) -> tuple[str, dict[str, Any]]:
    """The tasks another module makes for something new, which goes into an initiative with them."""
    made = {"op": "artifacts.register", "args": {"type": "made", "name": "orders"}}
    args = {"thing": ok(s.dispatch("maker.call", **made))["id"], "initiatives": [start(s, "Mine")],
            "change": "01K0000000000000000000RVN1"}  # fmt: skip
    args["tasks"] = [{"title": "Load erp", "description": "Words"}, {"title": "Load crm"}]
    return "maker.call", {"op": "work.create_for", "args": args}


def an_initiative(s: Session) -> tuple[str, dict[str, Any]]:
    return "work.initiative_create", {"name": "Billing", "goal": "All new", "end": "2027-03-31"}


def another_name(s: Session) -> tuple[str, dict[str, Any]]:
    id_ = start(s, "Billing", end="2027-01-31")
    return "work.initiative_update", {"initiative": id_, "name": "Invoices", "end": "none"}


def some_links(s: Session) -> tuple[str, dict[str, Any]]:
    """One that is taken out of another initiative, one that waits in the inbox, and one that
    belongs to none."""
    id_, others = start(s, "Billing"), [new(s, title) for title in ("a", "b")]
    link(s, id_, others[0])
    waits = {"op": "work.add", "args": {"line": "c", "unsorted": True}}
    others.append(ok(s.dispatch("maker.call", **waits))["id"])
    return "work.initiative_link", {
        "initiative": start(s, "Payroll"), "things": others, "instead": True,
    }  # fmt: skip


def links_away(s: Session) -> tuple[str, dict[str, Any]]:
    operation, params = some_links(s)
    ok(s.dispatch(operation, **params))
    return "work.initiative_unlink", {k: params[k] for k in ("initiative", "things")}


CHANGES = {
    "create": a_create,
    "a line": a_line,
    "done": a_done,
    "a new title and date": a_renaming,
    "a task of an initiative": a_task_of_one,
    "tasks for a project": of_a_project,
    "an initiative": an_initiative,
    "a new name and date": another_name,
    "links": some_links,
    "links taken away": links_away,
}
UNDONE = [(name, undone) for name in CHANGES for undone in (False, True)]


@pytest.fixture
def change(s, request) -> tuple[str, dict[str, Any]]:
    """An operation and its params, for `CHANGES`' name; or the undo of it."""
    name, undone = request.param
    operation, params = CHANGES[name](s)
    if undone:
        report = ok(s.dispatch(operation, **params))
        if operation == "maker.call":
            return operation, {"op": "work.undo_for", "args": {"change": params["args"]["change"]}}
        return "work.undo", {"run_id": report["undo"]}
    return operation, params


NAMES = [f"{'the undo of ' if undone else ''}{name}" for name, undone in UNDONE]


@pytest.mark.parametrize("change", UNDONE, indirect=True, ids=NAMES)
def test_after_a_kill_at_any_step_repair_ends_the_change_or_takes_it_back(
    s, monkeypatch, tmp_path, clock, change
):
    operation, params = change
    homes, before = Homes(tmp_path / "kills"), state(s)
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch(operation, **params))
    homes.keep()
    after = state(s)
    s.close()
    assert before != after and len(homes.kept) >= 4
    ends = []
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            ends.append(repaired(killed, clock))
    assert [end in (before, after) for end in ends] == [True] * len(ends)
    assert (ends[0], ends[-1]) == (before, after)


@pytest.mark.parametrize("change", UNDONE, indirect=True, ids=NAMES)
def test_ctrl_c_at_any_step_leaves_the_change_made_or_not(
    s, monkeypatch, tmp_path, clock, change, request
):
    """Also just after it was written: then it is made, and no title or task of it is taken away.
    What no press is needed for is done by the call itself, without repair."""
    operation, params = change
    homes, before = Homes(tmp_path / "presses"), state(s)
    homes.keep()
    s.close()
    ends, whole = [], []
    for at in itertools.count(1):
        home = tmp_path / str(at)
        shutil.copytree(homes.kept[0], home)
        steps = itertools.count(1)

        def press(steps=steps, at=at) -> None:
            if next(steps) == at:
                raise KeyboardInterrupt

        with session_in(monkeypatch, home) as pressed:
            try:
                with at_each_step(monkeypatch, press):
                    ok(pressed.dispatch(operation, **params))
            except KeyboardInterrupt:
                if operation != "work.undo" and params.get("op") != "work.undo_for":
                    whole.append(sorted(titles(pressed, status="all", subtasks=True)))
                ends.append(repaired(pressed, clock))
                continue
            after = state(pressed)
            break
    # links are all in one catalog: their undo sees whose they are, and is then one step
    least = 2 if "undo of links" in request.node.name else 4
    assert before != after and len(ends) >= least
    assert [end in (before, after) for end in ends] == [True] * len(ends)
    assert ends[0] == before and ends[-1] == after
    named = [sorted(one[0] for one in each[0]) for each in (before, after)]
    assert all(each in named for each in whole)


@pytest.mark.parametrize("then", ["again", "back"])
def test_after_a_kill_at_any_step_the_module_goes_on_or_takes_it_back_itself(
    s, monkeypatch, tmp_path, then
):
    """At once, and with no repair: the module that calls knows that the first call is over."""
    operation, params = of_a_project(s)
    back = {"op": "work.undo_for", "args": {"change": params["args"]["change"]}}
    homes, before = Homes(tmp_path / "kills"), state(s)
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch(operation, **params))
    after = state(s)
    s.close()
    assert len(homes.kept) >= 5
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            ok(killed.dispatch(operation, **(params if then == "again" else back)))
            assert state(killed) == (after if then == "again" else before)
            assert ok(killed.dispatch("work.doctor"))["findings"] == []


def each_kill(
    s: Session, monkeypatch: pytest.MonkeyPatch, homes: Homes, operation: str, params: Any
) -> Iterator[Session]:
    """A session in each home that a kill of the call leaves, and the first in that of none."""
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch(operation, **params))
    s.close()
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            yield killed


@pytest.mark.parametrize("changed", [some_links, links_away], ids=["made", "taken away"])
def test_after_a_kill_the_next_undo_of_links_ends_the_one_that_stopped(
    s, monkeypatch, tmp_path, changed
):
    """At once, and with no repair: once the links are back, that change can't be undone again."""
    operation, params = changed(s)
    before, run_id = state(s), ok(s.dispatch(operation, **params))["undo"]
    offered = []
    for killed in each_kill(
        s, monkeypatch, Homes(tmp_path / "kills"), "work.undo", {"run_id": run_id}
    ):
        offered.append(run_id in [one["run_id"] for one in undoable(killed)])
        if offered[-1]:
            ok(killed.dispatch("work.undo", run_id=run_id))
        assert state(killed) == before
        refused(killed.dispatch("work.undo", run_id=run_id), "CHANGE_NOT_FOUND")
        assert ok(killed.dispatch("work.doctor"))["findings"] == []
    assert offered.count(True) >= 3 and not offered[-1]


@pytest.mark.parametrize("changed", [some_links, links_away], ids=["made", "taken away"])
def test_after_a_kill_and_repair_the_same_call_changes_the_links_with_an_undo(
    s, monkeypatch, tmp_path, clock, changed
):
    operation, params = changed(s)
    before, homes = state(s), Homes(tmp_path / "kills")
    for killed in each_kill(s, monkeypatch, homes, operation, params):
        repaired(killed, clock)
        ok(killed.dispatch(operation, **params))
        after = state(killed)
        assert after != before
        ok(killed.dispatch("work.undo", run_id=undoable(killed)[0]["run_id"]))
        assert state(killed) == before


@pytest.mark.parametrize("changed", [a_renaming, another_name, some_links, links_away])
def test_repair_leaves_what_the_same_call_did_again_after_the_kill(
    s, monkeypatch, tmp_path, clock, changed
):
    """Its owner asked for it twice and saw it made: also where the killed call had made it."""
    operation, params = changed(s)
    for killed in each_kill(s, monkeypatch, Homes(tmp_path / "kills"), operation, params):
        ok(killed.dispatch(operation, **params))
        asked = state(killed)
        assert repaired(killed, clock) == asked


@pytest.mark.parametrize("instead", [False, True])
def test_repair_takes_back_the_links_that_no_later_call_was_asked_for(
    s, monkeypatch, tmp_path, clock, instead
):
    billing, payroll = start(s, "Billing"), start(s, "Payroll")
    first, second, waiting = new(s, "Load erp"), new(s, "Load wms"), new(s, "Load crm")
    link(s, payroll, first, second)
    homes, given = Homes(tmp_path / "kills"), {"things": [first, second, waiting], "instead": True}
    ends = []
    for killed in each_kill(
        s, monkeypatch, homes, "work.initiative_link", {"initiative": billing, **given}
    ):
        later = {"initiative": payroll, "things": [first], "instead": instead}
        ok(killed.dispatch("work.initiative_link", **later))
        repaired(killed, clock)
        ends.append(
            tuple(sorted(one["title"] for one in initiative(killed, ref)["tasks"])
                  for ref in (billing, payroll))
        )  # fmt: skip
    # the last kill came once the first call was over: then only what was asked for again changes
    whole = ([] if instead else ["Load erp"]) + ["Load crm", "Load wms"]
    assert ends[:-1] == [([], ["Load erp", "Load wms"])] * (len(ends) - 1) and len(ends) >= 4
    assert ends[-1] == (sorted(whole), ["Load erp"])


def test_the_call_that_was_slow_makes_none_beside_the_one_that_took_its_place(
    s, monkeypatch, clock
):
    operation, params = of_a_project(s)
    made = []

    def meanwhile() -> None:
        with inline_session(modules=(toft_work.MODULE, MAKER)) as other:
            made.append(ok(other.dispatch(operation, **params))["tasks"])

    act_before(monkeypatch, Tasks, "marks", meanwhile)
    refused(s.dispatch(operation, **params), "TASK_BUSY")
    assert [one["id"] for one in listed(s)] == [one["id"] for one in made[0]]
    assert ok(s.dispatch("work.doctor"))["findings"] == []


@pytest.mark.parametrize("whole", [True, False], ids=["at its end", "still at it"])
def test_a_call_that_repair_took_for_a_killed_one_changes_nothing(s, monkeypatch, clock, whole):
    """It took minutes, and repair ran in another window meanwhile, or runs still: what the call
    makes would have no title any more."""
    task = weekly(s)
    before = state(s)

    def pressed() -> None:
        raise KeyboardInterrupt

    def meanwhile() -> None:
        with inline_session(modules=(toft_work.MODULE,)) as other:
            if whole:
                repaired(other, clock)
                return
            act_before(monkeypatch, Tasks, "unregister", pressed)
            with pytest.raises(KeyboardInterrupt):
                repaired(other, clock)
        clock.set(2026, 12, 21, 9, 0)

    act_before(monkeypatch, Tasks, "marks", meanwhile)
    refused(s.dispatch("work.set_status", status="done", tasks=[task]), "TASK_BUSY")
    assert state(s) == before == repaired(s, clock)


def test_repair_spares_a_task_of_the_same_title_that_is_just_being_made(s, monkeypatch, clock):
    """It has its artifact and no row yet, as what a kill left of the other one has."""

    def pressed(*_: Any) -> None:
        raise KeyboardInterrupt

    clock.at = datetime.now(UTC) - timedelta(minutes=2)
    with monkeypatch.context() as patch:
        act_before(patch, Tasks, "register", lambda: clock.move(minutes=2))  # it took so long
        patch.setattr(Tasks, "marks", pressed)
        patch.setattr(Making, "take_back", lambda _: None)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("work.create", title="Load erp")
    clock.at = datetime.now(UTC) + timedelta(seconds=50)  # the killed one's artifact is as young

    def meanwhile() -> None:
        with inline_session(modules=(toft_work.MODULE,)) as other:
            ok(other.dispatch("work.doctor", repair=True))

    def titled() -> list[str]:
        found = ok(s.dispatch("artifacts.find", type="task", status="all"))["artifacts"]
        return [one["name"] for one in found]

    act_before(monkeypatch, Tasks, "marks", meanwhile)
    id_ = new(s, "Load erp")
    assert titles(s) == titled()[1:] == ["Load erp"]
    clock.at = datetime.now(UTC) + timedelta(minutes=2)  # now the other one can be told apart
    ok(s.dispatch("work.doctor", repair=True))
    assert titled() == ["Load erp"] and [one["id"] for one in listed(s)] == [id_]
    assert ok(s.dispatch("work.doctor"))["findings"] == []


def in_another_window(operation: str, **params: Any) -> Callable[[], None]:
    def act() -> None:
        with inline_session(modules=(toft_work.MODULE,)) as other:
            ok(other.dispatch(operation, **params))

    return act


def test_a_title_that_another_window_gave_it_first_stays(s, monkeypatch):
    """The same one: what was refused here is not taken back there."""
    task, id_ = new(s, "Load erp"), start(s, "Billing")
    given = {"task": task, "title": "Load the erp"}
    act_before(monkeypatch, Tasks, "rename", in_another_window("work.update", **given))
    refused(s.dispatch("work.update", **given), "TASK_RENAMED")
    given = {"initiative": id_, "name": "Payroll"}
    act_before(
        monkeypatch, Initiatives, "rename", in_another_window("work.initiative_update", **given)
    )
    refused(s.dispatch("work.initiative_update", **given), "INITIATIVE_RENAMED")
    assert titles(s) == ["Load the erp"]
    assert [one["name"] for one in initiatives(s)] == ["Payroll"]


def test_links_that_another_window_changed_first_stay(s, monkeypatch):
    billing, payroll, task = start(s, "Billing"), start(s, "Payroll"), new(s, "Load erp")
    link(s, payroll, task)
    given = {"initiative": billing, "things": [task], "instead": True}
    meanwhile = in_another_window("work.initiative_link", **given)
    act_before(monkeypatch, Making, "relink", meanwhile)
    refused(s.dispatch("work.initiative_link", **given), "LINK_GONE")
    assert [len(initiative(s, ref)["tasks"]) for ref in (billing, payroll)] == [1, 0]


@pytest.mark.parametrize("lost", ["task", "initiative"])
def test_a_repair_that_gives_one_a_new_id_and_stops_is_ended_by_the_next(
    s, monkeypatch, tmp_path, clock, lost
):
    """All that is linked to it follows: also what a kill found under neither id."""
    billing, task = start(s, "Billing", end="2027-01-31"), weekly(s)
    link(s, billing, task)
    ok(
        s.dispatch(
            "artifacts.link", source=(notes := new(s, "Notes")), type="references", target=task
        )
    )
    rows("UPDATE links SET written_by = 'docs' WHERE source_id = ?", notes, module="artifacts")
    id_ = task if lost == "task" else billing
    rows("DELETE FROM artifacts WHERE id = ?", id_, module="artifacts")
    homes = Homes(tmp_path / "kills")
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch("work.doctor", repair=True))
    after = state(s)
    assert f"Recovered {lost} {id_}" in str(after) and len(homes.kept) > 2
    (its,) = ok(s.dispatch("artifacts.linked", ids=[notes], direction="out"))["links"]
    assert its["written_by"] == "docs"  # it is its module's still, that takes it away one day
    s.close()
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            assert repaired(killed, clock) == after


def test_repair_says_which_links_it_leaves_as_they_were_changed_since(s, clock):
    """The initiative that the thing was taken out of is gone by then, so it can't go back there."""
    billing, task = start(s, "Billing"), new(s, "Load erp")
    payroll = ok(s.dispatch("work.initiative_create", name="Payroll", goal="All new"))
    link(s, payroll["id"], task)
    killed_linking("work.initiative_link", initiative=billing, things=[task], instead=True)
    ok(s.dispatch("work.undo", run_id=payroll["undo"]))
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    mended = s.dispatch("work.doctor", repair=True)
    (found,), (said,) = ok(mended)["findings"], mended.warnings
    run_id = found["what"].rpartition(" ")[2]
    assert (said.code, run_id in said.message, run_id in str(said.hint)) == (
        "LINKS_CHANGED", True, True
    )  # fmt: skip
    assert "stay as they are" in said.message and "Billing" not in str(said)
    assert [one["title"] for one in initiative(s, billing)["tasks"]] == ["Load erp"]
    assert ok(s.dispatch("work.doctor"))["findings"] == []


def test_a_call_that_fails_takes_back_the_links_it_made_and_no_other(s, monkeypatch):
    """Another window linked one of the two between the look and the change."""
    id_, first, second = start(s, "Billing"), new(s, "Load erp"), new(s, "Load wms")

    def fails(*_: Any, **__: Any) -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Try again.")

    def meanwhile() -> None:
        in_another_window("work.initiative_link", initiative=id_, things=[first])()
        monkeypatch.setattr("toft_work.initiative_changes.changing", fails)

    act_before(monkeypatch, Making, "relink", meanwhile)
    both = {"initiative": id_, "things": [first, second]}
    refused(s.dispatch("work.initiative_link", **both), "CATALOG_BUSY")
    assert [one["title"] for one in initiative(s, id_)["tasks"]] == ["Load erp"]


def test_an_undo_of_links_that_is_refused_leaves_nothing_to_repair(s, clock):
    id_, task = start(s, "Billing"), new(s, "Load erp")
    made = link(s, id_, task)
    (one,) = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
    ok(s.dispatch("artifacts.unlink", link_id=one["link_id"]))
    refused(s.dispatch("work.undo", run_id=made["undo"]), "CHANGED_SINCE")
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    assert ok(s.dispatch("work.doctor"))["findings"] == []


def test_an_undo_of_links_leaves_nothing_to_repair(s, clock):
    id_, task = start(s, "Billing"), new(s, "Load erp")
    ok(s.dispatch("work.undo", run_id=link(s, id_, task)["undo"]))
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    assert ok(s.dispatch("work.doctor"))["findings"] == []


def test_repair_leaves_a_slow_call_that_ended_after_it_had_looked(s, monkeypatch, clock):
    """It looked like a killed one; its rows are written by the time that repair comes to it."""
    task = new(s, "Load erp")

    def pressed(*_: Any, **__: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(WorkCatalog, "changing", pressed)
        patch.setattr(Making, "take_back", lambda _: None)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("work.update", task=task, title="Load the erp")
    take_back, ended = WorkCatalog.take_back, list[bool]()

    def ends_first(catalog: WorkCatalog, run_id: str) -> Any:
        ended.append(catalog.end(run_id))
        return take_back(catalog, run_id)

    monkeypatch.setattr(WorkCatalog, "take_back", ends_first)
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    ok(s.dispatch("work.doctor", repair=True))
    assert ended == [True] and titles(s) == ["Load the erp"]


def test_a_title_given_by_a_call_that_repair_took_for_a_killed_one_goes_back(s, monkeypatch, clock):
    task = new(s, "Load erp")

    def meanwhile() -> None:
        with inline_session(modules=(toft_work.MODULE,)) as other:
            repaired(other, clock)

    act_before(monkeypatch, Tasks, "rename", meanwhile)
    refused(s.dispatch("work.update", task=task, title="Load the erp"), "TASK_BUSY")
    assert titles(s) == ["Load erp"]


def test_a_call_ends_as_made_when_another_window_was_asked_for_the_same_meanwhile(s, monkeypatch):
    """That one found the title and the link given already."""
    id_, task = start(s, "Billing"), new(s, "Load erp")
    for operation, given in (
        ("work.update", {"task": task, "title": "Load the erp"}),
        ("work.initiative_link", {"initiative": id_, "things": [task]}),
    ):
        act_before(monkeypatch, WorkCatalog, "changing", in_another_window(operation, **given))
        ok(s.dispatch(operation, **given))
    assert titles(s) == ["Load the erp"]
    assert [one["title"] for one in initiative(s, id_)["tasks"]] == ["Load the erp"]
    assert ok(s.dispatch("work.doctor"))["findings"] == []
