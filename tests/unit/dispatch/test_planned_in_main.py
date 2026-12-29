"""An operation that runs in main and is planned there (`Handler.planned_in_main`): main plans it
as it plans a job, and its handler then makes the calls its plan named, and no other. What its
plan gives `planner.at_end` is written once as the call ends, whatever ended it."""

from __future__ import annotations

import contextvars
import functools
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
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
    Request,
)
from toft.dispatch import planner as planner_module
from toft.runs.catalog import RunCatalog, RunHistory
from toft.testing import inline_session

MARKER = "MARKER-VALUE-85"


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = "a"
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class ChainParams(Params):
    name: str = "a"
    values: Mapping[str, Any] = field(
        default_factory=dict, metadata={"unrecorded": True, "bound": True, "day_words": "on"}
    )
    on: str | None = field(default=None, metadata={"day_always": True})
    dry_run: bool = False


@dataclass(frozen=True, kw_only=True)
class EndParams(Params):
    run: str
    status: str
    name: str | None = None


class _Shop(Handler):
    module = "shop"
    safety_tier = "S0"
    done: ClassVar[list[tuple[str, Any]]] = []  # what ran, in order

    def on_handle(self, request: Request) -> Outcome:
        self.done.append((self.name, request.params))
        return Outcome(report={"name": request.params.name, "planned": request.planned is None})


class Look(_Shop):
    """A read main answers."""

    name = "shop.look"
    params_cls = NameParams


@dataclass(frozen=True, kw_only=True)
class SaysParams(Params):
    name: str = "a"
    on: str | None = None


class Says(_Shop):
    """A read that no history has."""

    name = "shop.says"
    params_cls = SaysParams
    reads_only = True
    recorded = False


class Read(_Shop):
    """A read the chain makes itself, which looks at something of its own."""

    name = "shop.read"
    params_cls = NameParams
    first: ClassVar[Callable[[], None] | None] = None  # done before anything else

    def on_handle(self, request: Request) -> Outcome:
        if self.first is not None:
            self.first()
        self.context.dispatch("shop.look", name="its-own")  # nobody planned that for it
        return super().on_handle(request)


class Keep(_Shop):
    """A write."""

    name = "shop.keep"
    params_cls = NameParams
    safety_tier = "S1"


@dataclass(frozen=True, kw_only=True)
class FreeParams(NameParams):
    told: bool = False


class Free(_Shop):
    """A call no plan holds, which looks from a thread of its own."""

    name = "shop.free"
    params_cls = FreeParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report={"made": from_a_thread(self.context, p.name, p.told)})


def from_a_thread(context: HandlerContext, name: str, told: bool) -> str:
    """How a look goes that a thread of a handler's makes: `told`, with its call's context, as
    the refusal's hint says."""

    def look() -> str:
        res = context.dispatch("shop.look", name=name, check=False)
        return str(res.status) if res.ok else res.errors[0].code

    with ThreadPoolExecutor(1) as pool:
        run = functools.partial(contextvars.copy_context().run, look) if told else look
        return pool.submit(run).result(30)


class Dated(_Shop):
    """A read with a day of its own."""

    name = "shop.dated"
    params_cls = ChainParams
    planned: ClassVar[Callable[[Planner], None] | None] = None

    @classmethod
    def plan(cls, params: ChainParams, planner: Planner) -> None:
        if cls.planned is not None:
            cls.planned(planner)

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"on": request.params.on})


@dataclass(frozen=True, kw_only=True)
class PlainParams(ChainParams):
    on: str | None = None


class Plain(_Shop):
    """One whose own values alone say whether its day is of any use."""

    name = "shop.plain"
    params_cls = PlainParams


class Ended(_Shop):
    """That a chain began, and how it ended."""

    name = "shop.ended"
    params_cls = EndParams
    hidden = child_only = True
    refuses: ClassVar[tuple[str, ...]] = ()  # the statuses it can't write

    def on_handle(self, request: Request) -> Outcome:
        if request.params.status in self.refuses:
            raise HandlerError(ErrorCategory.EXTERNAL, "SHELF_FULL", "no room", "Make some.")
        self.done.append((self.name, (request.params, request.value)))
        return Outcome()


class Chain(Handler):
    """Read, keep, and say how it ended. `act` is what its handler does."""

    name = "shop.chain"
    module = "shop"
    safety_tier = "S1"
    params_cls = ChainParams
    planned_in_main = True
    ends_with = "shop.ended"
    act: ClassVar[Callable[[HandlerContext, Request], Any]]
    planned: ClassVar[Callable[[Planner], None] | None] = None

    @classmethod
    def plan(cls, params: ChainParams, planner: Planner) -> None:
        planner.at_end(name=params.name)
        planner.ask("shop.look", name=params.name)
        planner.child("shop.read", name=params.name)
        if not planner.dry_run or planner.explain:
            planner.defer("shop.keep", name=params.name)
        if cls.planned is not None:
            cls.planned(planner)

    def on_handle(self, request: Request) -> Outcome:
        made = type(self).act(self.context, request)
        return made if isinstance(made, Outcome) else Outcome(report={"made": made})


@dataclass(frozen=True, kw_only=True)
class RowsParams(Params):
    level: Classification | None = None


class Rows(FetchHandler):
    """Rows whose level is a param."""

    module = "rows"
    source_cls = RowsParams
    runs_in = "main"

    @classmethod
    def planned_classification(cls, params: RowsParams, ask: Any) -> Classification | None:
        return params.level

    def batches(self, params: RowsParams, context: HandlerContext) -> Iterator[Any]:
        raise AssertionError("a plan reads no row")
        yield


ROWS = ModuleSpec("rows", FetchConfig, Rows.verbs())
SHOP = ModuleSpec("shop", ModuleConfig, (Look, Read, Keep, Free, Dated, Plain, Ended, Chain))


@pytest.fixture
def s() -> Iterator[Any]:
    _Shop.done.clear()
    Ended.refuses, Chain.planned, Dated.planned, Read.first = (), None, None, None
    Chain.act = staticmethod(lambda context, request: None)
    with inline_session(modules=(SHOP, ROWS)) as session:
        yield session


def acts(act: Callable[[HandlerContext, Request], Any]) -> None:
    Chain.act = staticmethod(act)


def ran() -> list[str]:
    return [name for name, _ in _Shop.done]


def told() -> list[tuple[str, str | None, Any]]:
    """What `shop.ended` was told: the run's status, its param `name`, and its value."""
    given = [given for name, given in _Shop.done if name == "shop.ended"]
    return [(params.status, params.name, value) for params, value in given]


def ends() -> list[tuple[str, str | None, Any]]:
    """What it was told of the ends."""
    return [each for each in told() if each[0] != "running"]


def refused(result: ExecutionResult, code: str) -> None:
    assert result.status is Status.FAILED and [e.code for e in result.errors] == [code], result


# -- the plan is the boundary ----------------------------------------------------------------------


def test_it_makes_the_calls_its_plan_named(s):
    acts(
        lambda context, request: [
            context.dispatch(f"shop.{op}", name="a").report["name"] for op in ("read", "keep")
        ]
    )
    res = s.dispatch("shop.chain")
    assert res.status is Status.SUCCESS and res.report["made"] == ["a", "a"], res.errors
    # its plan looked first; the read looked at something of its own, which no plan holds back
    assert ran() == [
        *("shop.ended", "shop.look"),  # that it began, before its plan asks anything
        *("shop.look", "shop.read", "shop.keep", "shop.ended"),
    ]


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("shop.read", {"name": "b"}),  # another value
        ("shop.read", {"name": "a", "note": "x"}),  # a param more
        ("shop.look", {"name": "b"}),  # another answer
        ("shop.keep", {"name": "b"}),
        ("shop.ended", {"run": "r", "status": "success"}),  # main's alone to call
        ("storage.list", {}),  # another operation
        ("shop.nothing", {}),
    ],
)
def test_any_other_call_is_refused_and_does_nothing(s, operation, params):
    acts(lambda context, request: context.dispatch(operation, **params))
    refused(s.dispatch("shop.chain"), "NOT_GRANTED")
    assert ran() == ["shop.ended", "shop.look", "shop.ended"]


def test_a_refusal_names_no_value_it_was_given(s):
    acts(lambda context, request: context.dispatch("shop.read", name=MARKER))
    res = s.dispatch("shop.chain")
    refused(res, "NOT_GRANTED")
    assert MARKER not in str(res.to_dict())


def test_a_read_it_asked_for_is_answered_as_its_plan_heard_it(s):
    """So what changed meanwhile can't make the run another than its plan."""
    acts(lambda context, request: dict(context.dispatch("shop.look", name="a").report))
    res = s.dispatch("shop.chain")
    assert res.report["made"] == {"name": "a", "planned": True}
    assert ran().count("shop.look") == 1  # asked once, while it was planned


def test_an_answer_one_asker_changes_is_the_same_for_the_next(s):
    def planned(planner: Planner) -> None:
        for _ in range(2):
            answer = planner.ask("shop.look", name="a")
            assert answer["name"] == "a"
            answer["name"] = "changed"  # type: ignore[index]

    Chain.planned = staticmethod(planned)
    acts(lambda context, request: context.dispatch("shop.look", name="a").report["name"])
    assert s.dispatch("shop.chain").raise_for_error().report["made"] == "a"


@pytest.mark.parametrize("operation", ["shop.look", "shop.read", "shop.keep"])
def test_a_value_is_refused_as_no_plan_can_name_one(s, operation):
    acts(lambda context, request: context.dispatch(operation, [MARKER], name="a"))
    res = s.dispatch("shop.chain")
    refused(res, "VALUE_NOT_PLANNED")
    assert MARKER not in str(res.to_dict())
    assert ran().count(operation) == (operation == "shop.look")  # as its plan asked


def test_a_write_is_granted_once_for_each_time_it_was_planned(s):
    acts(lambda context, request: [context.dispatch("shop.keep", name="a") for _ in range(2)])
    refused(s.dispatch("shop.chain"), "NOT_GRANTED")
    assert ran().count("shop.keep") == 1


def test_a_thread_of_its_handler_s_is_held_to_the_plan_too(s):
    """And refused while a child of its own module runs: that child's thread looks the same."""
    inside, tried = threading.Event(), threading.Event()

    def wait() -> None:
        inside.set()
        assert tried.wait(30)

    def act(context: HandlerContext, request: Request) -> list[str]:
        def call(name: str) -> str:
            res = context.dispatch("shop.read", name=name, check=False)
            return str(res.status) if res.ok else res.errors[0].code

        with ThreadPoolExecutor(2) as pool:
            planned = pool.submit(call, "a")
            assert inside.wait(30)
            try:
                other = pool.submit(call, "b").result(30)
            finally:
                tried.set()
            return [planned.result(30), other]

    acts(act)
    Read.first = staticmethod(wait)
    assert s.dispatch("shop.chain").report["made"] == ["success", "THREAD_HAS_NO_CALL"]


@pytest.mark.parametrize("told", [False, True])
def test_a_thread_beside_a_planned_call_says_whose_it_is_or_is_refused(s, told):
    """Nothing else tells: held to the other's plan it would get that one's answers, and held to
    none it could do what no plan named."""

    def act(context: HandlerContext, request: Request) -> Any:
        if request.params.name == "b":
            return from_a_thread(context, "b", told)
        with ThreadPoolExecutor(1) as pool:
            free = pool.submit(s.dispatch, "shop.free", name="c", told=told).result(60)
            chain = pool.submit(s.dispatch, "shop.chain", name="b").result(60)
        alone = from_a_thread(context, "a", told)  # the only one again, so it is known
        return [free.report["made"], chain.report["made"], alone]

    acts(act)
    seen = "success" if told else "THREAD_HAS_NO_CALL"
    res = s.dispatch("shop.chain", name="a").raise_for_error()
    assert res.report["made"] == [seen, seen, "success"]


def test_a_secret_marked_by_a_thread_nobody_knows_is_taken_out_of_every_call(s):
    """It can't be refused: the secret would stay in the one it is of, which need not be the
    latest."""
    given: list[HandlerContext] = []

    def act(context: HandlerContext, request: Request) -> Any:
        given.append(context)
        with ThreadPoolExecutor(1) as pool:
            if request.params.name == "b":
                return pool.submit(given[0].mark_secret, MARKER).result(30)
            pool.submit(s.dispatch, "shop.chain", name="b").result(60).raise_for_error()
        raise HandlerError(ErrorCategory.EXTERNAL, "NO_LOGIN", f"{MARKER} is refused", "Ask.")

    acts(act)
    res = s.dispatch("shop.chain", name="a")
    refused(res, "NO_LOGIN")
    kept = s.dispatch("runs.show", run_id=res.run_id).raise_for_error()
    assert "is refused" in str(kept.to_dict()) and MARKER not in str(kept.to_dict())


def test_a_name_marked_by_a_thread_of_the_call_s_is_taken_out_whole(s):
    """And each way it is said: the folder it is in, and a free name beside it."""

    def act(context: HandlerContext, request: Request) -> Any:
        context.mark_secret(MARKER)
        with ThreadPoolExecutor(1) as pool:
            pool.submit(context.mark_names, f"in/{MARKER}/a.csv", f"b_{MARKER}.tar.gz").result(30)
        said = f"[in/{MARKER}/a.csv] [in/{MARKER}] [b_{MARKER}.tar.gz] [b_{MARKER}-2.tar.gz]"
        raise HandlerError(ErrorCategory.CONFLICT, "FILE_EXISTS", said, "Name another.")

    acts(act)
    res = s.dispatch("shop.chain", name="a")
    refused(res, "FILE_EXISTS")
    (kept,) = s.dispatch("runs.show", run_id=res.run_id).report["result"]["errors"]
    gone = "<redacted>"
    assert kept["message"] == f"[{gone}] [{gone}] [{gone}] [{gone}-2.tar.gz]"


def test_what_its_plan_refuses_never_reaches_its_handler(s):
    acts(lambda context, request: pytest.fail("it ran"))

    def bad(planner: Planner) -> None:
        planner.child("shop.read", nmae="a")

    Chain.planned = staticmethod(bad)
    refused(s.dispatch("shop.chain"), "INVALID_PARAMS")


def test_a_plan_opens_run_history_no_more_often_for_each_thing_it_asks(s, monkeypatch):
    """Each question is a run of its own, and to open and close a catalog takes its time."""
    opened: list[Any] = []
    real = RunCatalog.for_tenant.__func__  # type: ignore[attr-defined]

    def for_tenant(cls: Any, tenant: Any) -> Any:
        opened.append(cls)
        return real(cls, tenant)

    monkeypatch.setattr(RunCatalog, "for_tenant", classmethod(for_tenant))

    def opens(questions: int) -> int:
        def planned(planner: Planner) -> None:
            for n in range(questions):
                planner.ask("shop.look", name=f"n{n}")

        Chain.planned = staticmethod(planned)
        opened.clear()
        s.dispatch("shop.chain").raise_for_error()
        return len(opened)

    assert opens(1) == opens(20)
    listed = s.dispatch("runs.list", operation="shop.look", limit=100, all=True)
    assert len(listed.raise_for_error().report["runs"]) >= 21  # and each is there


def test_its_plan_is_told_the_level_a_fetch_will_have(s):
    """So it can plan what is written with it at that level."""
    levels: list[Any] = []

    def look(planner: Planner) -> None:
        levels.append(planner.child("rows.fetch_all", level="restricted"))
        levels.append(planner.child("rows.fetch_all"))
        levels.append(planner.child("shop.read", name="z"))

    Chain.planned = staticmethod(look)
    s.dispatch("shop.chain").raise_for_error()
    assert levels == ["restricted", None, None]


def test_it_works_in_a_temp_scope_of_its_own_that_goes_with_it(s):
    seen: list[Any] = []

    def act(context: HandlerContext, request: Request) -> None:
        from pathlib import Path

        assert request.planned is not None and request.planned.run_id == request.run_id
        folder = Path(str(request.planned.temp))
        assert folder.is_dir()
        seen.append(folder)

    acts(act)
    assert s.dispatch("shop.chain").status is Status.SUCCESS
    assert not seen[0].exists()


# -- explained ------------------------------------------------------------------------------------


def test_explain_names_what_the_call_may_do_and_runs_none_of_it(s):
    report = s.dispatch("runtimes.explain", operation="shop.chain").raise_for_error().report
    assert (report["runs_in"], report["reads"], report["children"], report["writes"]) == (
        "main",
        ["shop.look"],
        ["shop.read"],
        ["shop.ended", "shop.keep"],
    )
    assert "runtime" not in report and "features" not in report
    assert ran() == ["shop.look"]


def test_a_dry_run_is_granted_no_write_and_ends_with_none(s):
    acts(lambda context, request: context.dispatch("shop.keep", name="a"))
    refused(s.dispatch("shop.chain", dry_run=True), "NOT_GRANTED")
    assert ran() == ["shop.look"]
    explained = s.dispatch(
        "runtimes.explain", operation="shop.chain", params={"dry_run": True}
    ).raise_for_error()
    assert explained.report["writes"] == []


# -- how it ended ---------------------------------------------------------------------------------


def test_its_end_is_written_once_with_what_it_gave(s):
    acts(lambda context, request: Outcome(report={"rows": 3}, value=object()))
    res = s.dispatch("shop.chain", name="b")
    ((status, name, value),) = ends()
    assert (status, name) == ("success", "b")
    assert value["report"] == {"rows": 3} and value["run_id"] == res.run_id
    assert "value" not in value


def test_a_call_that_fails_is_written_too(s):
    def act(context: HandlerContext, request: Request) -> None:
        raise HandlerError(ErrorCategory.EXTERNAL, "BROKE", "it broke", "Mend it.")

    acts(act)
    refused(s.dispatch("shop.chain"), "BROKE")
    ((status, _, value),) = ends()
    assert status == "failed" and value["errors"][0]["code"] == "BROKE"


def test_so_is_one_the_rest_of_its_plan_refused(s):
    Chain.planned = staticmethod(lambda planner: planner.child("shop.read", nmae="a"))
    refused(s.dispatch("shop.chain"), "INVALID_PARAMS")
    assert [status for status, _, _ in ends()] == ["failed"]


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_so_is_one_that_was_stopped(s, stop):
    def act(context: HandlerContext, request: Request) -> None:
        raise stop

    acts(act)
    with pytest.raises(stop):
        s.dispatch("shop.chain")
    assert ends() == [("cancelled", "a", None)]


def test_an_end_that_can_t_be_written_is_a_warning_and_the_call_stands(s):
    Ended.refuses = ("success",)
    res = s.dispatch("shop.chain")
    assert res.status is Status.SUCCESS
    (warning,) = res.warnings
    assert warning.code == "END_NOT_RECORDED" and "SHELF_FULL" in warning.message


def test_that_it_began_is_written_as_its_plan_says_so_and_before_the_rest_of_it(s):
    """So a call whose process is killed as it is planned is one that began too."""
    seen: list[list[str]] = []
    Chain.planned = staticmethod(lambda planner: seen.append(ran()))
    s.dispatch("shop.chain", name="b").raise_for_error()
    assert seen == [["shop.ended", "shop.look"]]
    assert told()[0] == ("running", "b", None)
    _Shop.done.clear()
    s.dispatch("shop.chain", dry_run=True).raise_for_error()
    s.dispatch("runtimes.explain", operation="shop.chain").raise_for_error()
    assert told() == []


def test_a_start_that_can_t_be_written_is_a_warning_and_the_call_goes_on(s):
    Ended.refuses = ("running",)
    res = s.dispatch("shop.chain")
    assert res.status is Status.SUCCESS
    (warning,) = res.warnings
    assert warning.code == "START_NOT_RECORDED" and "SHELF_FULL" in warning.message
    assert [status for status, _, _ in ends()] == ["success"]


def test_what_its_end_is_told_holds_no_secret_of_the_call(s):
    def act(context: HandlerContext, request: Request) -> None:
        context.mark_secret(MARKER)
        raise HandlerError(ErrorCategory.EXTERNAL, "BROKE", f"it broke on {MARKER}", "Mend it.")

    acts(act)
    s.dispatch("shop.chain")
    assert MARKER not in str(ends())


# -- the day it has --------------------------------------------------------------------------------

DAY = datetime(2026, 3, 1, 23, 59, tzinfo=UTC)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Makes it 1 March, and `step` later at each look at the clock."""

    def at(step: timedelta = timedelta()) -> None:
        now = [DAY - step]

        def look() -> datetime:
            now[0] += step
            return now[0]

        monkeypatch.setattr(planner_module, "_local_now", look)

    at()
    return at


def kept_params() -> list[dict[str, Any]]:
    """What history has of the params of each run of the chain."""
    (history,) = toft_home().glob("tenants/*/catalogs/runs.sqlite")
    with closing(sqlite3.connect(history)) as catalog:
        rows = catalog.execute("SELECT params_json FROM runs WHERE operation = 'shop.chain'")
        return [json.loads(params) for (params,) in rows]


def days_kept() -> list[str | None]:
    return [params["on"] for params in kept_params()]


def plans(plan: Callable[[Planner], None]) -> None:
    Chain.planned = staticmethod(plan)


def test_a_call_has_its_day_before_anything_of_it_is_done(s, clock):
    """In the one write that keeps its date words: so whatever refuses it, or ends it, a call that
    is made again has the day that it had."""
    seen = []

    def look_and_refuse(planner: Planner) -> None:
        seen.extend(kept_params())
        raise HandlerError(ErrorCategory.NOT_FOUND, "GONE", "it is gone", "Look for it.")

    plans(look_and_refuse)
    refused(s.dispatch("shop.chain", values={"day": "@Yesterday", "n": 1}), "GONE")
    assert seen == kept_params()
    assert seen[0]["on"] == "2026-03-01"
    assert seen[0]["values"] == {"day": "@Yesterday", "...": "<1 value>"}


@pytest.mark.parametrize(
    ("given", "day"),
    [(None, "2026-03-01"), (" @Today ", "2026-03-01"), ("2026-02-02", "2026-02-02")],
)
def test_a_call_that_says_no_day_has_the_one_it_was_made_on(s, clock, given, day):
    acts(lambda context, request: request.params.on)
    assert s.dispatch("shop.chain", on=given).report["made"] == day
    assert days_kept() == [day]


def test_a_call_has_one_day_though_each_look_at_the_clock_finds_another(s, clock):
    """Its param, its plan, its plan's children and its handler's children."""
    clock(step=timedelta(days=1))
    seen = []

    def plan(planner: Planner) -> None:
        planner.child("shop.dated", name="x")
        seen.append(planner.ask("shop.dated", name="y")["on"])
        seen.append(planner.planned_at.date().isoformat())

    def act(context: HandlerContext, request: Request) -> None:
        assert request.planned is not None
        seen.extend([request.params.on, request.planned.at.date().isoformat()])
        seen.extend(context.dispatch("shop.dated", name=name).report["on"] for name in "xy")

    plans(plan)
    acts(act)
    s.dispatch("shop.chain").raise_for_error()
    assert len({*seen, *days_kept()}) == 1 and len(seen) == 6


def test_a_day_that_a_call_has_no_use_for_is_none_of_its_params(s, clock):
    """Who makes it again is told of no day that says nothing."""
    plans(lambda planner: planner.day_unused("on"))
    done = s.dispatch("shop.chain")
    assert done.ok and done.warnings == () and days_kept() == [None]
    assert s.dispatch("shop.chain", on="@today").warnings == ()


def test_a_day_that_was_given_for_nothing_is_told_and_stays(s, clock):
    plans(lambda planner: planner.day_unused("on"))
    done = s.dispatch("shop.chain", on="2026-02-02")
    (note,) = done.warnings
    assert done.ok and note.code == "DAY_NOT_USED" and "`on`" in note.message
    assert days_kept() == ["2026-02-02"]


def test_what_a_child_has_no_use_for_is_its_own_affair(s, clock):
    Dated.planned = staticmethod(lambda planner: planner.day_unused("on"))
    plans(lambda planner: planner.child("shop.dated", name="x"))
    done = s.dispatch("shop.chain", on="2026-02-02")
    assert done.ok and done.warnings == ()
    s.dispatch("shop.chain").raise_for_error()
    assert days_kept() == ["2026-02-02", "2026-03-01"]


def test_a_day_that_nothing_uses_is_told_to_who_gave_it_and_to_no_module(s, clock):
    """A module gives the day of its own call to all that it calls, whatever they do with it."""
    plans(lambda planner: planner.child("shop.plain", on="2026-02-02"))
    acts(lambda context, _: context.dispatch("shop.plain", on="2026-02-02").warnings)
    assert s.dispatch("shop.chain").raise_for_error().report["made"] == ()
    (note,) = s.dispatch("shop.plain", on="2026-02-02").warnings
    assert note.code == "DAY_NOT_USED"


def test_a_plan_that_only_explains_changes_no_run(s, clock):
    plans(lambda planner: planner.day_unused("on"))
    s.dispatch("shop.chain", dry_run=True).raise_for_error()
    s.dispatch("runtimes.explain", operation="shop.chain").raise_for_error()
    s.dispatch("runtimes.explain", operation="shop.chain", params={"on": "2026-02-02"})
    assert days_kept() == [None]


def test_a_day_that_can_not_be_taken_out_again_stops_no_run(s, clock, monkeypatch):
    def fails(*_: Any) -> None:
        raise OSError(MARKER)

    plans(lambda planner: planner.day_unused("on"))
    with monkeypatch.context() as patched:
        patched.setattr(RunHistory, "param_dropped", fails)
        assert s.dispatch("shop.chain").ok
    assert days_kept() == ["2026-03-01"]  # one more than it needs: no harm
    monkeypatch.delattr(RunHistory, "param_dropped")  # a store that has no such thing
    assert s.dispatch("shop.chain").ok


def test_a_call_that_history_can_not_keep_says_so(s, clock, monkeypatch):
    """There is no run then, so none without its day."""

    def fails(*_: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(RunHistory, "started", fails)
    done = s.dispatch("shop.chain", values={"day": "@yesterday"})
    assert done.ok and {w.code for w in done.warnings} == {"RUN_NOT_RECORDED"}
    assert kept_params() == []


# -- what a module may declare --------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class _Nothing(Params):
    x: int = field(default=1)


@pytest.mark.parametrize(
    ("attributes", "code"),
    [
        ({"planned_in_main": True, "runs_in": "runtime"}, "INVALID_PLANNED_IN_MAIN"),
        ({"ends_with": "shop.ended"}, "INVALID_ENDS_WITH"),
        ({"planned_in_main": True, "ends_with": "other.ended"}, "INVALID_ENDS_WITH"),
        ({"planned_in_main": True, "ends_with": "shop.endde"}, "INVALID_ENDS_WITH"),
        ({"planned_in_main": True, "ends_with": "shop.look"}, "INVALID_ENDS_WITH"),
        ({"planned_in_main": True, "ends_with": "shop.bad"}, "INVALID_ENDS_WITH"),
        ({"days_by": "shop.lok"}, "INVALID_DAYS_BY"),
        ({"days_by": "other.look"}, "INVALID_DAYS_BY"),
        ({"days_by": "shop.look", "params_cls": NameParams}, "INVALID_DAYS_BY"),  # no read
        ({"days_by": "shop.says"}, "INVALID_DAYS_BY"),  # which takes a name
    ],
)
def test_a_declaration_nothing_can_keep_is_refused(tenant, store, attributes, code):
    bad = type(
        "Bad",
        (Handler,),
        {
            "name": "shop.bad",
            "module": "shop",
            "safety_tier": "S1",
            "params_cls": _Nothing,
            "on_handle": lambda self, request: Outcome(),
            **attributes,
        },
    )
    with Dispatcher(tenant, {}, store) as d, pytest.raises(HandlerError) as err:
        d.register(ModuleSpec("shop", ModuleConfig, (bad, Look, Says, Ended)))
    assert err.value.code == code


def test_who_says_the_days_of_a_call_takes_its_params(tenant, store):
    class Good(_Shop):
        name = "shop.good"
        params_cls = ChainParams
        days_by = "shop.says"

    with Dispatcher(tenant, {}, store) as d:
        d.register(ModuleSpec("shop", ModuleConfig, (Good, Says)))
        assert d.operation("shop.good").handler.days_by == "shop.says"
