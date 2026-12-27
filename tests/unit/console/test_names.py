"""The names of the lakes' tables and their columns, as a SQL box offers them while somebody types
(ticket 125): all in one answer, of the level alone, and nothing of it is a run."""

from __future__ import annotations

import time
from typing import Any

import deltalake
import pyarrow as pa

from toft.console.columns import Known
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import Browser, FakeSession

NAMES = "/api/levels/acme/scratch/names"
COLUMNS = {
    "sales.orders": [["id", "int64"], ["Tên khách", "string"]],
    "sales.customers": [["id", "int64"], ["name", "string"]],
    "old.orders": [["gone_id", "int64"]],
}


class Lakes(dict[str, Any]):
    """What a level's reads answer: `columns` of each table, and the lake `old` is archived."""

    def __init__(self, columns: dict[str, list[list[str]]] | None = None) -> None:
        self.columns = dict(COLUMNS if columns is None else columns)
        self.marks = dict.fromkeys(self.columns, "1")
        self.at_once = 500
        super().__init__({
            "storage.list": lambda s, kind, status: {"scopes": [{"alias": "old"}]},
            "dataset.tables": lambda s: {
                "tables": [{"table": name, "artifact_id": None} for name in self.columns]
            },
            "dataset.columns": self.told,
        })  # fmt: skip

    def told(self, s: Any, tables: list[str], marks: list[str]) -> dict[str, Any]:
        said = []
        for name, mark in list(zip(tables, marks, strict=True))[: self.at_once]:
            if not self.columns[name]:
                said.append(
                    {"table": name, "mark": "", "columns": [], "problem": {"code": "DAMAGED"}}
                )
            elif mark == self.marks[name]:
                said.append({"table": name, "mark": mark, "same": True})
            else:
                its = {"columns": self.columns[name], "problem": None}
                said.append({"table": name, "mark": self.marks[name], **its})
        return {"tables": said, "left": tables[len(said) :]}


def names(up: Any, mark: str = "") -> dict[str, Any]:
    said = up.browser.get(f"{NAMES}?mark={mark}" if mark else NAMES)
    assert said.status == 200, said.text
    return said.json()


def test_each_table_that_a_statement_can_name_has_its_columns(start):
    said = names(start(Lakes()))
    assert said["tables"] == [
        {"lake": "sales", "name": "customers", "columns": COLUMNS["sales.customers"]},
        {"lake": "sales", "name": "orders", "columns": COLUMNS["sales.orders"]},
    ]  # and none of an archived lake, which no statement reads
    assert (said["left"], said["lost"], said["over"]) == (0, 0, 0)


def test_what_the_page_has_already_is_not_sent_again(start, monkeypatch):
    monkeypatch.setattr("toft.console.columns.AGAIN_S", 0)
    monkeypatch.setattr("toft.console.columns.SHARE", 0)
    lakes = Lakes()
    up = start(lakes)
    mark = names(up)["mark"]
    again = names(up, mark)
    assert "tables" not in again and (again["same"], again["mark"]) == (True, mark)
    lakes.marks["sales.orders"] = "2"  # written, and its columns are what they were
    assert names(up, mark)["same"]
    lakes.columns["old.orders"], lakes.marks["old.orders"] = [["other", "int64"]], "2"
    assert names(up, mark)["same"]  # nobody is told of an archived one
    lakes.columns["sales.orders"], lakes.marks["sales.orders"] = [["id", "string"]], "3"
    said = names(up, mark)
    assert said["mark"] != mark
    assert said["tables"][1]["columns"] == [["id", "string"]]


def test_while_they_are_read_it_has_the_names_once_and_the_columns_once_at_the_end(start):
    lakes = Lakes(COLUMNS | {"sales.returns": [["id", "int64"]]})
    lakes.at_once = 1
    up = start(lakes)
    first = names(up)
    assert first["left"] == 3
    assert [one["name"] for one in first["tables"]] == ["customers", "orders", "returns"]
    assert [one["columns"] for one in first["tables"]] == [[], [], []]
    second = names(up, first["mark"])
    assert (second["left"], second["same"], "tables" in second) == (2, True, False)
    assert names(up, first["mark"])["left"] == 1
    last = names(up, first["mark"])
    assert (last["left"], "same" in last) == (0, False)
    assert [len(one["columns"]) for one in last["tables"]] == [2, 2, 1]


def test_a_look_that_finds_nothing_new_sends_nothing_however_many_parts_it_has(start, monkeypatch):
    monkeypatch.setattr("toft.console.columns.AGAIN_S", 0)
    monkeypatch.setattr("toft.console.columns.SHARE", 0)
    lakes = Lakes()
    up = start(lakes)
    mark = names(up)["mark"]
    lakes.at_once = 1
    said = [names(up, mark) for _ in range(6)]
    assert [one["left"] for one in said] == [2, 1, 0] * 2
    assert all(one["same"] and one["mark"] == mark for one in said)
    lakes.columns["sales.orders"], lakes.marks["sales.orders"] = [["id", "string"]], "2"
    said = [names(up, mark) for _ in range(3)]
    assert said[-1]["tables"][1]["columns"] == [["id", "string"]]


def test_while_another_page_has_them_listed_nothing_is_said_of_them(start, monkeypatch):
    known = Known(left=None)
    monkeypatch.setattr("toft.console.columns.Columns.look", lambda *_: known)
    said = names(start(Lakes()))
    assert (said["left"], "tables" in said, "same" in said) == (None, False, False)


def test_an_archived_lake_hides_no_other_that_begins_as_it_does(start):
    columns = {"old.orders": [["a", "int64"]], "old_eu.orders": [["b", "int64"]]}
    assert [one["lake"] for one in names(start(Lakes(columns)))["tables"]] == ["old_eu"]


def test_a_table_that_can_not_be_read_or_has_no_room_is_named_without_columns(start, monkeypatch):
    said = names(start(Lakes(COLUMNS | {"sales.bad": []})))
    assert said["lost"] == 1
    assert said["tables"][0] == {"lake": "sales", "name": "bad", "columns": []}
    monkeypatch.setattr("toft.console.columns.NAMES", 1)
    said = names(start(Lakes()))
    assert (said["over"], said["lost"]) == (2, 0)  # the archived one counts for nothing
    assert [one["columns"] for one in said["tables"]] == [[], []]


def test_a_level_with_no_lakes_has_none(start):
    said = names(start(Lakes({})))
    assert (said["tables"], said["left"]) == ([], 0)


def test_it_only_reads_in_a_reader_of_its_own_and_asks_for_nothing_of_personal(start):
    readers: list[FakeSession] = []

    def reader(level: str) -> FakeSession:
        readers.append(FakeSession(level, Lakes()))
        return readers[-1]

    up = start(Lakes(), open_reader=reader)
    names(up)
    assert {session.level for session in readers} == {"acme"}
    calls = [call for session in readers for call in session.calls]
    assert {how for how, _, _ in calls} == {"read"}
    assert [operation for _, operation, _ in calls] == [
        "dataset.tables", "dataset.columns", "storage.list",
    ]  # fmt: skip


def test_two_thousand_tables_are_answered_in_under_a_tenth_of_a_second(start):
    """Once they are known: the first look of all is the Lakes page's or the search's too."""
    columns = [[f"a_column_{n}", "decimal(18,2)"] for n in range(40)]
    up = start(Lakes({f"sales.table_{n}": columns for n in range(2000)}))
    while names(up)["left"]:
        pass
    mark = names(up)["mark"]
    took = []
    for _ in range(5):
        began = time.perf_counter()
        assert names(up, mark)["same"]
        took.append(time.perf_counter() - began)
    assert min(took) < 0.1


def runs(level: str) -> int:
    with Session(level, record=False, runs=False) as s:
        return len(s.dispatch("runs.list", all=True, limit=1000).report["runs"])


def test_over_real_lakes_no_run_is_made_and_no_other_level_is_named(real: Browser):
    for level, column in (("acme", "quokka_id"), ("beta", "secret_id"), ("personal", "own_id")):
        with Session(level) as s:
            for lake in ("sales", "old"):
                s.dispatch("storage.create", scope=lake, kind="lake").raise_for_error()
                path = toft_home() / "tenants" / level / "files" / lake / "orders"
                deltalake.write_deltalake(str(path), pa.table({column: [1]}))
            s.dispatch("storage.mark", scope="old", status="archived").raise_for_error()
    before = runs("acme")
    said = real.get(NAMES).json()
    assert runs("acme") == before
    assert [(one["lake"], one["name"]) for one in said["tables"]] == [("sales", "orders")]
    assert [name for name, _ in said["tables"][0]["columns"]] == ["quokka_id"]
