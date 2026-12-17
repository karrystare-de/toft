"""toft.dispatch.runlog: a call's log is redacted before it is cut, so no part of a secret is
kept at a cut; the tee on sys.stderr is found by identity, never doubles a line, and a write
from a finalizer while a log holds its lock does not deadlock."""

from __future__ import annotations

import io
import sys
import threading

import pytest

from toft.core.sizes import Progress
from toft.dispatch import runlog
from toft.dispatch.runlog import MARGIN, Capture, capturing

SECRET = "LEAKMARK0123456789abcdefghijklmnopqrstuvwxyzQQ"  # 46 characters


def terminal(monkeypatch) -> io.StringIO:
    """sys.stderr as a terminal would get it. Set in the test itself: pytest puts its own
    capture in after the fixtures."""
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    return stream


def logged(limit: int, *writes: str, secrets: tuple[str, ...] = (SECRET,)) -> runlog.RunLog:
    capture = Capture(limit)
    capture.add_secrets(secrets)
    with capturing(capture):
        for text in writes:
            sys.stderr.write(text)
    log = capture.log()
    assert log is not None
    return log


def no_piece_of(secret: str, text: str) -> bool:
    """No 4 characters of `secret` in a row are in `text`."""
    return all(secret[i : i + 4] not in text for i in range(len(secret) - 3))


@pytest.mark.parametrize("offset", range(0, len(SECRET), 5))
def test_a_secret_the_memory_trim_cuts_through_is_never_kept_in_part(monkeypatch, offset):
    """One long line (a progress bar's) of secrets: memory keeps its end only, and wherever
    that cut falls in a secret, no part of it is kept."""
    terminal(monkeypatch)
    limit = 1024 * 1024
    n = 2 * (limit + MARGIN) // len(SECRET) + 1
    log = logged(limit, " " * offset + SECRET * n)
    assert log.text and set(log.text.replace("<redacted>", "")) <= {" "}
    assert no_piece_of(SECRET, log.text)


def test_a_progress_line_cut_through_a_token_keeps_no_tail_of_it(monkeypatch):
    """`\\r` lines, one long line, each naming a token no param gave: memory drops the front
    inside one, redacting shrinks the rest under the cap, and no piece of it is kept."""
    terminal(monkeypatch)
    token = "tok" + "x7Q9" * 20
    writes = [f"\rcopying {i}% access_token={token}" for i in range(8000)]
    log = logged(256 * 1024, *writes, secrets=())
    assert log.cut > 0 and "access_token=<redacted>" in log.text
    assert no_piece_of(token, log.text)


def test_a_secret_written_in_pieces_is_redacted_whole(monkeypatch):
    terminal(monkeypatch)
    log = logged(1000, "A" + SECRET[:5], SECRET[5:9], SECRET[9:] + "\n")
    assert log.text == "A<redacted>\n"


def test_a_secret_known_only_after_it_was_written_is_redacted(monkeypatch):
    terminal(monkeypatch)
    capture = Capture(1000)
    with capturing(capture):
        print(f"connecting with {SECRET}", file=sys.stderr)
        capture.add_secrets({SECRET})  # as a vault child marks what it resolved
    log = capture.log()
    assert log is not None and log.text == "connecting with <redacted>\n"


def test_a_log_that_keeps_nothing_gives_none_and_catches_nothing(monkeypatch):
    stderr = terminal(monkeypatch)
    capture = Capture(0)
    with capturing(capture):
        assert sys.stderr is stderr
        print("not kept", file=sys.stderr)
    assert capture.log() is None and stderr.getvalue() == "not kept\n"


def test_progress_lines_on_a_terminal_land_in_the_log(monkeypatch):
    """`Progress` writes only to a terminal; there, its lines are in the call's log too."""

    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stderr", Terminal())
    capture = Capture(1000)
    with capturing(capture):
        progress = Progress(100, every=0)
        progress.add(50)
        progress.finish()
    assert capture.log().text == "copying 50 B of 100 B (50%)\ncopied 50 B\n"


def test_calls_on_threads_of_their_own_keep_their_own_lines(monkeypatch):
    terminal(monkeypatch)
    logs: dict[str, str] = {}

    def call(name: str) -> None:
        capture = Capture(1 << 20)
        with capturing(capture):
            for i in range(500):
                sys.stderr.write(f"{name}:{i}\n")
        logs[name] = capture.log().text

    workers = [threading.Thread(target=call, args=(f"T{n}",)) for n in range(8)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert logs == {f"T{n}": "".join(f"T{n}:{i}\n" for i in range(500)) for n in range(8)}


# -- the tee ---------------------------------------------------------------------------------


def test_the_tee_is_put_on_once_and_taken_off_by_the_last_holder(monkeypatch):
    stderr = terminal(monkeypatch)
    runlog.hold()
    tee = sys.stderr
    runlog.hold()
    assert sys.stderr is tee and tee is not stderr  # found by identity: never twice
    with capturing(Capture(100)):
        assert sys.stderr is tee
    runlog.release()
    assert sys.stderr is tee
    runlog.release()
    assert sys.stderr is stderr


def test_a_stream_bound_while_the_tee_is_on_is_caught_and_still_written(monkeypatch):
    """A logging handler made after the session opened, before its first call, writes to the
    stream it bound then: the tee, so its lines reach the call's log."""
    stderr = terminal(monkeypatch)
    runlog.hold()
    try:
        bound = sys.stderr  # what logging.StreamHandler() keeps
        capture = Capture(1000)
        with capturing(capture):
            bound.write("from a handler\n")
    finally:
        runlog.release()
    log = capture.log()
    assert log is not None and log.text == "from a handler\n"
    assert stderr.getvalue() == "from a handler\n"


def test_a_wrapper_left_over_the_tee_never_doubles_a_line(monkeypatch):
    stderr = terminal(monkeypatch)

    class Wrapper:  # colorama.init() style: wraps sys.stderr and never unwraps
        def __init__(self, stream):
            self.stream = stream

        def write(self, text):
            return self.stream.write(text)

        def flush(self):
            self.stream.flush()

    first = Capture(1000)
    with capturing(first):
        sys.stderr = Wrapper(sys.stderr)
        print("wrapped", file=sys.stderr)
    second = Capture(1000)
    with capturing(second):
        print("after", file=sys.stderr)
    assert (first.log().text, second.log().text) == ("wrapped\n", "after\n")
    assert stderr.getvalue() == "wrapped\nafter\n"


def test_a_write_made_while_the_log_holds_its_lock_does_not_deadlock(monkeypatch):
    """Python code run while a log holds its lock (a finalizer the collector runs there, here
    a text's own length) may write to stderr itself: the log takes it, and nothing hangs."""
    terminal(monkeypatch)

    class Loud(str):
        def __len__(self) -> int:
            sys.stderr.write("from inside\n")
            return super().__len__()

    done: list[runlog.RunLog | None] = []

    def work() -> None:
        capture = Capture(1000)
        with capturing(capture):
            sys.stderr.write(Loud("outer\n"))
        done.append(capture.log())

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "a write from inside the log's lock hung"
    assert done[0] is not None and "outer\n" in done[0].text and "from inside\n" in done[0].text
