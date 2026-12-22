"""Notes and contracts: what `dataset.annotate` and `dataset.contract` keep with a lake table,
what show says of it, and that an alias change, a drop and a restore keep it with its table.
`test_checked_writes.py` tests the contract every write keeps."""

from __future__ import annotations

import json
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext
from toft.session import operations
from toft_dataset import contracts
from toft_dataset.catalog import DatasetCatalog

from .conftest import (
    NOT_NULL,
    UNIQUE,
    annotate,
    artifact_ids,
    as_json,
    contract,
    contract_rules,
    dataset_catalog,
    error,
    history,
    lake_folder,
    ok,
    orders,
    shown,
    write,
)

SENTINEL = "VALUE-SENTINEL-c0d4"
RULES_TOML = """
[[rules]]
type = "unique"
columns = ["id"]

[[rules]]
type = "row_count"
min = 1
"""
RELATIONSHIP = {"type": "relationship", "column": "id", "to": "sales.customers", "to_column": "id"}


def put_rules(s: Any, path: str, text: str = RULES_TOML) -> None:
    """A rules file in scope work/rules."""
    ok(s.dispatch("storage.write_file", text.encode("utf-8"), scope="work/rules", path=path))


# -- the operations ------------------------------------------------------------------------


def test_annotate_and_contract_run_in_main_and_contract_rules_is_for_a_plan_only(t):
    for name, tier, hidden in (
        ("dataset.annotate", "S1", False),
        ("dataset.contract", "S1", False),
        ("dataset.contract_rules", "S0", True),
    ):
        (info,) = [o for o in operations() if o.name == name]
        found = (info.runs_in, info.safety_tier, info.hidden, info.child_only)
        assert found == ("main", tier, hidden, hidden), name
    refused = t.dispatch("dataset.contract_rules", table="sales.orders")
    assert refused.errors[0].code == "CHILD_ONLY"
    assert not hasattr(t.dataset, "contract_rules")


def test_a_real_session_keeps_a_note_and_a_contract_without_a_runtime(main):
    ok(write(main, "sales.orders", orders()))
    ok(annotate(main))
    ok(contract(main, rules=UNIQUE))
    assert shown(main)["contract"]["count"] == 1


def test_a_job_never_opens_the_dataset_catalog(tmp_path):
    with pytest.raises(HandlerError) as e:
        DatasetCatalog.for_tenant(TenantContext.for_runtime("t", None, tmp_path))
    assert e.value.code == "NOT_GRANTED"


def test_annotate_and_contract_refuse_a_table_that_is_not_there(t):
    (lake_folder(t) / "notes").mkdir()  # a folder without a Delta log is not a table
    for table in ("sales.order", "sales.notes"):
        for res in (annotate(t, table), contract(t, table, rules=UNIQUE)):
            e = error(res)
            assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND)
            assert "Did you mean `sales.orders`?" in e.hint or "holds: orders" in e.hint
    e = error(annotate(t, "sale.orders"))
    assert e.code == "LAKE_NOT_FOUND" and "Did you mean `sales`?" in e.hint
    for res in (annotate(t, "sales.orders@0"), contract(t, "sales.orders@0", rules=UNIQUE)):
        e = error(res)
        assert e.code == "TABLE_VERSION_INVALID" and "every version" in e.message
    assert not dataset_catalog().path.exists()  # nothing was kept


def test_annotate_keeps_a_trimmed_note_and_an_empty_one_clears_it(t):
    res = ok(annotate(t, note="  The web shop's orders.\nOne row per order.  "))
    assert res.report["table"] == "sales.orders"
    assert res.report["note"] == "The web shop's orders.\nOne row per order."
    assert res.report["updated_at"].endswith("+00:00")
    # the table's artifact is touched, so @last finds the table
    assert res.artifacts == (artifact_ids(t)["sales.orders"],)
    ok(contract(t, rules=UNIQUE))
    for empty in ("", "   "):
        ok(annotate(t))
        cleared = ok(annotate(t, note=empty))
        assert cleared.report["note"] is None and shown(t)["note"] is None
    assert shown(t)["contract"]["count"] == 1  # the contract stays


def test_a_note_is_text_of_at_most_4000_characters(t):
    e = error(annotate(t, note="x" * 4001))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "4000" in e.message and "x" * 20 not in e.message
    assert ok(annotate(t, note="x" * 4000)).report["note"] == "x" * 4000
    e = error(annotate(t, note="a lone surrogate: \udc00"))
    assert e.code == "INVALID_PARAMS" and "not text" in e.message
    assert shown(t)["note"] == "x" * 4000  # each refusal left it as it was


def test_a_contract_replaces_the_whole_one_and_clear_removes_it(t):
    first = ok(contract(t, rules=UNIQUE))
    said = {"table": "sales.orders", "rules": 1, "replaced": False, "cleared": False}
    assert first.report == said
    assert first.artifacts == (artifact_ids(t)["sales.orders"],)
    second = ok(contract(t, rules=[NOT_NULL, {"type": "row_count", "min": 1}]))
    assert (second.report["rules"], second.report["replaced"]) == (2, True)
    assert contract_rules(t) == [  # the whole list replaced, with levels filled in
        {**NOT_NULL, "level": "error"},
        {"type": "row_count", "min": 1, "level": "error"},
    ]
    ok(annotate(t, note="kept"))
    gone = ok(contract(t, clear=True))
    assert gone.report == {"table": "sales.orders", "rules": 0, "replaced": False, "cleared": True}
    assert contract_rules(t) == [] and shown(t)["note"] == "kept"  # the note stays
    ok(annotate(t, note=""))
    assert shown(t)["contract"] == {"count": 0, "rules": []}


def test_a_contract_s_rules_come_inline_or_from_a_file_and_are_validated(t):
    ok(t.dispatch("storage.create", scope="work/rules"))
    put_rules(t, "orders.toml")
    res = ok(contract(t, rules_scope="work/rules", rules_file="orders.toml"))
    assert res.report["rules"] == 2
    assert [r["type"] for r in contract_rules(t)] == ["unique", "row_count"]
    for params, code in (
        ({}, "RULES_REQUIRED"),
        ({"rules": [{"type": "not_null"}]}, "INVALID_RULES"),
        ({"rules": []}, "INVALID_RULES"),
        ({"rules": [{"type": "expect", "expr": "amt > :low"}]}, "EXPRESSION_INVALID"),
        ({"rules": UNIQUE, "rules_scope": "work/rules", "rules_file": "a.toml"}, "INVALID_PARAMS"),
        ({"rules_scope": "work/rules"}, "INVALID_PARAMS"),
        ({"rules_scope": "work/rules", "rules_file": "orderz.toml"}, "RULES_UNREADABLE"),
    ):
        e = error(contract(t, **params))
        assert e.code == code, params
        assert "dataset check" not in (e.hint or ""), params  # it names this command, not check
    e = error(contract(t))
    assert "--clear" in e.hint and "toft dataset contract sales.orders --rules-scope" in e.hint
    e = error(contract(t, rules_scope="work/rules", rules_file="orderz.toml"))
    assert "Did you mean `orders.toml`?" in e.hint
    assert len(contract_rules(t)) == 2  # every refusal left the contract as it was


def test_a_contract_over_1_mib_is_refused_inline_as_in_a_file(t):
    """Every write reads the contract and a job's ticket carries it, so its size is bound."""
    big = [{"type": "accepted_values", "column": "note", "values": ["x" * 1024] * 1100}]
    e = error(contract(t, rules=big))
    assert (e.code, e.category) == ("RULES_TOO_LARGE", ErrorCategory.INVALID_INPUT)
    assert "1 MiB" in e.message and "xxxx" not in as_json(t.dispatch("runs.recent"))
    assert contract_rules(t) == []


def test_a_contract_refuses_a_relationship_target_that_is_not_there(t):
    """A typo is refused when the contract is set, with the close name, not at every write."""
    ok(write(t, "sales.customers", orders(5)))
    for to, code, near in (
        ("sales.custmers", "TABLE_NOT_FOUND", "Did you mean `sales.customers`?"),
        ("sale.customers", "LAKE_NOT_FOUND", "Did you mean `sales`?"),
    ):
        e = error(contract(t, rules=[*UNIQUE, {**RELATIONSHIP, "to": to}]))
        assert (e.code, e.category) == (code, ErrorCategory.NOT_FOUND)
        assert near in e.hint and "contract" not in e.message  # nothing is kept yet
    assert contract_rules(t) == []
    ok(contract(t, rules=[*UNIQUE, RELATIONSHIP]))
    assert [r["to"] for r in contract_rules(t) if r["type"] == "relationship"] == [
        "sales.customers"
    ]
    # the table itself is no other table: it is read as the write leaves it
    ok(contract(t, rules=[{**RELATIONSHIP, "to": "sales.orders"}]))


def test_clear_takes_no_rules(t):
    ok(contract(t, rules=UNIQUE))
    for given in ({"rules": UNIQUE}, {"rules_scope": "work/rules", "rules_file": "a.toml"}):
        e = error(contract(t, clear=True, **given))
        assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
        assert "clear" in e.message
    assert len(contract_rules(t)) == 1  # unchanged


def test_show_says_a_table_s_note_and_contract_whatever_the_version(t):
    before = shown(t)
    assert before["note"] is None and before["contract"] == {"count": 0, "rules": []}
    ok(annotate(t, note="The web shop's orders."))
    ok(contract(t, rules=UNIQUE))
    after = shown(t)
    assert after["note"] == "The web shop's orders."
    assert after["contract"] == {
        "count": 1,
        "rules": [{"type": "unique", "columns": ["id"], "level": "error"}],
    }
    assert shown(t, "sales.orders@0")["note"] == "The web shop's orders."  # every version's


def test_reading_a_note_or_a_contract_makes_no_catalog(t):
    """A read leaves the tenant as it was: no `dataset.sqlite` before the first note."""
    assert shown(t)["note"] is None and contract_rules(t) == []
    ok(write(t, "sales.orders", orders()))
    path = dataset_catalog().path
    assert not path.exists()
    ok(annotate(t))
    assert path.exists()


def test_history_keeps_no_note_and_no_value_of_a_rule(t):
    noted = ok(annotate(t, note=f"about {SENTINEL}"))
    rules = [
        {"type": "accepted_values", "column": "note", "values": [SENTINEL]},
        {"type": "sql", "sql": f"SELECT * FROM data WHERE note = '{SENTINEL}'"},
    ]
    kept = ok(contract(t, rules=rules))
    ok(t.dispatch("dataset.show", table="sales.orders"))
    for handler, res in ((contracts.Annotate, noted), (contracts.Contract, kept)):
        run = ok(t.dispatch("runs.show", run_id=res.run_id)).report
        assert set(run["result"]["report"]) == set(handler.history_keys), (handler.name, run)
    assert SENTINEL not in history(t)


# -- where a note and a contract stay ------------------------------------------------------


def test_a_note_and_a_contract_survive_an_alias_change_and_a_scope_rename(t):
    ok(annotate(t, note="The web shop's orders."))
    ok(contract(t, rules=UNIQUE))
    ok(t.dispatch("storage.mark", scope="work/sales", alias="shop"))
    moved = shown(t, "shop.orders")
    assert moved["note"] == "The web shop's orders." and moved["contract"]["count"] == 1
    ok(t.dispatch("storage.rename", scope="work/sales", new="store"))
    assert len(contract_rules(t, "shop.orders")) == 1
    # a new lake that takes the old alias starts with nothing
    ok(t.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
    ok(write(t, "sales.orders", orders(1)))
    assert (shown(t)["note"], contract_rules(t)) == (None, [])


@pytest.mark.parametrize(
    "damaged", [SENTINEL + "[{not json", json.dumps([{"type": SENTINEL}]), "null", "[]"]
)
def test_a_damaged_contract_is_shown_as_one_and_annotate_leaves_it(t, damaged):
    """Rules the catalog can't read (not JSON, or rules no contract keeps) are never taken
    for no contract. Nothing of the stored text is shown."""
    ok(annotate(t, note="before"))
    ok(contract(t, rules=UNIQUE))
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = ?", (damaged,))
    ok(annotate(t, note="after"))
    with dataset_catalog() as cat:  # carried over, untouched
        assert cat.query("SELECT rules_json FROM entries") == [{"rules_json": damaged}]
    res = ok(t.dispatch("dataset.show", table="sales.orders"))
    assert (res.report["note"], res.report["contract"]) == ("after", {"unreadable": True})
    (w,) = res.warnings
    assert (w.code, w.message, w.hint) == (
        "CONTRACT_UNREADABLE",
        "sales.orders's contract cannot be read",
        "Set it again: toft dataset contract sales.orders --rules-scope SCOPE --rules-file "
        "FILE, or remove it: toft dataset contract sales.orders --clear.",
    )
    assert SENTINEL not in as_json(res) + history(t)
    ok(contract(t, clear=True))  # put right
    assert shown(t)["contract"] == {"count": 0, "rules": []} and shown(t)["note"] == "after"
