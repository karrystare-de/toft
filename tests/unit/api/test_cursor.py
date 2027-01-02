"""`Cursor`, what `<module>.fetch_many` returns, and the cursor's one run: through a session,
with echo's `Numbered` source run inline through the whole ticket path."""

from __future__ import annotations

import dataclasses
import gc
import json
import os
import signal
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import ANY

import pyarrow as pa
import pytest

import toft_echo
from toft.api import Cursor, OperationError
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Planner,
)
from toft.session import Session, TenantCommands
from toft.testing import inline_session


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_echo.MODULE, TALLY)) as session:
        yield session


# -- a source that Ctrl-C stops --------------------------------------------------------------


@dataclasses.dataclass(frozen=True, kw_only=True)
class TallyParams(Params):
    n: int
    stop_at: int = -1  # the batch where Ctrl-C comes
    register: str = ""


class Tally(FetchHandler):
    """Rows one by one; Ctrl-C at batch `stop_at` (a fixture for an interrupted cursor)."""

    module = "tally"
    source_cls = TallyParams

    @classmethod
    def plan(cls, params: Any, planner: Planner) -> None:
        if params.register:
            planner.defer("artifacts.register", type="tally", name=params.register)
        super().plan(params, planner)

    def batches(self, params: TallyParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        if params.register:
            context.dispatch("artifacts.register", type="tally", name=params.register)
        for i in range(params.n):
            if i == params.stop_at:
                raise KeyboardInterrupt
            yield pa.RecordBatch.from_pydict({"id": [i]}, schema=pa.schema([("id", pa.int64())]))


TALLY = ModuleSpec("tally", FetchConfig, Tally.verbs(), artifact_types=("tally",))


# -- fetching ------------------------------------------------------------------------------------


def test_fetch_many_returns_a_cursor_holding_the_first_batch(s, id_values):
    cur = s.echo.fetch_many(n=25, size=10)
    assert isinstance(cur, Cursor) and not cur.done and not cur.closed
    assert id_values(cur.to_arrow()) == list(range(10))
    cur.close()


def test_the_cursor_continues_with_fetch_many_fetch_one_and_fetch_all(s, id_values):
    cur = s.echo.fetch_many(n=25, size=10)
    assert id_values(cur.fetch_many()) == list(range(10, 20))
    assert id_values(cur.fetch_one()) == [20]
    assert id_values(cur.fetch_many(2)) == [21, 22]
    assert id_values(cur.fetch_all()) == [23, 24]
    assert cur.done
    empty = cur.fetch_many()
    assert empty.num_rows == 0 and empty.column_names == ["id", "name"]
    assert cur.fetch_one().num_rows == 0 and cur.fetch_all().num_rows == 0


def test_the_default_size_is_the_modules_fetch_size():
    with inline_session(modules=(toft_echo.MODULE,), echo=FetchConfig(fetch_size=4)) as s:
        cur = s.echo.fetch_many(n=25)
        assert cur.to_arrow().num_rows == 4 and cur.fetch_many().num_rows == 4
        cur.close()


def test_after_close_fetches_raise_cursor_closed_and_closing_twice_does_nothing(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10)
    cur.close()
    cur.close()  # nothing
    for fetch in (cur.fetch_many, cur.fetch_one, cur.fetch_all):
        with pytest.raises(OperationError) as e:
            fetch()
        assert e.value.code == "CURSOR_CLOSED" and "echo.fetch_many" in e.value.hint
    assert cur.closed and stored_runs.of(cur.run_id)["status"] == "success"


def test_a_cursor_whose_first_batch_holds_every_row_is_done_at_once(s, stored_runs, id_values):
    cur = s.echo.fetch_many(n=3, size=10)
    assert cur.done and id_values(cur.to_arrow()) == [0, 1, 2]
    assert stored_runs.of(cur.run_id)["status"] == "success"  # its run finished with the call
    cur.close()


# -- one run -----------------------------------------------------------------------------------


def test_a_cursor_is_one_run_running_while_open_and_finished_when_it_closes(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10)
    assert stored_runs.of(cur.run_id)["status"] == "running"
    cur.fetch_many()
    cur.fetch_one()
    assert [r["id"] for r in stored_runs("echo.fetch_many")] == [cur.run_id]  # batches are no runs
    assert stored_runs.of(cur.run_id)["finished_at"] is None
    cur.close()
    run = stored_runs.of(cur.run_id)
    assert run["status"] == "success" and run["finished_at"] is not None
    result = stored_runs.result(cur.run_id)
    assert result["metrics"] == {"rows": 21, "batches": 3, "seconds": ANY}
    assert result["report"] == {"opened": 1, "closed": 1, "yielded": 8}  # one looked ahead


def test_running_out_finishes_the_run_with_every_row_and_batch(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10)
    cur.fetch_all()
    assert stored_runs.of(cur.run_id)["status"] == "success"
    assert stored_runs.result(cur.run_id)["metrics"] == {"rows": 25, "batches": 3, "seconds": ANY}
    cur.close()  # nothing left to close


def test_a_cursors_effects_are_applied_when_it_closes_in_its_run(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10, register="orders")
    assert (
        stored_runs.children(cur.run_id, "artifacts.register") == []
    )  # deferred: nothing applied while it is open
    cur.close()
    (register,) = stored_runs.children(cur.run_id, "artifacts.register")
    assert register["status"] == "success" and register["caller"] == "echo"
    (artifact,) = cur.result.artifacts
    got = s.dispatch("artifacts.get", id=artifact).raise_for_error().report
    assert (got["module"], got["name"]) == ("echo", "orders")


def test_effects_are_applied_when_the_cursor_runs_out(s, stored_runs):
    cur = s.echo.fetch_many(n=12, size=10, register="orders")
    cur.fetch_many()
    assert cur.done and len(stored_runs.children(cur.run_id, "artifacts.register")) == 1


# -- refusals ------------------------------------------------------------------------------------


def test_the_tenant_commands_step_no_cursor():
    """What runs the commands that need no tenant opens no cursor: a step is CURSOR_NOT_FOUND,
    as for any id with no open cursor, so the CLI pages through either runner alike."""
    with TenantCommands() as runner:
        for res in (runner.next_batch("01NOPE"), runner.close_cursor("01NOPE")):
            assert res.errors[0].code == "CURSOR_NOT_FOUND"


def test_a_step_of_an_id_with_no_open_cursor_is_cursor_not_found(s):
    for res in (s.next_batch("01NOPE"), s.close_cursor("01NOPE")):
        assert res.status is Status.FAILED
        assert res.errors[0].code == "CURSOR_NOT_FOUND" and "fetch_many" in res.errors[0].hint
        assert "environment" in res.errors[0].hint and "Ctrl-C" in res.errors[0].hint
    cur = s.echo.fetch_many(n=25, size=10)
    cur.close()
    assert s.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"


@pytest.mark.parametrize("size", [0, -3])
def test_a_size_under_one_is_invalid_params_and_the_cursor_stays_open(
    s, size, stored_runs, id_values
):
    cur = s.echo.fetch_many(n=25, size=10)
    with pytest.raises(OperationError) as e:
        cur.fetch_many(size)
    assert e.value.code == "INVALID_PARAMS" and "size=1" in e.value.hint
    assert not cur.done and id_values(cur.fetch_many()) == list(range(10, 20))
    assert s.next_batch(cur.run_id, size).errors[0].code == "INVALID_PARAMS"
    cur.close()
    assert stored_runs.result(cur.run_id)["metrics"]["rows"] == 20


# -- a source that fails part way ----------------------------------------------------------------


def test_a_source_failing_in_a_later_batch_ends_the_cursor_failed_with_its_effects(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=3, batch=3, register="half", fault="fail", fault_at=2)
    cur.fetch_many()
    with pytest.raises(OperationError) as e:
        cur.fetch_many()
    assert e.value.code == "ECHO_SOURCE_FAILED" and cur.done
    assert cur.fetch_many().num_rows == 0  # done: the columns, no rows
    assert stored_runs.of(cur.run_id)["status"] == "failed"
    assert (
        len(stored_runs.children(cur.run_id, "artifacts.register")) == 1
    )  # the effects so far are applied
    cur.close()


def test_a_later_batch_cannot_call_what_the_plan_never_granted(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=3, fault="sneak", fault_at=1)
    with pytest.raises(OperationError) as e:
        cur.fetch_many()
    assert e.value.code == "NOT_GRANTED"
    assert stored_runs.of(cur.run_id)["status"] == "failed" and stored_runs("echo.say") == []


def test_ctrl_c_in_a_batch_records_the_cursor_cancelled_and_drops_its_effects(s, stored_runs):
    cur = s.tally.fetch_many(n=9, size=2, stop_at=3, register="never")
    with pytest.raises(KeyboardInterrupt):
        cur.fetch_many()
    assert stored_runs.of(cur.run_id)["status"] == "cancelled"
    assert stored_runs.children(cur.run_id, "artifacts.register") == []
    assert s.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"
    cur.close()  # it is gone: closing does nothing


def test_a_session_told_to_stop_drops_its_cursors_with_their_effects(stored_runs):
    """From another thread (`Session.interrupt`), between two batches."""
    with inline_session(modules=(TALLY,)) as s:
        stepped, left = (s.tally.fetch_many(n=9, size=2, register=str(i)) for i in (1, 2))
        s.interrupt()
        with pytest.raises(KeyboardInterrupt):
            stepped.fetch_many()
        s.close()  # raises nothing: nobody pressed Ctrl-C
    for cur in (stepped, left):
        assert stored_runs.of(cur.run_id)["status"] == "cancelled"
        assert stored_runs.children(cur.run_id, "artifacts.register") == []


def test_a_with_block_closes_the_cursor_and_its_own_error_is_not_hidden(s, stored_runs):
    with s.echo.fetch_many(n=25, size=10) as cur:
        cur.fetch_one()
    assert cur.closed and stored_runs.of(cur.run_id)["status"] == "success"
    with pytest.raises(ZeroDivisionError), s.echo.fetch_many(n=25, size=10) as other:
        1 / 0  # noqa: B018
    assert other.closed and stored_runs.of(other.run_id)["status"] == "success"


# -- dropped, or left open when the session ends ---------------------------------------------


def test_a_dropped_cursor_closes_at_the_sessions_next_call_never_in_the_collector(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10, register="dropped")
    run_id = cur.run_id
    del cur
    gc.collect()
    assert stored_runs.of(run_id)["status"] == "running"  # the collector only queued it
    s.dispatch("echo.say", text="next").raise_for_error()
    assert stored_runs.of(run_id)["status"] == "success"
    assert stored_runs.result(run_id)["report"]["closed"] == 1  # its source was closed
    assert len(stored_runs.children(run_id, "artifacts.register")) == 1


def test_a_dropped_cursor_closes_when_the_session_ends(stored_runs):
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        run_id = s.echo.fetch_many(n=25, size=10).run_id
        gc.collect()
    assert stored_runs.of(run_id)["status"] == "success"


def test_session_close_closes_every_open_cursor_and_finishes_their_runs(stored_runs):
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        first = s.echo.fetch_many(n=25, size=10)
        second = s.echo.fetch_many(n=25, size=5, register="kept")
    for cur in (first, second):
        assert stored_runs.of(cur.run_id)["status"] == "success"
    assert len(stored_runs.children(second.run_id, "artifacts.register")) == 1
    first.close()  # the session closed it: nothing to do
    with pytest.raises(OperationError) as e:
        first.fetch_many()
    assert e.value.code == "CURSOR_CLOSED"


def test_changing_the_environment_closes_the_cursors_its_old_handlers_held(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10, register="moved")
    s.use(environment="dev")
    assert stored_runs.of(cur.run_id)["status"] == "success"
    assert len(stored_runs.children(cur.run_id, "artifacts.register")) == 1
    with pytest.raises(OperationError) as e:  # its session closed it
        cur.fetch_many()
    assert e.value.code == "CURSOR_NOT_FOUND"
    cur.close()  # nothing left to close


def test_ctrl_c_stops_what_closes_an_environment_that_a_batch_was_the_last_to_use():
    """Its handlers and its workers may take long to let go."""
    heard: list[str] = []

    class Left(Tally):
        """Its session leaves the environment as the second batch is read."""

        module = "left"
        runs_in = "main"

        def batches(self, params, context):
            yield from super().batches(params, context)
            s.use(environment="dev")

    class Slow(Handler):
        name = "left.slow"
        module = "left"
        safety_tier = "S0"

        def on_handle(self, request):
            return Outcome()

        def on_shutdown(self) -> None:
            if not heard:
                heard.append("begins")
                signal.raise_signal(signal.SIGINT)
                heard.append("goes on")

    left = ModuleSpec("left", FetchConfig, (*Left.verbs(), Slow))
    with inline_session(modules=(left,)) as s:
        s.dispatch("left.slow").raise_for_error()
        cur = s.left.fetch_many(n=2, size=1)
        with pytest.raises(KeyboardInterrupt):
            cur.fetch_many()
    assert heard == ["begins"]


@pytest.mark.parametrize("step", ["close_released", "next_batch", "close_cursor"])
def test_ctrl_c_stops_at_once_what_a_session_s_step_does(s, monkeypatch, step):
    """Also outside the source: it may have much to give back of what was dropped."""

    def takes_long(*_given: object) -> None:
        signal.raise_signal(signal.SIGINT)
        pytest.fail("it went on")

    monkeypatch.setattr(Dispatcher, step, takes_long)
    with pytest.raises(KeyboardInterrupt):
        getattr(s, step)(*(() if step == "close_released" else ("C",)))


def test_a_cursor_released_and_closed_meanwhile_finishes_its_run_once(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=10)
    s.release_cursor(cur.run_id)
    cur.close()  # the release closes it first: this close finds it gone
    assert stored_runs.of(cur.run_id)["status"] == "success"
    assert [r["status"] for r in stored_runs("echo.fetch_many")] == ["success"]


def test_a_cursor_whose_opening_call_is_interrupted_on_the_way_out_still_closes(
    s, monkeypatch, stored_runs
):
    """Ctrl-C (or a warning turned into an error) after the call, before it is returned:
    the cursor exists by then, so dropping it closes it at the next call."""
    import toft.session as session_module

    def interrupted(result, *, stacklevel):
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(session_module, "raise_or_warn", interrupted)
        s.echo.fetch_many(n=25, size=10)
    gc.collect()
    s.dispatch("echo.say", text="next").raise_for_error()
    (run,) = stored_runs("echo.fetch_many")
    assert run["status"] == "success"


def test_ctrl_c_while_the_cursors_run_is_finished_leaves_it_cancelled(s, monkeypatch, stored_runs):
    from toft.runs.catalog import RunHistory

    cur = s.echo.fetch_many(n=25, size=10)
    real = RunHistory.finished

    def finished(self, result, *args, **kwargs):
        if result.run_id == cur.run_id:
            raise KeyboardInterrupt
        return real(self, result, *args, **kwargs)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(RunHistory, "finished", finished)
        cur.close()
    assert stored_runs.of(cur.run_id)["status"] == "cancelled"  # never left running


def test_closing_the_session_while_another_thread_reads_a_batch_waits_for_it(
    stored_runs, id_values
):
    entered, go = threading.Event(), threading.Event()

    class Slow(FetchHandler):
        """Rows one by one; the third waits until the test lets it go (read ahead of the
        second, which the other thread asks for)."""

        module = "slow"
        source_cls = TallyParams

        def batches(self, params: Any, context: HandlerContext) -> Iterator[pa.RecordBatch]:
            schema = pa.schema([("id", pa.int64())])
            for i in range(params.n):
                if i == 2:
                    entered.set()
                    assert go.wait(30)
                yield pa.RecordBatch.from_pydict({"id": [i]}, schema=schema)

    spec = ModuleSpec("slow", FetchConfig, Slow.verbs())
    s = inline_session(modules=(spec,))
    cur = s.slow.fetch_many(n=5, size=1)
    got: list[Any] = []
    reader = threading.Thread(target=lambda: got.append(cur.fetch_many()))
    reader.start()
    assert entered.wait(30)
    s.close()  # the other thread is inside a batch: the cursor closes after it
    go.set()
    reader.join(30)
    assert id_values(got[0]) == [1]
    result = stored_runs.result(cur.run_id)
    assert stored_runs.of(cur.run_id)["status"] == "success" and result["warnings"] == []
    assert result["metrics"] == {"rows": 2, "batches": 2, "seconds": ANY}


def test_a_bug_in_a_later_batch_names_its_type_only_in_the_result_and_history(s, stored_runs):
    cur = s.echo.fetch_many(n=25, size=3, fault="bug", fault_at=2)
    with pytest.raises(OperationError) as e:
        cur.fetch_all()
    assert e.value.code == "UNEXPECTED_ERROR" and "RuntimeError" in e.value.message
    assert "secret-value" not in json.dumps(e.value.result.to_dict())
    assert "secret-value" not in json.dumps(stored_runs())
    assert stored_runs.of(cur.run_id)["status"] == "failed"


LATE = "zz-MARKED-LATE-SECRET-zz"


class Telling(FetchHandler):
    """Rows one by one; at batch `stop_at` it marks a secret, then writes it to stderr."""

    module = "telling"
    source_cls = TallyParams

    def batches(self, params: Any, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        for i in range(params.n):
            if i == params.stop_at:
                context.mark_secret(LATE)
                print(f"read {i} with {LATE}", file=sys.stderr)
            yield pa.RecordBatch.from_pydict({"id": [i]}, schema=pa.schema([("id", pa.int64())]))


TELLING = ModuleSpec("telling", FetchConfig, Telling.verbs())


@pytest.mark.parametrize("verb", ["fetch_many", "fetch_all"])
def test_a_secret_the_source_marks_late_is_kept_out_of_the_runs_log(verb, stored_runs):
    with inline_session(modules=(TELLING,)) as s:
        if verb == "fetch_many":
            cur = s.telling.fetch_many(n=9, size=2, stop_at=5)
            cur.fetch_all()
            run_id = cur.run_id
        else:
            run_id = s.dispatch("telling.fetch_all", n=9, stop_at=5).raise_for_error().run_id
    text = stored_runs.log(run_id)
    assert "read 5 with <redacted>" in text and LATE not in text
    assert LATE not in json.dumps(stored_runs())


KERNEL = """
import os, sys
from pathlib import Path
import toft_echo
from toft.testing import inline_session

s = inline_session(modules=(toft_echo.MODULE,))
cur = s.echo.fetch_many(n=25, size=10)
ready = Path(sys.argv[1])
staged = ready.with_name(ready.name + ".part")
staged.write_text(f"{s.token} {cur.run_id}", encoding="utf-8")
os.replace(staged, ready)
os._exit(9)  # the kernel is killed with the cursor open: nothing is closed or recorded
"""


def test_a_cursor_its_dead_process_left_open_ends_interrupted_with_its_session(
    tmp_path, stored_runs
):
    with inline_session(modules=(toft_echo.MODULE,)):  # the tenant, made once
        pass
    ready = tmp_path / "ready"
    proc = subprocess.run(
        [sys.executable, "-c", KERNEL, str(ready)],
        env={**os.environ, "TOFT_HOME": str(toft_home())},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 9, proc.stderr
    token, run_id = ready.read_text(encoding="utf-8").split()
    assert stored_runs.of(run_id)["status"] == "running"
    deadline = time.monotonic() + 30
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        while True:  # its process is gone; its session's lock goes with it
            finished = s.dispatch("sessions.finish", token=token)
            if finished.ok or time.monotonic() > deadline:
                break
            time.sleep(0.1)
        finished.raise_for_error()
        shown = s.dispatch("runs.show", run_id=run_id).raise_for_error().report
    assert shown["status"] == "interrupted"
    assert stored_runs.result(run_id)["errors"][0]["code"] == "INTERRUPTED"


# -- in a notebook -----------------------------------------------------------------------------


def test_a_fetch_returns_the_table_itself(s, id_values):
    table = s.echo.fetch_all(n=3)
    assert isinstance(table, pa.Table) and id_values(table) == [0, 1, 2]
    assert isinstance(s.echo.fetch_one(n=3), pa.Table)
    assert isinstance(s.run("echo.fetch_all", n=2), pa.Table)


def test_a_truncated_fetch_all_warns_and_returns_the_rows(s):
    with pytest.warns(UserWarning, match="TRUNCATED"):
        table = s.echo.fetch_all(n=9, max_rows=2)
    assert table.num_rows == 2


def test_the_facades_signatures_say_what_each_verb_returns(s):
    import inspect

    assert inspect.signature(s.echo.fetch_many).return_annotation is Cursor
    assert inspect.signature(s.echo.fetch_one).return_annotation == "pyarrow.Table"
    # fetch_all(to=) writes the rows and returns the write's report instead
    assert inspect.signature(s.echo.fetch_all).return_annotation == "pyarrow.Table | Item"
    assert "Returns the rows (a pyarrow.Table); with `to`, " in s.echo.fetch_all.__doc__
    assert "Returns" not in s.echo.fetch_one.__doc__
    assert "size" in inspect.signature(s.echo.fetch_many).parameters


def test_a_cursor_shows_its_state_and_rows_escaped(s):
    cur = s.echo.fetch_many(n=60, size=55)
    text = repr(cur)
    assert text.startswith("echo.fetch_many cursor, open: 55 rows fetched in 1 batch")
    assert "row 0" in text and "… 5 more rows" in text
    page = cur._repr_html_()
    assert page.startswith("<p>echo.fetch_many cursor, open") and "<table>" in page
    assert "… 5 more rows" in page
    cur.close()
    assert "closed" in repr(cur)


def test_html_escapes_every_value():
    class Markup(FetchHandler):
        module = "markup"

        def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
            yield pa.RecordBatch.from_pydict({"<b>": ["<script>x</script>"], "n": [1]})
            yield pa.RecordBatch.from_pydict({"<b>": ["y"], "n": [2]})

    spec = ModuleSpec("markup", FetchConfig, Markup.verbs())
    with inline_session(modules=(spec,)) as s:
        cur = s.markup.fetch_many(size=1)
        page = cur._repr_html_()
        cur.close()
    assert "<script>" not in page and "&lt;script&gt;" in page and "&lt;b&gt;" in page


def test_a_cursor_shows_column_names_with_their_escapes():
    class Escaping(FetchHandler):
        module = "escaping"

        def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
            yield pa.RecordBatch.from_pydict({"\x1b[2J": ["\x1b]0;x\x07"]})
            yield pa.RecordBatch.from_pydict({"\x1b[2J": ["y"]})

    spec = ModuleSpec("escaping", FetchConfig, Escaping.verbs())
    with inline_session(modules=(spec,)) as s:
        cur = s.escaping.fetch_many(size=1)
        shown = repr(cur)
        cur.fetch_all()
        empty = repr(cur.fetch_many()) and repr(cur)  # done: no rows, the columns
        cur.close()
    assert "\x1b" not in shown and "\\x1b[2J" in shown
    assert "\x1b" not in empty and "\\x1b[2J" in empty and "(no rows)" in empty


def test_the_batch_in_which_the_source_runs_out_says_done(s, stored_runs, id_values):
    cur = s.echo.fetch_many(n=8, size=4, batch=4)
    assert id_values(cur.fetch_many()) == [4, 5, 6, 7]
    assert cur.done and stored_runs.of(cur.run_id)["status"] == "success"
    assert stored_runs.result(cur.run_id)["metrics"] == {"rows": 8, "batches": 2, "seconds": ANY}


def test_to_pandas_without_pandas_is_not_installed(s, monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", None)
    cur = s.echo.fetch_many(n=5, size=2)
    with pytest.raises(HandlerError) as e:
        cur.to_pandas()
    assert e.value.code == "NOT_INSTALLED"
    cur.close()


def test_a_cursor_opened_at_personal_steps_through_personals_dispatcher(s, stored_runs, id_values):
    cur = s.personal.echo.fetch_many(n=25, size=10)
    assert id_values(cur.fetch_many()) == list(range(10, 20))
    del cur
    gc.collect()
    s.dispatch("echo.say", text="next").raise_for_error()  # a call at the tenant's level
    (run,) = stored_runs("echo.fetch_many")
    assert (run["level"], run["status"]) == ("personal", "success")


SLOW_STEPS = {
    "a batch": lambda s, cursor: s.next_batch(cursor),
    "its close": lambda s, cursor: s.close_cursor(cursor),
    "a call": lambda s, cursor: s.dispatch("echo.fetch_all", n=1),
    "a safe point": lambda s, cursor: s.close_released(),
}


@pytest.mark.parametrize("step", SLOW_STEPS)
def test_no_step_waits_for_a_handler_that_starts_at_the_other_level(step):
    """A session has a Dispatcher for each level, and one holds its lock while a handler starts."""
    begun, go = threading.Event(), threading.Event()

    class Slow(Handler):
        """Take long to start."""

        name = "slow.look"
        module = "slow"
        safety_tier = "S0"

        def on_init(self, context: HandlerContext) -> None:
            begun.set()
            go.wait(60)

        def on_handle(self, request: Any) -> Outcome:
            return Outcome()

    modules = (toft_echo.MODULE, ModuleSpec("slow", ModuleConfig, (Slow,)))
    with inline_session(modules=modules) as s, ThreadPoolExecutor(2) as pool:
        opened = s.dispatch("echo.fetch_many", n=3, size=1)
        slow = pool.submit(lambda: s.personal.slow.look())
        try:
            assert begun.wait(30)
            done = pool.submit(SLOW_STEPS[step], s, opened.run_id).result(20)
            assert done is None or done.ok
            assert not slow.done()
        finally:
            go.set()
        slow.result(30)


def test_a_cursor_keeps_its_session_alive_until_it_is_dropped(id_values):
    s = inline_session(modules=(toft_echo.MODULE,))
    session = weakref.ref(s)
    cur = s.echo.fetch_many(n=25, size=10)
    del s
    gc.collect()
    assert id_values(cur.fetch_many()) == list(range(10, 20))  # its session is still there
    cur.close()
    alive = session()
    assert alive is not None
    alive.close()
