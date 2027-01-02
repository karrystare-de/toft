"""`Frames` by itself, with no Dispatcher: which call a thread is in, which one a context acts in,
and where what a handler marks goes. `test_dispatcher_and_frames.py` has the two together."""

from __future__ import annotations

import itertools
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import stop_if_told
from toft.dispatch import Grants, HandlerContext, Opener, cancelled_run
from toft.dispatch._frames import Frame, Frames, caught
from toft.dispatch._history import History
from toft.dispatch.runlog import Capture

from .conftest import Lock, LoginParams, RecordingStore

MARKER = "hunter2-marker-secret"
OPEN = "written-down-by-the-owner"


def made(module: str) -> HandlerContext:
    """A context of `module`, as the Dispatcher makes one."""
    return HandlerContext(None, ModuleConfig(), module, None)  # type: ignore[arg-type]


def frames(lock: Lock | None = None, interrupted: threading.Event | None = None) -> Frames:
    return Frames(lock=lock or Lock(), interrupted=interrupted or threading.Event())


def call(run: str, module: str = "a", *, bounds: Grants | None = None, **more: Any) -> Frame:
    """A call in progress of `module`'s, whose run is `run`."""
    return Frame((run,), (run,), Capture(1000), module, None, bounds=bounds, **more)


def elsewhere[T](act: Callable[..., T], *given: Any) -> T:
    """What `act` gives on a thread that knows nothing of this one's call, as a handler's may be."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(act, *given).result(30)


def code_of(act: Callable[[], object]) -> str:
    with pytest.raises(HandlerError) as raised:
        act()
    return raised.value.code


def forged(frames: Frames, context: HandlerContext) -> bool:
    """Whether `frames` refuses `context` as none of its."""
    try:
        frames.refuse_forged(context)
    except HandlerError as exc:
        assert (exc.code, exc.category) == ("NOT_A_HANDLER_CONTEXT", ErrorCategory.PERMISSION)
        return True
    return False


@pytest.fixture
def bounds(make_ticket) -> Grants:
    """What a plan allows: nothing."""
    return Grants.from_ticket(make_ticket("a.say"))


# -- which call a thread is in -------------------------------------------------------------------


def test_a_thread_is_in_the_innermost_call_that_it_runs_and_in_none_after_it():
    f, outer, inner = frames(), call("R"), call("S", "b")
    assert f.now() is None
    with f.running("a", outer):
        assert f.now() is outer
        with f.running("b", inner):
            assert f.now() is inner
        assert f.now() is outer
    assert f.now() is None


def test_a_call_is_in_progress_until_all_of_it_is_over_whatever_ends_it():
    """Its clean-up has it still: a secret that this meets is the call's, and so is what it
    calls."""
    f, mine = frames(), call("R")
    context, seen = f.context("a", made), []

    def clean_up() -> None:
        seen.append((f.now(), elsewhere(f.of, context)))
        elsewhere(f.mark_secret, context, MARKER)

    with pytest.raises(KeyboardInterrupt), f.running("a", mine):
        try:
            raise KeyboardInterrupt
        finally:
            clean_up()
    assert seen == [(mine, mine)]
    assert mine.scrub(f"login {MARKER}") == "login <redacted>"
    assert f.now() is None and elsewhere(f.of, context) is None


def test_what_ends_all_that_waits_ends_what_waits_in_a_call_and_nothing_after_it():
    told = threading.Event()
    f = frames(interrupted=told)
    told.set()
    stop_if_told()
    with f.running("a", call("R")), pytest.raises(KeyboardInterrupt):
        stop_if_told()
    stop_if_told()


def test_a_thread_joins_a_call_until_it_leaves_it():
    f, mine = frames(), call("R")

    def joined() -> list[Frame | None]:
        leave = f.join(mine)
        inside = f.now()
        leave()
        return [inside, f.now()]

    assert elsewhere(joined) == [mine, None]
    assert elsewhere(f.of, f.context("a", made)) is None  # it was no call more in progress


# -- which call a context acts in ----------------------------------------------------------------


def test_a_context_acts_in_the_call_of_its_thread_whosever_that_is():
    f, mine = frames(), call("R")
    with f.running("a", mine):
        assert f.of(f.context("b", made)) is mine


def test_on_a_thread_of_its_own_it_acts_in_its_module_s_latest_call():
    f = frames()
    a, b, c = (f.context(module, made) for module in "abc")
    first, second, other = call("R"), call("S"), call("T", "b")
    with f.running("a", first):
        with f.running("a", second), f.running("b", other):
            assert elsewhere(f.of, a) is second
            assert elsewhere(f.of, b) is other
            assert elsewhere(f.of, c) is None
        assert elsewhere(f.of, a) is first
    assert elsewhere(f.of, a) is None


def test_a_thread_that_was_given_its_call_s_context_is_in_that_one(bounds):
    f = frames()
    context, mine = f.context("a", made), call("R", bounds=bounds)
    with f.running("a", mine):
        known = copy_context()
        with f.running("a", call("S")):
            assert elsewhere(known.run, f.of, context) is mine


@pytest.mark.parametrize("held", ["first", "second"])
def test_a_thread_that_could_be_of_a_call_held_to_its_plan_or_of_another_is_refused(bounds, held):
    f = frames()
    context = f.context("a", made)
    first = call("R", bounds=bounds if held == "first" else None)
    second = call("S", bounds=bounds if held == "second" else None)
    with f.running("a", first):
        assert elsewhere(f.of, context) is first
        with f.running("a", second), pytest.raises(HandlerError) as raised:
            elsewhere(f.of, context)
    error = raised.value
    assert (error.code, error.category) == ("THREAD_HAS_NO_CALL", ErrorCategory.INTERNAL)
    assert error.message == (
        "a thread that a handler of a started has no call of its own, and a has several in "
        "progress, one of them held to its plan"
    )
    assert "copy_context().run" in error.hint


def test_a_call_and_itself_held_to_its_plan_are_one(bounds):
    """The Dispatcher runs a planned call's handler in a frame of its own, in the same run."""
    f = frames()
    context, held = f.context("a", made), call("R", bounds=bounds)
    with f.running("a", call("R")), f.running("a", held):
        assert elsewhere(f.of, context) is held


# -- which contexts are genuine ------------------------------------------------------------------


def test_a_module_has_one_context_and_any_other_is_none_of_its():
    f, other = frames(), frames()
    context = f.context("a", made)
    assert f.context("a", made) is context and not forged(f, context)
    assert f.context("b", made) is not context
    assert forged(f, made("a"))  # one just like it
    assert forged(f, other.context("a", made))
    assert forged(f, made("c"))  # a module that has none


def test_a_module_that_may_have_none_gets_none():
    f = frames()

    def refuse(module: str) -> HandlerContext:
        raise HandlerError(ErrorCategory.NOT_FOUND, "UNKNOWN_MODULE", module)

    assert code_of(lambda: f.context("a", refuse)) == "UNKNOWN_MODULE"
    assert not forged(f, f.context("a", made))  # nothing was kept of it


def test_contexts_that_are_forgotten_are_refused():
    f = frames()
    context = f.context("a", made)
    f.forget_contexts()
    assert forged(f, context)
    assert f.context("a", made) is not context


MARKS: dict[str, Callable[[Frames, HandlerContext], object]] = {
    "mark_secret": lambda f, context: f.mark_secret(context, MARKER),
    "mark_planned": lambda f, context: f.mark_planned(context, LoginParams(password=MARKER)),
    "mark_names": lambda f, context: f.mark_names(context, (f"in/{MARKER}",)),
    "mark_open": lambda f, context: f.mark_open(context, (MARKER,)),
    "secrets_of": lambda f, context: f.secrets_of(context),
}


@pytest.mark.parametrize("mark", MARKS)
def test_a_context_that_is_none_of_its_marks_nothing(mark):
    f, mine = frames(), call("R")
    f.context("a", made)
    for other in (made("a"), frames().context("a", made)):
        with f.running("a", mine):
            assert code_of(lambda f=f, c=other: MARKS[mark](f, c)) == "NOT_A_HANDLER_CONTEXT"
            assert code_of(lambda c=other: elsewhere(MARKS[mark], f, c)) == "NOT_A_HANDLER_CONTEXT"
    assert mine.capture.secrets == frozenset()


# -- what a handler marks on its call ------------------------------------------------------------


def hides(frame: Frame) -> bool:
    """Whether the call's log and history are redacted of the marker."""
    return MARKER not in frame.scrub(f"login {MARKER} refused")


@pytest.mark.parametrize("mark", ["mark_secret", "mark_planned"])
def test_a_secret_is_of_the_call_that_marks_it_and_of_no_other(mark):
    f = frames()
    context = f.context("a", made)
    first, second = call("R"), call("S")
    with f.running("a", first), f.running("a", second):
        MARKS[mark](f, context)
        assert f.secrets_of(context) == {MARKER}
    assert hides(second) and not hides(first)


@pytest.mark.parametrize("mark", ["mark_secret", "mark_planned"])
def test_one_that_a_thread_nobody_knows_marks_is_taken_out_of_every_call_of_its_module(mark):
    """It can't be refused: the secret would stay in the one it is of, which need not be the
    latest."""
    f = frames()
    context = f.context("a", made)
    first, second, other = call("R"), call("S"), call("T", "b")
    with f.running("a", first), f.running("a", second), f.running("b", other):
        elsewhere(MARKS[mark], f, context)
        assert elsewhere(f.secrets_of, context) == {MARKER}
    assert hides(first) and hides(second) and not hides(other)


def test_every_secret_of_each_call_that_a_thread_may_be_of_is_told():
    f = frames()
    context = f.context("a", made)
    with f.running("a", call("R")):
        f.mark_secret(context, "one-of-the-first")
        with f.running("a", call("S")):
            f.mark_secret(context, "one-of-the-second")
            assert f.secrets_of(context) == {"one-of-the-second"}
            assert elsewhere(f.secrets_of, context) == {"one-of-the-first", "one-of-the-second"}


def test_a_call_that_keeps_nothing_has_no_secrets_and_stops_no_mark():
    """A read that is not recorded, which no recorded call holds."""
    f, bare = frames(), Frame(("R",), (), None, "a", None)
    context = f.context("a", made)
    with f.running("a", bare):
        for mark in MARKS.values():
            mark(f, context)
        assert f.secrets_of(context) == frozenset()
    assert bare.log() is None and bare.scrub(MARKER) == MARKER


def test_a_name_that_a_secret_stands_in_is_hidden_whole_and_each_way_it_is_said():
    f, mine = frames(), call("R")
    context = f.context("a", made)
    with f.running("a", mine):
        f.mark_secret(context, MARKER)
        f.mark_names(context, (f"in/{MARKER}/a.csv", f"b_{MARKER}.tar.gz", "out/plain.csv"))
    said = f"[in/{MARKER}/a.csv] [in/{MARKER}] [b_{MARKER}-2.tar.gz] [out/plain.csv]"
    assert mine.scrub(said) == "[<redacted>] [<redacted>] [<redacted>-2.tar.gz] [out/plain.csv]"


def test_what_the_owner_wrote_down_is_no_secret_of_a_call_it_plans():
    f, mine = frames(), call("R")
    context = f.context("a", made)
    with f.running("a", mine):
        f.mark_planned(context, LoginParams(password=OPEN))
        f.mark_planned(context, LoginParams(password=MARKER))
        elsewhere(f.mark_open, context, (OPEN,))  # a thread that can't say whose: nothing
        assert f.secrets_of(context) == {OPEN, MARKER}
        f.mark_open(context, (7, {"in": [OPEN]}))  # a bind may hold its texts in a list
        assert f.secrets_of(context) == {MARKER}


# -- a call's log --------------------------------------------------------------------------------


@pytest.mark.parametrize(("owns", "joined", "kept"), [(1, 0, 1), (0, 0, 0), (0, 1, 1)])
def test_what_is_written_is_kept_by_the_run_that_has_the_log_or_for_a_thread_that_joined(
    owns, joined, kept
):
    mine = call("R", owns_log=True)
    frame = mine if owns else Frame(("R", "S"), ("R", "S"), mine.capture, "a", "a")
    with caught(frame, joined=bool(joined)):
        print("said", file=sys.stderr)
    print("after it", file=sys.stderr)
    assert mine.log().text == ("said\n" if kept else "")
    assert (frame.log() is None) is not bool(owns)


def test_outside_any_call_nothing_is_kept_of_what_is_written(capsys):
    for frame in (None, Frame(("R",), (), None, "a", None, owns_log=True)):
        with caught(frame, joined=True):
            print("said", file=sys.stderr)
    assert capsys.readouterr().err == "said\nsaid\n"


# -- how its run ended ---------------------------------------------------------------------------


@pytest.mark.parametrize("kept", [True, False])
@pytest.mark.parametrize("stopped", [True, False])
def test_a_call_knows_whether_history_kept_how_its_run_ended(stopped, kept):
    """What only its end needs, a job's answer on disk, stays until it is kept."""
    store, frame, stop = RecordingStore(), call("R"), KeyboardInterrupt()
    if not kept:
        store.fails = {name: itertools.repeat(OSError()) for name in ("finished", "cancelled")}
    history = History(
        store, find=lambda _: None, tenant=None, session_id="S", opener=Opener(kind="script")
    )
    if stopped:
        frame.write_cancelled(history, "R", stop)
        assert cancelled_run(stop) == "R"
    else:
        failed = frame.write_end(
            history, ExecutionResult(run_id="R", operation="a.say", status=Status.SUCCESS)
        )
        assert (failed is None) == kept
    assert frame.telling.whole == kept
    assert [event[:2] for event in store.events] == (
        [("cancelled" if stopped else "finished", "R")] if kept else []
    )


# -- its lock ------------------------------------------------------------------------------------


def test_it_takes_the_lock_it_was_given():
    """For each look at the calls and the contexts, and each change of them."""
    lock = Lock()
    f = frames(lock)

    def takes(act: Callable[..., object], *given: Any) -> bool:
        before = lock.taken
        act(*given)
        return lock.taken > before

    assert takes(f.context, "a", made)
    context = f.context("a", made)
    assert takes(f.refuse_forged, context)
    block = f.running("a", call("R"))
    assert takes(block.__enter__)
    assert takes(elsewhere, f.of, context)
    for name, mark in MARKS.items():
        assert takes(mark, f, context), name
    assert takes(block.__exit__, None, None, None)
    assert takes(f.forget_contexts)
