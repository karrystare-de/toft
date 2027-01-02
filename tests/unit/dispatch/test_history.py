"""`History` by itself, with a run store in memory: what the store is given, what comes of one that
fails, and what is taken of a run that a runtime sent back."""

from __future__ import annotations

import dataclasses
import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, NullRunStore, Opener, RunStart, runs_told
from toft.dispatch._history import History
from toft.dispatch.runlog import Capture, RunLog

from .conftest import Acme, WholeStore, op

AT = datetime(2027, 1, 4, 9, 30, tzinfo=UTC)
OPENER = Opener(kind="script")
ACME = Acme(environment="dev")
LOG = RunLog("said", 4)
# the three hints of a run that was not recorded
DISK = (
    "Free some disk space or fix the permissions of the tenant's catalogs folder; `toft doctor` "
    "looks at the run history too."
)
HELD = (
    "Another toft process is writing the run history; later runs are recorded once it is free "
    "(see them with: toft runs list)."
)
ITS_OWN = "What the catalog says."


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    word: str = ""


SAY = op("a.say", params_cls=SayParams, safety_tier="S1", history_keys=("rows", "said", "table"),
         result_names=("report.table",))  # fmt: skip


@pytest.fixture
def store() -> WholeStore:
    return WholeStore()


def history(store: object, tenant: Acme | None = ACME, *, says: type[Handler] = SAY) -> History:
    """One where `says` is what is registered, as `a.say`."""
    return History(store, find={"a.say": says}.get, tenant=tenant, session_id="S", opener=OPENER)


def start(run_id: str = "R") -> RunStart:
    return RunStart(
        run_id=run_id, operation="a.say", module="a", safety_tier="S1", caller=None,
        parent_run_id=None, tenant="acme", level="tenant", environment=None, session_id="S",
        params={},
    )  # fmt: skip


def result(**said: Any) -> ExecutionResult:
    return ExecutionResult(**{"run_id": "R", "operation": "a.say", "status": "success"} | said)


def unchanged(text: str, own: object = None) -> str:
    return text


def refusal(code: str) -> HandlerError:
    return HandlerError(ErrorCategory.RESOURCE, code, "its message", ITS_OWN)


def always(error: BaseException) -> Iterator[BaseException]:
    return itertools.repeat(error)


def last(store: WholeStore) -> tuple[tuple, dict[str, Any]]:
    _, args, kept = store.given[-1]
    return args, kept


# -- a run that begins ---------------------------------------------------------------------------


def test_a_run_that_begins_is_in_history_and_then_told(store):
    told = []
    with runs_told(lambda run: told.append((run, store.methods()))):
        assert history(store).begin(start()) is None
    assert store.given == [("started", (start(),), {})]
    assert told == [(start(), ["started"])]  # history has it by then


def test_nobody_is_told_of_a_run_that_history_has_not():
    told = []
    failing = WholeStore()
    failing.fails["started"] = always(OSError())
    with runs_told(told.append):
        assert history(failing).begin(start()).code == "RUN_NOT_RECORDED"
        assert history(NullRunStore()).begin(start()) is None
    assert told == []


# -- a store that fails --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "why", "hint"),
    [
        (OSError("E:/hunter2"), "OSError", DISK),
        (refusal("CATALOG_BUSY"), "CATALOG_BUSY", HELD),
        (refusal("CATALOG_TOO_NEW"), "CATALOG_TOO_NEW", ITS_OWN),
        (refusal("CATALOG_CORRUPT"), "CATALOG_CORRUPT", ITS_OWN),
        (refusal("CATALOG_WAL_UNAVAILABLE"), "CATALOG_WAL_UNAVAILABLE", ITS_OWN),
        (refusal("LEVEL_MISSING"), "LEVEL_MISSING", ITS_OWN),
        (refusal("SOMETHING_ELSE"), "SOMETHING_ELSE", DISK),
    ],
)
def test_a_store_that_fails_is_a_warning_that_says_why_and_what_to_do(
    store, caplog, error, why, hint
):
    store.fails["started"] = always(error)
    assert history(store).begin(start()) == Issue(
        "RUN_NOT_RECORDED",
        f"the operation ran, but its run history was not saved ({why})",
        hint,
    )
    assert caplog.messages == [f"run history: started failed ({why})"]
    assert caplog.records[0].name == "toft.dispatch"  # where toft's messages are looked for


RECORD = {"run_id": "C", "operation": "a.say", "params": {}, "started_at": AT.isoformat()}
TAKEN = {"ids": {"C"}, "parent": "R", "scrub": unchanged, "window": (AT, AT), "level": None}
ENDED = RECORD | {"result": result(run_id="C").to_dict()}
# what History is asked for, the method of the store that it needs, and how often that is tried
ASKED = {
    "begin": (lambda h: h.begin(start()), "started", 1),
    "end": (lambda h: h.end(result(), scrub=unchanged), "finished", 2),
    "end a cancelled job": (
        lambda h: h.end(result(), scrub=unchanged, cancelled=True), "cancelled", 2,
    ),
    "cancel": (lambda h: h.cancel("R", "KeyboardInterrupt"), "cancelled", 1),
    "take, its start": (lambda h: h.take(ENDED, **TAKEN), "started", 1),
    "take, its end": (lambda h: h.take(ENDED, **TAKEN), "finished", 1),
    "take one that was stopped": (lambda h: h.take(RECORD, **TAKEN), "cancelled", 1),
}  # fmt: skip


@pytest.mark.parametrize("asked", ASKED)
def test_whatever_a_store_fails_at_raises_nothing_and_is_told(store, asked):
    ask, method, tries = ASKED[asked]
    store.fails[method] = always(OSError())
    assert ask(history(store)).code == "RUN_NOT_RECORDED"
    assert store.methods().count(method) == tries


@pytest.mark.parametrize("asked", ["end", "end a cancelled job"])
def test_an_end_that_fails_once_is_written_the_second_time(store, asked):
    """A short lock should not leave the run `running`."""
    ask, method, _ = ASKED[asked]
    store.fails[method] = iter([OSError()])
    assert ask(history(store)) is None
    assert [event[:2] for event in store.events] == [(method, "R")]


def test_ctrl_c_in_a_store_is_no_failure_of_it(store):
    store.fails["started"] = always(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        history(store).begin(start())


# -- a run that ends -----------------------------------------------------------------------------


def test_of_a_report_history_keeps_the_keys_that_its_operation_names_when_they_are_short(store):
    kept = {"none": None, "yes": True, "n": 3, "x": 0.5, "text": "t" * 200}
    given = {**kept, "long": "t" * 201, "rows": [1], "nested": {"a": 1}, "untold": "u"}
    keys = [*(k for k in given if k != "untold"), "not there"]
    says = op("a.say", history_keys=tuple(keys))
    assert history(store, says=says).end(result(report=given), scrub=unchanged) is None
    ((told,), _) = last(store)
    assert dict(told.report) == kept


def test_of_an_operation_that_is_not_registered_history_keeps_no_key(store):
    told = result(operation="b.gone", report={"rows": 1})
    assert history(store).end(told, scrub=unchanged) is None
    ((kept,), _) = last(store)
    assert dict(kept.report) == {}


def test_where_an_executor_ran_it_is_kept_beside_the_keys_but_not_a_key_of_the_report_s_own(store):
    given = {"runtime": "py312", "installed": "x", "ticket_id": "T"}
    held = history(store)
    held.end(result(report=given, executor_keys=("runtime", "ticket_id")), scrub=unchanged)
    ((told,), _) = last(store)
    assert dict(told.report) == {"runtime": "py312", "ticket_id": "T"}


def test_a_result_reaches_history_without_its_value_and_with_all_else(store):
    given = result(
        status=Status.PARTIAL, value=object(), metrics={"rows": 2}, artifacts=("A",),
        classification="internal", warnings=(Issue("W", "w"),), errors=(Issue("E", "e", "h"),),
    )  # fmt: skip
    history(store).end(given, scrub=unchanged, log=LOG)
    ((told,), kept) = last(store)
    assert told == given and told.value is None  # `==` asks for no value
    assert kept == {"log": LOG}


def test_a_cancelled_job_s_run_ends_cancelled_with_what_it_left(store):
    given = result(report={"rows": 3, "untold": 1}, warnings=(Issue("LEFT", "in a.b"),))
    held = history(store)
    held.end(given, scrub=unchanged, log=LOG, cancelled=True)
    assert last(store) == (
        ("R", "cancelled with toft runs cancel"),
        {"log": LOG, "report": {"rows": 3}, "warnings": (Issue("LEFT", "in a.b"),)},
    )


# -- a run that was stopped ----------------------------------------------------------------------


def test_a_stopped_run_is_cancelled_with_its_reason_its_log_and_what_it_left(store):
    left = (Issue("LEFT", "in a.b"),)
    held = history(store)
    assert held.cancel("R", "SystemExit", log=lambda: LOG, warnings=left) is None
    assert last(store) == (("R", "SystemExit"), {"log": LOG, "warnings": left})


def test_warnings_are_given_only_when_there_are_some(store):
    """As `RunStore` says: one that was made before there were any takes none."""
    history(store).cancel("R", "KeyboardInterrupt", warnings=[])
    assert last(store) == (("R", "KeyboardInterrupt"), {"log": None})


def test_a_log_that_cannot_be_read_hides_no_ctrl_c(store):
    """What asks for a cancel is on its way out with the press."""

    def broken() -> RunLog:
        raise MemoryError

    assert history(store).cancel("R", "KeyboardInterrupt", log=broken).code == "RUN_NOT_RECORDED"


# -- what a store may have besides ---------------------------------------------------------------


def test_a_param_is_dropped_by_a_store_that_can_and_one_that_cannot_is_no_fault(store, caplog):
    history(store).drop_param("R", "on")
    assert store.given == [("param_dropped", ("R", "on"), {})]
    store.fails["param_dropped"] = always(OSError())
    history(store).drop_param("R", "on")  # it keeps a day more than it needs: nobody is told
    assert caplog.messages == ["run history: day failed (OSError)"]
    history(NullRunStore()).drop_param("R", "on")


def test_it_is_held_open_by_the_store_s_own_way_when_it_has_one(store):
    with history(store).kept_open():
        history(store).begin(start())
    assert store.methods() == ["kept_open", "started", "let_go"]
    with history(NullRunStore()).kept_open():
        pass


# -- a run that a runtime ran --------------------------------------------------------------------


def taken(store: WholeStore, record: object, **told: Any) -> RunStart:
    """The start of `record`, taken by a history of `acme`."""
    assert history(store).take(record, **TAKEN | told) is None
    return store.given[0][1][0]


def sent(**changed: Any) -> dict[str, Any]:
    """A record as toft's worker sends one, with what is `changed`."""
    done = result(run_id="C", report={"rows": 2, "untold": 1})
    return {
        "run_id": "C", "operation": "a.say", "module": "x", "safety_tier": "S2", "caller": "b",
        "parent_run_id": None, "params": {"word": "w"}, "status": "success",
        "started_at": AT.isoformat(), "finished_at": (AT + timedelta(seconds=3)).isoformat(),
        "result": done.to_dict(),
    } | changed  # fmt: skip


def test_a_runtime_s_run_is_kept_as_if_it_had_run_in_main(store):
    window = (AT - timedelta(hours=1), AT + timedelta(hours=1))
    assert taken(store, sent(), window=window) == RunStart(
        run_id="C", operation="a.say", caller="b", parent_run_id="R", params={"word": "w"},
        module="a", safety_tier="S1",  # the operation's here, whatever the runtime says
        tenant="acme", level="tenant", environment="dev", session_id="S", opener=OPENER,
        started_at=AT,
    )  # fmt: skip
    assert store.methods() == ["started", "finished"]
    ((told,), kept) = last(store)
    assert dict(told.report) == {"rows": 2}  # what history keeps of this operation's
    assert kept == {"at": AT + timedelta(seconds=3)}


def test_one_that_never_finished_there_is_cancelled_for_its_reason(store):
    begun = sent(result=None, finished_at=None, reason="SystemExit")
    now = AT + timedelta(minutes=5)
    taken(store, begun, window=(AT, now))
    assert last(store) == (("C", "SystemExit"), {"at": now})
    for reason in (None, 3):
        history(store).take(begun | {"reason": reason}, **TAKEN)
        assert last(store)[0] == ("C", "unfinished")


def test_one_of_an_operation_that_is_not_here_says_itself_what_it_is(store):
    began = taken(store, sent(operation="b.gone", result=None))
    assert (began.module, began.safety_tier) == ("x", "S2")


@pytest.mark.parametrize(("named", "parent"), [("D", "D"), ("elsewhere", "R"), (None, "R")])
def test_its_parent_is_one_that_came_with_it_or_the_call_s_run(store, named, parent):
    began = taken(store, sent(parent_run_id=named), ids={"C", "D"})
    assert began.parent_run_id == parent


@pytest.mark.parametrize(
    ("began", "ended", "kept"),
    [
        (-9, 99, (0, 60)),  # a clock that is nowhere near main's
        (70, 80, (60, 60)),  # it began after the call had ended, as it says
        (30, 10, (30, 30)),  # and ended before it began
        (10, 20, (10, 20)),
    ],
)
def test_its_times_are_kept_within_the_call_s(store, began, ended, kept):
    def after(seconds: int) -> datetime:
        return AT + timedelta(seconds=seconds)

    run = sent(started_at=after(began).isoformat(), finished_at=after(ended).isoformat())
    began_at = taken(store, run, window=(after(0), after(60))).started_at
    assert (began_at, last(store)[1]["at"]) == (after(kept[0]), after(kept[1]))


def test_a_call_with_no_start_of_its_own_holds_the_times_by_their_end_alone(store):
    """One that is not recorded itself, and runs something in a runtime that is."""
    began = taken(store, sent(started_at="2000-01-01T00:00:00+00:00"), window=(None, AT))
    assert began.started_at == datetime(2000, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("at", "tenant", "level"),
    [(None, "acme", "tenant"), ("personal", "personal", "personal"), ("other", "other", "tenant")],
)
def test_a_finished_job_s_runs_are_of_the_level_it_was_called_at(store, at, tenant, level):
    began = taken(store, sent(), level=at)
    assert (began.tenant, began.level) == (tenant, level)


def test_without_a_tenant_its_runs_have_none(store):
    assert history(store, tenant=None).take(sent(), **TAKEN) is None
    began = store.given[0][1][0]
    assert (began.tenant, began.level, began.environment) == (None, "tenant", None)


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        (["a list"], "it is not a record"),
        ({"operation": 3}, "its operation is not text"),
        ({"run_id": None}, "its run_id is not text"),
        ({"params": []}, "its params are not a mapping"),
        ({"started_at": 5}, "its started_at is not text"),
        ({"finished_at": "yesterday"}, "its finished_at is not a time"),
        ({"operation": "b.gone", "module": None}, "its module is not text"),
        ({"operation": "b.gone", "safety_tier": 0}, "its safety_tier is not text"),
        ({"caller": 1}, "its caller is not text"),
        ({"result": []}, "its result is not a result"),
        ({"started_at": "2027-01-04T09:30:00"}, "its started_at names no time zone"),
        ({"result": {"schema_version": 99}}, "its result is not a result"),
        ({"result": sent()["result"] | {"run_id": "D"}}, "it holds the result of another run"),
        ({"result": sent()["result"] | {"operation": "a.b"}}, "it holds the result of another run"),
    ],
)
def test_a_record_that_toft_s_worker_does_not_write_is_refused(store, wrong, why):
    record = wrong if isinstance(wrong, list) else sent(**wrong)
    assert history(store).take(record, **TAKEN) == Issue(
        "RUN_RECORD_INVALID",
        f"a run the runtime sent back was not recorded: {why}",
        "The runtime is not running toft's worker as it should; fix it: toft runtimes doctor, then "
        "toft runtimes reset, naming the runtime the call ran in (toft runtimes list).",
        ErrorCategory.PERMISSION,
    )
    assert store.given == []  # neither its start nor its end


# -- secrets -------------------------------------------------------------------------------------


def test_a_secret_the_call_met_is_in_nothing_that_a_store_is_given(store, marker):
    """A child marks it while its parent runs: the parent's own texts hold it by then."""
    call = Capture(1000)
    call.write(f"logged in with {marker}\n")
    call.add_secrets([marker])
    scrub, leaks = call.scrubber.scrub, Issue("LEAK", f"saw {marker}", f"change {marker}")
    told = result(
        report={"said": f"it was {marker}", "table": "sales.orders"}, errors=(leaks,),
        warnings=(leaks,), value=marker,
    )  # fmt: skip
    child = dataclasses.replace(told, run_id="C", value=None).to_dict()
    ran = sent(params={"word": f"w {marker}", marker: 1}, result=child)
    held = history(store)
    for cancelled in (False, True):
        held.end(told, scrub=scrub, log=call.log(), cancelled=cancelled)
    held.cancel("R", "KeyboardInterrupt", log=call.log)
    held.take(ran, **TAKEN | {"scrub": scrub})
    assert store.methods() == ["finished", "cancelled", "cancelled", "started", "finished"]
    assert marker not in repr(store.given)
    assert "logged in with <redacted>" in store.given[0][2]["log"].text
    assert store.given[3][1][0].params == {"word": "w <redacted>", "<redacted>": 1}


def test_a_name_that_a_result_says_stays_though_a_secret_is_in_it(store):
    call = Capture(0)
    call.add_secrets(["sales"])
    report = {"said": "sales went up", "table": "sales.orders"}
    held = history(store)
    held.end(result(report=report), scrub=call.scrubber.scrub)
    child = result(run_id="C", report=report).to_dict()
    held.take(sent(result=child), **TAKEN | {"scrub": call.scrubber.scrub})
    for _, (told, *_), _ in (store.given[0], store.given[-1]):
        assert dict(told.report) == {"said": "<redacted> went up", "table": "sales.orders"}


@pytest.mark.parametrize(
    ("read", "kept"),
    [
        ({f"sales.t{n}": n for n in range(500)}, {f"sales.t{n}": n for n in range(500)}),
        ({"sales.a": "of sales", "b": None}, {"sales.a": "of <redacted>", "b": None}),
        ({}, {}),
        ({"a": 1, "b": {"rows": 1}}, None),  # no value but a short one
        ({"a": 1, "b": [1]}, None),
        ({"a": "x" * 201}, None),
        ({"x" * 201: 1}, None),
        (["a", "b"], None),
    ],
)
def test_a_mapping_of_names_is_kept_whole_where_the_handler_says_so(store, read, kept):
    call = Capture(0)
    call.add_secrets(["sales"])
    told = result(report={"read": read, "said": {"a": 1}})
    for names in (("report.read",), ()):  # its keys are names, or may hold a secret
        says = op("a.say", history_keys=("read.*", "said"), result_names=names)
        history(store, says=says).end(told, scrub=call.scrubber.scrub)
        (held, *_) = store.given[-1][1]
        assert "said" not in held.report
        if names or kept is None or not read or "sales" not in str(read):
            assert held.report.get("read") == kept
        else:
            assert "sales" not in str(held.report["read"])
