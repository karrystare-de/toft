"""What another save, a rename or an archive can do between two steps of a save: a save finds or
registers its artifact first, and only then takes the query catalog's lock, for its own file and
rows alone. Each test puts the other call at one place, but the first, whose processes save and
rename at once on a slow disk."""

from __future__ import annotations

import json
from typing import Any

import pytest

from toft.artifacts.changes import Describe
from toft.artifacts.owners import Register, Rename
from toft.core import catalog as core_catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import SlowDisk, act_before, inline_session
from toft_query.catalog import QueryCatalog

from .conftest import MODULES, ORDERS, files, names, ok, refused, save
from .test_processes import finish, start

SAVERS, RENAMERS = 3, 2
FLUSH = 0.25  # seconds. A rename makes 7 flushes at least and a first save 10: four take 8.5 s

# Its session opens on a disk that is still quick; once every process has one, each makes its call.
SLOW = """
import json, sys
from pathlib import Path

from toft.testing import SlowDisk, inline_session, wait_for_all

folder, me, count, seconds = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
disk = SlowDisk(setattr)
with inline_session() as s:
    wait_for_all(folder, me, count)
    disk.seconds, before = seconds, disk.flushes
    what, _, name = me.partition("-")
    if what == "save":
        result = s.dispatch("query.save", name=name, sql="SELECT 1", engine="sqlite")
    else:
        result = s.dispatch("query.rename", name=name, to=f"{name}-now")
    print(json.dumps([[e.code for e in result.errors], disk.flushes - before]))
"""


def shown(s: Any, name: str = "orders") -> dict[str, Any]:
    return ok(s.dispatch("query.show", name=name))


def artifacts(s: Any) -> list[tuple[str, str]]:
    """Every query's artifact, as its name and status."""
    found = ok(s.dispatch("artifacts.find", type="query", status="all"))["artifacts"]
    return sorted((a["name"], a["status"]) for a in found)


def test_first_saves_and_renames_at_once_on_a_slow_disk_all_succeed(s, tmp_path):
    """While each held the lock over the artifact's operations, some waited more than 5 seconds
    for it (CATALOG_BUSY)."""
    old = [f"old{n}" for n in range(RENAMERS)]
    for name in old:
        save(s, name)
    calls = [f"save-new{n}" for n in range(SAVERS)] + [f"rename-{name}" for name in old]
    done = finish([start(SLOW, str(tmp_path), me, str(len(calls)), str(FLUSH)) for me in calls])
    assert [err for code, _, err in done if code] == []
    ended = [json.loads(out) for _, out, _ in done]
    assert [errors for errors, _ in ended] == [[]] * len(calls)
    # one call at a time, the last would wait for the flushes of the others: longer than it can
    flushes = sorted(flushes for _, flushes in ended)
    assert sum(flushes[:-1]) * FLUSH > core_catalog.BUSY_TIMEOUT_MS / 1000
    assert sorted(names(s.dispatch("query.list"))) == [
        "new0",
        "new1",
        "new2",
        "old0-now",
        "old1-now",
    ]


def test_a_save_holds_its_lock_for_its_own_flushes_only_and_a_rename_for_none(s, monkeypatch):
    """How long the others wait: the revision's file, a commit, and the start of the catalog's
    `-wal` file."""
    monkeypatch.setattr(core_catalog, "SYNCHRONOUS", "FULL")
    disk = SlowDisk(monkeypatch.setattr)
    save(s, description="Weekly")
    save(s, sql="SELECT 2", description="Daily")
    assert 0 < disk.most_under("query.sqlite") <= 4
    renames = SlowDisk(monkeypatch.setattr)
    ok(s.dispatch("query.rename", name="orders", to="sales"))
    assert renames.most_under("query.sqlite") == 0 and renames.flushes > 0


# -- another call between two steps ---------------------------------------------------------------


def test_a_first_save_that_finds_the_name_taken_uses_the_query_that_is_there(s, monkeypatch):
    theirs: list[dict[str, Any]] = []
    with inline_session(modules=MODULES) as other:
        act_before(
            monkeypatch, Register, "on_handle",
            lambda: theirs.append(save(other, sql="SELECT 1", description="Theirs")),
        )  # fmt: skip
        mine = save(s, sql="SELECT 2", description="Mine")
    assert (theirs[0]["rev"], mine["rev"]) == (1, 2) and mine["id"] == theirs[0]["id"]
    assert artifacts(s) == [("orders", "active")]
    assert (shown(s)["sql"], shown(s)["description"]) == ("SELECT 2", "Mine")


def test_a_save_for_another_engine_than_the_one_that_came_first_is_refused(s, monkeypatch):
    with inline_session(modules=MODULES) as other:
        act_before(
            monkeypatch, QueryCatalog, "transaction",
            lambda: save(other, sql="SELECT 1", engine="postgres"),
        )  # fmt: skip
        res = s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite")
    hint = refused(res, "ENGINE_MISMATCH").hint or ""
    assert "another name" in hint and "again" not in hint  # it is complete: for that engine
    assert (shown(s)["sql"], shown(s)["engine"]) == ("SELECT 1", "postgres")
    assert len(files()) == 1


def test_a_save_finds_the_query_that_took_the_name_by_a_rename(s, monkeypatch):
    made = save(s, "sales", sql="SELECT 1")
    with inline_session(modules=MODULES) as other:
        act_before(
            monkeypatch, Register, "on_handle",
            lambda: ok(other.dispatch("query.rename", name="sales", to="orders")),
        )  # fmt: skip
        kept = save(s, sql="SELECT 2")
    assert (kept["id"], kept["rev"]) == (made["id"], 2)
    assert artifacts(s) == [("orders", "active")]


def test_a_rename_to_a_name_a_save_took_meanwhile_is_refused(s, monkeypatch):
    save(s, "sales", sql="SELECT 1")
    with inline_session(modules=MODULES) as other:
        act_before(monkeypatch, Rename, "on_handle", lambda: save(other, sql="SELECT 2"))
        res = s.dispatch("query.rename", name="sales", to="orders")
    refused(res, "QUERY_EXISTS")
    assert (shown(s, "sales")["sql"], shown(s)["sql"]) == ("SELECT 1", "SELECT 2")


def test_of_two_renames_of_one_query_at_once_the_second_finds_none(s, monkeypatch):
    save(s)
    with inline_session(modules=MODULES) as other:
        act_before(
            monkeypatch, Rename, "on_handle",
            lambda: ok(other.dispatch("query.rename", name="orders", to="customers")),
        )  # fmt: skip
        res = s.dispatch("query.rename", name="orders", to="sales")
    assert refused(res, "QUERY_NOT_FOUND").message == "there is no query `orders` here"
    assert artifacts(s) == [("customers", "active")]


def test_a_save_of_the_old_name_during_a_rename_is_kept_under_the_new_one(s, monkeypatch):
    """As if the save had come first."""
    made = save(s, sql="SELECT 1")
    with inline_session(modules=MODULES) as other:
        act_before(monkeypatch, Rename, "on_handle", lambda: save(other, sql="SELECT 2"))
        ok(s.dispatch("query.rename", name="orders", to="sales"))
    assert artifacts(s) == [("sales", "active")]
    assert (shown(s, "sales")["id"], shown(s, "sales")["sql"]) == (made["id"], "SELECT 2")


@pytest.mark.parametrize("first", [True, False], ids=["first save", "later save"])
def test_a_query_renamed_or_archived_while_it_is_saved_keeps_the_revision(s, monkeypatch, first):
    """As if the save had come first: the revision is under the artifact the save found, and the
    name is free."""
    if not first:
        save(s, sql="SELECT 1")
    with inline_session(modules=MODULES) as other:

        def renamed_then_archived() -> None:
            id_ = ok(other.dispatch("query.rename", name="orders", to="sales"))["id"]
            ok(other.dispatch("artifacts.set_status", id=id_, status="archived"))

        act_before(monkeypatch, QueryCatalog, "transaction", renamed_then_archived)
        kept = save(s, sql="SELECT 2")
    assert artifacts(s) == [("sales", "archived")]
    refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    ok(s.dispatch("artifacts.set_status", id=kept["id"], status="active"))
    assert (shown(s, "sales")["id"], shown(s, "sales")["sql"]) == (kept["id"], "SELECT 2")


@pytest.mark.parametrize("stopped", [False, True], ids=["failed", "stopped"])
@pytest.mark.parametrize("sql", [ORDERS, "SELECT 2"], ids=["same text", "other text"])
def test_another_save_completes_the_query_a_first_save_failed_to_keep(s, monkeypatch, sql, stopped):
    """It finds the name, and the file, between the failure and the end of the failed save, which
    must take back no artifact and no file another save has kept."""
    exc: BaseException = KeyboardInterrupt()
    if not stopped:
        exc = HandlerError(ErrorCategory.RESOURCE, "CATALOG_UNAVAILABLE", "full", "Free some.")
    theirs: list[dict[str, Any]] = []
    with inline_session(modules=MODULES) as other, monkeypatch.context() as patched:

        def keep(self: QueryCatalog, *args: Any, **kwargs: Any) -> Any:
            patched.undo()  # there is room again
            act_before(
                monkeypatch, QueryCatalog, "transaction",
                lambda: theirs.append(dict(kept_by(other, sql))),
            )  # fmt: skip
            raise exc

        patched.setattr(QueryCatalog, "keep", keep)
        if stopped:
            with pytest.raises(KeyboardInterrupt):
                s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
        else:
            res = s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
            hint = refused(res, "CATALOG_UNAVAILABLE").hint
            assert hint is not None and f"artifact {theirs[0]['id']}" in hint
    assert theirs[0]["new"]
    assert artifacts(s) == [("orders", "active")]
    now = shown(s)
    assert (now["id"], now["rev"], now["sql"]) == (theirs[0]["id"], theirs[0]["rev"], sql)
    # the one file is the revision's: the failed save's own went, or is the one it adopted
    assert files() == {f"{now['id']}/{now['rev']}.sql": sql.encode()}


def kept_by(other: Any, sql: str) -> Any:
    result = other.dispatch("query.save", name="orders", sql=sql, engine="sqlite")
    assert result.ok, result.errors  # with a warning while the failed save's file is there
    return result.report


# -- the description, which is said once the text is kept ------------------------------------------


def test_a_text_that_is_kept_is_saved_when_its_description_can_not_be_said(s, monkeypatch):
    save(s, description="Weekly")

    def busy(*_: Any) -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "still locked", "Try again.")

    with monkeypatch.context() as patched:
        patched.setattr(Describe, "on_handle", busy)
        res = s.dispatch(
            "query.save", name="orders", sql="SELECT 2", engine="sqlite", description="Daily"
        )
    assert (res.ok, res.report["rev"]) == (True, 2)
    (told,) = res.warnings
    assert told.code == "DESCRIPTION_NOT_KEPT"
    assert "still locked" in told.message and "Daily" not in told.message + (told.hint or "")
    assert f"toft artifacts describe {res.report['id']} TEXT" in (told.hint or "")
    assert (shown(s)["sql"], shown(s)["description"]) == ("SELECT 2", "Weekly")


@pytest.mark.parametrize("mine", ["Weekly", ""], ids=["given", "cleared"])
def test_the_last_description_given_wins_whichever_text_is_latest(s, monkeypatch, mine):
    """Another save changes it after this one looked the query up, and before it says its own:
    the same words as were there then, or none."""
    save(s, sql="SELECT 0", description=mine)
    with inline_session(modules=MODULES) as other:

        def theirs() -> None:
            save(other, sql="SELECT 'theirs'", description="Theirs")

        act_before(monkeypatch, QueryCatalog, "transaction", theirs)
        save(s, sql="SELECT 'mine'", description=mine)
        assert (shown(s)["sql"], shown(s)["description"]) == ("SELECT 'mine'", mine or None)
        act_before(monkeypatch, Describe, "on_handle", theirs)
        save(s, sql="SELECT 'more'", description="Mine")
    assert (shown(s)["sql"], shown(s)["description"]) == ("SELECT 'theirs'", "Mine")


def test_a_description_that_is_there_already_is_not_written_again(s):
    id_ = save(s, description="Weekly")["id"]
    at = ok(s.dispatch("artifacts.get", id=id_))["updated_at"]
    save(s, sql="SELECT 2", description=" Weekly ")
    assert ok(s.dispatch("artifacts.get", id=id_))["updated_at"] == at


@pytest.mark.parametrize(
    "text, code",
    [("x" * 2001, "INVALID_PARAMS"), ("postgres://app:hunter2-Marker@db/shop", "SECRET_IN_TEXT")],
)
def test_a_description_that_is_refused_changes_nothing(s, text, code):
    save(s, description="Weekly")
    for name in ("orders", "new"):
        res = s.dispatch("query.save", name=name, sql="SELECT 2", engine="sqlite", description=text)
        issue = refused(res, code)
        assert "hunter2" not in issue.message + (issue.hint or "")
    assert artifacts(s) == [("orders", "active")] and len(files()) == 1
    assert (shown(s)["sql"], shown(s)["description"]) == (ORDERS, "Weekly")


# -- a new query only -----------------------------------------------------------------------------


def test_with_fail_a_name_that_a_query_has_is_refused_and_nothing_is_kept(s):
    ok(s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite", if_exists="fail"))
    before = (files(), shown(s))
    for engine, sql in (("sqlite", "SELECT 2"), ("sqlite", ORDERS), ("oracle", "SELECT 2")):
        again = s.dispatch(
            "query.save", name="orders", sql=sql, engine=engine, description="x", if_exists="fail"
        )
        assert "toft query rename orders NAME" in refused(again, "QUERY_EXISTS").hint
    assert (files(), shown(s)) == before


def test_with_fail_a_query_that_another_save_made_meanwhile_keeps_its_one_revision(s, monkeypatch):
    with inline_session(modules=MODULES) as other:
        act_before(monkeypatch, Register, "on_handle", lambda: save(other, sql="SELECT 2"))
        late = s.dispatch(
            "query.save", name="orders", sql=ORDERS, engine="sqlite", if_exists="fail"
        )
    assert "saving it again completes" not in refused(late, "QUERY_EXISTS").hint
    assert (shown(s)["sql"], len(files())) == ("SELECT 2", 1)


def test_with_fail_a_first_save_that_stopped_halfway_is_completed(s, monkeypatch):
    def stopped() -> None:
        raise OSError("no disk")

    act_before(monkeypatch, QueryCatalog, "transaction", stopped)
    assert not s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite").ok
    assert artifacts(s) == [("orders", "active")]
    ok(s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite", if_exists="fail"))
    assert shown(s)["sql"] == ORDERS and len(artifacts(s)) == 1
