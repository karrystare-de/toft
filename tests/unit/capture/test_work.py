"""What toft does for the window, with its own operations in a home of the test: by the same draft
and the same capture as the console's box."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest

from toft.capture.thoughts import File, Thought
from toft.capture.work import Home, Worker
from toft.core.errors import HandlerError
from toft.core.tenant import last_worked, toft_home
from toft.session import Session

from .conftest import refused, tenant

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


def test_the_same_one_sent_again_is_there_once_and_one_that_was_changed_is_another(home):
    thought = Thought(text="Call Anna", number=1)
    first, again = home.capture("acme", thought), home.capture("acme", thought)
    assert first.report["id"] == again.report["id"] and again.report["already"]
    assert not again.was_there
    home.capture("acme", thought.changed(text="Call Anna and Bo"))
    assert sorted(name for _, name in waiting()) == ["Call Anna", "Call Anna and Bo"]


def test_an_undo_takes_it_away_again(home):
    captured = home.capture("acme", Thought(text="Call Anna", number=1))
    home.undo("acme", captured.run_id)
    assert waiting() == []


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
    on = left.changed(text="Call Anna and Bo")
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


def test_a_draft_goes_along_to_another_level_and_back(home):
    thought = Thought(text="Call Anna", number=2)
    home.keep("acme", thought)
    for before, now in (("acme", "personal"), ("personal", "acme")):
        thought = thought.changed().changed()  # as the window counts it
        assert home.keep(now, thought).ours
        home.drop(before, thought)
        assert (len(drafts(now)), drafts(before)) == (1, [])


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


# -- the thread ----------------------------------------------------------------------------------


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
