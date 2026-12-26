"""The dataset operations that never open a table: tables, drop and restore."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

import pytest

import toft_dataset
from toft.artifacts import changes
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import folder_link
from toft_dataset import manage

from .conftest import (
    LINK_KINDS,
    artifact_ids,
    as_json,
    error,
    lake_folder,
    ok,
    orders,
    read,
    tables,
    write,
)


def test_tables_lists_each_lakes_delta_tables_with_their_artifacts(s):
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake"))
    ok(s.dispatch("storage.mark", scope="work/hr", classification="confidential"))
    assert tables(s) == []
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "hr.staff", orders(1)))
    (lake_folder(s) / "notes").mkdir()  # no Delta log: not a table
    (lake_folder(s) / "readme.txt").write_text("not a table", encoding="utf-8")
    ids = artifact_ids(s)
    assert tables(s) == [
        {
            "lake": "hr",
            "table": "hr.staff",
            "artifact_id": ids["hr.staff"],
            "level": "confidential",
            "registered": True,
        },
        {
            "lake": "sales",
            "table": "sales.orders",
            "artifact_id": ids["sales.orders"],
            "level": "internal",
            "registered": True,
        },
    ]
    assert [t["table"] for t in tables(s, lake="sales")] == ["sales.orders"]
    e = error(s.dispatch("dataset.tables", lake="sale"))
    assert (e.code, e.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "Did you mean `sales`?" in e.hint
    # a table folder with no active artifact is still a table: listed, not registered
    ok(s.dispatch("artifacts.set_status", id=ids["sales.orders"], status="archived"))
    (row,) = tables(s, lake="sales")
    assert (row["table"], row["artifact_id"], row["registered"]) == ("sales.orders", None, False)


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_tables_leaves_out_a_link_and_lists_the_rest(s, tmp_path, kind):
    """A link in a lake is no table, wherever it leads: `tables` says so and lists the others,
    and the close names of a missing table still come."""
    ok(write(s, "sales.orders", orders()))
    (tmp_path / "elsewhere" / "_delta_log").mkdir(parents=True)
    folder_link(lake_folder(s) / "away", tmp_path / "elsewhere", kind)
    folder_link(lake_folder(s) / "copy", lake_folder(s) / "orders", kind)
    res = ok(s.dispatch("dataset.tables"))
    assert [t["table"] for t in res.report["tables"]] == ["sales.orders"]
    assert [(w.code, w.message) for w in res.warnings] == [
        ("TABLE_SKIPPED", "'work/sales/away' is not listed: toft can't read it "
         "(PATH_OUTSIDE_SCOPE)"),
        ("TABLE_SKIPPED", "'work/sales/copy' is not listed: toft can't read it (TABLE_IS_LINK)"),
    ]  # fmt: skip
    assert all(w.hint == "See what is wrong with: toft dataset doctor" for w in res.warnings)
    assert str(tmp_path) not in as_json(res)
    e = error(s.dispatch("dataset.show", table="sales.order"))
    assert e.code == "TABLE_NOT_FOUND" and "Did you mean `sales.orders`?" in e.hint


def test_a_lake_whose_folder_is_gone_is_told_from_an_empty_one(s, tmp_path):
    """Its tables are lost or moved away: nothing says that it has none yet."""
    ok(write(s, "sales.orders", orders()))
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake"))
    lake_folder(s).rename(tmp_path / "away")
    res = ok(s.dispatch("dataset.tables"))
    assert res.report["tables"] == []
    (gone,) = res.warnings
    assert (gone.code, gone.message) == (
        "LAKE_FOLDER_MISSING", "the folder of lake sales (work/sales) is missing",
    )  # fmt: skip
    assert "toft storage show work/sales" in gone.hint and "storage trash work/sales" in gone.hint
    assert ok(s.dispatch("dataset.tables", lake="hr")).warnings == ()
    e = error(s.dispatch("dataset.show", table="sales.orders"))
    assert e.code == "TABLE_NOT_FOUND" and gone.hint in e.hint and "no tables yet" not in e.hint


def test_drop_and_restore(s):
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.orders", orders(3), mode="overwrite"))
    artifact = artifact_ids(s)["sales.orders"]
    folder = lake_folder(s) / "orders"

    dry = dict(ok(s.dispatch("dataset.drop", table="sales.orders", dry_run=True)).report)
    assert dry.pop("bytes") > 0
    assert dry == {
        "table": "sales.orders",
        "scope": "work/sales",
        "artifact_id": artifact,
        "dry_run": True,
    }
    assert folder.is_dir() and artifact_ids(s) == {"sales.orders": artifact}  # unchanged

    dropped = ok(s.dispatch("dataset.drop", table="sales.orders"))
    tid = dropped.report["trash_id"]
    assert dropped.report["restore"] == f"toft dataset restore {tid}"
    assert (dropped.report["table"], dropped.report["artifact_id"]) == ("sales.orders", artifact)
    assert dropped.artifacts == (artifact,)
    assert not folder.exists() and tables(s) == []
    assert artifact_ids(s) == {} and artifact_ids(s, "archived") == {"sales.orders": artifact}
    assert f"trash-{tid}" in tags_of(s, artifact)
    assert error(read(s, "sales.orders")).code == "TABLE_NOT_FOUND"
    (item,) = ok(s.dispatch("storage.trash_list")).report["trash"]
    assert (item["trash_id"], item["path"], item["lake_table"]) == (tid, "orders", True)
    e = error(s.dispatch("storage.restore", trash_id=tid))  # a person's restore: refused
    assert e.code == "LAKE_READ_ONLY" and "dataset module" in e.hint

    back = ok(s.dispatch("dataset.restore", trash_id=tid))
    assert dict(back.report) == {
        "trash_id": tid,
        "table": "sales.orders",
        "scope": "work/sales",
        "artifact_id": artifact,
        "artifact": "reactivated",
    }
    assert artifact_ids(s) == {"sales.orders": artifact}  # the same artifact, active again
    assert f"trash-{tid}" not in tags_of(s, artifact)  # the link is used up
    assert ok(read(s, "sales.orders")).value.num_rows == 3
    assert ok(read(s, "sales.orders@0")).value.num_rows == 2  # every version came back
    assert [t["registered"] for t in tables(s)] == [True]


def test_only_its_restore_makes_the_artifact_of_a_dropped_table_active(s):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    asked = {"id": artifact, "status": "active"}

    def where() -> dict:
        return dict(ok(s.dispatch("artifacts.whereabouts", id=artifact)).report)

    ok(s.dispatch("artifacts.set_status", id=artifact, status="archived"))  # by hand, no drop
    assert where() == {"id": artifact, "state": "there", "until": None, "restore": None}
    ok(s.dispatch("artifacts.set_status", **asked))

    dropped = ok(s.dispatch("dataset.drop", table="sales.orders")).report
    entry = ok(s.dispatch("storage.trash_list")).report
    until = datetime.fromisoformat(entry["trash"][0]["deleted_at"])
    until += timedelta(days=entry["trash_days"])
    said = where()
    assert datetime.fromisoformat(said["until"]) == until
    assert (said["state"], said["restore"]) == ("trash", dropped["restore"])
    e = error(s.dispatch("artifacts.set_status", **asked))
    assert e.code == "ARTIFACT_TRASHED" and dropped["restore"] in e.hint
    ok(s.dispatch("dataset.restore", trash_id=dropped["trash_id"]))
    assert artifact_ids(s) == {"sales.orders": artifact} and where()["state"] == "there"

    ok(s.dispatch("dataset.drop", table="sales.orders"))
    ok(s.dispatch("storage.gc", older_than="0s"))
    assert where() == {"id": artifact, "state": "gone", "until": None, "restore": None}
    assert error(s.dispatch("artifacts.set_status", **asked)).code == "ARTIFACT_GONE"
    assert artifact_ids(s) == {}


def test_each_of_several_dropped_tables_has_its_own_restore(s):
    said = {}
    for name in ("sales.orders", "sales.lines", "sales.notes"):
        ok(write(s, name, orders()))
        dropped = ok(s.dispatch("dataset.drop", table=name)).report
        said[dropped["artifact_id"]] = dropped["restore"]
    for artifact, restore in said.items():
        assert ok(s.dispatch("artifacts.whereabouts", id=artifact)).report["restore"] == restore


def test_restore_registers_a_table_whose_artifact_is_gone(s):
    ok(write(s, "sales.orders", orders()))
    ok(write(s, "sales.other", orders()))
    ids = artifact_ids(s)
    gone = {"id": ids["sales.orders"], "superseded_by": ids["sales.other"]}
    ok(s.dispatch("artifacts.set_status", status="superseded", **gone))  # nor active nor archived
    dropped = ok(s.dispatch("dataset.drop", table="sales.orders"))
    assert dropped.report["artifact_id"] is None and not dropped.warnings
    back = ok(s.dispatch("dataset.restore", trash_id=dropped.report["trash_id"]))
    assert back.report["artifact"] == "registered"
    assert back.report["artifact_id"] not in ids.values()
    assert artifact_ids(s) == {
        "sales.orders": back.report["artifact_id"],
        "sales.other": ids["sales.other"],
    }
    # registered anew as a write registers one: tagged with its lake's id
    lake_id = ok(s.dispatch("storage.show", scope="work/sales")).report["id"]
    assert tags_of(s, back.report["artifact_id"]) == [f"lake-{lake_id}"]


def test_drop_refuses_what_is_not_a_table(s):
    ok(write(s, "sales.orders", orders()))
    for table, code in (
        ("sales.order", "TABLE_NOT_FOUND"),
        ("sale.orders", "LAKE_NOT_FOUND"),
        ("sales.orders@0", "TABLE_VERSION_INVALID"),
    ):
        assert error(s.dispatch("dataset.drop", table=table)).code == code, table
    assert list(artifact_ids(s)) == ["sales.orders"]
    assert (lake_folder(s) / "orders").is_dir()


def _parquet(s) -> os.PathLike:
    (made,) = (lake_folder(s) / "orders").glob("*.parquet")
    return made


def test_a_busy_table_is_resource_busy_and_leaves_its_artifact_as_it_was(s, monkeypatch):
    """A table a program holds open cannot move to the trash: the drop is RESOURCE_BUSY,
    nothing changes, and it works once the file is closed. Windows holds a file really open;
    elsewhere the move is refused as Windows refuses it, as storage's own tests do."""
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    if sys.platform == "win32":
        with open(_parquet(s), "rb"):  # no sharing for delete, as Excel holds a file
            e = error(s.dispatch("dataset.drop", table="sales.orders"))
    else:

        def busy(src, dst):
            refused = PermissionError(13, "The process cannot access the file")
            refused.winerror = 32
            raise refused

        with monkeypatch.context() as m:
            m.setattr(os, "rename", busy)
            e = error(s.dispatch("dataset.drop", table="sales.orders"))
    assert (e.code, e.category) == ("RESOURCE_BUSY", ErrorCategory.RESOURCE)
    assert "Close" in e.hint
    assert (lake_folder(s) / "orders").is_dir() and artifact_ids(s) == {"sales.orders": artifact}
    assert tags_of(s, artifact) == [t for t in tags_of(s, artifact) if t.startswith("lake-")]
    assert ok(s.dispatch("storage.trash_list")).report["trash"] == []
    again = ok(s.dispatch("dataset.drop", table="sales.orders"))  # closed now: it works
    assert artifact_ids(s, "archived") == {"sales.orders": artifact} and again.report["trash_id"]


# The artifacts module is main's own, and its catalog fails only as a whole: so to fail one
# of a drop's or a restore's artifact steps and not the others, these tests stand that one
# operation's `run` in for a busy catalog. No public seam fails one step alone.
def busy_catalog(self, *args, **kwargs):
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the catalog is busy", "Retry.")


def tags_of(s, artifact: str) -> list[str]:
    return list(ok(s.dispatch("artifacts.get", id=artifact)).report["tags"])


def test_a_drop_whose_archive_fails_warns_artifact_missing(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    monkeypatch.setattr(changes.SetStatus, "run", busy_catalog)
    dropped = s.dispatch("dataset.drop", table="sales.orders")
    assert dropped.status is Status.SUCCESS  # the table is in the trash: that is the drop
    (w,) = dropped.warnings
    assert w.code == "ARTIFACT_MISSING" and "CATALOG_BUSY" in w.message
    assert f"toft artifacts set-status {artifact} archived" in w.hint
    assert not (lake_folder(s) / "orders").exists() and dropped.report["trash_id"]


def test_a_drop_that_cannot_tag_the_artifact_leaves_it_active_and_says_what_is_left(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    with monkeypatch.context() as m:
        m.setattr(changes.Tag, "run", busy_catalog)
        dropped = ok(s.dispatch("dataset.drop", table="sales.orders"))
    tid = dropped.report["trash_id"]
    (w,) = dropped.warnings
    assert w.code == "ARTIFACT_MISSING" and "CATALOG_BUSY" in w.message
    assert f"toft artifacts tag {artifact} trash-{tid}" in w.hint
    assert f"toft artifacts set-status {artifact} archived" in w.hint
    assert artifact_ids(s) == {"sales.orders": artifact}  # never archived: no tag to find it
    back = ok(s.dispatch("dataset.restore", trash_id=tid))
    assert (back.report["artifact_id"], back.report["artifact"]) == (artifact, "active")


def test_a_restore_whose_artifact_update_fails_warns_artifact_missing(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    tid = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    monkeypatch.setattr(changes.SetStatus, "run", busy_catalog)
    back = s.dispatch("dataset.restore", trash_id=tid)
    assert back.status is Status.SUCCESS  # the table is back: that is the restore
    (w,) = back.warnings
    assert w.code == "ARTIFACT_MISSING" and "CATALOG_BUSY" in w.message
    assert f"toft artifacts set-status {artifact} active" in w.hint
    assert (back.report["artifact"], back.report["artifact_id"]) == ("missing", None)
    assert ok(read(s, "sales.orders")).value.num_rows == 2


def test_a_restore_that_cannot_untag_the_artifact_warns_and_keeps_it(s, monkeypatch):
    ok(write(s, "sales.orders", orders()))
    artifact = artifact_ids(s)["sales.orders"]
    tid = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    monkeypatch.setattr(changes.Untag, "run", busy_catalog)
    back = ok(s.dispatch("dataset.restore", trash_id=tid))
    assert (back.report["artifact_id"], back.report["artifact"]) == (artifact, "reactivated")
    (w,) = back.warnings
    assert w.code == "ARTIFACT_TAG_LEFT" and "CATALOG_BUSY" in w.message
    assert f"toft artifacts untag {artifact} trash-{tid}" in w.hint
    assert artifact_ids(s) == {"sales.orders": artifact}


def test_restore_refuses_a_trash_id_that_is_not_a_dropped_table(s):
    ok(write(s, "sales.orders", orders()))
    ok(s.dispatch("storage.create", scope="work/docs"))
    ok(s.dispatch("storage.write_file", b"x", scope="work/docs", path="a.txt"))
    plain = ok(s.dispatch("storage.trash", scope="work/docs", path="a.txt")).report["trash_id"]
    e = error(s.dispatch("dataset.restore", trash_id=plain))
    assert (e.code, e.category) == ("NOT_A_LAKE_TABLE", ErrorCategory.INVALID_INPUT)
    assert "a file from work/docs" in e.message
    assert f"toft storage restore {plain}" in e.hint
    dropped = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    typo = dropped[:-1] + ("Y" if dropped.endswith("Z") else "Z")
    e = error(s.dispatch("dataset.restore", trash_id=typo))
    assert (e.code, e.category) == ("TRASH_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert f"Did you mean `{dropped}`?" in e.hint and "toft storage trash-list" in e.hint
    ok(s.dispatch("dataset.restore", trash_id=dropped.lower()))  # any case


def test_a_dropped_table_whose_lake_is_gone(s):
    ok(write(s, "sales.orders", orders()))
    tid = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    lake = ok(s.dispatch("storage.trash", scope="work/sales")).report["trash_id"]
    assert tables(s) == []  # no lake, no tables: nothing to fail on
    e = error(s.dispatch("dataset.restore", trash_id=tid))
    assert (e.code, e.category) == ("LAKE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "toft storage restore" in e.hint and f"toft dataset restore {tid}" in e.hint
    assert "--as" not in e.hint  # a table goes back into its own lake
    ok(s.dispatch("storage.restore", trash_id=lake))
    ok(s.dispatch("dataset.restore", trash_id=tid))
    assert [t["table"] for t in tables(s)] == ["sales.orders"]


def test_a_dropped_table_whose_lake_has_another_name_now(s):
    ok(write(s, "sales.orders", orders()))
    tid = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    ok(s.dispatch("storage.rename", scope="work/sales", new="shop"))
    e = error(s.dispatch("dataset.restore", trash_id=tid))
    assert (e.code, e.message) == (
        "LAKE_NOT_FOUND",
        "the lake work/sales it came from is called work/shop now",
    )
    assert "toft storage rename work/shop sales" in e.hint


def test_restore_when_the_table_was_made_again(s):
    ok(write(s, "sales.orders", orders()))
    tid = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    ok(write(s, "sales.orders", orders(1)))  # a new table of the same name
    e = error(s.dispatch("dataset.restore", trash_id=tid))
    assert (e.code, e.category) == ("RESTORE_CONFLICT", ErrorCategory.CONFLICT)
    assert "toft dataset drop sales.orders" in e.hint and "--as" not in e.hint


def test_restore_brings_back_the_artifact_its_own_drop_archived(s):
    """Drop T1 (artifact A), write the name again (B), drop T2: restoring T1 reactivates A,
    the artifact its drop tagged with the trash id, not B, the newest archived of that name."""
    ok(write(s, "sales.orders", orders()))
    first = artifact_ids(s)["sales.orders"]
    tid1 = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]
    ok(write(s, "sales.orders", orders(3)))
    second = artifact_ids(s)["sales.orders"]
    assert second != first
    tid2 = ok(s.dispatch("dataset.drop", table="sales.orders")).report["trash_id"]

    back = ok(s.dispatch("dataset.restore", trash_id=tid1))
    assert (back.report["artifact_id"], back.report["artifact"]) == (first, "reactivated")
    assert artifact_ids(s) == {"sales.orders": first}
    assert artifact_ids(s, "archived") == {"sales.orders": second}
    assert f"trash-{tid2}" in tags_of(s, second)
    assert ok(read(s, "sales.orders")).value.num_rows == 2  # T1's rows, with T1's artifact

    ok(s.dispatch("dataset.drop", table="sales.orders"))
    again = ok(s.dispatch("dataset.restore", trash_id=tid2))
    assert (again.report["artifact_id"], again.report["artifact"]) == (second, "reactivated")
    assert ok(read(s, "sales.orders")).value.num_rows == 3


def test_run_history_keeps_every_key_each_main_operation_names(s):
    """history_keys pick report keys for run history: each one an operation names is in its
    report. `tables` names none (its report is the list); its params (the lake) and its
    count (a metric) are kept anyway."""
    ok(write(s, "sales.orders", orders()))
    listed = ok(s.dispatch("dataset.tables", lake="sales"))
    dropped = ok(s.dispatch("dataset.drop", table="sales.orders"))
    back = ok(s.dispatch("dataset.restore", trash_id=dropped.report["trash_id"]))
    for handler, res in ((manage.Tables, listed), (manage.Drop, dropped), (manage.Restore, back)):
        kept = ok(s.dispatch("runs.show", run_id=res.run_id)).report
        assert set(kept["result"]["report"]) == set(handler.history_keys), handler.name
    kept = ok(s.dispatch("runs.show", run_id=listed.run_id)).report
    assert kept["params"] == {"lake": "sales"} and kept["result"]["metrics"] == {"tables": 1}
    assert "orders" not in str(kept["result"])  # the list itself is never stored


def test_tables_asks_for_the_artifacts_once_and_never_loses_one_to_a_limit(s, monkeypatch):
    """One `artifacts.find` for every table, not one per table; and a list cut at its limit
    never makes a table look unregistered: the tables it missed are asked one by one."""
    for name in ("a", "b", "c"):
        ok(write(s, f"sales.{name}", orders(1)))
    ids = artifact_ids(s)
    want = [(f"sales.{n}", ids[f"sales.{n}"], True) for n in ("a", "b", "c")]

    def listed_with_finds() -> int:
        """The tables, as `want`; and how many artifacts.find runs the list made (its
        child runs, which run history keeps)."""
        res = ok(s.dispatch("dataset.tables"))
        assert [
            (t["table"], t["artifact_id"], t["registered"]) for t in res.report["tables"]
        ] == want
        children = ok(s.dispatch("runs.show", run_id=res.run_id)).report["children"]
        return [c["operation"].strip() for c in children].count("artifacts.find")

    assert listed_with_finds() == 1
    monkeypatch.setattr(manage, "FIND_LIMIT", 2)  # the list comes back cut: the newest two
    assert listed_with_finds() == 2  # then sales.a, which it missed, on its own


@pytest.mark.parametrize("op", ["dataset.drop", "dataset.restore"])
def test_drop_and_restore_are_s1(s, op):
    (handler,) = [h for h in toft_dataset.MODULE.handlers if h.name == op]
    assert handler.safety_tier == "S1"
