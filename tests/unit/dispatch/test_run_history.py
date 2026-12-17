"""What the Dispatcher hands run history: which calls are recorded, what of a result is kept,
and each call's log, what it wrote to stderr (the design, "Runs")."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, replace

import pytest

from toft.contracts import ErrorCategory, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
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


class Quiet(_H):
    """Not recorded, as the session's bookkeeping is; runs `then` as a child."""

    name = "h.quiet"
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        print("quiet", file=sys.stderr)
        if request.params.then:
            self.context.dispatch(request.params.then)
        return Outcome(report={"text": "quiet"})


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


H = ModuleSpec("h", ModuleConfig, (Say, Quiet, Secret, Refuse, Stop))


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
