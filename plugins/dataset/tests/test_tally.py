"""What a level's lakes come to in the global view: how many tables, and how large they were as each
day ended, by their logs alone."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import deltalake
import pyarrow.parquet as pq
import pytest

from toft.testing import folder_link, ok, tally_of
from toft_dataset import refs
from toft_dataset.types.delta.sizes import sizes_at

from .conftest import drop, lake_folder, orders, write

DAYS = ("2026-12-10", "2026-12-12")


def at(day: int, hour: int = 12) -> datetime:
    """A moment in December 2026, by this computer's clock."""
    return datetime(2026, 12, day, hour).astimezone()


def told(s, days: tuple[str, str] = DAYS) -> Any:
    return tally_of(s, "dataset", *days, sizes=True)["daily"]


def entry(table: Path, version: int) -> Path:
    return table / "_delta_log" / f"{version:020}.json"


def committed(table: Path, version: int, when: datetime) -> None:
    """The table's version was committed then, by its own entry and by the file."""
    path = entry(table, version)
    lines = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    for line in lines:
        if "commitInfo" in line:
            line["commitInfo"]["timestamp"] = int(when.timestamp() * 1000)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), "utf-8")
    os.utime(path, (when.timestamp(), when.timestamp()))


def size_now(table: Path) -> int:
    """The bytes of the files of the table's version, as deltalake tells them."""
    actions = deltalake.DeltaTable(table).get_add_actions(flatten=True)
    return sum(actions.column("size_bytes").to_pylist())


@pytest.fixture
def table(t) -> Path:
    """The folder of sales.orders, made on 9 December, with rows added on the 11th at noon."""
    folder = lake_folder(t) / "orders"
    committed(folder, 0, at(9))
    ok(write(t, "sales.orders", orders(50), mode="append"))
    committed(folder, 1, at(11))
    return folder


def test_a_level_with_no_lake_has_no_table(s):
    ok(s.dispatch("storage.trash", scope="work/sales"))
    found = tally_of(s, "dataset", *DAYS, sizes=True)
    assert found["held"] == {"lake_tables": 0}
    assert found["daily"] == {"lake_size": [0, 0, 0], "lake_growth": [0, 0, 0]}


@pytest.mark.parametrize("sizes", [False, True])
def test_a_lake_whose_folder_is_not_there_is_not_known_and_never_empty(t, table, sizes):
    lake_folder(t).rename(lake_folder(t).with_name("elsewhere"))
    found = tally_of(t, "dataset", *DAYS, sizes=sizes)
    none = {"lake_size": [None] * 3, "lake_growth": [None] * 3}
    assert found["held"] == {"lake_tables": None} and found["daily"] == (none if sizes else {})
    assert found["unread"] == "LAKE_FOLDER_MISSING"


def test_a_folder_that_can_t_be_looked_into_may_be_a_table(t, table, monkeypatch):
    ok(write(t, "sales.other", orders(3)))
    look = refs._plainly_a_table

    def refused(folder: Any) -> bool | None:
        if folder.name == "other":
            raise PermissionError(13, "zanzibar")
        return look(folder)

    monkeypatch.setattr(refs, "_plainly_a_table", refused)
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["held"] == {"lake_tables": None} and found["unread"] == "LAKE_UNREADABLE"
    assert found["daily"] == {"lake_size": [None] * 3, "lake_growth": [None] * 3}


def test_a_link_in_a_lake_is_no_table_and_hides_none(t, table, tmp_path):
    (tmp_path / "far" / "_delta_log").mkdir(parents=True)
    folder_link(
        lake_folder(t) / "linked", tmp_path / "far", "junction" if os.name == "nt" else "symlink"
    )
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["held"] == {"lake_tables": 1} and found["unread"] is None
    assert None not in found["daily"]["lake_size"]


def test_what_takes_a_look_into_each_log_is_told_when_asked_for(t):
    found = tally_of(t, "dataset", *DAYS)
    assert found["held"] == {"lake_tables": 1} and found["daily"] == {}


def test_a_day_ends_with_the_files_of_the_version_of_then(t, table):
    whole = size_now(table)
    first = sizes_at(table / "_delta_log", [at(10).timestamp()])[0]
    assert 0 < first < whole
    assert told(t) == {
        "lake_size": [first, whole, whole],
        "lake_growth": [0, whole - first, 0],
    }


def test_the_files_of_an_older_version_are_not_in_the_size(t, table):
    ok(write(t, "sales.orders", orders(2), mode="overwrite"))
    committed(table, 2, at(12))
    found = told(t)
    assert found["lake_size"][2] == size_now(table) < found["lake_size"][1]
    assert found["lake_growth"][2] < 0
    assert len(list(table.glob("*.parquet"))) > len(deltalake.DeltaTable(table).file_uris())


def test_a_log_that_was_cleaned_up_tells_of_the_days_it_still_has(t, table):
    whole = size_now(table)
    deltalake.DeltaTable(table).create_checkpoint()
    before = told(t)
    assert before["lake_size"][1:] == [whole, whole]
    entry(table, 0).unlink()
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["daily"] == {"lake_size": [None, whole, whole], "lake_growth": [None, None, 0]}
    assert found["unread"] is None  # nothing is wrong there: a log is cleaned up in time
    # its entry gone too, the version is as old as its checkpoint's file
    entry(table, 1).unlink()
    (kept,) = (table / "_delta_log").glob("*.checkpoint.parquet")
    os.utime(kept, (at(11).timestamp(), at(11).timestamp()))
    assert told(t)["lake_size"] == [None, whole, whole]


def test_what_was_done_since_a_checkpoint_is_told_from_it(t, table):
    deltalake.DeltaTable(table).create_checkpoint()
    entry(table, 0).unlink()
    ok(write(t, "sales.orders", orders(9), mode="append"))
    committed(table, 2, at(12))
    entry(table, 1).unlink()
    (kept,) = (table / "_delta_log").glob("*.checkpoint.parquet")
    os.utime(kept, (at(9).timestamp(), at(9).timestamp()))
    now = size_now(table)
    size = told(t)["lake_size"]
    assert size[0] == size[1] < size[2] == now


def commit(table: Path, version: int, *actions: dict[str, Any]) -> None:
    """A version that another program wrote, at noon on the 12th."""
    lines = [{"commitInfo": {"timestamp": int(at(12).timestamp() * 1000)}}, *actions]
    entry(table, version).write_text("".join(json.dumps(one) + "\n" for one in lines), "utf-8")


@pytest.mark.parametrize("order", [1, -1])
def test_a_file_that_a_commit_names_again_counts_once(t, table, order):
    """Each writes its lines in the order it likes: a file that is taken out and put in again, as
    when rows of it are marked as deleted, is there."""
    whole = size_now(table)
    first = json.loads(entry(table, 0).read_text("utf-8").splitlines()[-1])["add"]
    commit(table, 2, {"add": first})
    assert told(t)["lake_size"] == [first["size"], whole, whole]
    again = {"remove": {"path": first["path"]}}, {"add": {**first, "size": first["size"] + 5}}
    commit(table, 2, *again[::order])
    found = told(t)
    assert found["lake_size"][2] == whole + 5 and found["lake_growth"][2] == 5


def test_a_checkpoint_counts_when_all_its_parts_are_there(t, table):
    whole = size_now(table)
    deltalake.DeltaTable(table).create_checkpoint()
    (kept,) = (table / "_delta_log").glob("*.checkpoint.parquet")
    parts = [kept.with_name(f"{1:020}.checkpoint.{n:010}.{2:010}.parquet") for n in (1, 2)]
    rows = pq.read_table(kept)
    pq.write_table(rows.slice(0, 1), parts[0])
    pq.write_table(rows.slice(1), parts[1])
    kept.unlink()
    entry(table, 0).unlink()
    assert told(t)["lake_size"][1:] == [whole, whole]
    parts[1].unlink()  # whoever wrote it was stopped halfway
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["daily"]["lake_size"] == [None] * 3 and found["unread"] == "LAKE_UNREADABLE"


@pytest.mark.parametrize("spoil", ["half an entry", "a gap", "something else"])
def test_a_log_that_can_t_be_read_is_not_known_and_never_nothing(t, table, spoil):
    ok(write(t, "sales.orders", orders(3), mode="append"))
    if spoil == "a gap":
        entry(table, 1).unlink()
    else:
        text = entry(table, 1).read_text("utf-8")
        entry(table, 1).write_text(text[:40] if spoil == "half an entry" else "[1]\n", "utf-8")
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["daily"] == {"lake_size": [None] * 3, "lake_growth": [None] * 3}
    assert found["held"] == {"lake_tables": 1} and found["unread"] == "LAKE_UNREADABLE"


def test_one_table_that_can_t_be_told_of_leaves_the_day_unknown(t, table):
    ok(write(t, "sales.other", orders(3)))
    committed(lake_folder(t) / "other", 0, at(12))
    assert None not in told(t)["lake_size"]
    entry(lake_folder(t) / "other", 0).write_text("{", "utf-8")
    assert told(t)["lake_size"] == [None] * 3


def test_a_dropped_table_is_in_none_of_the_days(t, table):
    drop(t)
    found = tally_of(t, "dataset", *DAYS, sizes=True)
    assert found["held"] == {"lake_tables": 0} and found["daily"]["lake_size"] == [0, 0, 0]


def test_a_clock_that_was_set_back_leaves_the_versions_in_their_order(t, table):
    whole = size_now(table)
    committed(table, 1, at(8))  # older than the version before it
    assert told(t)["lake_size"] == [whole] * 3
    assert sizes_at(table / "_delta_log", [(at(9) - timedelta(hours=1)).timestamp()]) == [0]


def test_a_table_is_read_without_deltalake(t, table, monkeypatch):
    def refused(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a table was opened")

    monkeypatch.setattr(deltalake.DeltaTable, "__init__", refused)
    assert None not in told(t)["lake_size"]
