"""storage.restore and storage.gc: a trashed scope or path goes back where it was (or under
--as NAME) through the gates a write takes there, never onto what took its place; gc empties
what is older than the trash keeps things, through the guarded delete."""

from __future__ import annotations

import errno
import json
import os
import shlex
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.cli import main
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage.catalog import StorageCatalog
from toft.storage.configs import StorageConfig

from .conftest import as_, err, ok, on_windows
from .test_runtime_scopes import RUNTIMES, legacy_folder, make_sealed


@pytest.fixture
def work(d, files):
    ok(d.dispatch("storage.create", scope="work/q3", purpose="Q3", classification="confidential"))
    (files / "work/q3/raw").mkdir()
    (files / "work/q3/raw/a.csv").write_bytes(b"12345")
    return files / "work/q3"


def trash(d, scope="work/q3", **args) -> str:
    return ok(d.dispatch("storage.trash", scope=scope, **args))["trash_id"]


def restore(d, trash_id, **args):
    return d.dispatch("storage.restore", trash_id=trash_id, **args)


def slots(home) -> list[str]:
    folder = home / "tenants/acme/temp/trash"
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def age(home, trash_id: str, days: int) -> None:
    """Make trash item `trash_id` look `days` old."""
    when = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.execute("UPDATE trash SET deleted_at = ? WHERE id = ?", (when, trash_id))


# -- restore -----------------------------------------------------------------------------------


def test_trash_reports_the_restore_command_and_running_it_brings_the_file_back(
    create, capsys, monkeypatch
):
    create("acme")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    def run(*argv: str) -> dict:
        code = main(["--json", *argv])
        out, _ = capsys.readouterr()
        assert code == 0, out
        return json.loads(out)["report"]

    run("storage", "create", "work")
    run("storage", "mkdir", "work", "raw")
    report = run("storage", "trash", "work", "raw")
    assert report["restore"] == f"toft storage restore {report['trash_id']}"
    words = shlex.split(report["restore"])
    assert words[0] == "toft"
    back = run(*words[1:])
    assert (back["kind"], back["scope"], back["path"]) == ("folder", "work", "raw")


def test_a_file_goes_back_where_it_was(d, home, work):
    tid = trash(d, path="raw/a.csv")
    report = ok(restore(d, tid))
    assert report == {"trash_id": tid, "kind": "file", "scope": "work/q3", "path": "raw/a.csv"}
    assert (work / "raw/a.csv").read_bytes() == b"12345" and slots(home) == []
    err(restore(d, tid), "TRASH_NOT_FOUND")  # it is no longer in the trash


def test_a_folder_goes_back_with_the_folders_above_it_made(d, home, work):
    (work / "raw/deep").mkdir()
    (work / "raw/deep/b.csv").write_bytes(b"b")
    tid = trash(d, path="raw/deep")
    (work / "raw/a.csv").unlink()
    os.rmdir(work / "raw")
    assert ok(restore(d, tid))["kind"] == "folder"
    assert (work / "raw/deep/b.csv").read_bytes() == b"b"


def test_a_whole_scope_comes_back_with_its_row_and_artifact(d, home, work):
    scope_id = ok(d.dispatch("storage.show", scope="work/q3"))["id"]
    tid = trash(d)
    report = ok(restore(d, tid))
    assert (report["kind"], report["scope"], report["path"]) == ("scope", "work/q3", None)
    shown = ok(d.dispatch("storage.show", scope="work/q3"))
    assert (shown["id"], shown["purpose"], shown["classification"]) == (
        scope_id, "Q3", "confidential",
    )  # fmt: skip
    assert (work / "raw/a.csv").read_bytes() == b"12345" and slots(home) == []
    artifact = ok(d.dispatch("artifacts.get", id=scope_id))
    assert (artifact["status"], artifact["name"]) == ("active", "work/q3")


def test_a_restore_conflict_suggests_a_name_the_command_line_takes(d, work):
    (work / ".env").write_bytes(b"old")
    tid = trash(d, path=".env")
    (work / ".env").write_bytes(b"new")
    e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert f"toft storage restore {tid} --as .env-2" in e.hint
    ok(restore(d, tid, as_=".env-2"))
    assert (work / ".env-2").read_bytes() == b"old"


def test_a_scope_or_file_restored_under_a_new_name(d, work):
    tid = trash(d, path="raw/a.csv")
    (work / "raw/a.csv").write_bytes(b"new")
    e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert f"toft storage restore {tid} --as a-2.csv" in e.hint
    assert ok(restore(d, tid, as_="a-2.csv"))["path"] == "raw/a-2.csv"
    assert (work / "raw/a-2.csv").read_bytes() == b"12345"
    assert (work / "raw/a.csv").read_bytes() == b"new"
    tid = trash(d)
    ok(d.dispatch("storage.create", scope="work/q3"))
    e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert "--as q3-2" in e.hint
    assert ok(restore(d, tid, as_="q3-old"))["scope"] == "work/q3-old"
    scope_id = ok(d.dispatch("storage.show", scope="work/q3-old"))["id"]
    assert ok(d.dispatch("artifacts.get", id=scope_id))["name"] == "work/q3-old"


@pytest.mark.parametrize("as_", ["a/b", "..", "nul", "x.", "a:b"])
def test_as_is_one_name_a_write_takes(d, work, as_):
    tid = trash(d, path="raw/a.csv")
    err(restore(d, tid, as_=as_), "INVALID_NAME")


def test_a_folder_in_the_place_of_a_scope_is_a_conflict_too(d, files, work):
    tid = trash(d)
    (files / "work/q3").mkdir()
    err(restore(d, tid), "RESTORE_CONFLICT")


def test_an_unknown_id_is_trash_not_found_with_the_closest(d, work):
    tid = trash(d, path="raw/a.csv")
    e = err(restore(d, tid[:-1] + ("0" if tid[-1] != "0" else "1")), "TRASH_NOT_FOUND")
    assert f"Did you mean `{tid}`?" in e.hint and "toft storage trash" in e.hint
    for bad in ("../x", "x" * 300, ""):
        err(restore(d, bad), "TRASH_NOT_FOUND")


def test_a_path_whose_scope_is_gone_says_to_restore_the_scope_first(d, work):
    tid = trash(d, path="raw/a.csv")
    trash(d)
    e = err(restore(d, tid), "SCOPE_NOT_FOUND")
    assert "Restore the scope first" in e.hint  # by its id: test_trash_look.py


def test_a_lake_table_comes_back_only_for_dataset_and_only_into_its_lake(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    tid = ok(as_(d, "dataset", "storage.trash", scope="erp", path="orders"))["trash_id"]
    err(restore(d, tid), "LAKE_READ_ONLY")
    lake = trash(d, scope="erp")
    e = err(as_(d, "dataset", "storage.restore", trash_id=tid), "LAKE_NOT_FOUND")
    assert "lake erp" in e.message
    ok(restore(d, lake))
    ok(as_(d, "dataset", "storage.restore", trash_id=tid))
    assert (files / "erp/orders/part-0.parquet").exists()


def test_a_lake_comes_back_with_a_free_alias_when_its_own_is_taken(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake", alias="sales"))
    tid = trash(d, scope="erp")
    ok(d.dispatch("storage.create", scope="crm", kind="lake", alias="sales"))
    report = ok(restore(d, tid))
    assert "sales-2" in report["note"]
    assert ok(d.dispatch("storage.show", scope="erp"))["alias"] == "sales-2"
    assert 'alias = "sales-2"' in (files / "erp/lake.toml").read_text(encoding="utf-8")


def test_a_restore_into_a_temp_scope_or_a_modules_scope_is_refused(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="a.md"))
    tid = ok(as_(d, "notes", "storage.trash", scope="notes", path="a.md"))["trash_id"]
    err(restore(d, tid), "SCOPE_OWNED")
    ok(as_(d, "notes", "storage.restore", trash_id=tid))
    assert (files / "notes/a.md").exists()


# -- runtimes and the store ---------------------------------------------------------------------


@pytest.fixture
def sealed(d, files):
    d.register(RUNTIMES)
    make_sealed(d, files)
    return d


@pytest.mark.parametrize("who", [None, "notes"])
def test_a_whole_runtime_or_the_store_comes_back_only_for_the_runtimes_module(sealed, files, who):
    for scope in ("runtimes/dev", "runtimes/store"):
        tid = ok(as_(sealed, "runtimes", "storage.trash", scope=scope))["trash_id"]
        call = restore(sealed, tid) if who is None else as_(
            sealed, who, "storage.restore", trash_id=tid
        )  # fmt: skip
        err(call, "SCOPE_OWNED")
        assert not (files / scope).exists()
        ok(as_(sealed, "runtimes", "storage.restore", trash_id=tid))
        assert (files / scope).is_dir()


def test_a_runtime_or_store_restored_under_a_new_name_keeps_its_shape(sealed, files):
    tid = ok(as_(sealed, "runtimes", "storage.trash", scope="runtimes/store"))["trash_id"]
    err(as_(sealed, "runtimes", "storage.restore", trash_id=tid, as_="store2"), "INVALID_NAME")
    tid = ok(as_(sealed, "runtimes", "storage.trash", scope="runtimes/dev"))["trash_id"]
    ok(sealed.dispatch("storage.create", scope="x"))
    err(as_(sealed, "runtimes", "storage.restore", trash_id=tid, as_="store"), "INVALID_NAME")
    assert ok(as_(sealed, "runtimes", "storage.restore", trash_id=tid, as_="dev2"))["scope"] == (
        "runtimes/dev2"
    )


@pytest.mark.parametrize("who", [None, "notes", "runtimes"])
def test_a_path_restored_into_a_runtime_is_runtime_managed_for_every_caller(sealed, files, who):
    tid = ok(as_(sealed, "runtimes", "storage.trash", scope="runtimes/dev",
                 path="runtime.toml"))["trash_id"]  # fmt: skip
    call = restore(sealed, tid) if who is None else as_(
        sealed, who, "storage.restore", trash_id=tid
    )  # fmt: skip
    err(call, "RUNTIME_MANAGED")
    assert not (files / "runtimes/dev/runtime.toml").exists()


@pytest.mark.parametrize("who", [None, "runtimes"])
def test_a_user_scope_never_comes_back_into_the_runtimes_folder(sealed, home, files, who):
    legacy_folder(home, files)
    tid = ok(as_(sealed, "runtimes", "storage.trash", scope="runtimes/x"))["trash_id"]
    call = restore(sealed, tid) if who is None else as_(
        sealed, who, "storage.restore", trash_id=tid
    )  # fmt: skip
    err(call, "SCOPE_RESERVED")
    assert not (files / "runtimes/x").exists()


def test_the_move_out_of_the_trash_goes_through_the_seal(sealed, monkeypatch):
    from toft.storage import trash as module

    seen: list[tuple[str, str]] = []
    real = module.folder_to_change

    def spy(tenant, name, who, action):
        seen.append((name, action))
        return real(tenant, name, who, action)

    ok(sealed.dispatch("storage.create", scope="work"))
    tid = trash(sealed, scope="work")
    monkeypatch.setattr(module, "folder_to_change", spy)
    ok(restore(sealed, tid))
    assert ("work", "restoring a scope") in seen


# -- gc ------------------------------------------------------------------------------------------


def test_gc_empties_what_is_older_than_the_trash_keeps_things(d, home, work):
    old = trash(d, path="raw/a.csv")
    new = trash(d, path="raw")
    age(home, old, 8)
    listed = ok(d.dispatch("storage.gc", dry_run=True))
    assert listed["older_than"] == "7d" and listed["dry_run"] is True
    (item,) = listed["items"]
    assert (item["trash_id"], item["bytes"], item["size"], item["age"]) == (old, 5, "5 B", "8d")
    assert listed["total_bytes"] == 5 and listed["size"] == "5 B"
    assert slots(home) == sorted([old, new])  # a dry run deletes nothing
    report = ok(d.dispatch("storage.gc"))
    assert [i["trash_id"] for i in report["emptied"]] == [old] and report["total_bytes"] == 5
    assert slots(home) == [new]
    err(restore(d, old), "TRASH_NOT_FOUND")
    report = ok(d.dispatch("storage.gc", older_than="0s"))
    assert [i["trash_id"] for i in report["emptied"]] == [new] and slots(home) == []


def test_gc_takes_its_default_from_the_config(home, work, d):
    tid = trash(d, path="raw/a.csv")
    age(home, tid, 2)
    from toft.dispatch import Dispatcher, NullRunStore

    with Dispatcher(TenantContext.at(home, "acme"), {"storage": StorageConfig(trash_days=1)},
                    NullRunStore()) as one_day:  # fmt: skip
        one_day.register(STORAGE)
        report = ok(one_day.dispatch("storage.gc", dry_run=True))
    assert report["older_than"] == "1d" and [i["trash_id"] for i in report["items"]] == [tid]


@pytest.mark.parametrize("bad", ["7", "d", "-1d", "1w", "1.5d"])
def test_gc_refuses_an_age_it_cannot_read(d, bad):
    err(d.dispatch("storage.gc", older_than=bad), "INVALID_PARAMS")


def test_gc_never_follows_a_link_out_of_the_trash(d, home, work, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"keep")
    link(work / "out", outside, link_kind)
    tid = trash(d, path="out")
    ok(d.dispatch("storage.gc", older_than="0s"))
    assert (outside / "keep.txt").read_bytes() == b"keep" and tid not in slots(home)


def _hold_open(path):
    return open(path, "rb")  # noqa: SIM115


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to move an open file")
def test_gc_leaves_an_item_whose_file_is_open_and_says_so(d, home, work):
    tid = trash(d, path="raw/a.csv")
    with _hold_open(home / "tenants/acme/temp/trash" / tid / "data"):
        result = d.dispatch("storage.gc", older_than="0s")
        assert result.ok and result.report["emptied"] == []
        assert result.warnings[0].code == "TRASH_NOT_EMPTIED"
    assert ok(restore(d, tid))["path"] == "raw/a.csv"


@on_windows
def test_gc_says_emptied_of_nothing_that_it_left(d, home, work, no_time, monkeypatch):
    """A program that opens a file of the folder right after that was taken out of the trash."""
    ok(d.dispatch("storage.write_file", b"12", scope="work/q3", path="gone.csv"))
    held, gone = trash(d, path="raw"), trash(d, path="gone.csv")
    real, opened = os.rename, []

    def rename_and_open(source, target) -> None:
        real(source, target)
        if held in str(source):
            opened.append(os.open(Path(target) / "data/a.csv", os.O_RDONLY))

    with monkeypatch.context() as last:
        last.setattr(os, "rename", rename_and_open)
        result = d.dispatch("storage.gc", older_than="0s")
    report = ok(result)
    assert [i["trash_id"] for i in report["emptied"]] == [gone] and report["total_bytes"] == 2
    (warning,) = result.warnings
    assert warning.code == "TRASH_NOT_EMPTIED" and "open in another program" in warning.message
    assert held in warning.message and "Close the program" in warning.hint
    os.close(opened.pop())
    again = d.dispatch("storage.gc", older_than="0s")
    assert ok(again)["emptied"] == [] and again.warnings == () and slots(home) == []


def test_gc_that_can_t_go_on_tells_what_it_did_before(d, home, work, monkeypatch):
    """Also when a part stayed of all that it took out so far."""
    first, second = trash(d, path="raw/a.csv"), trash(d, path="raw")
    unlink, find = os.unlink, StorageCatalog.trash_item

    def fail(path, **kw) -> None:
        if Path(path).name == "data":
            raise OSError(errno.EIO, "the disk gave up", str(path))
        unlink(path, **kw)

    def busy(self: StorageCatalog, entry: str):
        if entry == second:
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "storage.sqlite is busy")
        return find(self, entry)

    with monkeypatch.context() as last:
        last.setattr(os, "unlink", fail)
        last.setattr(StorageCatalog, "trash_item", busy)
        result = d.dispatch("storage.gc", older_than="0s")
    assert ok(result)["emptied"] == []
    stayed, left = result.warnings
    assert first in stayed.message and "storage.sqlite is busy" in left.message
    assert [i["trash_id"] for i in ok(d.dispatch("storage.gc", older_than="0s"))["emptied"]] == [
        second
    ]
    assert slots(home) == []


def test_gc_says_why_something_stayed_when_no_program_holds_it(d, home, work, monkeypatch):
    tid = trash(d, path="raw/a.csv")
    real = os.unlink

    def fail(path, **kw) -> None:
        if Path(path).name == "data":
            raise OSError(errno.EIO, "the disk gave up", str(path))
        real(path, **kw)

    with monkeypatch.context() as last:
        last.setattr(os, "unlink", fail)
        result = d.dispatch("storage.gc", older_than="0s")
    assert ok(result)["emptied"] == [] and ok(result)["total_bytes"] == 0
    (warning,) = result.warnings
    assert tid in warning.message and "the disk gave up" in warning.message
    assert "Close" not in warning.hint and "toft storage gc" in warning.hint
    ok(d.dispatch("storage.gc", older_than="1d"))
    assert slots(home) == []


def test_a_half_emptied_slot_is_finished_by_the_next_gc_and_never_restored(d, home, work):
    tid = trash(d, path="raw/a.csv")
    folder = home / "tenants/acme/temp/trash"
    os.rename(folder / tid, folder / f"{tid}.deleting")
    e = err(restore(d, tid), "TRASH_NOT_FOUND")
    assert "being emptied" in e.message
    ok(d.dispatch("storage.gc", older_than="1d"))
    assert slots(home) == []


def test_a_restore_never_goes_through_a_link_out_of_its_scope(d, work, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    tid = trash(d, path="raw/a.csv")
    os.rmdir(work / "raw")
    link(work / "raw", outside, link_kind)  # where raw was, a link out now
    err(restore(d, tid), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(outside) == []
    link_id = trash(d, path="raw")  # the link goes to the trash as a link, and comes back so
    assert ok(restore(d, link_id))["kind"] == "link"
    assert os.listdir(outside) == []


def test_a_restore_by_a_short_name_never_leads_out(d, work, tmp_path, link):
    from .test_write_file import short_name

    away = tmp_path / "away"
    away.mkdir()
    (work / "a-long-folder-name").mkdir()
    (work / "a-long-folder-name/x.csv").write_bytes(b"x")
    short = Path(short_name(work / "a-long-folder-name")).name
    tid = trash(d, path=f"{short}/x.csv")  # recorded by the name given, which leads in
    assert ok(restore(d, tid))["path"] in (f"{short}/x.csv", "a-long-folder-name/x.csv")
    assert (work / "a-long-folder-name/x.csv").read_bytes() == b"x"
    tid = trash(d, path="a-long-folder-name")
    link(work / "a-long-folder-name", away, "junction" if sys.platform == "win32" else "symlink")
    err(restore(d, tid), "PATH_OUTSIDE_SCOPE")  # a link out holds its name now
    assert os.listdir(away) == []


# -- a trash slot that changed on disk -----------------------------------------------------------


def slot_of(home, trash_id: str, tenant: str = "acme") -> Path:
    return home / "tenants" / tenant / "temp/trash" / trash_id


def swap_for_link(path: Path, target: Path, link, kind: str) -> None:
    """Put a link to `target` where `path` is, as someone with access to the temp folder
    could."""
    if path.is_dir() and not path.is_symlink() and not path.is_junction():
        import shutil

        shutil.rmtree(path)
    else:
        path.unlink()
    link(path, target, kind)


@pytest.fixture
def away(tmp_path) -> Path:
    folder = tmp_path / "away"
    folder.mkdir()
    (folder / "keep.txt").write_bytes(b"keep")
    return folder


def test_a_files_data_swapped_for_a_link_is_refused(d, home, work, away, link, link_kind):
    tid = trash(d, path="raw/a.csv")
    swap_for_link(slot_of(home, tid) / "data", away, link, link_kind)
    e = err(restore(d, tid), "TRASH_LINKED")
    assert "data" in e.message and "never what it leads to" in e.hint
    assert not os.path.lexists(work / "raw/a.csv")
    assert sorted(os.listdir(away)) == ["keep.txt"]


def test_a_slot_swapped_for_a_link_to_another_tenants_slot_is_refused(
    d, home, files, link, link_kind
):
    with Dispatcher(TenantContext.at(home, "beta"), {}, NullRunStore()) as beta:
        for spec in (STORAGE, ARTIFACTS):
            beta.register(spec)
        ok(beta.dispatch("storage.create", scope="work"))
        (home / "tenants/beta/files/work/mine.csv").write_bytes(b"BETA ONLY")
        theirs = ok(beta.dispatch("storage.trash", scope="work", path="mine.csv"))["trash_id"]
        ok(d.dispatch("storage.create", scope="work"))
        (files / "work/mine.csv").write_bytes(b"acme")
        mine = trash(d, scope="work", path="mine.csv")
        swap_for_link(slot_of(home, mine), slot_of(home, theirs, "beta"), link, link_kind)
        err(restore(d, mine), "TRASH_LINKED")
        assert not os.path.lexists(files / "work/mine.csv")
        assert (slot_of(home, theirs, "beta") / "data").read_bytes() == b"BETA ONLY"
        ok(beta.dispatch("storage.restore", trash_id=theirs))
        assert (home / "tenants/beta/files/work/mine.csv").read_bytes() == b"BETA ONLY"


def test_a_scopes_data_swapped_for_a_link_is_refused_and_the_scope_stays_in_the_trash(
    d, home, files, away, link, link_kind
):
    ok(d.dispatch("storage.create", scope="old"))
    tid = trash(d, scope="old")
    swap_for_link(slot_of(home, tid) / "data", away, link, link_kind)
    err(restore(d, tid), "TRASH_LINKED")
    assert not os.path.lexists(files / "old")
    err(d.dispatch("storage.show", scope="old"), "SCOPE_NOT_FOUND")
    assert sorted(os.listdir(away)) == ["keep.txt"]


def test_a_trash_folder_that_leads_elsewhere_is_refused(d, home, work, away, link, link_kind):
    tid = trash(d, path="raw/a.csv")
    trash_folder = home / "tenants/acme/temp/trash"
    moved = away / "trash"
    os.rename(trash_folder, moved)
    link(trash_folder, moved, link_kind)
    err(restore(d, tid), "PATH_OUTSIDE_SCOPE")
    assert not os.path.lexists(work / "raw/a.csv") and (moved / tid / "data").exists()


# -- who restores, and at what level --------------------------------------------------------------


def test_a_restore_refuses_data_stricter_than_its_scope_now(d, files):
    ok(d.dispatch("storage.create", scope="sec", classification="restricted"))
    (files / "sec/secret.txt").write_bytes(b"secret")
    tid = trash(d, scope="sec", path="secret.txt")
    ok(d.dispatch("storage.mark", scope="sec", classification="public"))
    e = err(restore(d, tid), "CLASSIFICATION_BLOCKED")
    assert "--allow-classification restricted" in e.hint
    assert not (files / "sec/secret.txt").exists()
    report = ok(restore(d, tid, allow_classification="restricted"))
    assert report["classification_override"]["value"] == "restricted"
    assert (files / "sec/secret.txt").read_bytes() == b"secret"


def test_a_module_restores_into_a_user_scope_as_it_writes_there(d, work):
    tid = trash(d, path="raw/a.csv")
    report = ok(as_(d, "notes", "storage.restore", trash_id=tid))
    assert report["path"] == "raw/a.csv" and (work / "raw/a.csv").read_bytes() == b"12345"


def test_trash_list_lists_every_item_and_marks_the_dropped_lake_tables(d, work):
    assert ok(d.dispatch("storage.trash_list")) == {"trash": [], "trash_days": 7}
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    plain = trash(d, path="raw/a.csv")
    table = ok(as_(d, "dataset", "storage.trash", scope="erp", path="orders"))["trash_id"]
    listed = ok(d.dispatch("storage.trash_list"))["trash"]
    assert [(i["trash_id"], i["scope"], i["path"], i["kind"], i["lake_table"]) for i in listed] == [
        (plain, "work/q3", "raw/a.csv", "file", False),
        (table, "erp", "orders", "folder", True),
    ]
    assert {"bytes", "size", "deleted_at", "age"} <= set(listed[0])
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    assert [i["scope_id"] for i in listed] == [ids["work/q3"], ids["erp"]]
    result = d.dispatch("storage.trash_list")
    assert (result.metrics["items"], result.classification) == (2, None)


def test_trash_list_tells_two_scopes_of_one_name_apart_by_id(d):
    """A scope trashed, and another made and trashed since under its name: a module that kept
    the first one's id finds which item holds it."""
    ids = []
    for _ in range(2):
        ok(d.dispatch("storage.create", scope="work/again"))
        ids.append(ok(d.dispatch("storage.show", scope="work/again"))["id"])
        ok(d.dispatch("storage.trash", scope="work/again"))
    listed = ok(d.dispatch("storage.trash_list"))["trash"]
    assert [(i["kind"], i["scope"], i["scope_id"]) for i in listed] == [
        ("scope", "work/again", ids[0]),
        ("scope", "work/again", ids[1]),
    ]
