"""toft.dispatch.runlog: a call's log is redacted before it is cut, so no part of a secret is
kept at a cut; the tee on sys.stderr is found by identity, never doubles a line, and a write
from a finalizer while a log holds its lock does not deadlock."""

from __future__ import annotations

import io
import logging
import sys
import threading

import pytest

from toft.core.sizes import Progress
from toft.dispatch import runlog
from toft.dispatch.runlog import MARGIN, Capture, capturing, scrubbed

SECRET = "LEAKMARK0123456789abcdefghijklmnopqrstuvwxyzQQ"  # 46 characters


@pytest.fixture(autouse=True)
def nobody_holds(monkeypatch):
    """Streams that nobody holds: a test before this one that played a killed process left its
    session open, and with it the tee on."""
    monkeypatch.setattr(runlog, "_STDERR", runlog._Stream("stderr"))
    monkeypatch.setattr(runlog, "_STDOUT", runlog._Stream("stdout"))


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


def test_a_call_makes_its_scrubber_once_and_again_only_for_a_new_secret():
    """Each run and each issue of a call is scrubbed: with 100,000 ids given, a scrubber made for
    each took a pipeline of three steps 20 seconds."""
    capture = Capture(1000)
    capture.add_secrets([SECRET])
    first, known = capture.scrubber, capture.secrets
    capture.add_secrets([SECRET, ""])
    assert capture.scrubber is first and capture.secrets is known == {SECRET}
    capture.add_params(["another-7"])
    assert capture.scrubber.scrub(f"{SECRET} another-7") == "<redacted> <redacted>"
    assert capture.secrets == {SECRET, "another-7"} and known == {SECRET}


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


# -- code that is not toft's (a kit in main) ---------------------------------------------------


def streams(monkeypatch) -> tuple[io.StringIO, io.StringIO]:
    """sys.stdout and sys.stderr as a terminal would get them."""
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    return out, terminal(monkeypatch)


def test_what_other_code_writes_is_a_jobs_log_scrubbed_and_off_stdout(monkeypatch):
    out, err = streams(monkeypatch)
    handler = logging.StreamHandler()  # bound to stderr before any call
    logger = logging.getLogger("other-code")
    logger.addHandler(handler)
    capture = Capture(1 << 20)
    try:
        with capturing(capture):
            print("before")
            with scrubbed(lambda: [SECRET]):
                print("printed", SECRET)
                print("on stderr", SECRET, file=sys.stderr)
                sys.stdout.buffer.write(f"bytes {SECRET}\n".encode())
                logger.warning("logged %s", SECRET)
                sys.stdout.write(SECRET[:20])  # in two pieces
                sys.stdout.write(SECRET[20:] + "\n")
            print("after")
    finally:
        logger.removeHandler(handler)
    said = ["printed", "on stderr", "bytes", "logged"]
    want = "".join(f"{s} <redacted>\n" for s in said) + "<redacted>\n"
    assert out.getvalue() == "before\nafter\n"
    assert err.getvalue() == want and capture.log().text == want
    assert sys.stdout is out and sys.stderr is err  # both as they were


def test_the_bytes_that_other_code_writes_are_read_as_a_programs_are(monkeypatch):
    """Of what a program printed, say, which it hands on as it came, in pieces."""
    _, err = streams(monkeypatch)
    secret = "Größenwahn-Käfer-77"
    data = f"it is {secret} end\n".encode("cp437")
    with scrubbed(lambda: [secret]):
        for at in range(len(data)):
            sys.stdout.buffer.write(data[at : at + 1])
        sys.stdout.buffer.write("Grö".encode()[:-1])
        sys.stdout.buffer.write("Grö".encode()[-1:])
        sys.stdout.buffer.write("Größenw".encode("cp437"))  # it may go on, and does not
        print(" said")
    first, second = err.getvalue().splitlines()
    assert first == "it is <redacted> end"
    assert second.startswith("GröGr") and second.endswith("enw said")


def test_what_ends_as_a_secret_begins_is_there_to_its_last_letter(monkeypatch):
    """Held until it is known what comes: nothing did."""
    _, err = streams(monkeypatch)
    with scrubbed(lambda: ["Größe-1234"]):
        sys.stdout.buffer.write(b"no line end: G")
    assert err.getvalue() == "no line end: G"


def test_a_thread_that_code_starts_is_its_own_and_another_is_not(monkeypatch):
    out, err = streams(monkeypatch)
    go, done = threading.Event(), threading.Event()

    def other() -> None:  # a notebook's thread, there before
        go.wait(10)
        print("mine")
        done.set()

    bystander = threading.Thread(target=other)
    bystander.start()
    capture = Capture(1000)
    with capturing(capture), scrubbed(lambda: [SECRET]):
        inner = threading.Thread(target=lambda: print("inner", SECRET))
        inner.start()
        inner.join()
        go.set()
        assert done.wait(10)
    bystander.join()
    assert out.getvalue() == "mine\n"
    assert err.getvalue() == capture.log().text == "inner <redacted>\n"


def test_two_at_once_keep_their_own_output(monkeypatch):
    out, err = streams(monkeypatch)
    logs: dict[str, str] = {}
    both = threading.Barrier(2, timeout=10)

    def call(name: str) -> None:
        capture = Capture(1 << 20)
        with capturing(capture), scrubbed(lambda: [f"{name}-secret"]):
            both.wait()
            for _ in range(200):
                print(name, f"{name}-secret")
            both.wait()
        logs[name] = capture.log().text

    workers = [threading.Thread(target=call, args=(n,)) for n in ("one", "two")]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert logs == {n: f"{n} <redacted>\n" * 200 for n in ("one", "two")}
    assert out.getvalue() == "" and "secret" not in err.getvalue().replace("<redacted>", "")


def test_what_was_written_before_an_error_is_shown(monkeypatch):
    out, err = streams(monkeypatch)
    with pytest.raises(KeyboardInterrupt), scrubbed(lambda: [SECRET]):
        print("half", SECRET, end="")
        raise KeyboardInterrupt
    assert (out.getvalue(), err.getvalue()) == ("", "half <redacted>")


def test_what_a_planned_call_is_given_is_a_secret_until_it_is_said_to_be_none():
    """Also when the call's scrubber was made before that; never what the call was given itself."""
    call = Capture(100)
    call.add_planned(["sales", "north", "east"])
    call.add_params(["north"])
    text = "sales in north and east"
    assert call.scrubber.scrub(text) == "<redacted> in <redacted> and <redacted>"
    call.mark_open(["sales", "north"])
    assert call.scrubber.scrub(text) == "sales in <redacted> and <redacted>"
    assert call.secrets == {"north", "east"}
