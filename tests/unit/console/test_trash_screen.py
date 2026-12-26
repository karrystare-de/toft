"""The Trash tab of the storage screen, as its page asks for it (ticket 130): what is in the trash
and for how many days still, a part at a time; what emptying it would take, by name; and an entry
that comes back, and goes there again by an Undo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.cli.main import main
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.storage import browsing
from toft.storage.catalog import StorageCatalog
from toft.storage.configs import StorageConfig
from toft.testing import ok

from .conftest import Browser, over_own_sessions
from .test_backs import change, hand, page, undo  # noqa: F401
from .test_commands import begin, ended
from .test_storage_screen import folder, got, make, write

ACME = "/api/levels/acme/"
WEEK = timedelta(days=7, minutes=1)


def trash(scope: str, path: str | None = None, ago: timedelta | None = None) -> str:
    """Put a scope, or what is at `path` in it, in the trash, `ago`; its trash id."""
    with Session("acme", record=False) as s:
        given = {"scope": scope} | ({} if path is None else {"path": path})
        said = ok(s.dispatch("storage.trash", **given)).report["trash_id"]
    if ago is not None:
        when = (datetime.now(UTC) - ago).isoformat(timespec="seconds")
        with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
            cat.execute("UPDATE trash SET deleted_at = ? WHERE id = ?", (when, said))
    return str(said)


@pytest.fixture
def full(real: Browser) -> tuple[Browser, dict[str, str]]:
    """A trash of a file and a scope that are past their days, and a file and a folder that are not;
    their ids."""
    make(raw="folder", old="folder")
    for name, size in (("Orders März.csv", 10), ("sub/b.csv", 20), ("later.csv", 30)):
        write("raw", name, b"x" * size)
    write("old", "a.csv", b"x" * 1000)
    ids = {
        "raw/Orders März.csv": trash("raw", "Orders März.csv", timedelta(days=30)),
        "old": trash("old", ago=WEEK),
        "raw/sub": trash("raw", "sub", timedelta(days=2)),
        "raw/later.csv": trash("raw", "later.csv"),
    }
    return real, ids


def names(said: dict[str, Any]) -> list[str]:
    return [row["name"] for row in said["trash"]]


def test_the_trash_lists_each_entry_by_name_kind_size_and_age_the_oldest_first(full):
    browser, ids = full
    said = got(browser, "storage/trash")
    assert names(said) == list(ids) and said["more"] is False
    assert [row["trash_id"] for row in said["trash"]] == list(ids.values())
    assert [row["kind"] for row in said["trash"]] == ["file", "scope", "folder", "file"]
    assert [row["bytes"] for row in said["trash"]] == [10, 1000, 20, 30]
    assert [row["days_left"] for row in said["trash"]] == [0, 0, 5, 7]
    assert {row["back"] for row in said["trash"]} == {"storage.restore"}
    assert all(row["deleted_at"].startswith("20") for row in said["trash"])
    assert said["counts"] == {"all": 4, "past": 2, "kept": 2}
    assert (said["entries"], said["past"], said["bytes"], said["trash_days"]) == (4, 2, 1060, 7)


def test_a_trash_that_keeps_its_entries_longer_says_so(full):
    longer = {"storage": StorageConfig(trash_days=60)}

    def look(level: str) -> Session:
        return Session(level, configs=longer, opened_by="console")

    with over_own_sessions(look) as browser:
        said, all_of_it = got(browser, "storage/trash"), got(browser, "storage/trash/emptying")
        usage = got(browser, "storage/scopes")["trash"]
    assert (said["trash_days"], said["past"], said["entries"]) == (60, 0, 4)
    assert (all_of_it["trash_days"], all_of_it["past"]["ids"]) == (60, [])
    assert usage["trash_days"] == 60


def test_an_empty_trash_says_so(real):
    said = got(real, "storage/trash")
    assert (said["trash"], said["entries"], said["bytes"]) == ([], 0, 0)
    assert said["counts"] == {"all": 0, "past": 0, "kept": 0}


@pytest.mark.parametrize(
    ("asked", "found", "counts"),
    [
        ("which=past", ["raw/Orders März.csv", "old"], (4, 2, 2)),
        ("which=kept", ["raw/sub", "raw/later.csv"], (4, 2, 2)),
        ("text=CSV", ["raw/Orders März.csv", "raw/later.csv"], (2, 1, 1)),
        ("text=marz+orders", ["raw/Orders März.csv"], (1, 1, 0)),  # its words, with no accent
        ("text=folder", ["raw/sub"], (1, 0, 1)),  # by its kind
        ("text=file+later", ["raw/later.csv"], (1, 0, 1)),
        ("text=raw&which=past", ["raw/Orders März.csv"], (3, 1, 2)),
        ("text=nothing", [], (0, 0, 0)),
        ("text=+", ["raw/Orders März.csv", "old", "raw/sub", "raw/later.csv"], (4, 2, 2)),
        ("which=else", ["raw/Orders März.csv", "old", "raw/sub", "raw/later.csv"], (4, 2, 2)),
    ],
)
def test_it_is_filtered_by_words_of_a_name_or_kind_and_by_its_days(full, asked, found, counts):
    """The counts are of what the words leave, and what is said of the trash is of all of it."""
    said = got(full[0], f"storage/trash?{asked}")
    assert names(said) == found
    assert tuple(said["counts"].values()) == counts
    assert (said["entries"], said["past"], said["bytes"]) == (4, 2, 1060)


def test_it_comes_a_page_at_a_time(full):
    browser, ids = full
    said = got(browser, "storage/trash?limit=3")
    assert names(said) == list(ids)[:3] and said["more"] is True
    assert said["counts"]["all"] == said["entries"] == 4
    assert got(browser, "storage/trash?limit=4")["more"] is False


def test_what_emptying_takes_is_named_past_their_days_and_all(full):
    browser, ids = full
    said = got(browser, "storage/trash/emptying")
    past, every = said["past"], said["all"]
    assert past["ids"] == list(ids.values())[:2] and every["ids"] == list(ids.values())
    assert (past["bytes"], every["bytes"]) == (1010, 1060)
    assert past["first"] == [
        {"name": "raw/Orders März.csv", "kind": "file", "bytes": 10},
        {"name": "old", "kind": "scope", "bytes": 1000},
    ]
    assert said["trash_days"] == 7


def test_what_emptying_takes_names_the_first_six(real):
    make(raw="folder")
    for n in range(8):
        write("raw", f"{n}.csv")
        trash("raw", f"{n}.csv")
    said = got(real, "storage/trash/emptying")
    assert said["past"] == {"ids": [], "bytes": 0, "first": []}
    assert [one["name"] for one in said["all"]["first"]] == [f"raw/{n}.csv" for n in range(6)]
    assert len(said["all"]["ids"]) == 8


def test_an_entry_whose_place_is_taken_has_a_free_name(full):
    browser, ids = full
    write("raw", "later.csv", b"new")
    said = got(browser, f"storage/trash/{ids['raw/later.csv']}/place")
    assert (said["free"], said["scope_trash_id"]) == ("later-2.csv", None)
    trash("raw")
    said = got(browser, f"storage/trash/{ids['raw/later.csv']}/place")
    assert said["scope_trash_id"] == got(browser, "storage/trash")["trash"][-1]["trash_id"]
    gone = browser.get(ACME + "storage/trash/01KDFAKE/place")
    assert gone.error["code"] == "TRASH_NOT_FOUND"


def test_looking_records_no_run_and_an_archived_tenants_trash_shows(full):
    browser, ids = full
    assert main(["tenant", "archive", "acme"]) == 0
    before = runs()
    for path in ("storage/trash", "storage/trash/emptying", f"storage/trash/{ids['old']}/place"):
        got(browser, path)
    assert runs() == before
    assert got(browser, "storage/trash")["entries"] == 4


def runs() -> int:
    with Session("acme", record=False) as s:
        return len(s.read("runs.list", limit=200).report["runs"])


def test_a_lake_table_is_one_and_says_what_brings_it_back(page, hand):  # noqa: F811
    ok(hand.dispatch("storage.create", scope="work/2026", kind="lake", alias="sales"))
    ok(hand.dispatch("dataset.write", pa.table({"id": [1]}), table="sales.orders"))
    ok(hand.dispatch("dataset.drop", table="sales.orders"))
    (row,) = got(page, "storage/trash")["trash"]
    assert (row["name"], row["kind"], row["back"]) == (
        "sales.orders",
        "lake table",
        "dataset.restore",
    )
    assert names(got(page, "storage/trash?text=lake+table")) == ["sales.orders"]


def test_an_entry_with_a_day_left_is_not_past_and_goes_with_no_other(real):
    """Its last day has begun and is not over: `past` says what a plain gc would take."""
    make(raw="folder")
    for name in ("a.csv", "b.csv"):
        write("raw", name)
    last_day = trash("raw", "a.csv", timedelta(days=6, hours=12))
    past = trash("raw", "b.csv", WEEK)
    said = got(real, "storage/trash")
    assert {row["trash_id"]: row["days_left"] for row in said["trash"]} == {past: 0, last_day: 1}
    assert (said["past"], said["counts"]) == (1, {"all": 2, "past": 1, "kept": 1})
    assert got(real, "storage/trash/emptying")["past"]["ids"] == [past]
    assert [row["trash_id"] for row in got(real, "storage/trash?which=kept")["trash"]] == [last_day]


# -- the Undo of a restore -------------------------------------------------------------------------


def at(path: str) -> Path:
    return folder("raw") / path


@pytest.mark.parametrize(
    ("path", "as_"),
    [
        ("a.csv", None),
        ("a.csv", "b.csv"),
        ("a.csv", "x"),
        ("sub", None),
        ("sub/in/b[1].csv", None),
        (None, None),
    ],
    ids=["a file", "another name", "one letter", "a folder", "one of odd letters", "a scope"],
)
def test_a_restore_is_taken_back_to_the_trash(page, hand, path, as_):  # noqa: F811
    trashed(hand, path)
    run = change(page, "storage.restore", trash_id=its_id(page), as_=as_)
    back = folder("raw") if path is None else at(as_ or path)
    assert back.exists() and got(page, "storage/trash")["entries"] == 0
    assert undo(page, run) is None
    assert not back.exists() and got(page, "storage/trash")["entries"] == 1
    again = undo(page, run)
    assert again is not None and again["code"] == "CHANGE_NOT_FOUND"


def trashed(s: Session, path: str | None) -> None:
    ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    for name in ("a.csv", "sub/in/b[1].csv", "sub/in/d/e.csv", "sub/c.csv"):
        write("raw", name)
    ok(s.dispatch("storage.trash", scope="raw", **({} if path is None else {"path": path})))


def its_id(browser: Browser) -> str:
    return got(browser, "storage/trash")["trash"][0]["trash_id"]


@pytest.mark.parametrize(
    ("path", "since", "said"),
    [
        ("a.csv", lambda: at("a.csv").write_bytes(b"longer than it was"), "its content was"),
        ("sub", lambda: at("sub/new.csv").write_bytes(b"x"), "new in it: new.csv"),
        ("sub", lambda: at("sub/in/d/w.csv").write_bytes(b"x"), "new in it: in/d/w.csv"),
        ("sub", lambda: at("sub/in/d/e.csv").write_bytes(b"much"), "changed in it: in/d/e.csv"),
        ("sub", lambda: at("sub/in/d/e.csv").unlink(), "gone from it: in/d/e.csv"),
        ("sub", lambda: at("sub/in/none").mkdir(), "new in it: in/none"),
        (None, lambda: at("new.csv").write_bytes(b"x"), "new in it: new.csv"),
        (None, lambda: at("sub/in/d/w.csv").write_bytes(b"x"), "new in it: sub/in/d/w.csv"),
        ("a.csv", lambda: (at("a.csv").unlink(), at("a.csv").mkdir()), "another one has its name"),
    ],
    ids=["a file", "a new one", "one deep in it", "a change deep in it", "a deletion",
         "an empty folder", "one in a scope", "one deep in a scope", "another thing"],
)  # fmt: skip
def test_what_was_written_since_it_came_back_stays(page, hand, path, since, said):  # noqa: F811
    trashed(hand, path)
    run = change(page, "storage.restore", trash_id=its_id(page))
    since()
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE", error
    assert said in error["message"], error
    assert (folder("raw") if path is None else at(path)).exists()


def test_the_1004th_file_is_looked_at_too_and_what_is_new_is_told_by_its_first(page, hand):  # noqa: F811
    trashed(hand, "a.csv")
    for n in range(1004):
        write("raw", f"many/{n:04}.csv", b"1")
    ok(hand.dispatch("storage.trash", scope="raw", path="many"))
    (many,) = [e["trash_id"] for e in got(page, "storage/trash?text=many")["trash"]]
    run = change(page, "storage.restore", trash_id=many)
    at("many/1003.csv").write_bytes(b"new work")
    for n in range(5):
        write("raw", f"many/new-{n}.csv")
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert (
        "new in it: new-0.csv, new-1.csv, new-2.csv and 2 more; changed in it: 1003.csv"
        in (error["message"])
    )


def test_what_is_too_much_to_look_through_is_not_said_to_go_back(page, hand, monkeypatch):  # noqa: F811
    trashed(hand, "sub")  # in it: in, in/b[1].csv, in/d, in/d/e.csv and c.csv
    monkeypatch.setattr(browsing, "LOOKED_THROUGH", 4)
    given = {"params": {"trash_id": its_id(page)}}
    (made,) = page.post(f"{ACME}make/storage.restore", given).json()["runs_made"]
    assert made["undoable"] is False
    error = undo(page, made["run_id"])
    assert error is not None and at("sub/c.csv").exists()


def test_a_folder_that_grew_too_large_to_look_through_stays(page, hand, monkeypatch):  # noqa: F811
    trashed(hand, "sub")
    monkeypatch.setattr(browsing, "LOOKED_THROUGH", 5)
    run = change(page, "storage.restore", trash_id=its_id(page))
    write("raw", "sub/new.csv")
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert "more than 5 files and folders" in error["message"] and at("sub/new.csv").exists()


def test_another_scope_of_its_name_is_not_touched(page, hand):  # noqa: F811
    trashed(hand, None)
    run = change(page, "storage.restore", trash_id=its_id(page))
    ok(hand.dispatch("storage.trash", scope="raw"))
    ok(hand.dispatch("storage.create", scope="raw", kind="folder"))
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert folder("raw").exists()


def test_a_lake_table_that_came_back_is_dropped_again_unless_it_was_written_to(page, hand):  # noqa: F811
    ok(hand.dispatch("storage.create", scope="sales", kind="lake", alias="sales"))
    for _ in range(2):
        ok(hand.dispatch("dataset.write", pa.table({"id": [1]}), table="sales.orders"))
    ok(hand.dispatch("dataset.drop", table="sales.orders"))
    run = change(page, "dataset.restore", trash_id=its_id(page))
    assert hand.read("dataset.tables").report["tables"] and undo(page, run) is None
    assert hand.read("dataset.tables").report["tables"] == []
    run = change(page, "dataset.restore", trash_id=its_id(page))
    ok(hand.dispatch("dataset.write", pa.table({"id": [2]}), table="sales.orders", mode="append"))
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert len(hand.read("dataset.tables").report["tables"]) == 1


def test_a_dropped_lake_table_comes_back_unless_there_is_another_of_its_name(page, hand):  # noqa: F811
    ok(hand.dispatch("storage.create", scope="sales", kind="lake", alias="sales"))
    for goes_back in (True, False):
        ok(hand.dispatch("dataset.write", pa.table({"id": [1]}), table="sales.orders"))
        run = change(page, "dataset.drop", table="sales.orders")
        if not goes_back:
            ok(hand.dispatch("dataset.write", pa.table({"id": [2]}), table="sales.orders"))
        error = undo(page, run)
        assert (error is None) is goes_back
        assert error is None or error["code"] == "CHANGED_SINCE"
        assert len(hand.read("dataset.tables").report["tables"]) == 1
        assert got(page, "storage/trash")["entries"] == (0 if goes_back else 1)


def test_an_undo_that_meets_a_taken_name_is_over(page, hand):  # noqa: F811
    """No further try gets past it: the next Ctrl+Z is about the change before it."""
    trashed(hand, "sub")
    given = {"scope": "raw", "path": "a.csv"}
    asks = begin(page, "storage.trash", **given).json()["asks"]
    said = ended(page, begin(page, "storage.trash", "k1", asks, **given).json()["started"])
    (made,) = said["runs_made"]
    assert made["undoable"] is True
    write("raw", "a.csv", b"new")
    error = undo(page, made["run_id"])
    assert error is not None and (error["code"], error["over"]) == ("RESTORE_CONFLICT", True)


def test_a_restore_that_nothing_is_kept_of_is_not_said_to_go_back(page, hand):  # noqa: F811
    """Its report has a trash id, as that of a trash has, and that one brings nothing back."""
    trashed(hand, "a.csv")
    given = {"params": {"trash_id": its_id(page)}}
    page.console.backs.can = lambda run_id: False  # type: ignore[method-assign]
    (made,) = page.post(f"{ACME}make/storage.restore", given).json()["runs_made"]
    assert made["undoable"] is False
