"""`dataset.newest`: the version that each of many tables is at, what tells it from any other, and
when it was committed. It looks at each table's log alone, so one bad table hides no other."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from toft.testing import folder_link, ok
from toft_dataset import facts as facts_module

from .conftest import LINK_KINDS, history, lake_folder, orders, write


def newest(s, *tables: str) -> list[dict[str, Any]]:
    return ok(s.read("dataset.newest", tables=list(tables))).report["tables"]


def entry(s, table: str, version: int) -> Path:
    return lake_folder(s) / table / "_delta_log" / f"{version:020}.json"


def test_it_tells_the_newest_version_and_an_older_one_as_show_does(t):
    ok(write(t, "sales.orders", orders(1), mode="append"))
    told, first = newest(t, "sales.orders", "sales.orders@0")
    shown = ok(t.dispatch("dataset.show", table="sales.orders")).report
    assert (told["table"], told["version"], told["problem"]) == ("sales.orders", 1, None)
    for key in ("version", "version_id"):
        assert told[key] == shown[key]
    assert datetime.fromisoformat(told["at"]) == datetime.fromisoformat(shown["at"])
    older = ok(t.dispatch("dataset.show", table="sales.orders@0")).report
    assert (first["table"], first["version"]) == ("sales.orders@0", 0)
    assert first["version_id"] == older["version_id"] != told["version_id"]


def test_a_read_says_which_version_it_read_by_the_same_id(t):
    """What a pipeline's run keeps, to tell later whether the table is still at it."""
    (told,) = newest(t, "sales.orders")
    for verb in ("fetch_one", "fetch_all"):
        read = ok(t.dispatch(f"dataset.{verb}", table="sales.orders")).report
        assert {k: read[k] for k in ("version", "version_id")} == {
            k: told[k] for k in ("version", "version_id")
        }
    ok(write(t, "sales.orders", orders(1), mode="append"))
    pinned = ok(t.dispatch("dataset.fetch_all", table="sales.orders@0")).report
    assert pinned["version_id"] == told["version_id"]


def test_a_table_made_anew_in_its_place_has_the_number_and_another_id(t):
    (before,) = newest(t, "sales.orders")
    ok(t.dispatch("dataset.drop", table="sales.orders"))
    ok(write(t, "sales.orders", orders(2)))
    (after,) = newest(t, "sales.orders")
    assert after["version"] == before["version"] == 0
    assert after["version_id"] != before["version_id"]


COMMIT = b'{"commitInfo":{"timestamp":1000}}\n'
LONG = b'{"pad":"' + b"x" * 2**20 + b'"}\n' + COMMIT


@pytest.mark.parametrize(
    ("text", "id_"), [(COMMIT, "8ba7c5436077b747"), (LONG, "26fa831e33cb84f6")]
)
def test_the_id_of_a_version_is_made_as_the_runs_that_keep_it_know_it(t, text, id_):
    """The sha256 of the entry's first MB and of its size, 16 digits of it, as `sha256sum` gives
    it. Made any other way, each pipeline that ran before would say that its inputs are newer."""
    entry(t, "orders", 0).write_bytes(text)
    (told,) = newest(t, "sales.orders")
    assert (told["version_id"], told["at"]) == (id_, "1970-01-01T00:00:01+00:00")


def test_another_entry_in_its_place_is_read_though_it_says_the_same_time(t):
    """A list that is asked for again opens only the entries that are new since."""
    path, ids = entry(t, "orders", 0), []
    for text in (COMMIT, COMMIT + b"\n"):
        path.write_bytes(text)
        os.utime(path, ns=(10**18, 10**18))
        ids.append(newest(t, "sales.orders")[0]["version_id"])
    assert ids[0] != ids[1]


def test_it_opens_no_table_and_leaves_no_run(t, monkeypatch):
    ran = history(t)

    def opened(*_: Any) -> Any:
        raise AssertionError("a table was opened")

    with monkeypatch.context() as patch:
        for name in ("open_table", "describe"):
            patch.setattr(facts_module.delta_engine(), name, opened)
        assert newest(t, "sales.orders")[0]["version"] == 0
    assert history(t) == ran


@pytest.mark.parametrize(
    ("table", "code"),
    [
        ("sales.gone", "TABLE_NOT_FOUND"),
        ("sales.orders@7", "TABLE_VERSION_NOT_FOUND"),
        ("nolake.orders", "LAKE_NOT_FOUND"),
        ("personal:mine.days", "PERSONAL_NOT_COPIED"),
        ("orders", "INVALID_NAME"),
        ("sales.orders@x", "TABLE_VERSION_INVALID"),
    ],
)
def test_one_that_can_t_be_told_says_why_and_hides_no_other(t, table, code):
    bad, good = newest(t, table, "sales.orders")
    assert (bad["table"], bad["problem"]["code"]) == (table, code)
    assert (bad["version"], bad["version_id"], bad["at"]) == (None, None, None)
    assert bad["problem"]["message"] and bad["problem"]["hint"]
    assert good["version"] == 0 and good["problem"] is None


def test_a_lake_whose_folder_is_gone_says_so_of_its_tables(t):
    shutil.rmtree(lake_folder(t))
    (bad,) = newest(t, "sales.orders")
    assert bad["problem"]["code"] == "TABLE_NOT_FOUND"


@pytest.mark.parametrize("text", [b"", b'{"commitInfo": {', b"\xff\xfe commitInfo"])
def test_an_entry_that_was_damaged_tells_of_no_version(t, text):
    ok(write(t, "sales.orders", orders(1), mode="append"))
    entry(t, "orders", 1).write_bytes(text)
    (bad,) = newest(t, "sales.orders")
    assert bad["problem"]["code"] == "TABLE_UNREADABLE"
    assert "backup" in bad["problem"]["hint"]


def test_a_log_with_no_entry_is_a_table_that_can_t_be_read(t):
    entry(t, "orders", 0).unlink()
    (bad,) = newest(t, "sales.orders")
    assert bad["problem"]["code"] == "TABLE_UNREADABLE"


def test_a_folder_that_can_t_be_looked_at_says_so_and_hides_no_other(t, monkeypatch):
    ok(write(t, "sales.shut", orders(1)))
    look = Path.lstat

    def shut(self: Path) -> Any:
        if "shut" in self.parts:
            raise PermissionError(13, "PLANTED")
        return look(self)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", shut)
        bad, good = newest(t, "sales.shut", "sales.orders")
    assert bad["problem"]["code"] == "TABLE_UNREADABLE"
    assert "PLANTED" not in json.dumps(bad)
    assert good["version"] == 0


@pytest.mark.parametrize("said", [None, "yesterday", 1e300, True])
def test_a_commit_that_gives_no_time_says_none(t, said):
    """Another tool may leave it out, or write it another way."""
    path = entry(t, "orders", 0)
    lines = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    info = next(line["commitInfo"] for line in lines if "commitInfo" in line)
    info["timestamp"] = said
    path.write_text("\n".join(map(json.dumps, lines)), "utf-8")
    (told,) = newest(t, "sales.orders")
    assert (told["version"], told["at"], told["problem"]) == (0, None, None)


@pytest.mark.parametrize("kind", LINK_KINDS)
@pytest.mark.parametrize("part", ["", "_delta_log"])
def test_a_link_is_no_table(t, tmp_path, kind, part):
    """It would tell of a table that toft refuses to read."""
    path = lake_folder(t) / "orders" / part
    elsewhere = tmp_path / "elsewhere"
    shutil.move(path, elsewhere)
    folder_link(path, elsewhere, kind)
    (bad,) = newest(t, "sales.orders")
    assert bad["problem"]["code"] in ("TABLE_IS_LINK", "PATH_OUTSIDE_SCOPE")
