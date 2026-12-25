"""`Dispatcher.operations()`: one record per registered operation, which the CLI's help, shell
completion and the facades' signatures read."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    OperationInfo,
    Outcome,
    Request,
)


@dataclass(frozen=True, kw_only=True)
class TrimParams(Params):
    table: str = field(metadata={"help": "The table.", "positional": True})
    dry_run: bool = field(default=False, metadata={"help": "Say what would go."})


class Trim(Handler):
    """Trim a table's old rows.

    Rows older than the table's keep are removed."""

    name = "a.trim"
    module = "a"
    params_cls = TrimParams
    safety_tier = "S2"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Peek(Handler):
    """Peek."""

    name = "a.peek"
    module = "a"
    safety_tier = "S0"
    runs_in = "runtime"
    hidden = True
    tables = {"seen": {"id": str, "rows": int}}

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Helper(Handler):
    name = "b.helper"
    module = "b"
    safety_tier = "S0"
    child_only = True
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


def registered(*specs: ModuleSpec) -> Dispatcher:
    dispatcher = Dispatcher(None, {}, NullRunStore())
    for spec in specs:
        dispatcher.register(spec)
    return dispatcher


def test_each_registered_operation_has_one_record_in_name_order():
    d = registered(
        ModuleSpec("b", ModuleConfig, (Helper,)), ModuleSpec("a", ModuleConfig, (Trim, Peek))
    )

    assert [o.name for o in d.operations()] == ["a.peek", "a.trim", "b.helper"]


def test_an_operation_s_record_is_made_once():
    """Each session asks for all of them, and there are hundreds."""
    one, other = (registered(ModuleSpec("a", ModuleConfig, (Trim, Peek))) for _ in range(2))
    assert all(a is b for a, b in zip(one.operations(), other.operations(), strict=True))
    assert one.operation("a.trim") is other.operation("a.trim")


def test_a_record_says_what_the_cli_completion_and_facades_need():
    (trim,) = [o for o in registered(ModuleSpec("a", ModuleConfig, (Trim,))).operations()]

    assert trim == OperationInfo(
        name="a.trim",
        module="a",
        safety_tier="S2",
        help="Trim a table's old rows.",
        handler=Trim,
        needs_tenant=True,
        hidden=False,
        child_only=False,
        runs_in="main",
    )
    assert trim.params_cls is TrimParams and trim.dry_run is True


def test_a_record_gives_the_tables_a_report_holds_and_their_column_types():
    """So a facade's `to_arrow()` types each column, even with no row or no value."""
    peek, trim = registered(ModuleSpec("a", ModuleConfig, (Trim, Peek))).operations()
    assert peek.tables == {"seen": {"id": str, "rows": int}}
    assert trim.tables == {}
    assert hash(peek)  # still a value: the tables are not part of its hash


def test_hidden_child_only_runtime_and_tenantless_operations_say_so():
    d = registered(ModuleSpec("a", ModuleConfig, (Peek,)), ModuleSpec("b", ModuleConfig, (Helper,)))
    peek, helper = d.operations()

    assert (peek.hidden, peek.runs_in, peek.dry_run, peek.help) == (True, "runtime", False, "Peek.")
    assert (helper.child_only, helper.needs_tenant) == (True, False)
    assert helper.help == ""  # no docstring: no help


def test_a_dispatcher_with_nothing_registered_has_no_operations():
    assert registered().operations() == []
