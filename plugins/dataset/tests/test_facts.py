"""`dataset.facts`: what a page that lists tables says of each. It opens a table whose `mark` is
another than the caller has, gives a bad one its own error, and stops after a while."""

from __future__ import annotations

import json
from typing import Any

import deltalake
import pyarrow as pa
import pytest

from toft.testing import ok
from toft_dataset import facts as facts_module

from .conftest import (
    UNIQUE,
    as_json,
    contract_rules,
    dataset_catalog,
    history,
    lake_folder,
    orders,
    write,
)


def facts(s, *tables: str, marks: tuple[str, ...] = (), **params: Any) -> dict[str, Any]:
    names = list(tables or ("sales.orders",))
    return ok(s.read("dataset.facts", tables=names, marks=list(marks), **params)).report


def fact(s, table: str = "sales.orders") -> dict[str, Any]:
    (found,) = facts(s, table)["tables"]
    return found


def test_it_says_what_the_newest_version_holds_and_who_made_it(t):
    run = ok(write(t, "sales.orders", orders(2), mode="append"))
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="One row an order. Daily."))
    ok(t.dispatch("dataset.contract", table="sales.orders", rules=[*UNIQUE, *UNIQUE]))
    found = fact(t)
    assert (found["table"], found["version"], found["rows"], found["files"]) == (
        "sales.orders", 1, 4, 2,
    )  # fmt: skip
    assert found["columns"] == ["id", "amt", "ts", "note"] and found["more_columns"] == 0
    assert (found["run_id"], found["operation"]) == (run.run_id, "WRITE")
    (newest, *_) = ok(t.dispatch("dataset.history", table="sales.orders")).report["versions"]
    assert found["at"] == newest["at"]
    assert (found["note"], found["contract"]["count"]) == ("One row an order. Daily.", 2)
    assert found["problem"] is None and found["bytes"] > 0 and not found["outside"]


def test_no_value_of_a_file_is_in_it(t):
    ok(write(t, "sales.orders", orders(2, note="PLANTED"), mode="append"))
    for operation, params in (
        ("facts", {"tables": ["sales.orders"]}),
        ("show", {}),
        ("history", {}),
    ):
        res = ok(t.read(f"dataset.{operation}", **(params or {"table": "sales.orders"})))
        assert "PLANTED" not in as_json(res)


def test_a_table_that_is_as_its_mark_says_is_not_opened(t, monkeypatch):
    before = fact(t)

    def opened(*_: Any) -> Any:
        raise AssertionError("it was opened")

    with monkeypatch.context() as patch:
        patch.setattr(facts_module.delta_engine(), "describe", opened)
        (same,) = facts(t, marks=(before["mark"],))["tables"]
        assert same == {"table": "sales.orders", "mark": before["mark"], "same": True}


@pytest.mark.parametrize(
    "change",
    [
        lambda s: write(s, "sales.orders", orders(1), mode="append"),
        lambda s: s.dispatch("dataset.annotate", table="sales.orders", note="new"),
        lambda s: s.dispatch("dataset.contract", table="sales.orders", rules=UNIQUE),
    ],
    ids=["a write", "a note", "a contract"],
)
def test_a_change_of_the_table_its_note_or_its_contract_makes_another_mark(t, change):
    before = fact(t)
    ok(change(t))
    (found,) = facts(t, marks=(before["mark"],))["tables"]
    assert found["mark"] != before["mark"] and found["rows"]


def test_a_table_made_anew_in_the_place_of_a_dropped_one_has_another_mark(t):
    before = fact(t)
    ok(t.dispatch("dataset.drop", table="sales.orders"))
    ok(write(t, "sales.orders", orders(2)))
    assert fact(t)["version"] == before["version"] == 0
    assert fact(t)["mark"] != before["mark"]


def test_each_table_that_cannot_be_told_of_has_its_own_error(t):
    ok(write(t, "sales.emptied", orders(2)))
    log = lake_folder(t) / "emptied" / "_delta_log" / f"{0:020}.json"
    log.write_bytes(b"")
    names = ["sales.emptied", "sales.gone", "elsewhere.orders", "no name", "sales.orders"]
    found = {row["table"]: row for row in facts(t, *names)["tables"]}
    said = {name: row["problem"] and row["problem"]["code"] for name, row in found.items()}
    assert said == {
        "sales.emptied": "TABLE_UNREADABLE",
        "sales.gone": "TABLE_NOT_FOUND",
        "elsewhere.orders": "LAKE_NOT_FOUND",
        "no name": "INVALID_NAME",
        "sales.orders": None,
    }
    assert all(row["problem"]["hint"] for row in found.values() if row["problem"])


def test_what_the_engine_raises_beyond_its_errors_is_told_by_its_type(t, monkeypatch):
    def broken(found: Any) -> Any:
        raise RuntimeError("a value: 4711")

    with monkeypatch.context() as patch:
        patch.setattr(facts_module.delta_engine(), "describe", broken)
        problem = fact(t)["problem"]
    assert problem["code"] == "TABLE_UNREADABLE" and "4711" not in json.dumps(problem)


def test_a_contract_that_cannot_be_read_is_said_and_the_rest_with_it(t):
    ok(t.dispatch("dataset.contract", table="sales.orders", rules=UNIQUE))
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = 'null'")
    found = fact(t)
    assert (found["contract"], found["rows"], found["problem"]) == ({"unreadable": True}, 2, None)


def test_it_stops_after_a_while_and_names_what_is_left(t, monkeypatch):
    ok(write(t, "sales.b", orders(1)))
    monkeypatch.setattr(facts_module, "LOOKS_S", 0.0)
    said = facts(t, "sales.orders", "sales.b")
    assert [row["table"] for row in said["tables"]] == ["sales.orders"]  # one at least
    assert said["left"] == ["sales.b"]
    assert facts(t, "sales.b")["left"] == []


def test_the_names_of_a_very_wide_table_are_cut_and_counted(t, monkeypatch):
    monkeypatch.setattr(facts_module, "COLUMNS", 3)
    found = fact(t)
    assert found["columns"] == ["id", "amt", "ts"] and found["more_columns"] == 1


def test_a_table_whose_files_do_not_say_their_rows_has_no_number_of_them(t):
    """Another tool may leave a file's statistics out: that is not no rows."""
    folder = lake_folder(t) / "orders"
    entry = next((folder / "_delta_log").glob("*.json"))
    lines = [json.loads(line) for line in entry.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        if "add" in line:
            line["add"]["stats"] = None
    entry.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    assert fact(t)["rows"] is None
    assert ok(t.dispatch("dataset.show", table="sales.orders")).report["rows"] is None


def test_a_version_made_outside_toft_names_no_run(t):
    folder = str(lake_folder(t) / "orders")
    deltalake.write_deltalake(folder, orders(3), mode="append")
    found = fact(t)
    assert (found["version"], found["run_id"], found["rows"]) == (1, None, 5)


def test_marks_that_are_not_one_for_each_table_are_refused(t):
    res = t.read("dataset.facts", tables=["sales.orders"], marks=["a", "b"])
    assert res.errors[0].code == "INVALID_PARAMS" and res.errors[0].hint


def test_the_mark_of_a_log_that_names_no_version(t):
    folder = lake_folder(t) / "half" / "_delta_log"
    folder.mkdir(parents=True)
    (found,) = facts(t, "sales.half")["tables"]
    assert found["problem"]["code"] == "TABLE_NOT_FOUND"


def says(s) -> tuple[bool, bool]:
    """What the list and the table's own page say of its contract."""
    shown = ok(s.read("dataset.show", table="sales.orders")).report["contract"]
    return fact(s)["contract"]["tested"], shown["tested"]


def test_a_contract_is_tested_by_the_writes_after_it_was_set(t):
    ok(t.dispatch("dataset.contract", table="sales.orders", rules=UNIQUE))
    assert says(t) == (False, False)
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    assert says(t) == (True, True)
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="A note changes no contract."))
    assert says(t) == (True, True)
    ok(t.dispatch("dataset.contract", table="sales.orders", rules=UNIQUE))
    assert says(t) == (False, False)
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    deltalake.write_deltalake(str(lake_folder(t) / "orders"), orders(3), mode="append")
    assert says(t) == (False, False) and fact(t)["outside"]


def test_a_contract_that_was_set_before_it_kept_a_version_goes_by_the_time(t):
    ok(t.dispatch("dataset.contract", table="sales.orders", rules=UNIQUE))
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    rules = json.dumps({"rules": UNIQUE, "lakes": {}})
    for at, passed in (("2020-01-01T00:00:00+00:00", True), ("2999-01-01T00:00:00+00:00", False)):
        with dataset_catalog() as cat:
            cat.execute("UPDATE entries SET rules_json = ?, updated_at = ?", (rules, at))
        assert says(t) == (passed, passed)
        assert fact(t)["contract"]["checked_as"] == f"{at}@1"


def test_a_version_whose_log_entry_was_cleaned_up_is_not_called_anothers(t):
    """A checkpoint keeps the table and not the commits it was made of."""
    folder = lake_folder(t) / "orders"
    deltalake.DeltaTable(str(folder)).create_checkpoint()
    (folder / "_delta_log" / f"{0:020}.json").unlink()
    found = ok(t.read("dataset.show", table="sales.orders")).report
    assert (found["version"], found["rows"]) == (0, 2)
    assert (found["at"], found["run_id"], found["outside"]) == (None, None, False)


def test_an_older_version_says_who_made_it(t):
    first = ok(t.dispatch("dataset.history", table="sales.orders")).report["versions"][0]
    ok(write(t, "sales.orders", orders(2), mode="append"))
    shown = ok(t.read("dataset.show", table="sales.orders@0")).report
    assert (shown["at"], shown["run_id"]) == (first["at"], first["run_id"])


def test_the_tables_of_a_lake_are_listed_without_a_run(t):
    listed = ok(t.read("dataset.tables")).report["tables"]
    assert [row["table"] for row in listed] == ["sales.orders"]
    assert ok(t.read("dataset.show", table="sales.orders")).report["rows"] == 2
    assert ok(t.read("dataset.history", table="sales.orders")).report["versions"]


def test_a_table_of_two_files_says_the_rows_of_both(t):
    ok(write(t, "sales.wide", pa.table({f"c{i}": [1, 2] for i in range(5)})))
    assert fact(t, "sales.wide")["rows"] == 2


def test_a_note_is_replaced_only_while_it_is_the_one_that_was_read(t):
    """Two pages edit one note: the later save would put the other's away unseen."""
    note = {"table": "sales.orders"}
    ok(t.dispatch("dataset.annotate", **note, note="one", was=""))
    ok(t.dispatch("dataset.annotate", **note, note="two", was="one"))
    for was in ("one", ""):
        refused = t.dispatch("dataset.annotate", **note, note="three", was=was).errors[0]
        assert refused.code == "NOTE_CHANGED" and refused.hint
    assert fact(t)["note"] == "two"
    ok(t.dispatch("dataset.annotate", **note, note="", was="two"))
    ok(t.dispatch("dataset.annotate", **note, note="again", was=""))
    kept = history(t)
    assert not any(f'"{said}"' in kept for said in ("one", "two", "three", "again"))


def test_a_contract_is_replaced_only_while_it_is_the_one_that_was_read(t):
    def put(**params: Any) -> Any:
        return t.dispatch("dataset.contract", table="sales.orders", **params)

    first = ok(put(rules=UNIQUE, replaces="")).report["id"]
    second = ok(put(rules=[{"type": "row_count", "min": 1}], replaces=first)).report["id"]
    assert fact(t)["contract"]["id"] == second != first
    for params in ({"clear": True}, {"rules": UNIQUE}):
        for replaces in (first, ""):
            refused = put(**params, replaces=replaces).errors[0]
            assert refused.code == "CONTRACT_REPLACED" and refused.hint
    assert contract_rules(t)[0]["type"] == "row_count"
    assert ok(put(clear=True, replaces=second)).report["id"] is None
    assert put(clear=True, replaces=second).errors[0].code == "CONTRACT_REPLACED"
