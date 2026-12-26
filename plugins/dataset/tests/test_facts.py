"""`dataset.facts`: what a page that lists tables says of each. It opens a table whose `mark` is
another than the caller has, gives a bad one its own error, and stops after a while."""

from __future__ import annotations

import json
import shutil
from typing import Any

import deltalake
import pyarrow as pa
import pytest

from toft.core.rules import RuleLevel, Verdict
from toft.dispatch import HISTORY_TEXT_MAX
from toft.testing import folder_link, ok
from toft_dataset import facts as facts_module
from toft_dataset.rulesets import UNABLE, broken
from toft_dataset.types.delta import commits

from .conftest import (
    LINK_KINDS,
    UNIQUE,
    artifact_ids,
    as_json,
    contract_rules,
    dataset_catalog,
    history,
    lake_folder,
    orders,
    shown,
    with_ids,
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
    assert "delta_id" not in found  # a list has no use for it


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


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.dispatch("storage.mark", scope="work/sales", classification="restricted"),
        lambda s: s.dispatch("storage.rename", scope="work/sales", new="shop"),
        lambda s: s.dispatch(
            "artifacts.set_status", id=artifact_ids(s)["sales.orders"], status="archived"
        ),
    ],
    ids=["its lake's level", "its lake's scope", "its artifact"],
)
def test_what_a_page_shows_of_its_lake_and_its_artifact_is_in_the_mark(t, change):
    """An open page asks with its mark, and showed `internal` of a lake that is restricted."""
    before = shown(t)
    assert before["mark"] == fact(t)["mark"]
    ok(change(t))
    after = shown(t)
    assert after["mark"] == fact(t)["mark"] != before["mark"]
    changed = {key for key in after if after[key] != before[key]}
    assert changed > {"mark"} and changed <= {"mark", "level", "scope", "artifact_id"}


def test_a_page_that_only_compares_a_mark_opens_no_table(t, monkeypatch):
    """It asks for the whole table afterwards, whose long log would be read twice."""
    before = fact(t)
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="new"))

    def opened(*_: Any) -> Any:
        raise AssertionError("it was opened")

    with monkeypatch.context() as patch:
        patch.setattr(facts_module.delta_engine(), "describe", opened)
        (other,) = facts(t, marks=(before["mark"],), compare=True)["tables"]
        (same,) = facts(t, marks=(other["mark"],), compare=True)["tables"]
        (gone,) = facts(t, "sales.none", marks=("",), compare=True)["tables"]
    assert other == {"table": "sales.orders", "mark": other["mark"], "same": False}
    assert same == {**other, "same": True}
    assert not gone.get("same")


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


def test_a_commit_that_cannot_be_read_is_an_error_and_no_table_without_a_writer(t, monkeypatch):
    def locked(*_: Any) -> Any:
        raise PermissionError(13, "in use")

    with monkeypatch.context() as patch:
        patch.setattr(commits, "info", locked)
        problem = fact(t)["problem"]
        said = t.read("dataset.show", table="sales.orders")
    assert (problem["code"], said.errors[0].code) == ("TABLE_UNREADABLE", "TABLE_UNREADABLE")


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


def test_a_long_note_and_a_long_name_are_cut_and_a_list_names_no_version(t):
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="n" * 4000))
    ok(write(t, "sales.wide", pa.table({"c" * 900: [1]})))
    assert fact(t)["note"] == "n" * 299 + "…"
    assert fact(t, "sales.wide")["columns"] == ["c" * 200]
    assert fact(t, "sales.orders@0")["problem"]["code"] == "TABLE_VERSION_INVALID"


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_in_the_place_of_a_table_is_refused_and_not_followed(t, kind):
    folder_link(lake_folder(t) / "copy", lake_folder(t) / "orders", kind)
    assert fact(t, "sales.copy")["problem"]["code"] == "TABLE_IS_LINK"


def test_a_write_while_the_table_is_read_makes_the_mark_an_old_one(t, monkeypatch):
    """The mark is taken first: taken last, it would say that the page knows that write."""
    for operation, params in (("show", {"table": "sales.orders"}), ("facts", None)):
        real = facts_module.delta_engine().describe

        def meanwhile(found: Any, real: Any = real) -> Any:
            said = real(found)
            ok(write(t, "sales.orders", orders(1)))
            return said

        with monkeypatch.context() as patch:
            patch.setattr(facts_module.delta_engine(), "describe", meanwhile)
            res = ok(t.read(f"dataset.{operation}", **(params or {"tables": ["sales.orders"]})))
        said = res.report if params else res.report["tables"][0]
        (now,) = facts(t, marks=(said["mark"],))["tables"]
        assert now["version"] == said["version"] + 1 and not now.get("same")


def test_the_notes_are_closed_again_also_when_a_table_fails(t, monkeypatch):
    closed = []
    real = facts_module.DatasetCatalog.close
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="x"))
    with monkeypatch.context() as patch:
        patch.setattr(
            facts_module.DatasetCatalog, "close", lambda self: closed.append(1) or real(self)
        )
        facts(t, "sales.orders", "sales.gone")
        assert closed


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


def promised(s) -> dict[str, Any]:
    """What the list and the table's own page say of its contract: the same."""
    shown = dict(ok(s.read("dataset.show", table="sales.orders")).report["contract"])
    shown.pop("rules")
    assert fact(s)["contract"] == shown
    return shown


def put(s, rules: Any = UNIQUE, **params: Any) -> None:
    ok(s.dispatch("dataset.contract", table="sales.orders", rules=rules, **params))


def outside(s, rows: pa.Table, *, anew: bool = False) -> None:
    """Another program writes the table, or makes it anew in its folder."""
    folder = lake_folder(s) / "orders"
    if anew:
        shutil.rmtree(folder)
    deltalake.write_deltalake(str(folder), rows, mode="error" if anew else "append")


def copied_back(s, *, meanwhile: Any) -> None:
    """The table's folder as it was before `meanwhile`, as a copy of the files brings it back."""
    folder = lake_folder(s) / "orders"
    kept = folder.parent.parent / "copy"
    shutil.copytree(folder, kept)
    meanwhile()
    shutil.rmtree(folder)
    shutil.move(kept, folder)


NEVER = [{"type": "row_count", "max": 0, "level": "warn"}]
NO_COLUMN = [{"type": "not_null", "column": "gone", "level": "warn"}]


# How the newest version came to be, and what is known of its rows: whether the write that made it
# tested them by the contract that the table has now, and the rules that they broke then. The one
# place that says `tested`; what the page makes of it is in console/tests/trust.test.ts.
@pytest.mark.parametrize(
    ("steps", "tested", "broken"),
    [
        ([put], False, None),
        ([put, lambda s: write(s, "sales.orders", orders(2), mode="overwrite")], True, None),
        ([put, lambda s: write(s, "sales.orders", with_ids(8, 9), mode="append")], True, None),
        ([lambda s: write(s, "sales.orders", orders(2), mode="overwrite"), put], False, None),
        (
            [
                put,
                lambda s: write(s, "sales.orders", orders(2), mode="overwrite"),
                lambda s: s.dispatch("dataset.annotate", table="sales.orders", note="No change."),
            ],
            True,
            None,
        ),
        ([put, lambda s: write(s, "sales.orders", orders(2), mode="overwrite"), put], False, None),
        (
            [
                put,
                lambda s: write(s, "sales.orders", orders(2), mode="overwrite"),
                lambda s: outside(s, orders(2)),
            ],
            False,
            None,
        ),
        (
            [
                put,
                lambda s: write(s, "sales.orders", orders(2), mode="overwrite"),
                lambda s: outside(s, orders(2), anew=True),
            ],
            False,
            None,
        ),
        # versions that toft made before the contract, brought back in a later one's place
        (
            [
                lambda s: write(s, "sales.orders", orders(2), mode="append"),
                lambda s: copied_back(
                    s,
                    meanwhile=lambda: (
                        ok(s.dispatch("dataset.drop", table="sales.orders")),
                        ok(write(s, "sales.orders", orders(1))),
                        put(s),
                    ),
                ),
            ],
            False,
            None,
        ),
        (
            [
                lambda s: put(s, [*UNIQUE, *NEVER, *NO_COLUMN]),
                lambda s: write(s, "sales.orders", orders(2), mode="overwrite"),
            ],
            True,
            "3:- 2:1",
        ),
    ],
    ids=[
        "set after the rows",
        "an overwrite",
        "an append",
        "a write, then set",
        "a note since",
        "set again",
        "another program added",
        "another program made it anew",
        "older versions brought back",
        "warn rules broken and not run",
    ],
)  # fmt: skip
def test_whether_a_write_tested_the_rows_by_the_contract_is_said_only_where_it_is_known(
    t, steps, tested, broken
):
    for step in steps:
        done = step(t)
        assert done is None or done.ok, done.errors
    said = promised(t)
    assert (said["tested"], said["broken"]) == (tested, broken)


def test_how_rules_went_fits_in_run_history_and_says_first_which_could_not_run():
    def verdict(violations: int, detail: str | None = None) -> Verdict:
        passed = not violations and detail is None
        return Verdict("x", "sql", "SECRET", RuleLevel.WARN, passed, violations, [], detail)

    assert broken([]) is None is broken([verdict(0)])
    assert broken([verdict(0), verdict(6), verdict(0, UNABLE)]) == "3:- 2:6"
    said = broken([*[verdict(10**9)] * 40, verdict(0, UNABLE)])
    assert said.startswith("41:- 1:1000000000 ") and said.endswith(" +")
    assert 180 < len(said) <= HISTORY_TEXT_MAX


def test_a_check_is_of_one_version_though_its_number_comes_again(t):
    put(t)
    before = promised(t)["checked_as"]
    assert ok(t.dispatch("dataset.check", table="sales.orders")).report["checked_as"] == before
    outside(t, orders(2), anew=True)
    assert fact(t)["version"] == 0 and promised(t)["checked_as"] != before
    now = promised(t)["checked_as"]
    assert ok(t.dispatch("dataset.check", table="sales.orders")).report["checked_as"] == now
    summary = ok(t.dispatch("dataset.stats", table="sales.orders")).report
    assert summary["version_id"] == fact(t)["version_id"] and summary["version"] == 0


def test_a_backup_of_the_files_keeps_what_a_check_was_of(t):
    put(t)
    before = promised(t)
    copied_back(t, meanwhile=lambda: outside(t, orders(1), anew=True))
    assert promised(t) == before


OLD = {"rules": [{**UNIQUE[0], "level": "error"}], "lakes": {}}


def stored_by_an_older_toft(kept: Any = OLD, at: str = "2020-01-01T00:00:00+00:00") -> None:
    with dataset_catalog() as cat:
        cat.execute("UPDATE entries SET rules_json = ?, updated_at = ?", (json.dumps(kept), at))


def test_a_contract_of_an_older_toft_is_kept_once_a_write_or_a_check_said_so(t):
    """It has no id, and the versions before say nothing of what tested them: when the second it
    was set in is the write's too, nobody can tell which came first."""
    put(t)
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    stored_by_an_older_toft()
    said = promised(t)
    assert not said["tested"]
    ok(t.dispatch("dataset.annotate", table="sales.orders", note="A note is no contract."))
    assert promised(t) == said
    assert (
        ok(t.dispatch("dataset.check", table="sales.orders")).report["checked_as"]
        == (said["checked_as"])
    )
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    assert promised(t)["tested"]
    put(t, replaces=said["id"])
    assert promised(t)["id"] != said["id"]


def test_two_contracts_of_an_older_toft_have_two_ids(t):
    put(t)
    ids = set()
    for kept in (OLD, {**OLD, "rules": NEVER}, {**OLD, "lakes": {"sales.orders": "01A"}}):
        stored_by_an_older_toft(kept)
        ids.add(promised(t)["id"])
    assert len(ids) == 3


@pytest.mark.parametrize("time", ["yesterday", None, [1], 1e30, {"a": 1}])
def test_a_commit_that_says_its_time_another_way_has_none(t, time):
    entry = lake_folder(t) / "orders" / "_delta_log" / f"{0:020}.json"
    lines = [json.loads(line) for line in entry.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        if "commitInfo" in line:
            line["commitInfo"]["timestamp"] = time
    entry.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    shown = ok(t.read("dataset.show", table="sales.orders")).report
    assert (shown["at"], shown["rows"]) == (None, 2) and fact(t)["at"] is None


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
