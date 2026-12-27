"""Notes and contracts: what `dataset.annotate` and `dataset.contract` keep with a lake table,
what show says of it, and that an alias change, a drop and a restore keep it with its table.
`test_checked_writes.py` tests the contract every write keeps."""

from __future__ import annotations

import json
import math
from typing import Any

import pyarrow as pa
import pytest

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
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
    drop,
    error,
    history,
    lake_folder,
    ok,
    orders,
    shown,
    with_ids,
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
    assert first.report == {**said, "changed": True, "id": shown(t)["contract"]["id"]}
    assert first.artifacts == (artifact_ids(t)["sales.orders"],)
    second = ok(contract(t, rules=[NOT_NULL, {"type": "row_count", "min": 1}]))
    assert (second.report["rules"], second.report["replaced"]) == (2, True)
    assert contract_rules(t) == [  # the whole list replaced, with levels filled in
        {**NOT_NULL, "level": "error"},
        {"type": "row_count", "min": 1, "level": "error"},
    ]
    ok(annotate(t, note="kept"))
    gone = ok(contract(t, clear=True))
    assert gone.report == {**said, "rules": 0, "cleared": True, "changed": True, "id": None}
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
        "id": after["contract"]["id"],  # test_facts.py tests this and the next
        "checked_as": f"{after['contract']['id']}@0.{after['version_id']}",
        "tested": False,
        "broken": None,
        "fresh_for_s": None,
        "others": [],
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


LOGIN = "postgresql://etl:hunter2-Fj48x@db.example/sales"  # a made-up one


def test_a_note_or_a_rule_with_a_credential_in_it_is_refused(t):
    """Both are kept and shown as they are given, so a credential belongs in the vault. The
    refusal says where it is, and nothing repeats it."""
    ok(annotate(t, note="kept"))
    ok(contract(t, rules=UNIQUE))
    ok(t.dispatch("storage.create", scope="work/rules"))
    text = f"[[rules]]\ntype = 'expect'\nexpr = \"note != '{LOGIN}'\"\n"
    params = {"scope": "work/rules", "path": "login.toml"}
    ok(t.dispatch("storage.write_file", text.encode("utf-8"), **params))
    refused = [
        ("`note`", annotate(t, note=f"loaded from {LOGIN}")),
        ("rule 1 (expect)", contract(t, rules_scope="work/rules", rules_file="login.toml")),
    ]
    for rule in (
        {"type": "sql", "sql": f"SELECT * FROM data WHERE note = '{LOGIN}'"},
        {"type": "accepted_values", "column": "note", "values": ["a", LOGIN]},
        {"type": "columns", "expect": {LOGIN: "integer"}},
        {"type": "not_null", "column": "id", "name": LOGIN},
    ):
        refused.append((f"rule 2 ({rule['type']})", contract(t, rules=[*UNIQUE, rule])))
    for where, res in refused:
        e = error(res)
        assert (e.code, e.category) == ("SECRET_IN_TEXT", ErrorCategory.INVALID_INPUT), where
        assert e.message.startswith(where) and "toft vault" in e.hint
        assert "hunter2" not in as_json(res)
    assert "hunter2" not in history(t)
    assert (shown(t)["note"], contract_rules(t)[0]["type"]) == ("kept", "unique")


def test_words_and_sql_that_only_look_like_a_credential_are_kept(t):
    ok(annotate(t, note="Each account's access token: refreshed daily; pass = 1 when it is."))
    sql = "SELECT * FROM data WHERE id = 0 AND 'pass = 1' <> 'account_key = 1'"
    ok(contract(t, rules=[{"type": "sql", "sql": sql}]))
    assert contract_rules(t)[0]["sql"] == sql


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


def test_nan_and_the_infinities_are_accepted_values_as_texts(t):
    """As numbers a new contract can't have them: they are in no JSON, and so in no job."""
    rows = [1.0, math.nan, math.inf, -math.inf]
    numbers = [{"type": "accepted_values", "column": "x", "values": rows}]
    ok(write(t, "sales.odd", pa.table({"x": rows})))
    refused = error(contract(t, "sales.odd", rules=numbers))
    assert refused.code == "INVALID_RULES" and "'NaN', 'Infinity', '-Infinity'" in refused.hint
    texts = [{**numbers[0], "values": [1.0, "NaN", "Infinity", "-Infinity"]}]
    ok(contract(t, "sales.odd", rules=texts))
    ok(t.dispatch("dataset.check", table="sales.odd"))
    ok(write(t, "sales.odd", pa.table({"x": rows}), mode="append"))
    bad = pa.table({"x": [3.0, None, math.nan]})
    assert error(write(t, "sales.odd", bad, mode="append")).code == "CONTRACT_FAILED"


def test_a_contract_that_an_older_toft_kept_with_nan_means_what_it_meant(t):
    """It let them through as numbers: the writes went on, and were tested by them. So they still
    are, and what it was can be read, set anew and put back."""
    accepted = {"type": "accepted_values", "column": "x", "values": [1.0, math.nan]}
    kept = [{**accepted, "level": "error"}]
    ok(write(t, "sales.odd", pa.table({"x": [1.0, math.nan]})))
    ok(contract(t, "sales.odd", rules=[{"type": "not_null", "column": "x"}]))
    with dataset_catalog() as cat:
        (row,) = cat.query("SELECT rules_json FROM entries")
        old = json.dumps({**json.loads(row["rules_json"]), "rules": kept})
        cat.execute("UPDATE entries SET rules_json = ?", (old,))
    ok(write(t, "sales.odd", pa.table({"x": [1.0, math.nan]}), mode="append"))
    bad = write(t, "sales.odd", pa.table({"x": [3.0]}), mode="append")
    assert error(bad).code == "CONTRACT_FAILED" and bad.report["broken"] == "1:1"
    assert str(contract_rules(t, "sales.odd")) == str(kept)
    assert error(contract(t, "sales.odd", rules=kept)).code == "INVALID_RULES"
    ok(contract(t, "sales.odd", clear=True))
    ok(contract(t, "sales.odd", rules=kept, put_back=True))
    assert str(contract_rules(t, "sales.odd")) == str(kept)


@pytest.mark.parametrize(
    "damaged",
    [
        SENTINEL + "[{not json",
        json.dumps({"rules": [{"type": SENTINEL}]}),
        json.dumps({"rules": []}),
        json.dumps(UNIQUE),
        "null",
    ],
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


# -- drop and restore ----------------------------------------------------------------------


def test_drop_hides_and_restore_brings_back_the_note_and_contract(t):
    ok(annotate(t, note="The web shop's orders."))
    ok(contract(t, rules=UNIQUE))
    ok(t.dispatch("dataset.drop", table="sales.orders", dry_run=True))
    assert len(contract_rules(t)) == 1  # a dry run hides nothing
    tid = drop(t)
    ok(write(t, "sales.orders", with_ids(1, 1)))  # a new table of the name gets none of it
    assert (shown(t)["note"], shown(t)["contract"]["count"]) == (None, 0)
    refused = error(t.dispatch("dataset.restore", trash_id=tid))
    assert refused.code == "RESTORE_CONFLICT"
    assert contract_rules(t) == []  # a refused restore brings back nothing
    drop(t)  # the new one, out of the way
    ok(t.dispatch("dataset.restore", trash_id=tid))
    back = shown(t)
    assert (back["note"], back["rows"]) == ("The web shop's orders.", 2)
    assert error(write(t, "sales.orders", with_ids(1))).code == "CONTRACT_FAILED"


def test_a_restored_table_is_never_there_without_its_contract(t, monkeypatch):
    """The contract is live before storage puts the folder back, so no write of another
    process finds the table unchecked."""
    ok(contract(t, rules=UNIQUE))
    tid = drop(t)
    seen: list[int] = []
    real = HandlerContext.dispatch

    def dispatch(self, operation, /, *args, **params):
        if operation == "storage.restore":
            with dataset_catalog() as cat:
                seen.extend(1 for row in cat.entries() if row.trash_id is None)
        return real(self, operation, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    ok(t.dispatch("dataset.restore", trash_id=tid))
    assert seen == [1]


def test_a_drop_whose_entry_cannot_be_marked_warns_and_keeps_its_report(t, monkeypatch):
    """The table is in the trash, which is the drop: a mark that fails is a warning, and the
    entry stays live (fail-closed: a new table of the name is checked against it)."""
    ok(annotate(t))
    ok(contract(t, rules=UNIQUE))

    def broken(self, key, trash_id):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "in use", "Retry.")

    with monkeypatch.context() as patched:
        patched.setattr(DatasetCatalog, "mark", broken)
        res = ok(t.dispatch("dataset.drop", table="sales.orders"))
    tid = res.report["trash_id"]
    assert res.report["restore"] == f"toft dataset restore {tid}"
    (w,) = res.warnings
    assert w.code == "ENTRY_NOT_MARKED" and "(CATALOG_BUSY)" in w.message
    assert "sales.orders is in the trash, but its note and contract stayed live" in w.message
    assert f"toft dataset restore {tid}" in w.hint and "toft dataset doctor --repair" in w.hint
    active = ok(t.dispatch("artifacts.find", name="sales.orders")).report["artifacts"]
    assert active == []  # the artifact was archived all the same
    assert error(write(t, "sales.orders", with_ids(1, 1))).code == "CONTRACT_FAILED"
    ok(t.dispatch("dataset.restore", trash_id=tid))
    assert len(contract_rules(t)) == 1


def test_a_new_table_of_a_dropped_one_s_name_warns_when_it_replaces_its_entry(t):
    ok(contract(t, rules=UNIQUE))
    tid = drop(t)
    ok(write(t, "sales.orders", with_ids(1)))
    assert ok(annotate(t, note="")).warnings == ()  # clearing replaces nothing
    (w,) = ok(annotate(t, note="the new one")).warnings
    assert w.code == "DROPPED_ENTRY_REPLACED" and tid in w.message
    assert f"toft dataset restore {tid}" in w.hint  # its trash item is there
    assert ok(contract(t, rules=[NOT_NULL])).warnings == ()  # now its own entry
    assert [r["type"] for r in contract_rules(t)] == ["not_null"]


def test_a_replaced_dropped_entry_whose_trash_item_is_gone_names_no_restore(t):
    """Once the trash is emptied the dropped table can't come back, so the warning names no
    restore that would fail."""
    ok(contract(t, rules=UNIQUE))
    tid = drop(t)
    ok(t.dispatch("storage.gc", older_than="0m"))
    ok(write(t, "sales.orders", with_ids(1)))
    (w,) = ok(contract(t, rules=[NOT_NULL])).warnings
    assert w.code == "DROPPED_ENTRY_REPLACED"
    assert w.message == (
        f"a dropped table named sales.orders (trash id {tid}) had a note or contract, which "
        "this one replaced; its trash item is gone, so that table cannot come back"
    )
    assert "toft dataset restore" not in w.hint and w.hint


def test_a_lock_that_cannot_be_taken_is_table_lock_failed(t, monkeypatch):
    ok(contract(t, rules=UNIQUE))

    def refused(path):
        raise PermissionError(f"{path} is not yours")

    monkeypatch.setattr(locks, "try_lock", refused)
    for res in (
        write(t, "sales.orders", with_ids(5)),
        t.dispatch("dataset.drop", table="sales.orders"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("TABLE_LOCK_FAILED", ErrorCategory.RESOURCE)
        assert e.message == "the locks of sales.orders could not be taken (PermissionError)"
        assert "toft storage show work/sales" in e.hint  # the lake's own scope
    assert shown(t)["version"] == 0
