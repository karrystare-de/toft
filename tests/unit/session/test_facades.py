"""A session's facades: real signatures and docstrings, `Item` and `Rows`, errors that carry
the code and hint, warnings that point at the caller, the tenant commands left to the CLI,
the `@last` shortcut, and a session that records nothing of itself (the CLI's)."""

from __future__ import annotations

import inspect
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import toft
from toft import modules
from toft.api import Item, OperationError, Previewed, Rows
from toft.contracts import ExecutionResult, Issue
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import (
    Handler,
    ModuleSpec,
    Outcome,
    Request,
    Returns,
    RunLog,
    RunStart,
    Shortcut,
)
from toft.session import Session, not_available

from .conftest import MANAGING, PROBE

MOVED = "storage.write_parquet moved: use files.write (s.files.write(table, ...))"


@dataclass(frozen=True, kw_only=True)
class PickParams(Params):
    table: str = field(metadata={"help": "The table.", "complete": "table", "positional": True})
    note: str = field(default="", metadata={"help": "Any text."})


class Pick(Handler):
    """Say which table was picked, with a warning."""

    name = "picks.pick"
    module = "picks"
    params_cls = PickParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        level = self.context.tenant.name
        return Outcome(
            report={"table": p.table, "note": p.note, "level": level},
            warnings=(Issue("PICKED", "a table was picked", "Pick another next time."),),
        )


class Recent(Handler):
    """Name the newest table of this level."""

    name = "picks.recent"
    module = "picks"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"name": f"newest-of-{self.context.tenant.name}"})


@dataclass(frozen=True, kw_only=True)
class NestParams(Params):
    operation: str = field(metadata={"help": "An operation.", "complete": "operation"})
    params: dict[str, Any] = field(
        default_factory=dict, metadata={"help": "Its params.", "params_of": "operation"}
    )


class Nest(Handler):
    """Report another operation's params as the session gave them (as explain takes them)."""

    name = "picks.nest"
    module = "picks"
    params_cls = NestParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"params": dict(request.params.params)})


PICKS = ModuleSpec("picks", ModuleConfig, (Pick, Recent, Nest))


@pytest.fixture
def picks(monkeypatch) -> ModuleSpec:
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, PICKS), raising=False)
    return PICKS


def filled(monkeypatch, **shortcuts: Shortcut) -> None:
    """A module that fills shortcut words (`last=` fills `@last`), registered beside picks."""
    words = {"@" + word.replace("_", "-"): found for word, found in shortcuts.items()}
    keeper = ModuleSpec("keeper", ModuleConfig, (), shortcuts=words)
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, keeper), raising=False)


def sessions_recorded(home: Path) -> int:
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path)) as con:
        return con.execute("SELECT count(*) FROM sessions").fetchone()[0]


# -- signatures, docstrings and results --------------------------------------------------------


def test_a_value_without_its_name_is_told_the_name_and_not_repeated(home):
    """The command line takes SCOPE SOURCE so, and Python's own words name neither."""
    with Session("acme") as s:
        with pytest.raises(TypeError) as raised:
            s.storage.copy_in("raw", "C:/in/hunter2.csv")
        assert str(raised.value) == (
            "copy_in() takes its values by name: copy_in(scope=..., source=...). "
            "help(copy_in) says what each is"
        )


def test_a_facade_method_has_the_params_as_its_keyword_only_signature(home):
    s = toft.init()
    sig = inspect.signature(s.probe.note)
    assert list(sig.parameters) == ["text", "how"]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values())
    assert sig.parameters["text"].default == "note" and sig.parameters["text"].annotation is str
    assert s.probe.note.__doc__.startswith("Write a row in a catalog it opens itself")
    assert "text: What to write. (default: 'note')" in s.probe.note.__doc__
    assert "note(*, text: str = 'note', how: str = 'catalog_path')" in repr(s.probe)


def test_a_report_comes_back_as_an_item_and_a_list_of_records_as_rows(home):
    s = toft.init()
    look = s.probe.look()
    assert isinstance(look, Item) and look.tenant == "acme" and look.result.ok
    listed = s.sessions.list()
    assert isinstance(listed, Rows) and listed[0]["token"] == s.token
    assert "<table>" in listed._repr_html_() and listed.to_arrow().num_rows == 1


def test_a_failed_call_raises_an_error_with_code_message_hint_and_its_result(home):
    s = toft.init()
    with pytest.raises(OperationError) as e:
        s.probe.look(nope=1)
    assert e.value.code == "INVALID_PARAMS" and "nope" in e.value.message and e.value.hint
    assert e.value.result.errors[0].code == "INVALID_PARAMS"
    assert str(e.value).endswith(f"\nhint: {e.value.hint}")


def test_a_call_s_warnings_point_at_the_line_that_made_the_call(home, picks):
    s = toft.init()
    with pytest.warns(UserWarning, match=r"PICKED: a table was picked \(hint: Pick") as seen:
        s.picks.pick(table="orders")
    with pytest.warns(UserWarning, match="PICKED") as also:
        s.run("picks.pick", table="orders")
    assert [w.filename for w in (*seen, *also)] == [__file__, __file__]


# -- the tenant commands are the CLI's ---------------------------------------------------------


def test_a_session_promotes_and_says_where_the_other_tenant_commands_run(home):
    s = toft.init()
    assert dir(s.tenant) == ["promote", "use_here"] and "tenant" in dir(toft)
    for tenant in (s.tenant, toft.tenant, s.personal.tenant):
        with pytest.raises(AttributeError, match=r"a terminal \(toft tenant undo-settings --help"):
            tenant.undo_settings  # noqa: B018
        with pytest.raises(AttributeError, match="no operation 'promot'. Did you mean `promote`"):
            tenant.promot  # noqa: B018


def test_without_a_session_a_tenant_command_says_where_it_runs_too():
    with pytest.raises(AttributeError, match="NO_SESSION") as caught:
        toft.tenant.create  # noqa: B018
    assert "toft.init()" in caught.value.hint
    assert "in a terminal (toft tenant --help)" in caught.value.hint
    with pytest.raises(AttributeError) as caught:
        toft.sessions  # noqa: B018
    assert "terminal" not in caught.value.hint


def test_a_session_lists_the_operations_a_call_of_it_may_name(home):
    with Session("acme") as s:
        listed = {o.name: o for o in s.operations()}
    assert {name.partition(".")[0] for name in listed} == s.groups
    assert "storage.create" in listed and listed["storage.gc"].asks_first
    assert not any(o.hidden or o.child_only or not o.needs_tenant for o in listed.values())
    assert "tenant.list" not in listed and "storage.entries" not in listed


# -- @last -----------------------------------------------------------------------------------


def test_at_last_is_not_available_until_a_module_fills_it(home, picks):
    s = toft.init()
    for word in ("@last", "@last-run"):
        with pytest.raises(OperationError) as e:
            s.picks.pick(table=word)
        assert e.value.code == "NOT_AVAILABLE" and word in e.value.message
        assert "Pass the table's name itself" in e.value.hint
        assert s.dispatch("picks.pick", table=word).errors[0].code == "NOT_AVAILABLE"


def test_at_last_in_a_field_with_nothing_to_complete_is_plain_text(home, picks):
    s = toft.init()
    with pytest.warns(UserWarning):
        assert s.picks.pick(table="t", note="@last").note == "@last"


def test_at_last_is_resolved_through_the_hook_at_the_calls_own_level(home, picks, monkeypatch):
    asked = []

    def newest(dispatch, complete):
        asked.append(complete)
        return dispatch("picks.recent").report["name"]

    filled(monkeypatch, last=Shortcut({"table"}, newest))
    s = toft.init()
    with pytest.warns(UserWarning):
        assert s.picks.pick(table="@last").table == "newest-of-acme"
    with pytest.warns(UserWarning):
        assert s.personal.picks.pick(table="@last").table == "newest-of-personal"
    assert asked == ["table", "table"]
    assert s.dispatch("picks.pick", table="@last-run").errors[0].code == "NOT_AVAILABLE"


def test_at_last_in_another_operations_params_resolves_as_in_that_operations_call(
    home, picks, monkeypatch
):
    """A `params_of` field holds the params of the operation another field names: `@last`
    in them is resolved with that operation's fields (`resolve_shortcuts(ops=)`)."""
    filled(monkeypatch, last=Shortcut({"table"}, lambda dispatch, complete: "orders"))
    s = toft.init()
    params = {"table": "@last", "note": "@last"}  # note completes nothing: plain text
    got = s.dispatch("picks.nest", operation="picks.pick", params=params)
    assert got.report["params"] == {"table": "orders", "note": "@last"}
    assert params == {"table": "@last", "note": "@last"}  # the caller's dict is left as it is
    # an operation the session does not know: its params stay, for the call to refuse
    got = s.dispatch("picks.nest", operation="picks.nope", params={"table": "@last"})
    assert got.report["params"] == {"table": "@last"}
    # a word nothing fills for that operation's field is refused as in its own call
    error = s.dispatch("picks.nest", operation="picks.pick", params={"table": "@last-run"})
    assert error.errors[0].code == "NOT_AVAILABLE"


def test_at_last_in_a_field_whose_type_it_does_not_name_is_not_available(home, picks, monkeypatch):
    filled(monkeypatch, last=Shortcut({"profile"}, lambda d, c: "p"))
    error = toft.init().dispatch("picks.pick", table="@last").errors[0]
    assert (error.code, error.message) == ("NOT_AVAILABLE", "@last names no table")
    assert error.hint == "Pass the table's name itself."
    error = not_available("@last", "personal_thing", filled=True)
    assert error.message == "@last names no personal thing"  # in words
    assert error.hint == "Pass the personal thing's name itself."


# -- a session that records nothing of itself ---------------------------------------------------


def test_a_session_opened_with_record_false_has_no_token_and_no_record(home):
    with Session(record=False) as s:
        assert s.token is None and s.probe.look().tenant == "acme"
        assert s.sessions.list().result.report["sessions"] == []  # nothing recorded
        assert s.current().token is None and s.current().expires_at is None
        assert "not recorded" in repr(s)
        s.use(environment="prod")
        assert s.probe.look().environment == "prod"
    assert sessions_recorded(home) == 0


class Store:
    """A run store that keeps the operations it is told of, and no log."""

    max_log_bytes = 0

    def __init__(self) -> None:
        self.operations: list[str] = []

    def started(self, run: RunStart) -> None:
        self.operations.append(run.operation)

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        pass

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        pass


def test_a_session_opened_with_runs_false_records_no_run(home, monkeypatch):
    store = Store()
    history = ModuleSpec("history", ModuleConfig, (), run_store=lambda tenant, config: store)
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, history), raising=False)
    with Session(record=False, runs=False) as quiet:
        quiet.probe.look()
    assert store.operations == []
    with Session(record=False) as command:
        command.probe.look()
    assert store.operations == ["probe.look"]


# -- a module's facade hook and an operation that takes a value --------------------------------


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    name: str = field(metadata={"help": "Where it goes.", "positional": True})


class Keep(Handler):
    """Keep the value it is given."""

    name = "shelf.keep"
    module = "shelf"
    params_cls = KeepParams
    safety_tier = "S1"
    value_required = "Pass what to keep as the value: s.shelf.keep(name='a', value=[1])."

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"name": request.params.name, "kept": list(request.value)})


class Give(Handler):
    """Give back a value, or with `name` a report."""

    name = "shelf.give"
    module = "shelf"
    params_cls = KeepParams
    safety_tier = "S0"
    returns = Returns.VALUE

    def on_handle(self, request: Request) -> Outcome:
        if request.params.name == "report":
            return Outcome(report={"name": "report"})
        return Outcome(value=[request.params.name])


class Look(Handler):
    """Look at what is kept: a report, and with rows to show a preview of them."""

    name = "shelf.look"
    module = "shelf"
    params_cls = KeepParams
    safety_tier = "S0"
    returns = Returns.PREVIEW

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.name
        table = None if name == "blob" else pa.table({"code": ["007", "<b>"], "n": [1, 2]})
        return Outcome(report={"name": name, "level": "internal"}, value=table)


WRAPPED: list[Any] = []


class Shelf:
    """A module's own face over its generic facade (`ModuleSpec.facade`)."""

    def __init__(self, generic: Any) -> None:
        WRAPPED.append(generic)
        self._generic = generic

    def __getattr__(self, name: str) -> Any:
        return getattr(self._generic, name)

    def __getitem__(self, name: str) -> Any:
        return self._generic.give(name=name)


SHELF = ModuleSpec("shelf", ModuleConfig, (Keep, Give, Look), facade=Shelf)


@pytest.fixture
def shelf(monkeypatch) -> ModuleSpec:
    WRAPPED.clear()
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, PICKS, SHELF), raising=False)
    return SHELF


def test_a_module_s_facade_hook_wraps_its_group_once_for_the_session_and_toft(home, shelf):
    s = toft.init()
    assert isinstance(s.shelf, Shelf) and s.shelf is s.shelf and s.shelf is toft.shelf
    (generic,) = WRAPPED
    assert {"keep", "give"} <= set(dir(generic))
    assert s.shelf["x"] == ["x"]  # the wrapper's own, through the generic facade
    assert not isinstance(s.picks, Shelf)  # a group with no hook keeps the generic facade


def test_a_module_s_own_face_is_given_the_module_s_config(home, shelf):
    """For what it does itself, with no operation; the personal level's has the same."""
    given = ModuleConfig()
    s = toft.init(shelf=given)
    assert s.shelf.module_config is given and s.personal.shelf.module_config is given
    assert "module_config" not in dir(WRAPPED[0])
    s.close()
    assert toft.init().shelf.module_config == ModuleConfig()


def test_a_module_with_a_face_has_a_group_before_it_has_an_operation(home, monkeypatch):
    bare = ModuleSpec("bare", ModuleConfig, (), facade=Shelf)
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, bare), raising=False)
    with pytest.raises(HandlerError) as e:
        toft.bare  # noqa: B018
    assert e.value.code == "NO_SESSION"
    s = toft.init()
    assert isinstance(s.bare, Shelf) and toft.bare is s.bare and "bare" in dir(s)


def test_an_operation_that_needs_a_value_takes_it_as_a_keyword(home, shelf):
    s = toft.init()
    sig = inspect.signature(s.shelf.keep)
    assert list(sig.parameters) == ["name", "value"]
    assert "value: The data it takes" in s.shelf.keep.__doc__
    assert s.shelf.keep(name="a", value=[1, 2]).kept == [1, 2]
    with pytest.raises(OperationError) as e:
        s.shelf.keep(name="a")
    assert e.value.code == "VALUE_REQUIRED" and "value=[1]" in e.value.hint
    assert "value" not in inspect.signature(s.shelf.give).parameters


def test_an_operation_that_returns_a_value_gives_it_or_its_report_when_it_has_none(home, shelf):
    s = toft.init()
    assert s.shelf.give(name="x") == ["x"]
    report = s.shelf.give(name="report")
    assert isinstance(report, Item) and report.name == "report"
    assert inspect.signature(s.shelf.give).return_annotation == "pyarrow.Table"


def test_a_report_with_a_preview_shows_both(home, shelf):
    """An operation that gives a preview (`Returns.PREVIEW`): the report, then the preview;
    the item is the report's, and `to_arrow()` the preview."""
    with toft.init() as s:
        got = s.shelf.look(name="a")
        assert isinstance(got, Previewed) and isinstance(got, Item)
        assert got.name == "a" and dict(got) == {"name": "a", "level": "internal"}
        assert got.to_arrow().column("n").to_pylist() == [1, 2]
        assert got.to_arrow() is got.result.value
        report, preview = repr(got).split("\n\n", 1)
        assert "level: internal" in report and "007" not in report
        assert [line.split() for line in preview.splitlines()] == [
            ["code", "n"], ["007", "1"], ["<b>", "2"],
        ]  # fmt: skip
        html = got._repr_html_()
        assert html.index("level") < html.index("007") and html.count("<table>") == 2
        assert "&lt;b&gt;" in html and "<b>" not in html
        assert inspect.signature(s.shelf.look).return_annotation is Previewed

        blob = s.shelf.look(name="blob")  # nothing to show: the report alone
        assert blob.to_arrow() is None and "\n\n" not in repr(blob)
        assert blob._repr_html_().count("<table>") == 1


def test_a_method_that_moved_says_where(home):
    """storage.write_parquet was debox's: files.write took its place."""
    with toft.init() as s:
        with pytest.raises(AttributeError) as raised:
            s.storage.write_parquet  # noqa: B018
        assert str(raised.value) == MOVED
        assert "write_parquet" not in dir(s.storage)
        with pytest.raises(AttributeError, match="write_file"):
            s.storage.write_fil  # noqa: B018 (any other name still gets the close one)
