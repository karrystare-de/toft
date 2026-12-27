"""What the console keeps of the columns of the lakes' tables (`toft.console.columns`): it looks a
moment at a time at what is another than it knows, and finds a table by a column's name."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from toft.console import columns as columns_module
from toft.console.columns import Columns, Known, Sought


class Lakes:
    """Reads as a level answers them: `tables` with their columns, `at_once` of them a call."""

    def __init__(self, tables: dict[str, list[str]], at_once: int = 500) -> None:
        self.tables, self.at_once = tables, at_once
        self.unnamed: set[str] = set()  # those that no artifact names
        self.marks = dict.fromkeys(tables, "1")
        self.asked: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, operation: str, **params: Any) -> dict[str, Any]:
        self.asked.append((operation, params))
        if operation == "dataset.tables":
            ids = {name: f"id of {name}" for name in self.tables if name not in self.unnamed}
            rows = [{"table": name, "artifact_id": ids.get(name)} for name in self.tables]
            return {"tables": rows}
        told = []
        for name, mark in list(zip(params["tables"], params["marks"], strict=True))[: self.at_once]:
            told.append(self._told(name, mark))
        return {"tables": told, "left": params["tables"][len(told) :]}

    def _told(self, name: str, mark: str) -> dict[str, Any]:
        if name not in self.tables or not self.tables[name]:
            return {"table": name, "mark": "", "columns": [], "problem": {"code": "GONE"}}
        if mark == self.marks[name]:
            return {"table": name, "mark": mark, "same": True}
        columns = [[one, "int64"] for one in self.tables[name]]
        return {"table": name, "mark": self.marks[name], "columns": columns, "problem": None}


@pytest.fixture(autouse=True)
def always(monkeypatch) -> None:
    """Each look is an old one at once."""
    monkeypatch.setattr(columns_module, "OLDEST_S", 0)


SALES = {
    "sales.orders": ["id", "customer_id", "amount"],
    "sales.customers": ["id", "name"],
    "sales.visits": ["day", "customer", "old_customer_id"],
}


def sought(text: str) -> Sought:
    of, _, name = text.rpartition(".")
    return Sought(name, of)


def found(known: Columns, *words: str, level: str = "acme") -> dict[str, list[str]]:
    hits = known.find([level], [sought(word) for word in words])
    return {one.table.name: [name for name, _ in one.columns] for one in hits}


def test_a_table_is_found_by_a_column_and_not_by_its_name_alone():
    known = Columns()
    said = known.look("acme", Lakes(SALES))
    assert (said.left, said.lost) == (0, 0) and said.at
    assert found(known, "customer") == {
        "sales.visits": ["customer", "old_customer_id"],  # called just so
        "sales.orders": ["customer_id"],
    }
    assert found(known, "customer", "id") == {
        "sales.orders": ["customer_id", "id"],
        "sales.visits": ["old_customer_id", "customer"],
        "sales.customers": ["id"],  # its name has the other word
    }
    assert found(known, "orders", "amount") == {"sales.orders": ["amount"]}
    assert found(known, "customers") == {} and found(known, "customer", "zzyzx") == {}
    assert found(known) == {} and found(known, "customer", level="beta") == {}
    (one, _) = known.find(["acme"], [Sought("customer")])
    assert (one.table.artifact_id, one.columns[0]) == ("id of sales.visits", ("customer", "int64"))


def test_a_table_without_an_artifact_is_found_by_its_name_alone_before_what_has_such_a_column():
    """Nothing else knows it by its name; one with an artifact is found by that."""
    known = Columns()
    lakes = Lakes({**SALES, "sales.odd": [], "raw.visitors": ["customers", "id"]})
    lakes.unnamed = {"sales.customers", "sales.odd"}
    known.look("acme", lakes)
    assert found(known, "customers") == {"sales.customers": [], "raw.visitors": ["customers"]}
    in_that_lake = found(known, "sales.cust")
    assert list(in_that_lake) == ["sales.customers", "sales.orders", "sales.visits"]
    assert found(known, "cust", "sales") == {
        "sales.customers": [], "sales.orders": ["customer_id"],
        "sales.visits": ["customer", "old_customer_id"],
    }  # fmt: skip
    assert found(known, "odd") == {"sales.odd": []}  # which can not be looked into
    assert found(known, "orders") == {} and found(known, "sales.customers", "zzyzx") == {}


def test_what_stands_before_a_dot_is_the_table_or_an_alias_of_it():
    """`o` of `o.customer_id` is a letter of many names, and says nothing of any."""
    known = Columns()
    known.look("acme", Lakes({**SALES, "raw.t": ["customer_id"], "raw.owners": ["id", "note"]}))
    both = {"raw.t": ["customer_id"], "sales.orders": ["customer_id"]}
    for alias in ("o", "x", "or", "cl", "ranked"):  # and `old_customer_id` is not what was copied
        assert found(known, f"{alias}.customer_id") == both, alias
    assert found(known, "t.customer_id") == {"raw.t": ["customer_id"]}  # the only one called so
    assert found(known, "orders.customer_id") == {"sales.orders": ["customer_id"]}
    assert found(known, "sales.orders.customer") == {"sales.orders": ["customer_id"]}
    assert found(known, "visits.customer") == {"sales.visits": ["customer", "old_customer_id"]}
    assert found(known, "www.example.customer") == {}  # no alias has a dot
    assert found(known, "o.customer_id", "amount") == {"sales.orders": ["customer_id", "amount"]}


def test_a_table_that_is_called_so_in_one_level_leaves_out_what_only_has_the_column_in_the_other():
    known = Columns()
    known.look("acme", Lakes({"sales.visits": ["customer_id"]}))
    known.look("personal", Lakes({"mine.orders": ["customer_id"], "mine.visits": ["customer_id"]}))

    def names(text: str) -> list[tuple[str, str]]:
        hits = known.find(["acme", "personal"], [sought(text)])
        return [(one.level, one.table.name) for one in hits]

    assert names("orders.customer_id") == [("personal", "mine.orders")]
    assert names("customer_id")[0] == ("acme", "sales.visits") and len(names("o.customer_id")) == 3


def test_a_condition_finds_the_tables_that_hold_the_most_of_its_names():
    known = Columns()
    tables = {"sales.stores": ["id", "region"], "sales.old": ["id"], "sales.days": ["day"]}
    known.look("acme", Lakes({**SALES, **tables}))

    def names(*text: str) -> list[str]:
        hits = known.find(["acme"], [sought(word) for word in text], is_condition=True)
        return [one.table.name for one in hits]

    assert names("customer_id") == ["sales.orders", "sales.visits"]
    assert names("customer_id", "amount") == ["sales.orders"]  # it has both
    assert names("region", "amount") == ["sales.orders", "sales.stores"]  # no table has both
    # what stands before a dot parts them: a join is of two tables
    assert names("o.customer_id", "o.amount", "s.region") == ["sales.orders", "sales.stores"]
    assert names("orders.amount", "stores.id") == ["sales.orders", "sales.stores"]
    assert names("zzyzx") == [] and names() == []


def test_it_says_which_words_it_found_in_the_name_and_which_in_the_columns():
    known, lakes = Columns(), Lakes(dict(SALES))
    lakes.unnamed = {"sales.orders"}
    known.look("acme", lakes)

    def marks(*words: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        (one,) = known.find(["acme"], [sought(word) for word in words])
        return one.in_name, one.in_columns

    assert marks("o.amount") == ((), ("amount",))
    assert marks("orders.amount") == (("orders",), ("amount",))
    assert marks("orders", "amount") == (("orders",), ("amount",))
    assert marks("sales.orders") == (("sales.orders",), ())


def test_a_look_goes_on_where_the_last_one_stopped():
    known, lakes = Columns(), Lakes(SALES, at_once=1)
    said = known.look("acme", lakes)
    assert (said.left, said.at) == (2, None)
    assert found(known, "customer") == {"sales.orders": ["customer_id"]}
    assert known.look("acme", lakes).left == 1
    last = known.look("acme", lakes)
    assert last.left == 0 and last.at is not None
    assert [operation for operation, _ in lakes.asked].count("dataset.tables") == 1


def test_what_is_known_shows_while_it_is_looked_at_again():
    known, lakes = Columns(), Lakes(dict(SALES))
    first = known.look("acme", lakes)
    lakes.tables["sales.orders"] = ["id", "client_id"]
    lakes.marks["sales.orders"] = "2"
    del lakes.tables["sales.visits"]
    lakes.at_once = 0
    said = known.look("acme", lakes)
    assert (said.left, said.at) == (2, first.at)  # of the last whole look
    assert found(known, "customer") == {"sales.orders": ["customer_id"]}  # the one that went is not
    lakes.at_once = 500
    assert known.look("acme", lakes).left == 0
    assert found(known, "customer") == {}
    assert found(known, "client") == {"sales.orders": ["client_id"]}
    assert lakes.asked[-1][1]["marks"] == ["1", "1"]  # each with the mark that it had


@dataclass
class Clock:
    """The time that `toft.console.columns` goes by; a table that is looked at takes `a_table`."""

    now: float = 1000.0
    a_table: float = 0.0

    def monotonic(self) -> float:
        return self.now

    def of(self, lakes: Lakes) -> Callable[..., dict[str, Any]]:
        def read(operation: str, **params: Any) -> dict[str, Any]:
            self.now += self.a_table * len(params.get("tables", ()))
            return lakes(operation, **params)

        return read


@pytest.mark.parametrize(
    ("a_table", "after"),
    [(0.0, 2), (0.03, 2), (0.5, 15), (50, 30)],  # what the look at three tables takes, ten times
)
def test_a_new_table_is_found_as_soon_as_a_look_costs_little(monkeypatch, a_table, after):
    """Who writes a table and looks for it waits for nothing when the look is cheap; where it takes
    long, it is no more than a tenth of the time that somebody asks."""
    clock = Clock()
    monkeypatch.setattr(columns_module, "OLDEST_S", 30)
    monkeypatch.setattr(columns_module, "time", clock)
    known, lakes = Columns(), Lakes(dict(SALES))
    clock.a_table = 4.0  # each is read for the first time: that says nothing of the next look
    known.look("acme", clock.of(lakes))
    clock.now += 2
    clock.a_table = a_table
    known.look("acme", clock.of(lakes))
    began = clock.now
    lakes.tables["sales.late"], lakes.marks["sales.late"] = ["customer"], "1"
    clock.now = began + after - 0.01
    known.look("acme", clock.of(lakes))
    assert "sales.late" not in found(known, "customer")
    clock.now = began + after
    known.look("acme", clock.of(lakes))
    assert "sales.late" in found(known, "customer")


def test_a_look_that_is_new_enough_asks_nothing(monkeypatch):
    monkeypatch.setattr(columns_module, "OLDEST_S", 60)
    monkeypatch.setattr(columns_module, "AGAIN_S", 60)
    known, lakes = Columns(), Lakes(SALES)
    first = known.look("acme", lakes)
    asked = len(lakes.asked)
    assert known.look("acme", lakes) == first and len(lakes.asked) == asked
    known.forget("acme")
    assert found(known, "customer") == {}
    known.look("acme", lakes)
    assert len(lakes.asked) == 2 * asked


def test_a_table_that_can_not_be_looked_into_is_counted_and_asked_for_again():
    known, lakes = Columns(), Lakes({**SALES, "sales.broken": []})
    assert known.look("acme", lakes).lost == 1
    lakes.tables["sales.broken"], lakes.marks["sales.broken"] = ["customer"], "1"
    assert known.look("acme", lakes).lost == 0
    assert "sales.broken" in found(known, "customer")


def test_a_level_with_no_table_is_looked_at_once_and_done():
    known, lakes = Columns(), Lakes({})
    said = known.look("acme", lakes)
    assert said.left == 0 and said.at and [one for one, _ in lakes.asked] == ["dataset.tables"]


def test_a_look_that_fails_is_told_and_the_next_one_goes_on():
    known, lakes = Columns(), Lakes(SALES)

    def failing(operation: str, **params: Any) -> dict[str, Any]:
        raise RuntimeError(operation)

    with pytest.raises(RuntimeError):
        known.look("acme", failing)
    assert known.look("acme", lakes).left == 0 and found(known, "customer")


def test_no_more_is_kept_than_there_is_room_for_and_the_rest_is_counted(monkeypatch):
    monkeypatch.setattr(columns_module, "NAMES", 5)
    known, lakes = Columns(), Lakes({**SALES, "sales.last": ["customer"]})
    said = known.look("acme", lakes)
    assert (said.left, said.lost, said.over) == (0, 0, 2)  # 3 and 2 fill it
    assert found(known, "customer") == {"sales.orders": ["customer_id"]}


def test_a_table_there_was_no_room_for_is_not_read_again_until_there_is_some(monkeypatch):
    monkeypatch.setattr(columns_module, "NAMES", 5)
    known, lakes = Columns(), Lakes(dict(SALES))
    assert known.look("acme", lakes).over == 1
    known.look("acme", lakes)
    assert lakes.asked[-1][1]["marks"] == ["1", "1", "1"]  # it is as it was
    del lakes.tables["sales.orders"]
    assert known.look("acme", lakes).over == 0
    assert list(found(known, "customer")) == ["sales.visits"]
    lakes.tables["sales.customers"], lakes.marks["sales.customers"] = ["a", "b", "c"], "2"
    assert known.look("acme", lakes).over == 1  # one that grew has none for what is new of it
    assert found(known, "name") == {} and "sales.visits" in found(known, "customer")


def test_a_level_nobody_asks_of_any_more_gives_its_room_to_the_one_that_is_looked_at(monkeypatch):
    monkeypatch.setattr(columns_module, "NAMES", 8)
    known = Columns()
    assert known.look("acme", Lakes(SALES)).over == 0
    assert known.look("beta", Lakes(SALES)).over == 3  # acme's page may be open
    assert found(known, "customer") and known.look("acme", Lakes(SALES)).over == 0
    monkeypatch.setattr(columns_module, "IDLE_S", 0)
    assert known.look("beta", Lakes(SALES)).over == 0
    assert found(known, "customer", level="beta") and found(known, "customer") == {}


def test_a_table_that_can_not_be_looked_into_is_no_table_without_room(monkeypatch):
    known = Columns()
    known.look("acme", Lakes(SALES))
    monkeypatch.setattr(columns_module, "NAMES", 5)  # as after two levels that filled it at once
    said = known.look("beta", Lakes({"sales.broken": [], "sales.last": ["customer"]}))
    assert (said.lost, said.over) == (1, 1)


def test_two_pages_that_ask_at_once_look_once():
    known, lakes = Columns(), Lakes(SALES)
    inside, go = threading.Event(), threading.Event()

    def slow(operation: str, **params: Any) -> dict[str, Any]:
        inside.set()
        assert go.wait(30)
        return lakes(operation, **params)

    first = threading.Thread(target=lambda: known.look("acme", slow))
    first.start()
    assert inside.wait(30)
    # it waits for nothing, and does not know yet how many there are: that is not none
    assert known.look("acme", lakes) == Known(left=None, lost=0, at=None) and lakes.asked == []
    go.set()
    first.join(30)
    assert found(known, "customer") and known.look("acme", lakes).left == 0


def test_a_page_that_asks_while_another_one_looks_is_told_how_far_that_is():
    known, lakes = Columns(), Lakes(SALES, at_once=1)
    assert known.look("acme", lakes).left == 2
    inside, go = threading.Event(), threading.Event()

    def slow(operation: str, **params: Any) -> dict[str, Any]:
        inside.set()
        assert go.wait(30)
        return lakes(operation, **params)

    first = threading.Thread(target=lambda: known.look("acme", slow))
    first.start()
    assert inside.wait(30)
    assert [known.look("acme", lakes).left for _ in range(3)] == [2, 2, 2]
    go.set()
    first.join(30)
    assert known.look("acme", lakes).left == 0


def test_marks_and_case_are_no_matter():
    known = Columns()
    known.look("acme", Lakes({"kho.đơn": ["Mã_Đơn", "SỐ_LƯỢNG"]}))
    assert found(known, "so_luong") == {"kho.đơn": ["SỐ_LƯỢNG"]}
    assert found(known, "don") == {"kho.đơn": ["Mã_Đơn"]}
