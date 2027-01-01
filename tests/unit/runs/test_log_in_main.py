"""`runs.log` of a call that this process runs in main (ticket 50): another session of the same
process, as the console's pages have, follows it while it runs, as it follows a job's. It is
scrubbed as a job's log is before anything of it is given."""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from queue import Queue
from typing import Any, ClassVar

import pytest

from toft.core.config import ModuleConfig
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, runlog
from toft.session import Session

from .conftest import MARKER, ok

SECRET = "LEAKMARK-of-this-call-0123456789"
WAIT_S = 30


class Held(Handler):
    """Write each text it is told to, until it is told to end; a child writes for `>text`."""

    name = "main.held"
    module = "main"
    safety_tier = "S0"
    told: ClassVar[Queue[str | None]]
    wrote: ClassVar[Queue[str]]

    def on_handle(self, request: Request) -> Outcome:
        self.context.mark_secret(SECRET)
        self.wrote.put(request.run_id)
        while (text := self.told.get(timeout=WAIT_S)) is not None:
            if text.startswith(">"):
                self.context.dispatch("probe.ok", say=text[1:])
            else:
                sys.stderr.write(text)
            self.wrote.put("")
        return Outcome()


@dataclass
class Call:
    run_id: str
    reader: Session
    thread: threading.Thread

    def writes(self, text: str) -> None:
        Held.told.put(text)
        Held.wrote.get(timeout=WAIT_S)

    def ends(self) -> None:
        Held.told.put(None)
        self.thread.join(WAIT_S)
        assert not self.thread.is_alive()

    def part(self, **bounds: Any) -> dict[str, Any]:
        return ok(self.reader.read("runs.log", run_id=self.run_id, **bounds))


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    return (*specs, ModuleSpec("main", ModuleConfig, (Held,)))


@pytest.fixture(autouse=True)
def held(home) -> None:
    Held.told, Held.wrote = Queue(), Queue()


@contextmanager
def calling(specs: Sequence[ModuleSpec]) -> Iterator[Call]:
    """A held call in a session of its own, and another session that reads. Made in the test
    itself: pytest puts another stderr in after the fixtures."""

    def run() -> None:
        with Session("acme", specs=specs, opened_by="console") as own:
            own.dispatch("main.held").raise_for_error()

    thread = threading.Thread(target=run)
    thread.start()
    run_id = Held.wrote.get(timeout=WAIT_S)
    with Session("acme", specs=specs, opened_by="console") as reader:
        made = Call(run_id, reader, thread)
        try:
            yield made
        finally:
            if thread.is_alive():
                made.ends()


def test_a_call_in_main_is_followed_while_it_runs_and_read_once_it_ended(specs):
    with calling(specs) as call:
        assert call.part(limit=1000) == {
            "run_id": call.run_id, "operation": "main.held", "live": True, "log": None,
            "note": "it is still running, and has written nothing yet",
        }  # fmt: skip
        call.writes("syncing\nrow 1\nrow")
        first = call.part(limit=1000)
        assert first["live"] is True and first["log"] == "syncing\nrow 1\n"
        call.writes(" 2\n")
        then = call.part(after=first["end"])
        assert (then["log"], then["start"]) == ("row 2\n", first["end"])
        assert call.part(after=then["end"])["log"] == ""
        assert call.part()["note"].startswith("it is still running")
        call.ends()
        kept = call.part(limit=1000)
        assert kept["live"] is False and kept["log"] == "syncing\nrow 1\nrow 2\n"


def test_a_childs_lines_are_in_it_too(specs):
    with calling(specs) as call:
        call.writes("mine\n")
        call.writes(">the child's")
        assert call.part()["log"] == "mine\nthe child's\n"


def test_no_part_of_a_live_log_has_a_secret_of_the_call_nor_what_looks_like_one(specs):
    with calling(specs) as call:
        call.writes(f"with {SECRET[:12]}")
        held = call.part(limit=1000)
        call.writes(f"{SECRET[12:]} and PGPASSWORD={MARKER}\n")
        seen = [held, call.part(limit=1000), call.part(after=0), call.part(limit=30), call.part()]
        assert call.part()["log"] == "with <redacted> and PGPASSWORD=<redacted>\n"
        text = str(seen)
        assert "LEAKMARK" not in text and MARKER not in text and "this-call" not in text


def test_a_line_of_it_is_found_while_it_runs_and_no_secret_is(specs):
    with calling(specs) as call:

        def found(text: str, **bounds: Any) -> dict[str, Any]:
            return ok(call.reader.read("runs.log_find", run_id=call.run_id, text=text, **bounds))

        assert found("row")["size"] == 0
        call.writes(f"syncing\nrow 1 with {SECRET}\nrow")
        said = found("row")
        assert (said["live"], said["found"]["line"], said["found"]["lines"]) == (True, 2, 2)
        assert found("this-call")["found"] is None and found(SECRET)["found"] is None
        assert found("redacted")["found"]["line"] == 2
        call.writes(" 2\n")
        assert found("row", after=said["found"]["end"])["found"]["line"] == 3
        call.ends()
        assert found("row 2")["live"] is False


def test_a_line_of_a_long_one_is_found_in_what_is_still_held(specs):
    with calling(specs) as call:
        call.writes("".join(f"line {n:07}\n" for n in range(250_000)))
        reads = {"run_id": call.run_id, "text": "line"}
        said = ok(call.reader.read("runs.log_find", **reads))
        assert said["found"]["at"] == said["first"] > 1_000_000  # the first that is held
        assert said["found"]["line"] == 1
        assert said["found"]["lines"] == (said["size"] - said["first"]) // 13
        last = ok(call.reader.read("runs.log_find", **reads, before=said["found"]["at"]))
        assert last["found"] is None and last["done"]


def test_a_call_that_ended_or_runs_in_another_process_is_not_followed(specs):
    with calling(specs) as call:
        call.writes("a\n")
        call.ends()
        assert runlog.running(call.run_id) is None and call.part(limit=10)["live"] is False


def test_a_long_one_is_read_from_where_what_is_held_of_it_begins(specs):
    """Bounds from before that, of a reader who came early, give its first lines."""
    with calling(specs) as call:
        call.writes("".join(f"line {n:07}\n" for n in range(250_000)))  # 3,250,000 bytes
        end = call.part(limit=100)
        first = end["first"]
        assert first > 1_000_000 and end["end"] == end["size"] == 3_250_000
        begins = f"line {first // 13:07}\n"
        for bounds in ({"after": 0}, {"after": first}, {"before": first + 130, "limit": 5000}):
            part = call.part(**{"limit": 130} | bounds)
            assert part["start"] == first and part["log"].startswith(begins), bounds
            assert part["end"] == first + 130
        before = call.part(before=5, limit=100)
        assert (before["start"], before["end"], before["log"]) == (first, first, "")


# -- the memory it takes ------------------------------------------------------------------------


def followed(capture: runlog.Capture) -> tuple[int, str]:
    start, data = capture.live()
    return start, data.decode("utf-8")


def test_a_long_one_keeps_its_end_and_says_where_that_begins():
    capture = runlog.Capture(1000)
    for n in range(500):
        capture.write(f"line {n:04}\n")
    start, text = followed(capture)
    assert text.endswith("line 0499\n") and text.startswith("line ")
    assert start + len(text) == 5000 and len(text) <= 2000
    capture.write("more\n")
    again, more = followed(capture)
    assert more.endswith("line 0499\nmore\n") and again + len(more) == 5005


def test_one_that_wrote_more_than_memory_holds_between_two_looks_goes_on_from_there(monkeypatch):
    monkeypatch.setattr(runlog, "MARGIN", 10_000)
    capture = runlog.Capture(1000)
    capture.add_secrets([SECRET])
    capture.write("first\n")
    start, text = followed(capture)
    for n in range(9_000):  # memory drops the front, in the middle of a secret here and there
        capture.write(f"{n} {SECRET}\n")
    then, more = followed(capture)
    assert then > start + len(text) and more.endswith("8999 <redacted>\n")
    assert "LEAK" not in more and "0123456789" not in more


@pytest.mark.parametrize("cut", range(0, 33, 4))
def test_one_whose_front_was_cut_in_a_secret_shows_no_rest_of_it(monkeypatch, cut):
    monkeypatch.setattr(runlog, "MARGIN", 100)
    capture = runlog.Capture(20_000)
    capture.add_secrets([SECRET])
    capture.write("first\n")
    followed(capture)
    capture.write("x" * cut + f"{SECRET}\n" * 3000)
    _, more = followed(capture)
    assert more.endswith("<redacted>\n") and set(more.splitlines()) == {"<redacted>"}
