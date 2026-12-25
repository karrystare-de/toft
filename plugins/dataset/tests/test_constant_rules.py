"""An `expect` rule with a condition that names no column is the same for each row. Mostly a
column's name stands in it in quotes, which is a text: `"Trạng thái" != 'cancelled'` held for every
row and said nothing. A new one is refused, by `dataset.check` and as a contract is set. One that a
contract has since before means what it meant: every write goes on as it did, and `dataset.show` and
`dataset.doctor` say what is wrong with it."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import ExecutionResult, Issue

from .conftest import (
    UNIQUE,
    as_json,
    contract,
    contract_rules,
    dataset_catalog,
    error,
    history,
    lake_folder,
    ok,
    shown,
    write,
)

README = Path(__file__).parents[1] / "README.md"
SENTINEL = "ROW-SENTINEL-3c9f"
STATE = "Trạng thái"
SAYS = "a condition names no column, so it is the same for each row"
IN_QUOTES = f"\"{STATE}\" != 'cancelled'"
ROWS = pa.table(
    {
        STATE: ["open", "cancelled", None],
        'Mã "cũ"': ["a", "b", "c"],
        "status": ["open", "cancelled", "open"],
        "amount": [1, 2, 3],
    }
)


def expect(expr: str, **more: Any) -> dict[str, Any]:
    return {"type": "expect", "expr": expr, **more}


@pytest.fixture
def t(s):
    """`s` with sales.orders written."""
    ok(write(s, "sales.orders", ROWS))
    return s


def check(s: Any, table: str = "sales.orders", **params: Any) -> ExecutionResult:
    return s.dispatch("dataset.check", table=table, **params)


def in_a_file(s: Any, rules: list[dict[str, Any]]) -> dict[str, str]:
    """The params that name a rules file with `rules`."""
    made = s.dispatch("storage.create", scope="work/rules")
    assert made.ok or made.errors[0].code == "SCOPE_EXISTS", made.errors
    tables = [
        "\n".join(
            ["[[rules]]", *(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in r.items())]
        )
        for r in rules
    ]
    given = {"scope": "work/rules", "path": "orders.toml"}
    ok(s.dispatch("storage.write_file", "\n".join(tables).encode(), **given))
    return {"rules_scope": "work/rules", "rules_file": "orders.toml"}


def refused(res: ExecutionResult, place: int = 1) -> str:
    """The hint of the refusal of the rule at `place`."""
    e = error(res)
    assert (e.code, e.message) == ("INVALID_RULES", f"rule {place} (expect): {SAYS}")
    return str(e.hint)


def hint_for(s: Any, expr: str) -> str:
    """What a check and a contract both say of the rule."""
    hint = refused(check(s, rules=[expect(expr)]))
    assert refused(contract(s, rules=[expect(expr)])) == hint
    return hint


def rule_in(hint: str) -> dict[str, Any]:
    """The rule of another type that a hint shows, as `--rules` and Python take it."""
    rule, _ = json.JSONDecoder().raw_decode(hint[hint.index("{") :])
    return dict(rule)


def select_in(hint: str) -> str:
    """The SELECT of a `sql` rule that a hint shows."""
    return hint[hint.index("SELECT") :].removesuffix(".")


# -- a new rule ------------------------------------------------------------------------------------


@pytest.mark.parametrize("filed", [False, True], ids=["inline", "file"])
@pytest.mark.parametrize("call", [check, contract])
def test_a_new_rule_that_names_no_column_is_refused(t, call, filed):
    rules = [*UNIQUE, expect(IN_QUOTES, name="not cancelled", level="warn")]
    ok(contract(t, rules=UNIQUE))
    hint = refused(call(t, **(in_a_file(t, rules) if filed else {"rules": rules})), place=2)
    assert STATE in hint
    assert [r["type"] for r in contract_rules(t)] == ["unique"]  # the contract is as it was


def test_a_check_is_refused_before_a_runtime_starts(main):
    """`main` can start none: a check that needs one is FEATURE_MISSING."""
    ok(write(main, "sales.orders", ROWS))
    assert error(check(main, rules=UNIQUE)).code == "FEATURE_MISSING"
    assert STATE in refused(check(main, rules=[expect(IN_QUOTES)]))


def test_a_name_an_expression_can_t_write_goes_in_a_rule_of_another_type(t):
    """The hint's rules run as they stand: a lake table's column has no other name in a rule."""
    hint = hint_for(t, IN_QUOTES)
    assert hint.startswith("In quotes it is a text, and an expression can't write that name.")
    assert all(kind in hint for kind in ("not_null", "unique", "range"))
    accepted, select = rule_in(hint), select_in(hint)
    assert (accepted["type"], accepted["column"]) == ("accepted_values", STATE)
    assert f'"{STATE}"' in select
    ok(check(t, rules=[{**accepted, "values": ["open", "cancelled"]}]))
    failed = check(t, rules=[{"type": "sql", "sql": select}])
    assert error(failed).code == "RULE_FAILED"
    assert failed.report["verdicts"][0]["sample"][0][STATE] == "cancelled"
    ok(contract(t, rules=[{**accepted, "values": ["open", "cancelled"]}]))


def test_a_name_with_a_quote_in_it_is_written_so_that_the_rules_run(t):
    hint = hint_for(t, "'Mã \"cũ\"' == 'a'")
    assert rule_in(hint)["column"] == 'Mã "cũ"'
    ok(check(t, rules=[{**rule_in(hint), "values": ["a", "b", "c"]}]))
    ok(check(t, rules=[{"type": "sql", "sql": select_in(hint)}]))


def test_a_name_an_expression_can_write_is_written_without_quotes(t):
    for expr in ("\"status\" == 'open'", "'STATUS' != 'open'", 'is_null("status")'):
        assert hint_for(t, expr) == "In quotes it is a text: write status without quotes."
    assert hint_for(t, '"status" == \'x\' or "amount" > 1') == (
        "In quotes each is a text: write status and amount without quotes."
    )


def test_a_sql_rule_is_for_a_condition_of_two_columns(t):
    hint = hint_for(t, f'"status" == "{STATE}"')
    assert hint.startswith("In quotes each is a text, and an expression can't write Trạng thái.")
    ok(check(t, rules=[{"type": "sql", "sql": f'SELECT * FROM data WHERE "{STATE}" <> status'}]))


def test_a_name_with_another_accent_is_asked_about(t):
    """A heading with one wrong accent is a text that no column is called as."""
    hint = hint_for(t, "\"Trạng thai\" == 'open'")
    assert hint.startswith(f"Did you mean `{STATE}`? In quotes it is a text, and")
    assert rule_in(hint)["column"] == STATE
    assert hint_for(t, "\"statu\" == 'open'") == (
        "Did you mean `status`? In quotes it is a text: write status without quotes."
    )


def test_the_readme_s_rules_for_such_a_column_do_what_it_says(s):
    text = README.read_text(encoding="utf-8")
    (block,) = [b for b in re.findall(r"```toml\n(.*?)```", text, re.DOTALL) if STATE in b]
    ok(s.dispatch("storage.create", scope="work/rules"))
    ok(s.dispatch("storage.write_file", block.encode(), scope="work/rules", path="r.toml"))
    filed = {"rules_scope": "work/rules", "rules_file": "r.toml"}
    sold = pa.table({STATE: ["open", "paid", None], "Giá bán": [5, 1, 2]})
    ok(write(s, "sales.orders", sold))
    ok(contract(s, **filed))
    ok(write(s, "sales.orders", sold))  # the null passes both, as the README says
    worse = pa.table({STATE: ["open", "cancelled"], "Giá bán": [5, 1]})
    e = error(write(s, "sales.orders", worse, mode="overwrite"))
    assert e.code == "CONTRACT_FAILED"
    assert "rule 1 (accepted_values): 1 violation; rule 2 (sql): 1 violation" in e.message


@pytest.mark.parametrize(
    "expr",
    [
        "1 == 1",
        "1",
        "'a' == 'b'",
        "amount > 0 and 'a' == 'b'",
        "amount > 0 or 1",
        "case(1, amount, 0) > 0",
    ],
)
def test_so_is_one_of_constants_that_no_column_is_called_as(t, expr):
    hint = hint_for(t, expr)
    assert hint.startswith("Name a column of the table, without quotes, such as status == 'open'.")
    assert f'The columns are {STATE}, Mã "cũ", status, amount.' in hint
    assert rule_in(hint)["column"] == STATE  # a name of the table's own that needs another rule


def test_a_table_whose_names_can_all_be_written_needs_no_rule_of_another_type(s):
    ok(write(s, "sales.orders", pa.table({"id": [1]})))
    assert hint_for(s, "1 == 1") == (
        "Name a column of the table, without quotes, such as status == 'open'. The columns are id."
    )


def test_a_text_beside_a_column_stays_a_value(t):
    """A value may be called as a column is, and toft can't tell."""
    rules = [expect("status != 'amount'"), expect("status == 'open' or amount > 1")]
    ok(check(t, rules=rules))
    ok(contract(t, rules=rules))
    ok(write(t, "sales.orders", ROWS))


def test_the_columns_are_those_of_the_version_that_is_checked(t):
    ok(write(t, "sales.orders", pa.table({"state": ["open"]}), mode="overwrite"))
    of = [expect("\"state\" == 'open'")]
    assert "write state without" in refused(check(t, rules=of))
    old = refused(check(t, "sales.orders@0", rules=[expect("\"status\" == 'open'")]))
    assert "write status without" in old


def test_a_table_that_can_t_be_read_takes_a_contract_and_no_such_rule(t):
    """Setting a contract opens no table; only the hint of a refusal needs its columns."""
    (log,) = (lake_folder(t) / "orders" / "_delta_log").glob("*.json")
    log.write_text("no log", encoding="utf-8")
    ok(contract(t, rules=UNIQUE))
    hint = refused(contract(t, rules=[expect(IN_QUOTES)]))
    assert hint.startswith("Name a column of the table, without quotes, such as status == 'open'.")
    assert rule_in(hint)["column"] == "Unit price"
    assert error(check(t, rules=UNIQUE)).code == "TABLE_UNREADABLE"


def test_no_value_of_a_rule_is_repeated(t):
    for call in (check, contract):
        res = call(
            t, rules=[expect(f"'{SENTINEL}' == 'open'"), expect(f"\"{STATE}\" == '{SENTINEL}'")]
        )
        refused(res)
        assert SENTINEL not in as_json(res)
        assert SENTINEL not in as_json(call(t, rules=[expect(f"\"{STATE}\" == '{SENTINEL}'")]))
    assert SENTINEL not in history(t)


# -- one that a contract has since before ----------------------------------------------------------


def stored(s: Any, *exprs: str, table: str = "sales.orders") -> None:
    """Give the table a contract that an older toft took: `exprs`, after a rule on its rows."""
    ok(contract(s, table, rules=[expect(f"amount > {n}") for n in range(-len(exprs), 1)]))
    with dataset_catalog() as cat:
        (row,) = cat.query("SELECT rules_json FROM entries WHERE folder = ?", (table[6:],))
        kept = json.loads(row["rules_json"])
        for rule, expr in zip(kept["rules"][1:], exprs, strict=True):
            rule["expr"] = expr
        text = json.dumps(kept)
        cat.execute("UPDATE entries SET rules_json = ? WHERE folder = ?", (text, table[6:]))


def warned(res: ExecutionResult, code: str = "CONTRACT_RULE_CONSTANT") -> Issue:
    (w,) = ok(res).warnings
    assert w.code == code and w.hint
    return w


def test_a_stored_rule_means_what_it_meant(t):
    """`!=` holds for every row and `==` for none: a write goes through or is refused, as before."""
    stored(t, IN_QUOTES)
    ok(write(t, "sales.orders", ROWS))
    assert error(
        write(t, "sales.orders", ROWS.slice(0, 1).set_column(3, "amount", [[-9]]))
    ).code == ("CONTRACT_FAILED")
    checked = ok(check(t))
    assert [v["passed"] for v in checked.report["verdicts"]] == [True, True]
    stored(t, f"\"{STATE}\" == 'open'")
    assert error(write(t, "sales.orders", ROWS)).code == "CONTRACT_FAILED"
    assert [v["passed"] for v in check(t).report["verdicts"]] == [True, False]


def test_show_says_which_of_a_contract_s_rules_say_nothing_and_what_to_write(t):
    assert ok(t.dispatch("dataset.show", table="sales.orders")).warnings == ()
    stored(t, IN_QUOTES)
    w = warned(t.dispatch("dataset.show", table="sales.orders"))
    assert w.message == f"rule 2 (expect) of sales.orders's contract: {SAYS}"
    assert w.hint.startswith("In quotes it is a text, and an expression can't write that name.")
    assert rule_in(w.hint)["column"] == STATE
    assert "Then set the contract again: toft dataset contract sales.orders" in w.hint
    assert [r["expr"] for r in contract_rules(t)] == ["amount > -1", IN_QUOTES]
    stored(t, "\"status\" == 'open'", "1 == 1", "amount > 0")
    w = warned(t.dispatch("dataset.show", table="sales.orders"))
    assert w.message == f"rules 2 and 3 (expect) of sales.orders's contract: {SAYS}"
    assert "write status without quotes" in w.hint


def test_the_doctor_finds_them_in_every_table_and_opens_none(t):
    ok(write(t, "sales.bills", ROWS))
    ok(contract(t, "sales.bills", rules=UNIQUE_AMOUNT))
    assert ok(t.dispatch("dataset.doctor")).warnings == ()
    stored(t, IN_QUOTES, f"'{SENTINEL}' == 'open'")
    (log,) = (lake_folder(t) / "orders" / "_delta_log").glob("*.json")
    log.write_text("no log", encoding="utf-8")
    res = t.dispatch("dataset.doctor")
    w = warned(res)
    assert w.message == f"rules 2 and 3 (expect) of sales.orders's contract: {SAYS}"
    assert "toft dataset show sales.orders" in w.hint and "--repair" not in w.hint
    assert SENTINEL not in as_json(res)
    repaired = ok(t.dispatch("dataset.doctor", repair=True))
    assert [w.code for w in repaired.warnings] == ["CONTRACT_RULE_CONSTANT"]
    assert repaired.report["repaired"] == []


UNIQUE_AMOUNT = [{"type": "unique", "columns": ["amount"]}]


def test_a_contract_the_table_had_is_put_back_as_it_was(t):
    """What Undo does, in the console: the rules are not new, though no new contract may have
    them. That goes for a number whose digits a new rule may not have, too."""
    stored(t, IN_QUOTES, "amount < 0.33333333333333333333")
    had = shown(t)["contract"]["rules"]
    ok(contract(t, clear=True))
    refused(contract(t, rules=had[:2]), place=2)
    ok(contract(t, rules=had, put_back=True))
    assert contract_rules(t) == had
    filed = in_a_file(t, had)
    assert error(contract(t, **filed)).code == "EXPRESSION_INVALID"
    ok(contract(t, **filed, put_back=True))
    assert contract_rules(t) == had
    e = error(contract(t, rules=[expect("evil(amount) > 1")], put_back=True))
    assert e.code == "EXPRESSION_INVALID"  # it was never one a contract had


def test_a_dropped_table_comes_back_with_its_contract(t):
    stored(t, IN_QUOTES)
    had = contract_rules(t)
    trash = ok(t.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    ok(t.dispatch("dataset.restore", trash_id=trash))
    assert contract_rules(t) == had
    ok(write(t, "sales.orders", ROWS))
