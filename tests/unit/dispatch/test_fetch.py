"""The fetch verbs (`toft.dispatch.fetch`) through a session: echo's `Numbered` source gives
`echo.fetch_one`, `fetch_many` and `fetch_all`, run inline through the whole ticket path."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator, Mapping
from typing import Any, ClassVar

import pyarrow as pa
import pytest

import toft_echo
from toft import modules
from toft.contracts import BatchMessage, Call, Status, Ticket
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, describe
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
    Returns,
)
from toft.dispatch._inline import InlineExecutor
from toft.dispatch._ticketrun import TicketRun
from toft.session import Session
from toft.testing import EXECUTOR_MODULE, inline_session, without_runtimes


@pytest.fixture(autouse=True)
def no_dataset_plugin(monkeypatch) -> None:
    """Main's modules without the dataset plugin. These are core's tests: they run where the
    dataset plugin is not installed (CI's light-main job), so they must not need it; and the
    real `dataset` module would clash with conftest's stand-in lake write under the same name
    (MODULE_EXISTS). The plugin's own tests (plugins/dataset/tests) run fetch_all(to=) against
    the real write."""
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_echo.MODULE,)) as session:
        yield session


def result_of(run: Mapping[str, Any]) -> dict[str, Any]:
    return json.loads(run["result_json"])


# -- a source that can tell it may have more -------------------------------------------------------


class _Paged(FetchHandler):
    """Pages of two rows, each counted when it is read; `more` once it knows of another."""

    module = "paged"
    read: ClassVar[list[int]] = []  # one list for the three verbs

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self.read.clear()
        for page in range(3):
            self.read.append(page)
            self._more = page < 2
            rows = [] if page == 2 else [{"id": 2 * page}, {"id": 2 * page + 1}]
            yield pa.RecordBatch.from_pylist(rows, schema=pa.schema([("id", pa.int64())]))

    def may_have_more(self) -> bool:
        return self._more


def test_a_source_that_may_have_more_is_not_read_ahead(stored_runs):
    """Its last batch may then hold no rows; the cursor closes with it all the same."""
    module = ModuleSpec("paged", FetchConfig, handlers=_Paged.verbs())
    with inline_session(modules=(module,)) as s:
        cur = s.paged.fetch_many(size=2)
        steps = [(cur.to_arrow().num_rows, len(_Paged.read), cur.done)]
        while not cur.done:
            steps.append((cur.fetch_many().num_rows, len(_Paged.read), cur.done))
        assert steps == [(2, 1, False), (2, 2, False), (0, 3, True)]
        with s.paged.fetch_many(size=2) as cur:
            assert cur.fetch_all().num_rows == 2
    (first, _) = [r for r in stored_runs() if r["operation"] == "paged.fetch_many"]
    metrics = result_of(first)["metrics"]
    assert (first["status"], metrics["rows"], metrics["batches"]) == ("success", 4, 2)


# -- FetchConfig ---------------------------------------------------------------------------------


def test_fetch_config_defaults_to_a_million_rows_and_batches_of_ten_thousand():
    config = FetchConfig()
    assert (config.max_rows, config.fetch_size) == (1_000_000, 10_000)
    assert isinstance(config, ModuleConfig)


@pytest.mark.parametrize("name", ["max_rows", "fetch_size"])
def test_fetch_config_under_one_is_invalid_config_with_its_default(name):
    with pytest.raises(HandlerError) as e:
        FetchConfig(**{name: 0})
    assert e.value.code == "INVALID_CONFIG" and name in e.value.message
    default = {"max_rows": "1000000", "fetch_size": "10000"}[name]
    assert e.value.hint == f"Set `{name}` to 1 or more (default: {default})."  # as it is typed


# -- the verbs -----------------------------------------------------------------------------------


def test_a_source_gives_three_runtime_operations_at_s0_that_return_a_value():
    by_name = {h.name: h for h in toft_echo.MODULE.handlers}
    returns = {"fetch_one": Returns.VALUE, "fetch_many": Returns.CURSOR, "fetch_all": Returns.VALUE}
    for verb, kind in returns.items():
        h = by_name[f"echo.{verb}"]
        assert (h.module, h.runs_in, h.safety_tier, h.returns) == ("echo", "runtime", "S0", kind)
        fields = {f.name: f for f in describe(h.params_cls)}
        assert fields["allow_classification"].default is None
        assert fields["n"].required  # the source's own params come first
    many = {f.name for f in describe(by_name["echo.fetch_many"].params_cls)}
    every = {f.name for f in describe(by_name["echo.fetch_all"].params_cls)}
    assert {"size"} <= many and {"max_rows", "to", "mode", "keys"} <= every


def test_operation_info_says_what_an_operation_returns():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_echo.MODULE)
    info = {o.name: o.returns for o in d.operations()}
    assert info["echo.fetch_all"] is Returns.VALUE and info["echo.fetch_many"] is Returns.CURSOR
    assert info["echo.say"] is Returns.REPORT  # the default


def test_fetch_all_returns_the_whole_result_as_a_table(s, id_values):
    res = s.dispatch("echo.fetch_all", n=7)
    assert res.status is Status.SUCCESS, res.errors
    assert isinstance(res.value, pa.Table) and id_values(res.value) == list(range(7))
    assert res.value.column_names == ["id", "name"]
    assert res.metrics["rows"] == 7
    assert (res.report["opened"], res.report["closed"]) == (1, 1)


def test_fetch_all_past_max_rows_is_partial_truncated_and_names_fetch_many(s, id_values):
    res = s.dispatch("echo.fetch_all", n=10, max_rows=4)
    assert res.status is Status.PARTIAL
    assert id_values(res.value) == [0, 1, 2, 3]
    (warning,) = res.warnings
    assert warning.code == "TRUNCATED" and "max_rows=4" in warning.message
    assert "echo.fetch_many" in warning.hint and "max_rows" in warning.hint
    assert "to=" in warning.hint  # or write every row to a lake table
    assert res.report["closed"] == 1  # the source was cancelled


def test_fetch_all_stops_at_the_modules_max_rows_when_the_call_names_none():
    with inline_session(modules=(toft_echo.MODULE,), echo=FetchConfig(max_rows=5)) as s:
        res = s.dispatch("echo.fetch_all", n=6)
    assert res.status is Status.PARTIAL and res.value.num_rows == 5


def test_fetch_all_exactly_at_max_rows_is_whole(s):
    res = s.dispatch("echo.fetch_all", n=6, max_rows=6)
    assert res.status is Status.SUCCESS and res.value.num_rows == 6


def test_fetch_one_returns_the_first_row_and_closes_the_source(s):
    res = s.dispatch("echo.fetch_one", n=50)
    assert res.ok and res.value.to_pylist() == [{"id": 0, "name": "row 0"}]
    assert (res.report["opened"], res.report["closed"], res.report["yielded"]) == (1, 1, 1)


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_no_row_is_an_empty_table_that_keeps_its_columns(s, verb):
    res = s.dispatch(f"echo.{verb}", n=0)
    assert res.ok, res.errors
    assert res.value.num_rows == 0 and res.value.column_names == ["id", "name"]
    assert res.value.schema.field("id").type == pa.int64()


def test_a_fetch_is_one_run_whose_history_keeps_rows_and_the_source_counts(s, stored_runs):
    res = s.dispatch("echo.fetch_all", n=4)
    (run,) = stored_runs("echo.fetch_all")
    assert (run["id"], run["status"]) == (res.run_id, "success")
    stored = result_of(run)
    assert stored["metrics"] == {"rows": 4}
    assert stored["report"] == {"opened": 1, "closed": 1, "yielded": 2}
    assert "value" not in stored  # the rows are never stored


def test_a_source_error_fails_the_fetch_and_still_closes_the_source(s):
    res = s.dispatch("echo.fetch_all", n=9, fault="fail", fault_at=1)
    assert res.status is Status.FAILED and res.errors[0].code == "ECHO_SOURCE_FAILED"
    assert res.report["closed"] == 1 and res.value is None


def test_a_bug_in_the_source_names_its_type_only(s, stored_runs):
    res = s.dispatch("echo.fetch_all", n=9, fault="bug", fault_at=0)
    assert res.status is Status.FAILED
    error = res.errors[0]
    assert error.code == "UNEXPECTED_ERROR" and "RuntimeError" in error.message
    assert "secret-value" not in json.dumps(res.to_dict())
    assert "secret-value" not in json.dumps(stored_runs("echo.fetch_all"))


def test_a_source_that_fails_to_close_early_warns_source_not_closed_with_the_type(s):
    res = s.dispatch("echo.fetch_one", n=9, fault="close")
    assert res.ok and res.value.num_rows == 1
    (warning,) = res.warnings
    assert warning.code == "SOURCE_NOT_CLOSED" and "RuntimeError" in warning.message
    assert "on purpose" not in warning.message


@pytest.mark.parametrize(
    ("params", "word"),
    [
        ({"max_rows": 0}, "max_rows"),
        ({"mode": "merge"}, "mode"),
        ({"keys": ("id",)}, "keys"),
    ],
)
def test_fetch_all_params_that_cannot_hold_are_invalid_params(s, params, word, stored_runs):
    res = s.dispatch("echo.fetch_all", n=3, **params)
    assert res.errors[0].code == "INVALID_PARAMS" and word in res.errors[0].message
    assert stored_runs("echo.fetch_all")[0]["status"] == "failed"


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_allow_classification_without_to_is_invalid_params(s, verb, stored_runs):
    res = s.dispatch(f"echo.{verb}", n=3, allow_classification="confidential")
    error = res.errors[0]
    assert error.code == "INVALID_PARAMS" and "allow_classification" in error.message
    assert "to=" in error.message + error.hint
    assert stored_runs(f"echo.{verb}")[0]["status"] == "failed"


def test_fetch_all_to_a_lake_table_with_no_dataset_write_is_needs_dataset(s):
    res = s.dispatch("echo.fetch_all", n=3, to="lake.orders")
    error = res.errors[0]
    assert (error.code, error.category) == ("NEEDS_DATASET", ErrorCategory.UNSUPPORTED)
    assert "no installed plugin provides dataset.write" in error.hint.lower()
    assert "echo.fetch_all without `to`" in error.hint and "uv sync" not in error.hint
    res = s.dispatch("echo.fetch_all", n=3, to="lake.orders", max_rows=2)
    assert res.errors[0].code == "INVALID_PARAMS" and "max_rows" in res.errors[0].message


# -- fetch_all(to=): a dataset.write child -------------------------------------------------------

WRITES: list[dict[str, Any]] = []  # what each dataset.write was given: its params and rows
MADE: list[int] = []  # one entry per batch the counted source made, as it made it


@dataclasses.dataclass(frozen=True, kw_only=True)
class CountedParams(Params):
    batches: int = dataclasses.field(default=4, metadata={"help": "Batches of one row."})
    level: Classification | None = dataclasses.field(
        default=None, metadata={"help": "The level the source reports."}
    )
    planned: Classification | None = dataclasses.field(
        default=None, metadata={"help": "The level its plan says the rows will be."}
    )
    refuse: bool = dataclasses.field(
        default=False, metadata={"help": "Refuse to= before a row is read (refuse_write)."}
    )


REFUSED: list[dict[str, Any]] = []  # the write params each refuse_write was given


class Counted(FetchHandler):
    """Batches of one row each, counted in MADE as they are made; its rows' level is `level`,
    and its plan says `planned`."""

    module = "count"
    source_cls = CountedParams

    def batches(self, params: CountedParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        schema = pa.schema([("id", pa.int64())])
        for i in range(params.batches):
            MADE.append(i)
            yield pa.RecordBatch.from_pydict({"id": [i]}, schema=schema)

    def source_classification(self, params: CountedParams) -> Classification | None:
        return params.level

    def refuse_write(self, params: CountedParams, write: Mapping[str, Any]) -> None:
        if params.refuse:
            REFUSED.append(dict(write))
            raise HandlerError(ErrorCategory.PERMISSION, "WRITE_REFUSED", "refused", "Don't.")

    @classmethod
    def planned_classification(cls, params: CountedParams, ask) -> Classification | None:
        return params.planned

    @classmethod
    def classification_origin(cls, params: CountedParams, ask) -> str | None:
        return "the counted batches' own level" if params.planned is not None else None

    def source_label(self, params: CountedParams) -> str:
        return "the counted batches"

    def no_records_fix(self, params: CountedParams) -> str:
        return "Nothing to do if that is right; otherwise pass --batches 1 or more."


COUNT = ModuleSpec("count", FetchConfig, Counted.verbs())


@pytest.fixture
def lake(lake_write, lake_module, monkeypatch) -> Iterator[Session]:
    """A session with the stand-in lake write (conftest's), whose writes go to WRITES, each
    with how many batches the counted source had made as the write read it (MADE)."""
    WRITES.clear()
    MADE.clear()
    monkeypatch.setattr(lake_write, "writes", WRITES)
    monkeypatch.setattr(lake_write, "progress", staticmethod(lambda: len(MADE)))
    with inline_session(modules=(toft_echo.MODULE, COUNT, lake_module)) as session:
        yield session


def test_fetch_all_to_writes_every_row_through_a_planned_dataset_write_child(lake, stored_runs):
    res = lake.dispatch(
        "echo.fetch_all",
        n=7,
        to="sales.orders",
        mode="merge",
        keys=["id"],
        allow_classification="confidential",
    )
    assert res.status is Status.SUCCESS, res.errors
    assert res.value is None and res.report["written"] == {"table": "sales.orders", "rows": 7}
    (write,) = WRITES
    assert {k: write[k] for k in ("table", "mode", "keys", "allow_classification", "rows")} == {
        "table": "sales.orders",
        "mode": "merge",
        "keys": ("id",),
        "allow_classification": Classification.CONFIDENTIAL,
        "rows": 7,
    }
    assert write["classification"] is None  # echo's rows have no level
    (child,) = stored_runs("dataset.write")
    assert child["parent_run_id"] == res.run_id  # a child of the call, in its runtime


def test_fetch_all_to_carries_the_write_s_warnings_into_its_result(lake):
    """The design: TIMESTAMP_TRUNCATED comes through fetch_all(to=), as a contract's warning
    will: the child write's warnings are the call's too."""
    res = lake.dispatch("count.fetch_all", batches=2, to="sales.warned")
    assert res.status is Status.SUCCESS, res.errors
    assert [w.code for w in res.warnings] == ["TIMESTAMP_TRUNCATED"]
    assert lake.dispatch("count.fetch_all", batches=2, to="sales.orders").warnings == ()


def test_a_source_with_no_records_writes_nothing_and_its_hint_is_the_source_s_fix(lake):
    """NO_RECORDS names the source (`source_label`) and says how to fix what the call read
    (`no_records_fix`): a file source's fix is not a database's, so each source gives its
    own, and one that gives none gets the general fix."""
    res = lake.dispatch("count.fetch_all", batches=0, to="sales.orders", mode="overwrite")
    assert res.status is Status.SUCCESS, res.errors
    (w,) = res.warnings
    assert w.code == "NO_RECORDS" and w.message == (
        "the counted batches holds no records: nothing was written to sales.orders; an "
        "overwrite with no records leaves any earlier rows in place"
    )
    assert w.hint == "Nothing to do if that is right; otherwise pass --batches 1 or more."
    assert WRITES == [] and res.report["written"]["rows"] == 0
    assert FetchHandler.no_records_fix(None, None) == (  # a source that gives no fix: the default
        "Nothing to do if the source was empty this time; otherwise check that the call "
        "reads what you meant (its params), and run it again."
    )


def test_fetch_all_to_streams_the_rows_to_the_write_never_holding_them_all(lake):
    res = lake.dispatch("count.fetch_all", batches=4, to="sales.orders")
    assert res.ok, res.errors
    (write,) = WRITES
    assert write["value"] is pa.RecordBatchReader and write["rows"] == 4
    # the write read batch k when the source had made k: the first was read for the schema,
    # each next one as the write asked for it
    assert write["made"] == [1, 2, 3, 4]
    assert res.metrics == {"rows": 4}


def test_the_rows_level_reaches_the_write_as_the_plan_planned_it(lake):
    """The write gets the level the source reports, and so does the call. A grant matches
    every param, so the plan holds the level too: the source's planned_classification."""
    res = lake.dispatch(
        "count.fetch_all", level="confidential", planned="confidential", to="sales.orders"
    )
    assert res.ok, res.errors
    assert WRITES[0]["classification"] == Classification.CONFIDENTIAL
    assert WRITES[0]["level_from"] == "the counted batches' own level"  # for its hint
    assert res.classification == "confidential"
    # a planned level stricter than the source's: the write gets the planned one, as granted
    WRITES.clear()
    res = lake.dispatch("count.fetch_all", level="internal", planned="restricted", to="t.o")
    assert res.ok, res.errors
    assert WRITES[0]["classification"] == Classification.RESTRICTED


def test_a_write_the_source_refuses_is_refused_before_a_row_is_read(lake):
    """refuse_write gets the write's params, the planned level in them, before the source
    makes a batch: a write it refuses reads nothing and writes nothing."""
    REFUSED.clear()
    res = lake.dispatch("count.fetch_all", planned="confidential", refuse=True, to="sales.o")
    assert res.status is Status.FAILED
    assert [e.code for e in res.errors] == ["WRITE_REFUSED"]
    assert MADE == [] and WRITES == []
    (write,) = REFUSED
    assert (write["table"], write["classification"]) == ("sales.o", "confidential")
    assert write["level_from"] == "the counted batches' own level"


@pytest.mark.parametrize("planned", [None, "internal"])
def test_a_level_the_plan_never_saw_writes_nothing(lake, planned):
    """The source reports a level stricter than its plan said (or its plan said none): the
    write would not be the one granted, so it never runs: CLASSIFICATION_NOT_PLANNED."""
    res = lake.dispatch("count.fetch_all", level="confidential", planned=planned, to="sales.orders")
    assert res.status is Status.FAILED
    (e,) = res.errors
    assert (e.code, e.category) == ("CLASSIFICATION_NOT_PLANNED", ErrorCategory.PERMISSION)
    assert "confidential" in e.message and e.hint
    assert WRITES == []
    assert res.classification == "confidential"  # the call keeps the source's level


def test_a_source_that_fails_mid_stream_fails_the_call_with_its_own_error(lake):
    res = lake.dispatch("echo.fetch_all", n=4, batch=1, fault="fail", fault_at=2, to="t.o")
    assert res.status is Status.FAILED
    assert [e.code for e in res.errors] == ["ECHO_SOURCE_FAILED"]
    assert res.report["closed"] == 1 and WRITES == []


def test_fetch_all_to_a_table_the_write_refuses_is_refused_while_planning(lake):
    res = lake.dispatch("echo.fetch_all", n=3, to="nowhere.orders")
    assert res.errors[0].code == "LAKE_NOT_FOUND" and WRITES == []


def test_fetch_all_without_to_still_returns_its_rows(lake):
    res = lake.dispatch("echo.fetch_all", n=3)
    assert res.value.num_rows == 3 and "written" not in res.report and WRITES == []


# -- stage_source: the plan's last step ----------------------------------------------------------

STEPS: list[str] = []  # what each plan did, in order


class _Staging(FetchHandler):
    module = "staging"

    @classmethod
    def plan(cls, params: Params, planner) -> None:
        STEPS.append("source")
        super().plan(params, planner)

    @classmethod
    def stage_source(cls, params: Params, planner) -> None:
        STEPS.append("stage")

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        yield pa.RecordBatch.from_pydict({"x": [1]})


STAGING = ModuleSpec("staging", FetchConfig, _Staging.verbs())


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_stage_source_runs_last_after_the_sources_plan(verb):
    STEPS.clear()
    with inline_session(modules=(STAGING,)) as s:
        res = s.dispatch(f"staging.{verb}")  # the session closes a cursor it left open
        assert res.status is Status.SUCCESS, res.errors
    assert STEPS == ["source", "stage"]


def test_a_write_refused_while_planning_stages_nothing(lake_module):
    STEPS.clear()
    with inline_session(modules=(STAGING, lake_module)) as s:
        res = s.dispatch("staging.fetch_all", to="nowhere.orders")
    assert res.errors[0].code == "LAKE_NOT_FOUND" and STEPS == ["source"]


@pytest.mark.parametrize("size", [0, -1])
def test_fetch_many_with_a_size_under_one_is_invalid_params(s, size):
    res = s.dispatch("echo.fetch_many", n=3, size=size)
    assert res.errors[0].code == "INVALID_PARAMS" and "size" in res.errors[0].message


@dataclasses.dataclass(frozen=True, kw_only=True)
class VerbParams(Params):
    verb: str


class Reader(Handler):
    """Read echo rows as a child, with one of the verbs."""

    name = "reader.read"
    module = "reader"
    params_cls = VerbParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch(f"echo.{request.params.verb}", n=3)
        return Outcome(report={"rows": res.value.num_rows})


READER = ModuleSpec("reader", ModuleConfig, (Reader,))


def test_a_child_call_cannot_open_a_cursor_but_can_fetch_all(stored_runs):
    with inline_session(modules=(toft_echo.MODULE, READER)) as s:
        assert s.dispatch("reader.read", verb="fetch_all").report["rows"] == 3
        res = s.dispatch("reader.read", verb="fetch_many")
    error = res.errors[0]
    assert error.code == "CURSOR_IN_CHILD"
    assert "echo.fetch_all" in error.hint and "echo.fetch_one" in error.hint
    assert stored_runs("echo.fetch_many") == []  # refused before it ran: no run


class FarReader(Reader):
    """The same, in a runtime."""

    name = "reader.far"
    runs_in = "runtime"


def test_in_a_runtime_only_a_call_that_is_a_cursor_itself_hands_on_its_childs(make_ticket):
    """Main would take no cursor for the ticket's own call, so nobody could step or close it."""
    child = Call("reader", "echo.fetch_many", {"n": 3})
    ticket = make_ticket("reader.far", {"verb": "fetch_many"}, children=(child,))
    reader = ModuleSpec("reader", ModuleConfig, (FarReader,))
    (error,) = TicketRun(ticket, (toft_echo.MODULE, reader)).result().outcome.errors
    assert error.code == "CURSOR_IN_CHILD"


# -- a module's own source ---------------------------------------------------------------------


seen_first: list[int | None] = []


class _Sized(FetchHandler):
    """Records how many rows each call reads first, as a database sets its fetch size."""

    module = "sized"

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        seen_first.append(self.first_rows(params))
        yield pa.RecordBatch.from_pydict({"x": list(range(30))})


@pytest.mark.parametrize(
    ("verb", "params", "first"),
    [
        ("fetch_one", {}, 1),
        ("fetch_many", {"size": 7}, 7),
        ("fetch_many", {}, 4),  # the module's fetch_size
        ("fetch_all", {"max_rows": 9}, 10),  # one more says the source has more
        ("fetch_all", {}, 13),  # the module's max_rows, and one more
    ],
)
def test_a_source_knows_how_many_rows_its_call_reads_first(verb, params, first):
    sized = ModuleSpec("sized", FetchConfig, _Sized.verbs())
    seen_first.clear()
    config = FetchConfig(max_rows=12, fetch_size=4)
    with inline_session(modules=(sized,), sized=config) as s:
        res = s.dispatch(f"sized.{verb}", **params)
        assert res.ok, res.errors
    assert seen_first == [first]


def test_fetch_all_to_reads_every_row_so_it_bounds_nothing(lake_write, lake_module, monkeypatch):
    sized = ModuleSpec("sized", FetchConfig, _Sized.verbs())
    seen_first.clear()
    monkeypatch.setattr(lake_write, "writes", [])
    with inline_session(modules=(sized, lake_module)) as s:
        res = s.dispatch("sized.fetch_all", to="sales.orders")
        assert res.ok, res.errors
    assert seen_first == [None]


@dataclasses.dataclass(frozen=True, kw_only=True)
class Clashing(Params):
    size: int = 1


class _Plain(FetchHandler):
    module = "plain"

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        yield pa.RecordBatch.from_pydict({"x": [1]})


def test_a_source_param_named_like_a_verbs_is_fetch_param_clash():
    class Clash(_Plain):
        source_cls = Clashing

    with pytest.raises(HandlerError) as e:
        Clash.verbs()
    assert e.value.code == "FETCH_PARAM_CLASH" and "size" in e.value.message
    assert "allow_classification" in e.value.hint


def test_a_module_without_a_fetch_config_is_refused_with_how_to_fix_it():
    plain = ModuleSpec("plain", ModuleConfig, _Plain.verbs())
    with inline_session(modules=(plain,)) as s:
        res = s.dispatch("plain.fetch_all")
    assert res.errors[0].code == "NOT_A_FETCH_CONFIG" and "FetchConfig" in res.errors[0].hint


def test_each_verbs_help_starts_with_what_it_does_then_the_sources():
    class Documented(_Plain):
        """Plain rows."""

    one, many, every = Documented.verbs()
    assert one.__doc__.startswith("Fetch the first row") and "Plain rows." in one.__doc__
    assert many.__doc__.startswith("Fetch the rows in batches")
    assert every.__doc__.startswith("Fetch all rows")
    assert (one.name, many.name, every.name) == (
        "plain.fetch_one",
        "plain.fetch_many",
        "plain.fetch_all",
    )


def test_batches_with_another_schema_fail_the_call_as_schema_changed():
    class Drifting(_Plain):
        def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
            yield pa.RecordBatch.from_pydict({"x": [1]})
            yield pa.RecordBatch.from_pydict({"y": ["a"]})

    spec = ModuleSpec("plain", FetchConfig, Drifting.verbs())
    with inline_session(modules=(spec,)) as s:
        res = s.dispatch("plain.fetch_all")
    assert res.errors[0].code == "SCHEMA_CHANGED"


closed: list[str] = []
alive: list[Iterator[pa.RecordBatch]] = []  # held, so only a verb's close runs `finally`


class Leveled(_Plain):
    """Rows whose level the source cannot tell."""

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        rows = self._rows()
        alive.append(rows)
        return rows

    @staticmethod
    def _rows() -> Iterator[pa.RecordBatch]:
        try:
            yield pa.RecordBatch.from_pydict({"x": [1]})
            yield pa.RecordBatch.from_pydict({"x": [2]})
        finally:
            closed.append("closed")

    def source_classification(self, params: Params) -> None:
        raise HandlerError(ErrorCategory.EXTERNAL, "LEVEL_UNKNOWN", "no level", "Ask later.")


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_a_source_whose_level_cannot_be_read_fails_and_is_closed_in_the_call(verb):
    alive.clear()  # first: a source the last test left goes before the count starts
    closed.clear()
    spec = ModuleSpec("plain", FetchConfig, Leveled.verbs())
    with inline_session(modules=(spec,)) as s:
        res = s.dispatch(f"plain.{verb}", **({"size": 1} if verb == "fetch_many" else {}))
        assert res.errors[0].code == "LEVEL_UNKNOWN"
        assert closed == ["closed"]  # closed by the call, not by the garbage collector


class Confidential(_Plain):
    """Three rows, one a batch, of confidential data."""

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        for x in range(3):
            yield pa.RecordBatch.from_pydict({"x": [x]})

    def source_classification(self, params: Params) -> Classification:
        return Classification.CONFIDENTIAL


def test_the_sources_level_reaches_the_result_and_a_cursors_run_when_it_closes(stored_runs):
    spec = ModuleSpec("plain", FetchConfig, Confidential.verbs())
    with inline_session(modules=(spec,)) as s:
        for verb in ("fetch_one", "fetch_all"):
            res = s.dispatch(f"plain.{verb}").raise_for_error()
            assert res.classification == "confidential"
            assert stored_runs.result(res.run_id)["classification"] == "confidential"
        cur = s.plain.fetch_many(size=1)
        assert stored_runs.of(cur.run_id)["status"] == "running"
        cur.fetch_all()
        assert cur.done
    assert stored_runs.result(cur.run_id)["classification"] == "confidential"


# -- a ticket's cursor, as a runtime serves it (TicketRun) ---------------------------------------


class Keeping(InlineExecutor):
    """An inline executor that keeps each ticket main planned."""

    tickets: ClassVar[list[Ticket]] = []

    def ticket_run(self, ticket: Ticket, value: Any) -> TicketRun:
        Keeping.tickets.append(ticket)
        return super().ticket_run(ticket, value)


@pytest.fixture
def ticket_of(create, monkeypatch) -> Iterator[Any]:
    """`ticket_of(operation, **params)`: the ticket main planned for that call, and the specs
    a runtime loads."""
    monkeypatch.setattr(Keeping, "tickets", [])
    create("t")
    runtimes = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (), executor=lambda c: Keeping(c))
    specs = (*without_runtimes(modules.MODULES), toft_echo.MODULE)  # the stand-in replaces it
    with Session("t", specs=(*specs, runtimes)) as s:

        def ticket(operation: str, **params: Any) -> tuple[Ticket, tuple[ModuleSpec, ...]]:
            s.dispatch(operation, **params).raise_for_error()
            return Keeping.tickets[-1], specs

        yield ticket


def refused(call: Any, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code
    return e.value


def test_a_ticket_run_serves_a_cursor_with_batch_and_close_once(ticket_of, id_values):
    ticket, specs = ticket_of("echo.fetch_many", n=7, size=3)
    run = TicketRun(ticket, specs, None)
    refused(run.close, "CURSOR_NOT_OPEN")
    assert (run.batch(), id_values(run.value)) == (BatchMessage(3, None, False), [0, 1, 2])
    assert run.batch(10) == BatchMessage(4, None, True) and id_values(run.value) == [3, 4, 5, 6]
    assert run.batch() == BatchMessage(0, None, True) and run.value.column_names == ["id", "name"]
    final = run.close()
    assert final.outcome.status is Status.SUCCESS
    assert dict(final.outcome.metrics) == {"rows": 7, "batches": 2}
    assert run.close() is final  # a second close gives the same envelope
    refused(run.batch, "BATCH_AFTER_CLOSE")
    refused(run.result, "TICKET_USED")


def test_a_cursors_ticket_is_served_in_batches_and_any_other_once(ticket_of):
    many, specs = ticket_of("echo.fetch_many", n=7, size=3)
    every, _ = ticket_of("echo.fetch_all", n=2)
    wrong = TicketRun(many, specs, None).result()
    assert wrong.outcome.errors[0].code == "CURSOR_MISMATCH"
    run = TicketRun(every, specs, None)
    assert run.batch() == BatchMessage(0, None, True)
    error = run.close().outcome.errors[0]
    assert error.code == "CURSOR_MISMATCH" and "result()" in error.hint


# -- FetchHandler.request: the call being read ------------------------------------------------

SEEN: list[Any] = []  # what each source saw of its call, and its handler


class _Asking(FetchHandler):
    module = "asking"

    def batches(self, params: Params, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        SEEN.append((self.request.operation, self))
        yield pa.RecordBatch.from_pydict({"x": [1]})


ASKING = ModuleSpec("asking", FetchConfig, _Asking.verbs())


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_a_source_reads_its_call_and_none_is_held_once_it_ends(verb):
    """A source's `batches` reads `self.request`, the call its verb set; once the call ends
    it is cleared, and reading it is REQUEST_OUTSIDE_A_CALL saying where it can be read."""
    SEEN.clear()
    with inline_session(modules=(ASKING,)) as s:
        res = s.dispatch(f"asking.{verb}")
        assert res.status is Status.SUCCESS, res.errors
    ((operation, handler),) = SEEN
    assert operation == f"asking.{verb}"
    with pytest.raises(HandlerError) as outside:
        handler.request  # noqa: B018  # the property's refusal is what is tested
    assert outside.value.code == "REQUEST_OUTSIDE_A_CALL"
    assert "batches" in outside.value.hint
