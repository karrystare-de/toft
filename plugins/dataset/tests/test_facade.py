"""The dataset module's Python face: `s.dataset["alias.table"]`, `toft.dataset[...]` and a
write that takes the table first, all run in main with no runtime (ADR 0004)."""

from __future__ import annotations

import inspect

import pytest

import toft
import toft_dataset
from toft.api import Item, OperationError, Rows
from toft.contracts import Status
from toft.core.params import describe
from toft.dispatch import Dispatcher, NullRunStore
from toft.session import Session
from toft.tenants import MODULE as TENANTS

from .conftest import error, ok, orders, write


def test_the_facade_reads_a_table_by_name(s):
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.orders", orders(1)))
    assert s.dataset["sales.orders"].num_rows == 3  # the latest version
    assert s.dataset["sales.orders@0"].equals(orders())
    with pytest.raises(OperationError) as e:
        s.dataset["sales.order"]
    assert e.value.code == "TABLE_NOT_FOUND" and "sales.orders" in e.value.hint
    with pytest.raises(TypeError, match="alias.table"):
        s.dataset[0]
    made = s.dataset.write("sales.new", value=orders(), mode="overwrite")
    assert isinstance(made, Item) and made["created"] is True and made["mode"] == "overwrite"
    assert s.dataset.write(table="sales.new", value=orders())["version"] == 1
    listed = s.dataset.tables()
    assert isinstance(listed, Rows)
    assert [t["table"] for t in listed] == ["sales.new", "sales.orders"]
    assert {"write", "fetch_all", "tables", "drop", "restore"} <= set(dir(s.dataset))
    shown = repr(s.dataset)
    assert '["alias.table"]' in shown
    assert "  write(table: str, *, mode" in shown  # the table first, positional too
    with pytest.raises(AttributeError, match="Did you mean `write`"):
        _ = s.dataset.wirte
    with pytest.raises(OperationError) as e:
        s.dataset.write("sales.none")  # no rows: refused before it runs
    assert e.value.code == "VALUE_REQUIRED"


def test_a_table_of_personals_is_read_from_a_tenant_by_the_call_that_the_console_copies(s):
    """`readInTenant` in the page's `words.ts`: its bare name is no table of the tenant's."""
    with Session("personal", opened_by="script") as personal:
        ok(personal.dispatch("storage.create", scope="work/mine", kind="lake"))
        ok(write(personal, "mine.budget", orders()))
        ok(write(personal, "mine.budget", orders(1)))
    with Session("t", opened_by="script") as tenant:
        assert tenant.personal.dataset.fetch_all(table="mine.budget").num_rows == 3
        assert tenant.personal.dataset.fetch_all(table="mine.budget@0").equals(orders())
        assert error(tenant.dispatch("dataset.show", table="mine.budget")).code == "LAKE_NOT_FOUND"


def test_show_s_columns_are_typed_rows(s):
    """show declares its `columns` (`Handler.tables`), so a notebook gets Rows with a typed
    `to_arrow()`, as history's versions and the tables list are."""
    ok(write(s, "sales.orders", orders()))
    columns = s.dataset.show(table="sales.orders")["columns"]
    assert isinstance(columns, Rows)
    arrow = columns.to_arrow()
    assert arrow.column("name").to_pylist() == ["id", "amt", "ts", "note"]
    assert arrow.column("type").to_pylist()[0] == "int64"


def test_the_facades_signatures_are_the_operations_params(s):
    for handler in toft_dataset.MODULE.handlers:
        if handler.hidden:  # no method: dataset.read_rules
            assert not hasattr(s.dataset, handler.name.partition(".")[2]), handler.name
            continue
        method = getattr(s.dataset, handler.name.partition(".")[2])
        names = list(inspect.signature(method).parameters)
        want = [f.name for f in describe(handler.params_cls)]
        assert names == want + (["value"] if handler.value_required else []), handler.name
    table = inspect.signature(s.dataset.write).parameters["table"]
    assert table.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert "value:" in s.dataset.write.__doc__


def test_the_current_session_reads_and_writes_tables_with_no_runtime():
    """`toft.dataset[...]` in a real session (not an inline one): main writes and reads the
    table itself, so no runtime is made or used."""
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="t").status is Status.SUCCESS
    with toft.init(tenant="t") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        toft.dataset.write("sales.orders", value=orders())
        assert toft.dataset["sales.orders"].equals(orders())
        assert toft.dataset.fetch_all(table="sales.orders@0").equals(orders())
        assert ok(s.dispatch("runtimes.list")).report["runtimes"] == []


def test_a_write_with_the_rows_beside_the_table_is_told_their_name(s):
    """`write("sales.orders", rows)` is what a person types first: the rows are `value`."""
    with pytest.raises(TypeError, match=r"write\(table=\.\.\., value=\.\.\.\)"):
        s.dataset.write("sales.orders", orders())
