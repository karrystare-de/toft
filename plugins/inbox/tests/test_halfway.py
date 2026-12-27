"""A capture, a sorting or a deleting that a kill or Ctrl-C ends between its steps: its Undo takes
back all that was done of it, and the same call again leaves things as if nothing had stopped."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import inline_session
from toft_docs import making
from toft_inbox.catalog import InboxCatalog

from .conftest import MODULES, capture, ok, refused

type Call = tuple[str, dict[str, Any]]


SHOW = {"document": ("docs.show", "doc"), "library_file": ("docs.library_show", "file")}


def state(s: Session) -> tuple[Any, ...]:
    """All that is there and not in the trash, as a person sees it; without what docs made only
    halfway, which its own doctor sees to."""
    found, says = [], {}
    for one in ok(s.dispatch("artifacts.find", wide=True))["artifacts"]:
        if one["type"] in SHOW:
            operation, name = SHOW[one["type"]]
            shown = s.dispatch(operation, **{name: one["id"]})
            says[one["id"]] = shown.report.get("text")
            if not shown.ok:
                continue
        if one["type"] != "scope":
            found.append(one)
    # a file that is added again beside such a rest gets a number from docs
    names = {one["id"]: one["name"].replace(" (2)", "") for one in found}
    things = []
    for one in found:
        links = ok(s.dispatch("artifacts.linked", ids=[one["id"]]))["links"]
        ends = [(link["direction"], link["type"], names.get(link["id"])) for link in links]
        things.append((
            one["type"], names[one["id"]], one["kind"], one["unsorted"], one["tags"],
            says.get(one["id"]), sorted(end for end in ends if end[2] is not None),
        ))  # fmt: skip
    tasks = ok(s.dispatch("work.list", status="all"))["tasks"]
    return (
        sorted(things, key=str),
        sorted((one["title"], one["status"], one["due"]) for one in tasks),
    )


class Homes:
    """Copies of the home after each step of a call, as a kill leaves it there."""

    def __init__(self, to: Path) -> None:
        self.to, self.kept, self.seen = to, list[Path](), set[bytes]()

    def keep(self) -> None:
        folder = toft_home() / "tenants" / "t" / "catalogs"
        held = b"|".join(
            file.read_bytes()
            for name in ("work", "docs", "artifacts", "inbox")
            for file in sorted(folder.glob(f"{name}.sqlite*"))
            if not file.name.endswith("-shm")
        )
        if held not in self.seen:
            self.seen.add(held)
            self.kept.append(self.to / str(len(self.kept)))
            shutil.copytree(toft_home(), self.kept[-1], ignore=shutil.ignore_patterns("*-shm"))


@contextmanager
def after_each_step(monkeypatch: pytest.MonkeyPatch, act: Callable[[], None]) -> Iterator[None]:
    """Run `act` after each call of another module and each write of the Inbox's own."""
    call, write = HandlerContext.dispatch, InboxCatalog.transaction

    def dispatch(self: HandlerContext, *args: Any, **params: Any) -> Any:
        result = call(self, *args, **params)
        act()
        return result

    @contextmanager
    def transaction(self: InboxCatalog) -> Iterator[None]:
        with write(self):
            yield
        act()

    with monkeypatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", dispatch)
        patch.setattr(InboxCatalog, "transaction", transaction)
        yield


@contextmanager
def session_in(monkeypatch: pytest.MonkeyPatch, home: Path) -> Iterator[Session]:
    monkeypatch.setenv("TOFT_HOME", str(home))
    with inline_session(modules=MODULES) as s:
        yield s


def about(s: Session) -> str:
    return str(ok(s.dispatch("docs.new", title="Lock notes"))["id"])


def a_note(s: Session, _: Path) -> Call:
    return "inbox.capture", {"text": "Load failed #ops\nbody", "about": about(s), "once": "w"}


def over_a_rest(s: Session, _: Path) -> Call:
    """A document of its title was made only halfway: the capture finishes that one."""
    real = HandlerContext.dispatch

    def dies(self: HandlerContext, operation: str, *args: Any, **params: Any) -> Any:
        done = real(self, operation, *args, **params)
        if operation == "artifacts.register":
            raise KeyboardInterrupt
        return done

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", dies)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.new", title="Load failed", kind="problem")
    assert ok(s.dispatch("artifacts.find", name="Load failed"))["artifacts"]
    return "inbox.capture", {"text": "Load failed\nbody", "once": "w"}


def a_task(s: Session, _: Path) -> Call:
    given = {"text": "Call Anna fri", "kind": "task", "about": about(s), "once": "w"}
    return "inbox.capture", given


def a_line(s: Session, _: Path) -> Call:
    capture(s, "Earlier", kind="log")
    return "inbox.capture", {"text": "Restarted", "kind": "log", "once": "w"}


def a_file(s: Session, folder: Path) -> Call:
    (folder / "load.txt").write_text("rows", "utf-8")
    return "inbox.capture", {"file": str(folder / "load.txt"), "about": about(s), "once": "w"}


def two(s: Session, **more: Any) -> list[str]:
    return [capture(s, f"Load {n} failed\nbody", **more)["id"] for n in range(2)]


def as_problems(s: Session, _: Path) -> Call:
    ok(s.dispatch("work.initiative_create", name="Oracle move", goal="Off 11g"))
    captures = two(s)
    link = {"source": captures[1], "type": "part_of", "target": "Oracle move"}
    ok(s.dispatch("artifacts.link", **link))  # it is the owner's, and stays
    given = {"as_": "problem", "initiative": "Oracle move", "about": about(s)}
    return "inbox.sort", {"captures": captures, **given}


def as_tasks(s: Session, _: Path) -> Call:
    ok(s.dispatch("work.initiative_create", name="Oracle move", goal="Off 11g"))
    one = capture(s, "Load failed\nbody", about=about(s))["id"]
    return "inbox.sort", {"captures": [one], "as_": "task", "initiative": "Oracle move"}


def with_words(s: Session, _: Path) -> Call:
    (one, _other) = two(s)
    given = {"as_": "problem", "title": "The load failed", "tags": ["dwh"]}
    return "inbox.sort", {"captures": [one], **given}


def deleted(s: Session, folder: Path) -> Call:
    (folder / "load.txt").write_text("rows", "utf-8")
    file = capture(s, file=str(folder / "load.txt"))["id"]
    note = capture(s, "A note")["id"]
    return "inbox.delete", {"captures": [*two(s, kind="task"), file, note]}


CASES = (a_note, over_a_rest, a_task, a_line, a_file, as_problems, as_tasks, with_words, deleted)


CALLS = []


def stopped(s: Session, monkeypatch, tmp_path: Path, case: Any) -> tuple[Any, ...]:
    """What the call gave, the state before it and after it, and the home after each step of it."""
    (folder := tmp_path / "given").mkdir()
    operation, params = case(s, folder)
    CALLS.append((operation, params))
    before, homes = state(s), Homes(tmp_path)
    homes.keep()
    with after_each_step(monkeypatch, homes.keep):
        done = s.dispatch(operation, **params)
        assert done.ok
    return done, before, state(s), homes.kept[:-1]


def tidied(s: Session, clock: Any) -> tuple[Any, ...]:
    """The state, once work's doctor saw to a task that a kill left half made."""
    was, clock.at = clock.at, datetime.now().astimezone() + timedelta(minutes=2)
    ok(s.dispatch("work.doctor", repair=True))
    clock.at = was
    return state(s)


@pytest.mark.parametrize("case", CASES)
def test_undo_takes_back_all_that_a_killed_call_did(s, monkeypatch, tmp_path, clock, case):
    done, before, _, homes = stopped(s, monkeypatch, tmp_path, case)
    ran = done.run_id
    offered = []
    for home in homes:
        with session_in(monkeypatch, home) as after:
            changes = ok(after.dispatch("inbox.undoable"))["changes"]
            mine = [one for one in changes if one["run_id"] == ran]
            offered.append(len(mine))
            for one in mine:
                ok(after.dispatch("inbox.undo", run_id=one["run_id"]))
            assert tidied(after, clock) == before, home.name
            assert ran not in str(ok(after.dispatch("inbox.undoable")))
    assert offered == sorted(offered) and offered[-1] == 1  # from its first step on


@pytest.mark.parametrize("case", CASES)
def test_the_same_call_again_ends_what_a_killed_one_began(s, monkeypatch, tmp_path, clock, case):
    whole, _, after_it, homes = stopped(s, monkeypatch, tmp_path, case)
    wrong = {}
    for home in homes:
        with session_in(monkeypatch, home) as after:
            done = after.dispatch(*CALLS[-1][:1], **CALLS[-1][1])
            if not done.ok and done.errors[0].code != "CAPTURE_NOT_FOUND":  # it was all done
                wrong[home.name] = done.errors[0].code, done.errors[0].message
            for name in ("day", "at"):  # where a line of the log is
                assert done.report.get(name) == whole.report.get(name), home.name
            if (now := tidied(after, clock)) != after_it:
                wrong.setdefault(home.name, now)
    for one in wrong.items():
        print(one)
    assert not wrong


@pytest.mark.parametrize("after", [False, True], ids=["before a step", "after a step"])
@pytest.mark.parametrize("case", [a_note, a_task, a_line, as_problems, as_tasks, with_words])
def test_undo_takes_back_all_that_a_call_did_when_ctrl_c_ends_it(
    s, monkeypatch, tmp_path, case, after
):
    operation, params = case(s, tmp_path)
    params.pop("once", None)  # or the next would find this one
    before, real, left = state(s), HandlerContext.dispatch, [0]

    def dispatch(self: HandlerContext, *args: Any, **given: Any) -> Any:
        left[0] -= self.module == "inbox"
        if left[0] == 0 and self.module == "inbox" and not after:
            raise KeyboardInterrupt
        result = real(self, *args, **given)
        if left[0] == 0 and self.module == "inbox":
            raise KeyboardInterrupt
        return result

    for step in range(1, 20):
        left[0] = step
        with monkeypatch.context() as patch:
            patch.setattr(HandlerContext, "dispatch", dispatch)
            try:
                ok(s.dispatch(operation, **params))
                break
            except KeyboardInterrupt:
                pass
        for one in ok(s.dispatch("inbox.undoable"))["changes"]:
            if one["operation"] == operation and state(s) != before:
                ok(s.dispatch("inbox.undo", run_id=one["run_id"]))
        assert state(s) == before, step
    assert step > 1


def ended_after(s: Session, monkeypatch, ended: str, operation: str, **params: Any) -> str:
    """Run `operation`, end it right after the call of `ended` that it makes; its run."""
    real = HandlerContext.dispatch

    def dispatch(self: HandlerContext, op: str, *args: Any, **given: Any) -> Any:
        result = real(self, op, *args, **given)
        if op == ended and self.module == "inbox":
            raise KeyboardInterrupt
        return result

    with monkeypatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", dispatch)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch(operation, **params)
    (last, *_) = ok(s.dispatch("inbox.undoable"))["changes"]
    assert last["operation"] == operation
    return str(last["run_id"])


@pytest.mark.parametrize("rest", [False, True], ids=["new", "over one made halfway"])
def test_undo_knows_a_document_whose_making_was_ended_at_its_very_end(s, monkeypatch, rest):
    if rest:
        over_a_rest(s, Path())
    before = state(s)

    def ends(*args: Any) -> None:
        real(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        real = making.add_text
        patch.setattr(making, "add_text", ends)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("inbox.capture", text="Load failed\nbody")
    assert state(s) != before
    (one,) = ok(s.dispatch("inbox.undoable"))["changes"]
    ok(s.dispatch("inbox.undo", run_id=one["run_id"]))
    assert state(s) == before


CHANGED: dict[str, Callable[[Session, str], Any]] = {
    "another title": lambda s, id_: s.dispatch("docs.rename", doc=id_, to="Another"),
    "another text": lambda s, id_: s.dispatch("docs.save", doc=id_, text="She said yes"),
    "a tag": lambda s, id_: s.dispatch("artifacts.tag", id=id_, tags=["dwh"]),
    "pinned": lambda s, id_: s.dispatch("artifacts.views", action="pin", id=id_),
    "typed": lambda s, id_: s.dispatch("docs.draft", id=id_, text="She said", base=1),
    "typed in a form": lambda s, id_: s.dispatch(
        "artifacts.draft", save="docs.rename", of=id_, texts={"to": "Anna called"}
    ),
}


@pytest.mark.parametrize("what", CHANGED)
def test_what_was_changed_since_the_kill_is_not_taken_back(s, monkeypatch, what):
    run = ended_after(s, monkeypatch, "docs.new", "inbox.capture", text="Call Anna")
    (one,) = ok(s.dispatch("inbox.list"))["captures"]
    ok(CHANGED[what](s, one["id"]))
    before = state(s)
    refused(s.dispatch("inbox.undo", run_id=run), "CHANGED_SINCE")
    assert state(s) == before


def test_a_task_that_was_changed_since_the_kill_stays_beside_the_new_one(s, monkeypatch):
    note = capture(s, "Call Anna")["id"]
    ended_after(s, monkeypatch, "work.add", "inbox.sort", captures=[note], as_="task")
    (made,) = ok(s.dispatch("work.list"))["tasks"]
    ok(s.dispatch("work.update", task=made["id"], due="2027-02-01"))
    ok(s.dispatch("inbox.sort", captures=[note], as_="task"))
    dues = [one["due"] for one in ok(s.dispatch("work.list"))["tasks"]]
    assert sorted(dues, key=str) == ["2027-02-01", None]


def test_a_note_that_came_back_from_the_trash_leaves_the_task_it_was(s):
    note = capture(s, "Call Anna")["id"]
    ok(s.dispatch("inbox.sort", captures=[note], as_="task"))
    ok(s.dispatch("docs.restore", doc=note))
    ok(s.dispatch("inbox.sort", captures=[note], as_="task"))
    assert len(ok(s.dispatch("work.list"))["tasks"]) == 2


def test_an_undo_that_was_killed_does_not_skip_a_note_that_was_changed_after_it(s, monkeypatch):
    made = capture(s, "Call Anna")
    real = HandlerContext.dispatch

    def dies(self: HandlerContext, op: str, *args: Any, **given: Any) -> Any:
        if op == "docs.delete":
            raise KeyboardInterrupt
        return real(self, op, *args, **given)

    with monkeypatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", dies)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("inbox.undo", run_id=made["undo"])
    ok(s.dispatch("docs.save", doc=made["id"], text="She said yes"))
    refused(s.dispatch("inbox.undo", run_id=made["undo"]), "CHANGED_SINCE")
    assert len(ok(s.dispatch("inbox.list"))["captures"]) == 1


def test_a_capture_that_was_ended_is_found_again_when_its_undo_is_over(s, monkeypatch, clock):
    given = {"text": "Restarted", "kind": "log", "once": "w"}
    ended_after(s, monkeypatch, "docs.daily_line", "inbox.capture", **given)
    first = capture(s, **given)
    clock.later(hours=2)
    again = capture(s, **given)
    told = {"already": True, "day": "2026-12-21", "at": "09:00"}
    assert told.items() <= first.items() and told.items() <= again.items()
    assert ok(s.dispatch("docs.show", doc=first["id"]))["text"].count("Restarted") == 1


def test_a_capture_that_is_refused_leaves_no_change_to_undo(s):
    given = {"text": "Call Anna\npassword=Hunter2-Zx91!", "kind": "task"}
    refused(s.dispatch("inbox.capture", **given), "SECRET_IN_TEXT")
    assert ok(s.dispatch("inbox.undoable"))["changes"] == []
