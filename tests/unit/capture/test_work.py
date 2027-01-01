"""What toft does for the window, with its own operations in a home of the test: by the same draft
and the same capture as the console's box."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator
from dataclasses import replace

import pytest

from toft import modules
from toft.capture.thoughts import File, Thought, new_id
from toft.capture.work import ASKS_ABOVE, Home, Worker
from toft.core import terminal
from toft.core.errors import HandlerError
from toft.core.tenant import last_worked, toft_home
from toft.session import Session
from toft.storage import StorageConfig

from .conftest import Desk, refused, tenant

LOOKS_SECRET = "password=" + "Hunter2" * 3


@pytest.fixture
def home() -> Iterator[Home]:
    tenant("create", "acme")
    home = Home(toft_home())
    yield home
    home.close()


def waiting(level: str = "acme") -> list[tuple[str, str]]:
    """What waits in the level's Inbox: what it is, and its title."""
    with Session(level, record=False) as session:
        listed = session.read("inbox.list").raise_for_error().report["captures"]
    return [(one["type"], one["name"]) for one in listed]


def drafts(level: str = "acme") -> list[dict]:
    with Session(level, record=False) as session:
        found = session.read("artifacts.drafts", save="inbox.capture")
    return found.raise_for_error().report["drafts"]


def test_a_task_is_captured_with_what_its_line_says(home):
    thought = Thought(text="Ask the DBA fri #oracle", picked="task", number=4)
    line = home.read("acme", thought.text, "task", ())
    assert (line.title, [one["what"] for one in line.read]) == ("Ask the DBA", ["day", "tag"])
    captured = home.capture("acme", thought)
    assert captured.report["name"] == "Ask the DBA" and captured.run_id
    assert waiting() == [("task", "Ask the DBA")]
    assert drafts() == []


def test_it_has_the_modules_it_is_given_and_no_other(home):
    with contextlib.closing(Home(toft_home(), modules.MANAGING)) as without:
        with pytest.raises(HandlerError) as refused_:
            without.read("acme", "Call Anna", "task", ())
        assert refused_.value.code == "UNKNOWN_OPERATION"  # the plugin `inbox` is not among them
    assert home.read("acme", "Call Anna", "task", ()).title == "Call Anna"


def test_the_same_one_sent_again_is_there_once_and_one_that_was_changed_is_another(home):
    thought = Thought(text="Call Anna", number=1)
    first, again = home.capture("acme", thought), home.capture("acme", thought)
    assert first.report["id"] == again.report["id"] and again.report["already"]
    assert not again.was_there
    home.capture("acme", replace(thought, id=new_id(), text="Call Anna and Bo"))
    assert sorted(name for _, name in waiting()) == ["Call Anna", "Call Anna and Bo"]


def test_an_undo_takes_it_away_again(home):
    captured = home.capture("acme", Thought(text="Call Anna", number=1))
    home.undo("acme", captured)
    assert waiting() == []


@pytest.mark.parametrize("kind", ["note", "task"])
def test_an_undo_of_what_is_undone_already_is_done(home, kind):
    captured = home.capture("acme", Thought(text="Call Anna", picked=kind, number=1))
    home.undo("acme", captured)
    home.undo("acme", captured)


def test_an_undo_of_what_was_changed_since_is_refused(home):
    captured = home.capture("acme", Thought(text="Call Anna", number=1))
    with Session("acme", record=False) as session:
        asked = {"doc": captured.report["id"], "to": "Call Bo"}
        session.dispatch("docs.rename", **asked).raise_for_error()
    with pytest.raises(HandlerError) as error:
        home.undo("acme", captured)
    assert error.value.code == "CHANGED_SINCE"


def test_what_is_typed_is_a_draft_that_the_console_lists_as_not_captured(home):
    thought = Thought(text="Call Anna fri", picked="task", keep=("fri",), number=2)
    assert home.keep("acme", thought) == home.keep("acme", thought)
    (draft,) = drafts()
    assert draft["of"] == f"sent:window-{thought.id}"
    assert draft["texts"] == {"text": "Call Anna fri", "kind": "task", "keep": ["fri"]}


def test_the_next_window_finds_it_and_goes_on_from_it(home):
    thought = Thought(text="Call Anna", picked="idea", number=2)
    home.keep("acme", thought)
    (left,) = home.left("acme")
    assert (left.id, left.text, left.picked) == (thought.id, "Call Anna", "idea")
    assert left.typed_at is not None
    on = left.changed(text="Call Anna and Bo")  # the window has it as another by then
    assert home.keep("acme", on).ours
    assert [one["texts"]["text"] for one in drafts()] == ["Call Anna and Bo"]
    home.keep("acme", on.changed(text=""))
    assert drafts() == []


def test_one_that_was_captured_just_as_its_window_ended_is_not_captured_twice(home):
    thought = Thought(text="Call Anna", number=3)
    home.keep("acme", thought)
    with Session("acme", record=False) as session:  # and then nobody dropped the draft
        session.dispatch("inbox.capture", text="Call Anna", once=thought.once).raise_for_error()
    (left,) = home.left("acme")
    assert home.capture("acme", left).report["already"]
    assert (waiting(), drafts()) == ([("document", "Call Anna")], [])


@pytest.mark.parametrize("does", ["captures", "discards"])
def test_a_draft_that_the_console_takes_is_no_longer_the_windows(home, does):
    thought = Thought(text="Call Anna", number=1)
    assert home.keep("acme", thought).ours
    assert home.keep("acme", thought.changed(text="Call Anna on")).ours
    with Session("acme", record=False) as session:  # as `console.screens.drafts.Saves` does it
        place = {"save": "inbox.capture", "of": f"sent:window-{thought.id}"}
        now = session.read("artifacts.typed", **place).raise_for_error().report
        if does == "captures":
            given = {"text": now["texts"]["text"], "once": f"window-{thought.id}"}
            session.dispatch("inbox.capture", **given).raise_for_error()
        page = {"base": now["edit"], "writer": "a-page", "number": 3}
        session.dispatch("artifacts.draft", **place, **page).raise_for_error()
    assert not home.keep("acme", replace(thought, text="Call Anna on Monday", number=3)).ours


def test_one_that_the_console_captured_too_is_there_once(home):
    thought = Thought(text="Call Anna", number=1)
    home.keep("acme", thought)
    with Session("acme", record=False) as session:
        once = f"window-{thought.id}"
        session.dispatch("inbox.capture", text="Call Anna", once=once).raise_for_error()
    assert home.capture("acme", thought).report["already"]
    assert waiting() == [("document", "Call Anna")]


@pytest.mark.parametrize("kind", ["note", "task"])
def test_one_that_was_undone_in_the_console_since_is_captured_again(home, kind):
    thought = Thought(text="Call Anna", picked=kind, number=1)
    first = home.capture("acme", thought)
    home.undo("acme", first)
    again = home.capture("acme", thought)
    assert "already" not in again.report and again.report["id"] != first.report["id"]
    assert [name for _, name in waiting()] == ["Call Anna"]


def test_a_line_that_seems_to_hold_a_password_is_in_no_draft(home):
    kept = home.keep("acme", Thought(text=f"The lock\n{LOOKS_SECRET}", number=1))
    assert not kept.whole
    assert [one["texts"] for one in drafts()] == [{"text": "The lock"}]
    held = [one for one in toft_home().rglob("*") if one.is_file() and one.suffix != ".lock"]
    assert held and not [one for one in held if LOOKS_SECRET.encode() in one.read_bytes()]


def test_a_level_that_is_archived_meanwhile_refuses_and_the_draft_stays(home):
    thought = Thought(text="Call Anna", number=1)
    home.keep("acme", thought)
    tenant("archive", "acme")
    with pytest.raises(HandlerError) as error:
        home.capture("acme", thought)
    assert error.value.code == "TENANT_ARCHIVED"
    home.drop("acme", thought)  # no error: it can't be dropped there
    tenant("unarchive", "acme")
    assert home.capture("acme", thought).report["name"] == "Call Anna"


def test_a_level_that_is_gone_is_said(home):
    with pytest.raises(HandlerError) as error:
        home.capture("nowhere", Thought(text="Call Anna", number=1))
    assert error.value.code == "TENANT_NOT_FOUND"


def test_a_picture_and_a_file_are_in_the_library(home, tmp_path):
    picture = File("2026-12-24 14.05.png", 3, is_picture=True, data=b"png")
    home.capture("acme", Thought(text="The lock tree", file=picture, number=1))
    path = tmp_path / "orders.csv"
    path.write_bytes(b"id\n1\n")
    of_disk = File("orders.csv", 5, path=path)
    home.capture("acme", Thought(file=of_disk, number=1))
    names = sorted(name for _, name in waiting())
    assert names == ["2026-12-24 14.05.png", "orders.csv"]
    assert path.exists()
    again = home.capture("acme", Thought(file=of_disk, number=1))
    assert again.was_there and again.run_id is None
    assert "the same file is in the library already" in again.warnings[0]


def test_a_picture_that_was_undone_is_captured_again(home):
    picture = File("2026-12-24 14.05.png", 3, is_picture=True, data=b"png")
    thought = Thought(text="The lock tree", file=picture, number=1)
    home.undo("acme", home.capture("acme", thought))
    assert waiting() == []
    for again in (thought, replace(thought, id=new_id())):  # sent again, or put in anew
        captured = home.capture("acme", again)
        assert not captured.was_there and captured.warnings == ()
        assert [name for _, name in waiting()] == ["2026-12-24 14.05.png"]
        home.undo("acme", captured)


def test_a_file_gets_the_name_that_it_was_given_in_the_window(home, tmp_path):
    path = tmp_path / "x.csv"
    path.write_bytes(b"id\n1\n")
    home.capture("acme", Thought(file=File("Orders of May.csv", 5, path=path), number=1))
    assert [name for _, name in waiting()] == ["Orders of May.csv"]


def test_a_line_for_the_log_waits_nowhere(home):
    captured = home.capture("acme", Thought(text="Restarted it", picked="log", number=1))
    assert captured.report["kind"] == "log" and waiting() == []


def test_a_level_that_something_was_captured_to_is_the_last_worked_in(home):
    home.keep("personal", Thought(text="Call Anna", number=1))
    assert last_worked(toft_home()) == ()
    home.capture("personal", Thought(text="Call Anna", number=1))
    assert last_worked(toft_home()) == ("personal",)


@pytest.mark.parametrize("does", ["looks", "writes"])
def test_a_level_that_was_only_looked_at_is_open_for_a_restore(home, does):
    thought = Thought(text="Call Anna", number=1)
    if does == "writes":
        home.keep("acme", thought)
    home.left("acme")
    held = list((toft_home() / "tenants" / "acme" / "temp" / "sessions").glob("*.lock"))
    assert len(held) == (0 if does == "looks" else 1)
    home.close()
    assert not [one for one in held if one.exists()]


def test_a_draft_that_was_written_later_elsewhere_is_not_ours(home):
    thought = Thought(text="Call Anna", number=5)
    home.keep("acme", thought)
    assert not home.keep("acme", replace(thought, text="Call Bo", number=3)).ours
    assert [one["texts"]["text"] for one in drafts()] == ["Call Anna"]


def test_a_draft_that_another_wrote_over_is_not_ours_and_stays(home):
    thought = Thought(text="Call Anna")
    home.keep("acme", thought)
    (there,) = drafts()
    with Session("acme", record=False) as page:
        texts = {"text": "Call Anna and Bo"}
        what = {"save": "inbox.capture", "of": there["of"], "texts": texts}
        page.dispatch(
            "artifacts.draft", **what, base=there["edit"], writer="page", number=1
        ).raise_for_error()
    assert not home.keep("acme", thought.changed(text="Call Anne")).ours
    assert [one["texts"]["text"] for one in drafts()] == ["Call Anna and Bo"]


def test_a_large_file_is_captured_once_it_is_said_so(home, tmp_path):
    assert StorageConfig().copy_warn_bytes == ASKS_ABOVE
    path = tmp_path / "dump.zip"
    path.write_bytes(b"0" * 200)
    thought = Thought(file=File("dump.zip", 2 << 30, path=path), number=1)  # as it says
    with pytest.raises(HandlerError) as error:
        home.capture("acme", thought)
    assert error.value.code == "COPY_NOT_CONFIRMED" and "2.0 GiB" in error.value.message
    assert waiting() == []
    assert home.capture("acme", thought, confirm=True).report["added"]


# -- ended at any moment -------------------------------------------------------------------------


def desk_of(home: Home) -> Desk:
    """A window without a screen, for which toft works as it does for a real one."""
    desk = Desk(home, next(one for one in home.levels() if one.name == "acme"))
    desk.answer()
    return desk


def times_there(text: str) -> int:
    """How often it was captured, and is there."""
    with Session("acme", record=False) as session:
        log = str(session.read("docs.daily_show").report)  # none says so
    return [name for _, name in waiting()].count(text) + log.count(text)


@pytest.mark.parametrize("kind", ["note", "task", "log"])
@pytest.mark.parametrize("does", ["saves", "undoes"])
def test_whenever_the_process_is_ended_the_thought_is_captured_or_there_to_capture(kind, does):
    """Between any two things that toft does for the window. Captured again by the next window, it
    is there once."""
    tenant("create", "acme")
    for steps in range(10):
        text, home = f"Call Anna {steps}{kind}", Home(toft_home())
        desk = desk_of(home)
        desk.window.pick_kind(kind)
        desk.type(text)
        desk.wait(1100)  # until then it is in the window alone
        desk.window.save()
        if does == "undoes":
            desk.answer()
            assert times_there(text) == 1
            desk.window.undo()
        desk.answer(steps)
        is_over = not desk.asked
        home.close()  # and nothing after it: the process is gone

        home = Home(toft_home())
        again = desk_of(home)
        if again.screen.text:
            assert again.screen.text == text
            again.window.save()
            again.answer()
        assert (times_there(text), drafts()) == (1, [])
        home.close()
        if is_over:
            return
    pytest.fail("the window never came to an end")


# -- the thread ----------------------------------------------------------------------------------


def test_nobody_is_asked_in_the_terminal_that_opened_the_window(monkeypatch):
    monkeypatch.setattr(terminal, "is_terminal", lambda _: True)
    got = []
    worker = Worker(toft=None)
    worker.ask(terminal.interactive, got.append, got.append)
    worker.start()
    worker.stop(10)
    worker.answers()
    assert (got, terminal.interactive()) == ([False], True)


def test_the_worker_works_in_turn_and_answers_on_the_thread_that_asks():
    closed, got = [], []
    worker = Worker(toft=None, close=lambda: closed.append(threading.current_thread().name))
    here = threading.current_thread().name

    def fails(exc: Exception):
        raise exc

    def note(what):
        got.append((what, threading.current_thread().name))

    worker.ask(lambda: threading.current_thread().name, note, note)
    worker.ask(lambda: fails(refused("DISK_FULL")), note, lambda why: note(why.code))
    worker.ask(lambda: fails(KeyError("typed words")), note, lambda why: note(why.message))
    worker.start()
    worker.stop(10)
    assert got == []  # nothing before it is asked for
    worker.answers()
    assert got == [("toft-capture", here), ("DISK_FULL", here), ("toft failed: KeyError", here)]
    assert closed == ["toft-capture"]
