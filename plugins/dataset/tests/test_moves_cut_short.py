"""A drop and a restore of a table that a process was killed in, between the move of its folder
and the commit of its rows: the next command finishes it. And a lake whose folder is gone, moved
by hand or by a rename that was cut short once: no write makes a new lake in its place."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import toft_dataset
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import ENDED, inline_session, killed_in_a_move

from .conftest import (
    UNIQUE,
    annotate,
    artifact_ids,
    contract,
    contract_rules,
    drop,
    error,
    lake_folder,
    ok,
    orders,
    read,
    shown,
    tables,
    with_ids,
    write,
)

Cut = Callable[..., Session]


@pytest.fixture
def cut(t: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cut]:
    """`cut("dataset.drop", table=...)`: a session on TOFT_HOME as a process leaves it that is
    killed in that call, when storage has moved the folder and is to commit its rows."""
    opened: list[Session] = []

    def run(operation: str, **params: object) -> Session:
        with killed_in_a_move(monkeypatch, before="commit") as left:
            ok(t.dispatch(operation, **params))
        monkeypatch.setenv("TOFT_HOME", str(left))
        after = inline_session(modules=(toft_dataset.MODULE,))
        opened.append(after)
        return after

    yield run
    for one in opened:
        one.close()


def trashed(s: Session) -> list[tuple[str, str]]:
    found = ok(s.dispatch("storage.trash_list")).report["trash"]
    return [(item["path"], item["trash_id"]) for item in found]


def moved_away(s: Session, to: Path) -> Path:
    """The folder of lake `sales`, moved out of TOFT_HOME by hand: where it was."""
    folder = lake_folder(s)
    folder.rename(to)
    return folder


def test_a_drop_that_was_cut_short_is_in_the_trash_and_comes_back(cut, t):
    ok(annotate(t))
    ok(contract(t, rules=UNIQUE))
    rules = contract_rules(t)
    after = cut("dataset.drop", table="sales.orders")
    assert tables(after) == []
    ((path, tid),) = trashed(after)
    assert path == "orders"
    e = error(after.dispatch("dataset.drop", table="sales.orders"))  # the same one again
    assert e.code == "TABLE_NOT_FOUND"
    back = ok(after.dispatch("dataset.restore", trash_id=tid))
    assert (back.report["table"], back.report["artifact"]) == ("sales.orders", "active")
    assert ok(read(after, "sales.orders")).value.num_rows == 2
    assert contract_rules(after) == rules and list(artifact_ids(after)) == ["sales.orders"]
    assert ok(after.dispatch("dataset.doctor")).warnings == ()


def test_a_repair_keeps_the_contract_of_a_table_whose_drop_was_cut_short(cut, t):
    """The drop never came to put the note and contract away with the table."""
    ok(annotate(t))
    ok(contract(t, rules=UNIQUE))
    rules = contract_rules(t)
    after = cut("dataset.drop", table="sales.orders")
    ((_, tid),) = trashed(after)
    fixed = ok(after.dispatch("dataset.doctor", repair=True))
    assert ("CONTRACT_ORPHAN", "sales.orders", "put away") in [
        (one["code"], one["what"], one["done"]) for one in fixed.report["repaired"]
    ]
    assert ok(after.dispatch("dataset.doctor")).warnings == ()
    ok(write(after, "sales.orders", orders()))  # a new table of the name has neither
    assert contract_rules(after) == [] and shown(after)["note"] is None
    drop(after, "sales.orders")
    ok(after.dispatch("dataset.restore", trash_id=tid))
    assert contract_rules(after) == rules


def test_a_restore_that_was_cut_short_is_back(cut, t):
    ok(contract(t, rules=UNIQUE))
    rules = contract_rules(t)
    tid = drop(t)
    after = cut("dataset.restore", trash_id=tid)
    assert trashed(after) == [] and [row["table"] for row in tables(after)] == ["sales.orders"]
    assert ok(read(after, "sales.orders")).value.num_rows == 2
    assert contract_rules(after) == rules  # which no write goes around
    assert error(after.dispatch("dataset.restore", trash_id=tid)).code == "TRASH_NOT_FOUND"
    # its artifact is what the call had yet to make active: the doctor's, as of any restore
    (w,) = ok(after.dispatch("dataset.doctor")).warnings
    assert w.code == "ARTIFACT_STILL_ARCHIVED"
    ok(after.dispatch("dataset.doctor", repair=True))
    assert ok(after.dispatch("dataset.doctor")).warnings == ()
    assert list(artifact_ids(after)) == ["sales.orders"]


KILLED = """
import sys
import toft_dataset
from toft.testing import end_before_commit, inline_session

with inline_session(modules=(toft_dataset.MODULE,)) as s:
    end_before_commit()
    print(s.dispatch(sys.argv[1], **{sys.argv[2]: sys.argv[3]}).to_dict())
"""


def test_a_process_that_is_killed_in_a_drop_and_one_in_its_restore(t):
    ok(contract(t, rules=UNIQUE))

    def killed(*args: str) -> None:
        ran = subprocess.run(
            [sys.executable, "-c", KILLED, *args],
            capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        assert ran.returncode == ENDED, ran.stdout + ran.stderr

    killed("dataset.drop", "table", "sales.orders")
    ((path, tid),) = trashed(t)
    assert path == "orders" and tables(t) == []
    killed("dataset.restore", "trash_id", tid)
    assert trashed(t) == [] and ok(read(t, "sales.orders")).value.num_rows == 2
    assert error(write(t, "sales.orders", with_ids(1))).code == "CONTRACT_FAILED"  # it holds yet


def test_a_new_table_takes_the_name_of_one_whose_drop_was_cut_short(cut, t):
    after = cut("dataset.drop", table="sales.orders")
    assert ok(write(after, "sales.orders", orders(3))).report["version"] == 0
    ((path, tid),) = trashed(after)
    assert path == "orders"
    assert error(after.dispatch("dataset.restore", trash_id=tid)).code == "RESTORE_CONFLICT"
    assert ok(read(after, "sales.orders")).value.num_rows == 3


def test_a_lake_whose_rename_was_cut_short_has_its_tables(cut, t):
    after = cut("storage.move", scope="work/sales", under="shop")
    ok(write(after, "sales.orders", with_ids(2, 3)))
    assert ok(read(after, "sales.orders")).value.num_rows == 4
    assert [row["name"] for row in ok(after.dispatch("storage.list")).report["scopes"]] == [
        "shop/sales"
    ]


# -- a lake whose folder is gone ---------------------------------------------------------------

WRITES = {
    "append": {},
    "overwrite": {"mode": "overwrite"},
    "merge": {"mode": "merge", "keys": ["id"]},
}


@pytest.mark.parametrize("dry_run", [False, True], ids=["write", "dry run"])
@pytest.mark.parametrize("args", WRITES.values(), ids=WRITES.keys())
def test_no_write_makes_a_new_lake_in_the_place_of_one_that_is_gone(t, tmp_path, args, dry_run):
    folder = moved_away(t, tmp_path / "away")
    for table in ("sales.orders", "sales.other"):  # one it had, and one it never had
        e = error(write(t, table, orders(3), dry_run=dry_run, **args))
        assert (e.code, e.category) == ("LAKE_FOLDER_MISSING", ErrorCategory.NOT_FOUND)
        assert e.message == "the folder of lake sales (work/sales) is missing"
        assert "toft storage show work/sales" in e.hint
    assert not folder.exists() and list(artifact_ids(t)) == ["sales.orders"]
    (tmp_path / "away").rename(folder)  # as the hint says
    ok(write(t, "sales.orders", with_ids(2)))
    assert ok(read(t, "sales.orders")).value.num_rows == 3


def test_neither_does_what_a_fetch_writes_or_a_change_of_a_table(t, tmp_path):
    ok(t.dispatch("storage.create", scope="hr", kind="lake"))
    ok(write(t, "hr.staff", orders(2)))
    ok(write(t, "sales.lines", orders(2)))
    tid = drop(t, "sales.lines")
    folder = moved_away(t, tmp_path / "away")
    for res in (
        read(t, "hr.staff", to="sales.copy"),
        t.dispatch("dataset.fetch_all", sql="SELECT * FROM hr.staff", to="sales.copy"),
        t.dispatch("dataset.drop", table="sales.orders"),
        t.dispatch("dataset.restore", trash_id=tid),
        contract(t, rules=UNIQUE),
    ):
        assert error(res).code == "LAKE_FOLDER_MISSING"
    assert not folder.exists()
    assert [path for path, _ in trashed(t)] == ["lines"]  # its restore works once it is back
    (tmp_path / "away").rename(folder)
    ok(t.dispatch("dataset.restore", trash_id=tid))
    assert ok(read(t, "sales.lines")).value.num_rows == 2


def test_a_new_lake_s_first_write_makes_its_table(s):
    ok(s.dispatch("storage.create", scope="hr", kind="lake"))
    assert ok(write(s, "hr.staff", orders(1), dry_run=True)).report["created"]
    assert ok(write(s, "hr.staff", orders(1))).report["created"]
    assert (toft_home() / "tenants/t/files/hr/staff/_delta_log").is_dir()
