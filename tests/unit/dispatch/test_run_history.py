"""What the Dispatcher hands run history: which calls are recorded, what of a result is kept,
and each call's log, what it wrote to stderr (the design, "Runs")."""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import ClassVar

import pytest

from toft.contracts import ErrorCategory, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.redact import Scrubber
from toft.dispatch import Dispatcher, Handler, HandlerError, ModuleSpec, Outcome, Request

WROTE_TO: list[object] = []  # the sys.stderr each `h.say` saw


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str = "hello"
    password: str = field(default="", metadata={"secret": True})
    binds: dict = field(default_factory=dict)
    times: int = 1
    then: str | None = None  # an operation to run as a child afterwards


class _H(Handler):
    module = "h"
    safety_tier = "S0"
    params_cls = SayParams


class Say(_H):
    """Write to stderr, then run `then` as a child."""

    name = "h.say"
    reads_only = True
    history_keys = ("text", "times", "flag", "long", "nested", "nothing")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        WROTE_TO.append(sys.stderr)
        for i in range(p.times):
            print(f"{p.text} {i}", file=sys.stderr)
        if p.then:
            self.context.dispatch(p.then, text=f"child of {p.text}", password=p.password)
        report = {
            "text": p.text,
            "times": p.times,
            "flag": True,
            "long": "x" * 201,
            "nested": {"a": 1},
            "rows": [p.password],
        }
        return Outcome(report=report, metrics={"rows": 3}, artifacts=("A1",))


class Many(_H):
    """Run `h.say` `times` times as a child, each given the same secret."""

    name = "h.many"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        for i in range(p.times):
            self.context.dispatch("h.say", text=f"{i} of {p.password}", password=p.password)
        return Outcome()


class Quiet(_H):
    """Not recorded, as the session's bookkeeping is; runs `then` as a child."""

    name = "h.quiet"
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        print("quiet", file=sys.stderr)
        if request.params.then:
            self.context.dispatch(request.params.then)
        return Outcome(report={"text": "quiet"})


class Listing(Quiet):
    """A read that is never recorded, made of another module's reads (a document list)."""

    name = "h.listing"
    reads_only = True


class Secret(_H):
    """Report a secret, as `vault.secret` does: it names no history key."""

    name = "h.secret"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"value": request.params.password})


class Refuse(_H):
    """Fail, quoting what it was given (a careless message)."""

    name = "h.refuse"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        print(f"about to refuse {p.password}", file=sys.stderr)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "PROBE_BAD",
            f"bad login {p.password} for {p.binds.get('id')}",
            f"try again without {p.password}",
        )


class Stop(_H):
    """Ctrl-C half way."""

    name = "h.stop"

    def on_handle(self, request: Request) -> Outcome:
        print("stopping soon", file=sys.stderr)
        raise KeyboardInterrupt


class Metrics(_H):
    """Return the metrics `text` names: numbers, or what is not one."""

    name = "h.metrics"
    METRICS: ClassVar[dict[str, dict]] = {
        "numbers": {"rows": 3, "seconds": 1.5},
        "text": {"rows": "hunter2-marker-secret"},
        "yes": {"ok": True},
        "nan": {"ratio": float("nan")},
        "key": {7: 1},
    }

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(metrics=self.METRICS[request.params.text])


class Threaded(_H):
    """Run `h.say` as a child from a thread of its own, as a handler fanning out does."""

    name = "h.threaded"

    def on_handle(self, request: Request) -> Outcome:
        print("before the thread", file=sys.stderr)
        worker = threading.Thread(
            target=self.context.dispatch, args=("h.say",), kwargs={"text": "from a thread"}
        )
        worker.start()
        worker.join()
        return Outcome()


RESOLVED = "resolved-s3cret-from-the-vault"  # no param holds it: only the vault knows it


class VaultSecret(_H):
    """A fake `vault.secret`: resolves a secret no param named, and marks it secret."""

    name = "h.vault_secret"
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        self.context.mark_secret(RESOLVED)
        return Outcome(report={"value": RESOLVED})


class UsesVault(_H):
    """Get a secret from the fake vault, then print it and fail quoting it (careless)."""

    name = "h.uses_vault"

    def on_handle(self, request: Request) -> Outcome:
        value = self.context.dispatch("h.vault_secret").report["value"]
        print(f"connecting with {value}", file=sys.stderr)
        raise HandlerError(ErrorCategory.EXTERNAL, "PROBE_DOWN", f"login {value} refused")


class Change(_H):
    """Change something (S1), then run `then` as a child."""

    name = "h.change"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        if request.params.then:
            self.context.dispatch(request.params.then)
        return Outcome()


class Fetch(_H):
    """Run in a runtime: a job, though it only reads."""

    name = "h.fetch"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("never run in main")


H = ModuleSpec(
    "h",
    ModuleConfig,
    (
        Say,
        Many,
        Quiet,
        Listing,
        Secret,
        Refuse,
        Stop,
        Metrics,
        Threaded,
        VaultSecret,
        UsesVault,
        Change,
        Fetch,
    ),
)


@pytest.fixture(autouse=True)
def _reset():
    WROTE_TO.clear()


def make(tenant, store, **kw) -> Dispatcher:
    d = Dispatcher(tenant, {}, store, **kw)
    d.register(H)
    return d


# -- which calls are recorded ---------------------------------------------------------------


def test_each_run_names_its_tenant_and_session(tenant, store):
    d = make(replace(tenant, environment="dev"), store, session_id="01JSESSION0000000000000000")
    d.dispatch("h.say")
    (run,) = store.started_runs
    assert (run["tenant"], run["environment"]) == ("acme", "dev")
    assert run["session_id"] == "01JSESSION0000000000000000"


def test_an_unrecorded_operation_is_never_recorded_and_its_child_hangs_under_a_recorded_one(
    tenant, store
):
    d = make(tenant, store)
    alone = d.dispatch("h.quiet", then="h.say")
    assert alone.ok
    (child,) = store.started_runs
    assert child["operation"] == "h.say" and child["parent_run_id"] is None
    assert child["caller"] == "h"  # still called by the module

    store.started_runs.clear()
    store.events.clear()
    top = d.dispatch("h.say", then="h.quiet")
    assert [r["operation"] for r in store.started_runs] == ["h.say"]
    assert store.events == [("started", top.run_id, "h.say"), ("finished", top.run_id, "success")]

    store.started_runs.clear()
    d.dispatch("h.say", text="outer", then="h.say")  # a recorded child of a recorded run
    outer, inner = store.started_runs
    assert inner["parent_run_id"] == outer["run_id"]


def test_a_read_that_is_never_recorded_records_none_of_the_reads_it_makes(tenant, store):
    d = make(tenant, store)
    assert d.dispatch("h.listing", then="h.say").ok
    assert store.started_runs == [] and store.events == []
    assert d.dispatch("h.listing", then="h.secret").ok  # not a read: it is a run all the same
    assert [r["operation"] for r in store.started_runs] == ["h.secret"]


def test_a_read_with_recording_off_records_nothing_nor_do_its_reading_children(tenant, store):
    """What the console's own reads use: browsing adds nothing to run history."""
    store.max_log_bytes = 1000
    d = make(tenant, store)
    read = d.read("h.say", text="page", then="h.say")
    assert read.ok and read.report["text"] == "page"  # the caller's whole result
    assert store.started_runs == [] and store.events == [] and store.logs == {}
    assert d.dispatch("h.say").ok and len(store.started_runs) == 1  # the next call is recorded


def test_a_child_that_changes_something_is_recorded_under_a_read_with_recording_off(tenant, store):
    d = make(tenant, store)
    assert d.read("h.say", then="h.change").ok
    (child,) = store.started_runs
    assert (child["operation"], child["parent_run_id"]) == ("h.change", None)


def test_a_child_that_does_not_say_it_only_reads_is_recorded_under_one_too(tenant, store):
    assert make(tenant, store).read("h.say", then="h.secret").ok
    assert [r["operation"] for r in store.started_runs] == ["h.secret"]


# an S0 operation may end or repair something: its tier alone does not say that it only reads
@pytest.mark.parametrize("operation", ["h.change", "h.fetch", "h.metrics"])
def test_only_an_operation_that_says_it_only_reads_can_leave_recording_off(
    tenant, store, operation
):
    result = make(tenant, store).read(operation)
    (error,) = result.errors
    assert (error.code, error.category) == ("NOT_A_READ", ErrorCategory.INTERNAL)
    assert operation in error.message and "dispatch" in error.hint
    assert store.started_runs == []


def test_a_read_with_recording_off_is_refused_as_a_call_is(tenant, store):
    d = make(tenant, store)
    assert d.read("h.nope").errors[0].code == "UNKNOWN_OPERATION"
    assert d.read("h.vault_secret").errors[0].code == "CHILD_ONLY"
    assert d.read("h.say", times="many").errors[0].code == "INVALID_PARAMS"
    assert d.read("h.say", from_cli=True, times="2").report["times"] == 2


def test_each_run_names_its_level_personal_for_a_read_of_personal(tenant, store):
    make(tenant, store).dispatch("h.say")
    make(replace(tenant, name="personal", read_only=True), store).dispatch("h.say")
    assert [(r["tenant"], r["level"]) for r in store.started_runs] == [
        ("acme", "tenant"),
        ("personal", "personal"),
    ]


def test_a_child_dispatched_from_a_handlers_own_thread_hangs_under_its_run(tenant, store):
    """A thread a handler starts has none of the call's context: its child still names the
    handler's run as its parent, so it never lists as a top-level run, and what it writes
    goes to the call's log."""
    store.max_log_bytes = 1000
    top = make(tenant, store).dispatch("h.threaded")
    assert top.ok
    outer, child = store.started_runs
    assert outer["run_id"] == top.run_id and child["parent_run_id"] == top.run_id
    assert store.logs[top.run_id].text == "before the thread\nfrom a thread 0\n"
    assert store.logs[child["run_id"]] is None


# -- what of a result is kept ---------------------------------------------------------------


def test_history_keeps_only_the_history_keys_with_short_values(tenant, store, marker):
    res = make(tenant, store).dispatch("h.say", text="one", password=marker)
    assert res.report["rows"] == [marker] and len(res.report["long"]) == 201  # the caller's
    kept = store.results[res.run_id]
    assert dict(kept.report) == {"text": "one", "times": 1, "flag": True}
    assert dict(kept.metrics) == {"rows": 3} and kept.artifacts == ("A1",)
    assert marker not in repr(store.results)


def test_a_report_with_no_history_key_keeps_nothing_as_vault_secret(tenant, store, marker):
    res = make(tenant, store).dispatch("h.secret", password=marker)
    assert res.report["value"] == marker
    assert dict(store.results[res.run_id].report) == {}
    assert marker not in repr(store.results) + repr(store.started_runs)


def test_the_errors_history_keeps_are_redacted(tenant, store, marker):
    res = make(tenant, store).dispatch("h.refuse", password=marker, binds={"id": "acct-991"})
    (error,) = store.results[res.run_id].errors
    assert (error.code, error.category) == ("PROBE_BAD", ErrorCategory.INVALID_INPUT)
    assert error.message == "bad login <redacted> for <redacted>"
    assert error.hint == "try again without <redacted>"
    assert marker not in repr(store.results) and "acct-991" not in repr(store.results)


def test_a_secret_quoted_in_a_plain_field_is_redacted_from_the_stored_params(tenant, store, marker):
    """A secret field is redacted by name; the same value quoted in a plain field (SQL text,
    a note) is redacted by value, and text that looks like a secret by its pattern."""
    d = make(tenant, store)
    d.dispatch("h.say", text=f"login as {marker}", password=marker, then="h.say")
    outer, inner = store.started_runs
    assert outer["params"]["text"] == "login as <redacted>"
    assert outer["params"]["password"] == "<redacted>"
    assert inner["params"]["text"] == "child of login as <redacted>"
    store.started_runs.clear()
    d.dispatch("h.say", text="connect app/hunter22@db password=letmein")
    said = store.started_runs[0]["params"]["text"]
    assert said == "connect <connection string> password=<redacted>"
    assert marker not in repr(store.started_runs)


def test_a_secret_a_child_marked_is_redacted_from_what_its_caller_prints_and_raises(tenant, store):
    """`vault.secret` marks what it resolves (`context.mark_secret`): its caller printing it
    or quoting it in an error leaves it in no log, message or stored run."""
    store.max_log_bytes = 1000
    res = make(tenant, store).dispatch("h.uses_vault")
    assert not res.ok and RESOLVED in res.errors[0].message  # the caller's own result
    assert store.results[res.run_id].errors[0].message == "login <redacted> refused"
    assert store.logs[res.run_id].text == "connecting with <redacted>\n"
    stored = repr(store.results) + repr(store.logs) + repr(store.started_runs)
    assert RESOLVED not in stored


@pytest.mark.parametrize("kind", ["text", "yes", "nan", "key"])
def test_metrics_that_are_not_numbers_are_refused_and_never_stored(tenant, store, kind):
    res = make(tenant, store).dispatch("h.metrics", text=kind)
    assert res.status is Status.FAILED and dict(res.metrics) == {}
    (error,) = res.errors
    assert (error.code, error.category) == ("INVALID_RESULT", ErrorCategory.INTERNAL)
    assert error.hint and "hunter2" not in repr(res) + repr(store.results)


def test_a_call_makes_no_scrubber_for_each_of_its_children(tenant, store, marker, monkeypatch):
    built: list[object] = []
    init = Scrubber.__init__

    def counted(self: Scrubber, secrets: Iterable[str] = ()) -> None:
        built.append(self)
        init(self, secrets)

    monkeypatch.setattr(Scrubber, "__init__", counted)
    counts = []
    d = make(tenant, store)
    for times in (1, 9):
        built.clear()
        assert d.dispatch("h.many", password=marker, times=times).ok
        counts.append(len(built))
    assert counts[0] == counts[1]
    said = [r["params"]["text"] for r in store.started_runs if r["operation"] == "h.say"]
    assert said == [f"{i} of <redacted>" for i in (0, *range(9))]


def test_metrics_that_are_numbers_are_kept(tenant, store):
    res = make(tenant, store).dispatch("h.metrics", text="numbers")
    assert res.ok and dict(store.results[res.run_id].metrics) == {"rows": 3, "seconds": 1.5}


# -- a run's log ----------------------------------------------------------------------------


def test_what_a_call_writes_to_stderr_is_its_log_and_still_reaches_the_terminal(
    tenant, store, marker, capsys
):
    store.max_log_bytes = 1000
    res = make(tenant, store).dispatch("h.say", text=f"progress {marker}", password=marker)
    log = store.logs[res.run_id]
    assert log.text == "progress <redacted> 0\n" and log.cut == 0
    assert log.written == len(f"progress {marker} 0\n")
    assert capsys.readouterr().err == f"progress {marker} 0\n"  # what the handler wrote
    assert marker not in repr(store.logs)


def test_a_child_writes_to_the_log_of_the_call_it_is_part_of(tenant, store, marker):
    """The outermost recorded run keeps the whole call's log, its children's lines in place;
    a child keeps none. A secret only the child was given is redacted from it too."""
    store.max_log_bytes = 1000
    res = make(tenant, store).dispatch("h.say", text="parent", then="h.refuse")
    assert not res.ok
    child = next(r["run_id"] for r in store.started_runs if r["operation"] == "h.refuse")
    assert store.logs[res.run_id].text == "parent 0\nabout to refuse \n"
    assert store.logs[child] is None

    store.logs.clear()
    deep = make(tenant, store).dispatch("h.say", text=marker, password=marker, then="h.say")
    assert store.logs[deep.run_id].text == "<redacted> 0\nchild of <redacted> 0\n"


def test_an_unrecorded_call_keeps_no_log_and_its_recorded_child_keeps_its_own(tenant, store):
    store.max_log_bytes = 1000
    make(tenant, store).dispatch("h.quiet", then="h.say")
    (run,) = store.started_runs
    assert store.logs[run["run_id"]].text == "hello 0\n"  # "quiet" was written before it


def test_the_log_keeps_the_end_from_a_line_start_and_says_how_much_was_cut(tenant, store):
    store.max_log_bytes = 100
    res = make(tenant, store).dispatch("h.say", text="line", times=50)  # "line 0\n" ...
    log = store.logs[res.run_id]
    written = sum(len(f"line {i}\n") for i in range(50))
    assert log.written == written
    assert log.text == "".join(f"line {i}\n" for i in range(38, 50))  # whole lines, the end
    assert log.cut == written - len(log.text) and len(log.text) <= 100


def test_a_huge_log_is_held_to_its_end_and_no_part_of_a_secret_is_left(tenant, store, marker):
    """Far more than the cap goes through, and what is kept never starts inside a secret:
    each kept line is whole, redacted."""
    store.max_log_bytes = 2000
    res = make(tenant, store).dispatch(
        "h.say", text=f"row {marker} tail", password=marker, times=20_000
    )
    log = store.logs[res.run_id]
    assert log.written > 500_000 and len(log.text.encode()) <= 2000
    lines = log.text.splitlines()
    assert lines and all(line.startswith("row <redacted> tail ") for line in lines)
    assert log.cut == log.written - len(log.text.encode())
    for size in range(4, len(marker) + 1):  # not even a piece of the secret
        assert all(marker[i : i + size] not in log.text for i in range(len(marker) - size + 1))


def test_ctrl_c_keeps_the_log_of_the_cancelled_run(tenant, store):
    store.max_log_bytes = 1000
    with pytest.raises(KeyboardInterrupt):
        make(tenant, store).dispatch("h.stop")
    (run,) = store.started_runs
    assert store.events[-1][0] == "cancelled"
    assert store.logs[run["run_id"]].text == "stopping soon\n"


def test_stderr_is_put_back_after_the_call_and_left_alone_with_no_log(tenant, store):
    before = sys.stderr
    store.max_log_bytes = 1000
    make(tenant, store).dispatch("h.say")
    assert sys.stderr is before and WROTE_TO[-1] is not before  # a tee while it ran
    store.max_log_bytes = 0  # a store that keeps no log (NullRunStore)
    make(tenant, store).dispatch("h.say")
    assert sys.stderr is before and WROTE_TO[-1] is before
    store.max_log_bytes = 1000
    with pytest.raises(KeyboardInterrupt):
        make(tenant, store).dispatch("h.stop")
    assert sys.stderr is before


def test_a_failed_handler_keeps_its_log(tenant, store):
    store.max_log_bytes = 1000
    res = make(tenant, store).dispatch("h.refuse", password="pw-12345")
    assert res.status is Status.FAILED
    assert store.logs[res.run_id].text == "about to refuse <redacted>\n"


class Reads(_H):
    """Not recorded, and neither is what it reads (`context.read`)."""

    name = "reads.one"
    module = "reads"
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        found = self.context.read(request.params.then, text=request.params.text)
        return Outcome(report={"text": found.report["text"]})


def test_a_read_an_unrecorded_operation_makes_leaves_no_run_and_any_other_child_does(tenant, store):
    d = make(tenant, store)
    d.register(ModuleSpec("reads", ModuleConfig, (Reads,)))
    assert d.dispatch("reads.one", then="h.say", text="hi").report["text"] == "hi"
    assert store.started_runs == []
    result = d.dispatch("reads.one", then="h.refuse")  # it does not say that it only reads
    assert result.errors[0].code == "PROBE_BAD"
    assert [r["operation"] for r in store.started_runs] == ["h.refuse"]
