"""Pinned and Recent, each kind of thing as its own module puts it away: in the trash it is in
neither list, it is back with its Restore, and of what is gone for good only a pin stays, marked
(`toft.artifacts.pages`, `ModuleSpec.whereabouts`)."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import StillClock, add_profile, clock_at, inline_session, ok

TABLE = "sales.orders"
IN_BOTH = {"pins": False, "recent": False}  # by the list: whether it is `gone`
IN_NEITHER: dict[str, bool] = {}
GONE = {"pins": True}


@pytest.fixture
def clock() -> Iterator[StillClock]:
    with clock_at(datetime(2027, 1, 5, 9).astimezone()) as clock:
        yield clock


@pytest.fixture
def s(clock) -> Iterator[Session]:
    with inline_session("acme") as s:
        yield s


def do(s: Session, op: str, /, **params: Any) -> dict[str, Any]:
    return dict(ok(s.dispatch(op, **params)).report)


def keep(s: Session, **of: str) -> None:
    """Open a page, and pin it."""
    do(s, "artifacts.views", action="visit", **of)
    do(s, "artifacts.views", action="pin", **of)


def shown(s: Session, key: str) -> dict[str, bool]:
    """Of each list that has it, whether it says that it is gone."""
    said = ok(s.read("artifacts.pages", by_day=True)).report
    return {
        of: one["gone"]
        for of in ("pins", "recent")
        for one in said[of]
        if key in (one["id"], one["page"])
    }


# -- each kind that has a trash --------------------------------------------------------------------


@dataclass(frozen=True)
class Trashed:
    """A kind of thing: how one is made (its artifact's id), goes to the trash (what its restore
    takes), comes back, and is emptied from it."""

    make: Callable[[Session], str]
    away: Callable[[Session, str], str]
    back: Callable[[Session, str], Any]
    empty: Callable[[Session, StillClock], Any]


def table(s: Session) -> str:
    do(s, "storage.create", scope="work/sales", kind="lake", alias="sales")
    ok(s.dispatch("dataset.write", pa.table({"id": [1]}), table=TABLE))
    return str(do(s, "artifacts.get", type="lake_table", name=TABLE)["id"])


def file(s: Session) -> str:
    path = Path(toft_home()).parent / "paper.txt"
    path.write_text("a text", encoding="utf-8")
    return str(do(s, "docs.library_add", file=str(path))["id"])


def scope(kind: str) -> Trashed:
    return Trashed(
        lambda s: str(do(s, "storage.create", scope=f"work/{kind}", kind=kind)["id"]),
        lambda s, _: trashed(s, f"work/{kind}"), restored, emptied,
    )  # fmt: skip


def trashed(s: Session, name: str) -> str:
    return str(do(s, "storage.trash", scope=name)["trash_id"])


def restored(s: Session, trash_id: str) -> None:
    do(s, "storage.restore", trash_id=trash_id)


def emptied(s: Session, clock: StillClock) -> None:
    do(s, "storage.gc", older_than="0s")


def past_its_days(s: Session, clock: StillClock) -> None:
    clock.move(days=40)
    do(s, "docs.gc")


KINDS = {
    "table": Trashed(
        table, lambda s, _: str(do(s, "dataset.drop", table=TABLE)["trash_id"]),
        lambda s, tid: do(s, "dataset.restore", trash_id=tid), emptied,
    ),
    "table whose lake goes": Trashed(
        table, lambda s, _: trashed(s, "work/sales"), restored, emptied
    ),
    "folder": scope("folder"),
    "project": scope("project"),
    "document": Trashed(
        lambda s: str(do(s, "docs.new", title="Plan", kind="note")["id"]),
        lambda s, id_: str(do(s, "docs.delete", doc=id_)["id"]),
        lambda s, id_: do(s, "docs.restore", doc=id_), past_its_days,
    ),
    "file": Trashed(
        file, lambda s, id_: str(do(s, "docs.library_delete", file=id_)["id"]),
        lambda s, id_: do(s, "docs.library_restore", file=id_), past_its_days,
    ),
}  # fmt: skip


@pytest.mark.parametrize("before", ["active", "archived"])
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_what_is_in_the_trash_is_in_neither_list_till_its_restore(s, clock, kind, before):
    """Also of what its owner had archived before, as its artifact says only that then."""
    id_ = kind.make(s)
    keep(s, id=id_)
    do(s, "artifacts.set_status", id=id_, status=before)
    assert shown(s, id_) == IN_BOTH
    its = kind.away(s, id_)
    assert shown(s, id_) == IN_NEITHER
    kind.back(s, its)
    assert shown(s, id_) == IN_BOTH
    kind.away(s, id_)
    kind.empty(s, clock)
    assert shown(s, id_) == GONE


def test_a_dropped_table_is_in_the_trash_though_another_has_its_name_now(s, clock):
    old = table(s)
    keep(s, id=old)
    do(s, "dataset.drop", table=TABLE)
    ok(s.dispatch("dataset.write", pa.table({"id": [2]}), table=TABLE))
    new = str(do(s, "artifacts.get", type="lake_table", name=TABLE)["id"])
    keep(s, id=new)
    assert (shown(s, old), shown(s, new)) == (IN_NEITHER, IN_BOTH)
    emptied(s, clock)
    assert (shown(s, old), shown(s, new)) == (GONE, IN_BOTH)


def test_what_a_restore_left_on_a_table_says_nothing_of_it(s):
    """Its tag of the trash, which the restore takes off last."""
    id_ = table(s)
    keep(s, id=id_)
    entry = do(s, "dataset.drop", table=TABLE)["trash_id"]
    do(s, "dataset.restore", trash_id=entry)
    do(s, "artifacts.tag", id=id_, tags=[f"trash-{entry}"])
    assert shown(s, id_) == IN_BOTH


@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_personal_s_are_no_other_for_a_tenant_that_reads_them(s, clock, kind):
    with inline_session("personal") as me:
        id_ = kind.make(me)
        theirs = f"personal:{id_}"
        keep(s, id=theirs)
        assert shown(s, theirs) == IN_BOTH
        its = kind.away(me, id_)
        assert shown(s, theirs) == IN_NEITHER
        where = do(s, "artifacts.whereabouts", id=theirs)
        assert where["restore"].startswith("toft --tenant personal ")
        kind.back(me, its)
        assert shown(s, theirs) == IN_BOTH
        kind.away(me, id_)
        kind.empty(me, clock)
        assert shown(s, theirs) == GONE


def test_each_module_is_asked_once_however_many_things_it_has_in_the_trash(s, monkeypatch):
    made = [do(s, "docs.new", title=f"Plan {n}", kind="note")["id"] for n in range(6)]
    for n in range(6):
        made.append(do(s, "storage.create", scope=f"work/f{n}", kind="folder")["id"])
    for id_ in made:
        do(s, "artifacts.views", action="visit", id=id_)
    for n, id_ in enumerate(made[:5]):
        do(s, "docs.delete", doc=id_)
        trashed(s, f"work/f{n}")
    asked: list[str] = []
    dispatch = HandlerContext.dispatch

    def told(context: HandlerContext, operation: str, /, *args: Any, **params: Any) -> Any:
        asked.append(operation)
        return dispatch(context, operation, *args, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", told)
    said = ok(s.read("artifacts.pages")).report
    assert [one["name"] for one in said["recent"]] == ["work/f5", "Plan 5"]
    assert sorted(asked) == ["docs.whereabouts", "storage.whereabouts"]


# -- and each that has none ------------------------------------------------------------------------


@pytest.mark.parametrize("engine", ["sqlite", "lakes"])
def test_a_query_is_kept_as_one_whatever_it_runs_over(s, engine):
    id_ = do(s, "query.save", name="late", sql="SELECT 1", engine=engine)["id"]
    do(s, "artifacts.tag", id=id_, tags=["finance"])
    said = do(s, "artifacts.visit", page="queries/late", title="late")
    assert (said["id"], said["type"], said["name"]) == (id_, "query", "late")
    do(s, "query.rename", name="late", to="later")
    do(s, "artifacts.visit", page="queries?tag=finance", title="Queries: Tag finance")
    recent = ok(s.read("artifacts.pages")).report["recent"]
    assert [one["name"] for one in recent] == ["Queries: Tag finance", "later"]


def test_a_query_a_pipeline_and_a_preset_have_no_trash_and_stay_when_they_are_archived(s):
    made = [
        do(s, "query.save", name="orders", sql="SELECT 1", engine="sqlite")["id"],
        do(s, "runs.preset_save", name="lakes", operation="storage.list",
           params={"kind": "lake"})["id"],
        do(s, "pipeline.save", document={"schema_version": 1, "name": "daily", "steps": [
            {"op": "lake", "args": {"table": TABLE}}]})["id"],
    ]  # fmt: skip
    for id_ in made:
        keep(s, id=id_)
        do(s, "artifacts.set_status", id=id_, status="archived")
        assert shown(s, id_) == IN_BOTH
        pin = ok(s.read("artifacts.pages")).report["pins"][-1]
        assert (pin["id"], pin["status"]) == (id_, "archived")


def test_a_profile_that_was_archived_is_gone_as_its_secret_is(s):
    add_profile(s, "erp", "sqlite", settings={"path": "C:/a.db"})
    id_ = do(s, "artifacts.get", type="profile", name="erp")["id"]
    keep(s, id=id_)
    assert shown(s, id_) == IN_BOTH
    do(s, "vault.archive", name="erp")
    assert shown(s, id_) == GONE


# -- what is kept by its address -------------------------------------------------------------------


def test_a_table_that_toft_did_not_write_is_gone_with_its_folder(s):
    do(s, "storage.create", scope="work/sales", kind="lake", alias="sales")
    lake = Path(do(s, "storage.path", scope="work/sales")["path"])
    (lake / "ext" / "_delta_log").mkdir(parents=True)
    page = "lakes/sales.ext"
    do(s, "artifacts.visit", page=page, title="sales.ext")
    do(s, "artifacts.views", action="pin", page=page, title="sales.ext")
    assert shown(s, page) == IN_BOTH
    shutil.move(lake / "ext", lake.parent / "elsewhere")
    assert shown(s, page) == GONE
    shutil.move(lake.parent / "elsewhere", lake / "ext")
    assert shown(s, page) == IN_BOTH
    dropped = do(s, "dataset.drop", table="sales.ext")["trash_id"]
    assert shown(s, page) == IN_NEITHER
    do(s, "dataset.restore", trash_id=dropped)
    assert shown(s, page) == IN_BOTH
    lake_id = trashed(s, "work/sales")
    assert shown(s, page) == IN_NEITHER
    restored(s, lake_id)
    assert shown(s, page) == IN_BOTH
