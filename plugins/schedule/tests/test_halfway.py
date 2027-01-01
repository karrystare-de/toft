"""A change that stops between its two catalogs, killed or by Ctrl-C: it is made or it is not, and
what a kill leaves, `schedule.doctor --repair` ends or takes back. So the schedule is always as it
is with no kill: as before the change, or as after it."""

from __future__ import annotations

import itertools
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import act_before, inline_session
from toft_schedule.catalog import ScheduleCatalog
from toft_schedule.entries import Entries
from toft_schedule.halfway import Making

from .conftest import MODULES, listed, new, ok, refused, remove, rows, show, update
from .files import calendar, event, saved

ALL = "2026-12-01..2027-03-31"


def shown(s: Session) -> list[tuple[Any, ...]]:
    return [(one["title"], one["start"], one["end"], one["kind"], one["changed"])
            for one in listed(s, ALL)]  # fmt: skip


def state(s: Session) -> tuple[Any, ...]:
    """What a person sees of the schedule: each day of each entry, and its links."""
    lines = shown(s)
    found = ok(s.dispatch("artifacts.find", status="active", wide=True))["artifacts"]
    linked = [(one["name"], [link["name"] for link in show(s, one["id"])["links"]])
              for one in found if one["type"] == "schedule_entry"]  # fmt: skip
    return lines, sorted(linked), sorted(one["name"] for one in found)


@contextmanager
def at_each_step(monkeypatch: pytest.MonkeyPatch, act: Callable[[], None]) -> Iterator[None]:
    """Run `act` after each step of a call: one is what may have changed one of the level's two
    catalogs, a call of another module or a transaction of this one."""
    dispatch, real = HandlerContext.dispatch, ScheduleCatalog.transaction

    def stepping(*args: Any, **kwargs: Any) -> Any:
        result = dispatch(*args, **kwargs)
        act()
        return result

    @contextmanager
    def transaction(catalog: ScheduleCatalog) -> Iterator[None]:
        with real(catalog):
            yield
        act()

    with monkeypatch.context() as patch:
        patch.setattr(ScheduleCatalog, "transaction", transaction)
        patch.setattr(HandlerContext, "dispatch", stepping)
        yield


class Homes:
    """Copies of the home, as a kill leaves it."""

    def __init__(self, to: Path) -> None:
        self.to, self.kept, self.seen = to, list[Path](), set[bytes]()

    def keep(self) -> None:
        """Another one, when what the level's two catalogs hold is no longer as in the last."""
        files = [catalogs() / f"{name}.sqlite{end}" for name in ("schedule", "artifacts")
                 for end in ("", "-wal")]  # fmt: skip
        held = b"|".join(file.read_bytes() if file.exists() else b"" for file in files)
        if held not in self.seen:
            self.seen.add(held)
            self.kept.append(self.to / str(len(self.kept)))
            shutil.copytree(toft_home(), self.kept[-1], ignore=shutil.ignore_patterns("*-shm"))


@contextmanager
def session_in(monkeypatch: pytest.MonkeyPatch, home: Path) -> Iterator[Session]:
    monkeypatch.setenv("TOFT_HOME", str(home))
    with inline_session(modules=MODULES) as s:
        yield s


def repaired(s: Session, clock: Any) -> tuple[Any, ...]:
    """The state, once repair has run two minutes later and finds nothing any more."""
    was, clock.at = clock.at, datetime.now(UTC) + timedelta(minutes=2)
    ok(s.dispatch("schedule.doctor", repair=True))
    assert ok(s.dispatch("schedule.doctor"))["findings"] == []
    clock.at = was
    return state(s)


def series(s: Session) -> str:
    """A meeting that repeats, with a changed day, a removed one and a link."""
    new(s, "The plan"), new(s, "The notes")
    id_ = new(s, "Review", "2026-12-03", repeat="weekly", about=["The plan"])
    update(s, id_, on="24 Dec", at="10:00", title="Early")
    remove(s, id_, on="31 Dec")
    return id_


def a_create(s: Session) -> tuple[str, dict[str, Any]]:
    new(s, "Review")  # one of the same title is there already
    return "schedule.create", {"title": "Review", "day": "fri", "at": "9", "about": ["Review"]}


def a_renaming(s: Session) -> tuple[str, dict[str, Any]]:
    given = {"title": "Renamed", "at": "16:00", "about": ["The notes"]}
    return "schedule.update", {"entry": series(s), "every": True, **given}


def a_link(s: Session) -> tuple[str, dict[str, Any]]:
    return "schedule.update", {"entry": series(s), "every": True, "about": ["The notes"]}


def a_day(s: Session) -> tuple[str, dict[str, Any]]:
    return "schedule.update", {"entry": series(s), "on": "7 Jan", "title": "New", "at": "16:00"}


def a_removal(s: Session) -> tuple[str, dict[str, Any]]:
    return "schedule.remove", {"entry": series(s), "every": True}


def an_import(s: Session) -> tuple[str, dict[str, Any]]:
    new(s, "Review")
    times = "DTSTART:20261224T133000Z\nDURATION:PT45M"
    events = (event(times, title="Review"), event(f"{times}\nRRULE:FREQ=DAILY;COUNT=3", uid="two"))
    return "schedule.import", {"file": saved(toft_home().parent, calendar(*events))}


CHANGES = {
    "a create": a_create, "a renaming": a_renaming, "a link": a_link, "a day": a_day,
    "a removal": a_removal, "an import": an_import,
}  # fmt: skip
UNDONE = [(name, undone) for name in CHANGES for undone in (False, True)]
NAMES = [f"{'the undo of ' if undone else ''}{name}" for name, undone in UNDONE]


@pytest.fixture
def change(request, s) -> tuple[str, dict[str, Any]]:
    """An operation and its params, for `CHANGES`' name; or the undo of it."""
    name, undone = request.param
    operation, params = CHANGES[name](s)
    if undone:
        return "schedule.undo", {"run_id": ok(s.dispatch(operation, **params))["undo"]}
    return operation, params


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
    assert before != after and len(homes.kept) >= 3
    ends = []
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            ends.append(repaired(killed, clock))
    assert [end in (before, after) for end in ends] == [True] * len(ends)
    assert (ends[0], ends[-1]) == (before, after)


@pytest.mark.parametrize("change", UNDONE, indirect=True, ids=NAMES)
def test_ctrl_c_at_any_step_leaves_the_change_made_or_not(s, monkeypatch, tmp_path, clock, change):
    """Also just after it was written: then it is made, and no title or link of it is taken away."""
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
                if operation != "schedule.undo":  # the call takes it back itself, with no repair
                    whole.append(shown(pressed))
                ends.append(repaired(pressed, clock))
                continue
            after = state(pressed)
            break
    assert before != after and len(ends) >= 3
    assert [end in (before, after) for end in ends] == [True] * len(ends)
    assert ends[0] == before and ends[-1] == after
    assert all(lines in (before[0], after[0]) for lines in whole)


@pytest.mark.parametrize(
    ("whole", "step"),
    [(True, "marks"), (False, "marks"), (True, "register")],
    ids=["at its end", "still at it", "before it made any"],
)
def test_a_call_that_repair_took_for_a_killed_one_changes_nothing(
    s, monkeypatch, clock, whole, step
):
    """It took minutes, and repair ran in another window meanwhile, or runs still: what the call
    makes would have no title any more."""
    new(s, "Review")
    before = state(s)

    def pressed() -> None:
        raise KeyboardInterrupt

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            if whole:
                repaired(other, clock)
                return
            act_before(monkeypatch, Entries, "unregister", pressed)
            with pytest.raises(KeyboardInterrupt):
                repaired(other, clock)
        clock.on("2026-12-21")

    act_before(monkeypatch, Entries, step, meanwhile)
    refused(s.dispatch("schedule.create", title="Talk", day="fri", at="9"), "ENTRY_BUSY")
    assert state(s) == before == repaired(s, clock)


def test_an_entry_that_was_changed_in_between_is_not_written_over(s, monkeypatch):
    """Another window moved it between the look and the change."""
    id_ = new(s, "Review", repeat="weekly")

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            update(other, id_, on="24 Dec", at="10:00")

    act_before(monkeypatch, Entries, "rename", meanwhile)
    refused(s.dispatch("schedule.update", entry=id_, every=True, title="Grants", at="16:00"),
            "ENTRY_CHANGED")  # fmt: skip
    assert [(one["title"], one["at"]) for one in listed(s)] == [("Review", "10:00")]
    assert ok(s.dispatch("schedule.doctor"))["findings"] == []


@pytest.mark.parametrize(
    ("given", "step", "code", "left"),
    [
        ({"title": "Grants"}, (Entries, "rename"), "ENTRY_RENAMED", ("Grants", ["Dinner"])),
        ({"about": ["Talk"]}, (Making, "relink"), "LINK_GONE", ("Review", ["Talk"])),
        (
            {"title": "Grants", "about": ["Talk"]},
            (Entries, "rename"),
            "ENTRY_RENAMED",
            ("Grants", ["Talk"]),
        ),
    ],
    ids=["title", "links", "both, refused at the first"],
)
def test_what_another_window_changed_first_stays(s, monkeypatch, given, step, code, left):
    """The same change: what was refused here is not taken back there."""
    new(s, "Talk"), new(s, "Dinner")
    id_ = new(s, "Review", about=["Dinner"])

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            update(other, id_, **given)

    act_before(monkeypatch, *step, meanwhile)
    refused(s.dispatch("schedule.update", entry=id_, **given), code)
    now = show(s, id_)
    assert (now["title"], [one["name"] for one in now["links"]]) == left


def test_repair_leaves_what_the_same_call_did_again_after_the_kill(s, monkeypatch, tmp_path, clock):
    """Its owner asked for it twice and saw it made: also where the killed call had made it."""
    operation, params = a_renaming(s)
    homes = Homes(tmp_path / "kills")
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch(operation, **params))
    s.close()
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            ok(killed.dispatch(operation, **params))
            asked = state(killed)
            assert repaired(killed, clock) == asked


def killed(s: Session, monkeypatch: pytest.MonkeyPatch, title: str) -> None:
    """What a kill leaves of a create: its artifact and its record, and no row."""

    def pressed(*_: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Entries, "marks", pressed)
        patch.setattr(Making, "take_back", lambda _: None)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("schedule.create", title=title, day="fri", at="9")


def test_a_repair_that_gives_an_entry_a_new_id_and_stops_is_ended_by_the_next(
    s, monkeypatch, tmp_path, clock
):
    """All that is linked to it follows: also what a kill found under neither id."""
    id_ = series(s)
    new(s, "Dinner", about=["Review"])
    rows("DELETE FROM artifacts WHERE id = ?", id_, module="artifacts")
    homes = Homes(tmp_path / "kills")
    homes.keep()
    with at_each_step(monkeypatch, homes.keep):
        ok(s.dispatch("schedule.doctor", repair=True))
    after = state(s)
    assert f"Recovered entry {id_}" in str(after) and len(homes.kept) > 2
    s.close()
    for home in homes.kept:
        with session_in(monkeypatch, home) as killed:
            assert repaired(killed, clock) == after


def test_repair_says_which_links_it_leaves_as_they_were_changed_since(s, monkeypatch, clock):
    """What it was about before is gone by then, so it can't be about that again."""
    plan = ok(s.dispatch("schedule.create", title="The plan", day="fri", at="9"))
    new(s, "The notes")
    id_ = new(s, "Review", about=["The plan"])

    def pressed(*_: Any, **__: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(ScheduleCatalog, "changing", pressed)
        patch.setattr(Making, "take_back", lambda _: None)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("schedule.update", entry=id_, about=["The notes"])
    ok(s.dispatch("schedule.undo", run_id=plan["undo"]))
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    mended = s.dispatch("schedule.doctor", repair=True)
    (found,), (said,) = mended.report["findings"], mended.warnings
    run_id = found["what"].rpartition(" ")[2]
    assert mended.report["repaired"][0]["outcome"] == "fixed"
    assert said.code == "LINKS_CHANGED" and run_id in said.message and run_id in str(said.hint)
    assert [one["name"] for one in show(s, id_)["links"]] == ["The notes"]
    assert ok(s.dispatch("schedule.doctor"))["findings"] == []


def titles(s: Session) -> list[str]:
    found = ok(s.dispatch("artifacts.find", type="schedule_entry", status="all"))["artifacts"]
    return sorted(one["name"] for one in found)


def test_repair_spares_an_entry_of_the_same_title_that_is_just_being_made(s, monkeypatch, clock):
    """It has its artifact and no row yet, as what a kill left of the other one has."""
    clock.at = datetime.now(UTC) - timedelta(minutes=2)
    act_before(monkeypatch, Entries, "register", lambda: clock.move(minutes=2))  # it took so long
    killed(s, monkeypatch, "Talk")
    clock.at = datetime.now(UTC) + timedelta(seconds=50)  # the killed one's artifact is as young

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            ok(other.dispatch("schedule.doctor", repair=True))

    act_before(monkeypatch, Entries, "marks", meanwhile)
    id_ = new(s, "Talk", "fri", at="11")
    assert show(s, id_)["title"] == "Talk" and titles(s) == ["Talk", "Talk"]
    clock.at = datetime.now(UTC) + timedelta(minutes=2)  # now the other one can be told apart
    ok(s.dispatch("schedule.doctor", repair=True))
    assert titles(s) == ["Talk"] and show(s, id_)["at"] == "11:00"
    assert ok(s.dispatch("schedule.doctor"))["findings"] == []


def test_repair_spares_a_change_that_just_began(s, monkeypatch, clock):
    clock.at = datetime.now(UTC)

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            assert ok(other.dispatch("schedule.doctor", repair=True))["findings"] == []

    act_before(monkeypatch, Entries, "marks", meanwhile)
    assert show(s, new(s, "Talk", "fri", at="9"))["title"] == "Talk"


def test_repair_spares_what_lost_its_row_before_the_killed_call_began(s, monkeypatch, clock):
    """Nothing knows when that one was, so its owner says what becomes of it."""
    clock.at = datetime.now(UTC)
    lost = new(s, "Talk", "fri", at="9")
    rows("DELETE FROM entries")
    clock.at = datetime.now(UTC)
    killed(s, monkeypatch, "Talk")
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    s.dispatch("schedule.doctor", repair=True)
    (left,) = s.dispatch("schedule.doctor").report["findings"]
    assert lost in left["fix"] and titles(s) == ["Talk"]


def catalogs() -> Path:
    return toft_home() / "tenants" / "t" / "catalogs"


def written() -> list[Any]:
    """The rows of the entries and their days, as another program reads them."""
    with closing(sqlite3.connect(catalogs() / "schedule.sqlite")) as other:
        return [other.execute(f"SELECT * FROM {table}").fetchall() for table in ("entries", "days")]


@pytest.mark.parametrize("name", ["schedule", "artifacts"])
@pytest.mark.parametrize("change", UNDONE, indirect=True, ids=NAMES)
def test_a_change_is_made_once_its_rows_are_written(s, monkeypatch, tmp_path, clock, change, name):
    """Another program holds a catalog from then on for longer than a call waits: what is left to
    do is a warning, and repair does it. An answer that says it failed would have the change made
    twice."""
    operation, params = change
    copy, before, rows_before = Homes(tmp_path / "copy"), state(s), written()
    copy.keep()
    monkeypatch.setattr("toft.core.catalog.BUSY_TIMEOUT_MS", 50)
    real, held = ScheduleCatalog.transaction, list[sqlite3.Connection]()

    @contextmanager
    def transaction(catalog: ScheduleCatalog) -> Iterator[None]:
        with real(catalog):
            yield
        if not held and written() != rows_before:
            held.append(sqlite3.connect(catalogs() / f"{name}.sqlite", isolation_level=None))
            held[0].execute("BEGIN IMMEDIATE")

    with monkeypatch.context() as patch:
        patch.setattr(ScheduleCatalog, "transaction", transaction)
        result = s.dispatch(operation, **params)
    held[0].execute("ROLLBACK")
    held[0].close()
    assert result.ok, result.errors
    assert all("is made" in one.message or "is undone" in one.message for one in result.warnings)
    assert all(one.hint for one in result.warnings)
    after = repaired(s, clock)
    s.close()
    with session_in(monkeypatch, copy.kept[0]) as other:
        ok(other.dispatch(operation, **params))
        assert after == state(other) != before
