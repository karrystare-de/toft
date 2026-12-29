"""storage.trash: a scope, or a path in one, goes to the tenant's trash in one move, with a
row; a dry run moves nothing, and a file another program
holds open leaves everything where it was."""

from __future__ import annotations

import json
import os
import sys

import pytest

from toft.core import paths
from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog

from .conftest import err, ok


@pytest.fixture
def work(d, files):
    ok(d.dispatch("storage.create", scope="work/q3", purpose="Q3"))
    (files / "work/q3/raw").mkdir()
    (files / "work/q3/raw/a.csv").write_bytes(b"12345")
    return files / "work/q3"


def trash_rows(home) -> list[dict]:
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        return cat.query("SELECT id, scope, relative_path, kind, deleted_at, snapshot FROM trash")


def slots(home) -> list[str]:
    folder = home / "tenants/acme/temp/trash"
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def test_trashing_a_scope_moves_its_folder_and_row(d, home, work):
    report = ok(d.dispatch("storage.trash", scope="work/q3"))
    tid = report["trash_id"]
    assert report == {"trash_id": tid, "scope": "work/q3", "kind": "scope", "path": None,
                      "bytes": 5, "restore": f"toft storage restore {tid}"}  # fmt: skip
    assert not work.exists()
    slot = home / "tenants/acme/temp/trash" / tid
    assert (slot / "data/raw/a.csv").read_bytes() == b"12345"
    assert json.loads((slot / "origin.json").read_text(encoding="utf-8"))["scope"] == "work/q3"
    (row,) = trash_rows(home)
    assert (row["id"], row["scope"], row["relative_path"], row["kind"]) == (
        tid,
        "work/q3",
        None,
        "scope",
    )
    assert row["deleted_at"] and json.loads(row["snapshot"])["purpose"] == "Q3"
    err(d.dispatch("storage.show", scope="work/q3"), "SCOPE_NOT_FOUND")
    ok(d.dispatch("storage.create", scope="work/q3"))  # the name is free again


def test_origin_json_is_written_whole_never_in_place(d, home, work, monkeypatch):
    from toft.storage import trash as module

    written: list[str] = []

    def spy(path, data):
        written.append(path.name)
        real(path, data)

    real = module.write_atomic
    monkeypatch.setattr(module, "write_atomic", spy)
    report = ok(d.dispatch("storage.trash", scope="work/q3", path="raw/a.csv"))
    assert written == ["origin.json"]
    slot = home / "tenants/acme/temp/trash" / report["trash_id"]
    assert sorted(os.listdir(slot)) == ["data", "origin.json"]  # no staged file left


def test_trashing_a_path_moves_only_it(d, home, work):
    report = ok(d.dispatch("storage.trash", scope="work/q3", path="raw\\a.csv"))
    assert (report["kind"], report["path"], report["bytes"]) == ("file", "raw/a.csv", 5)
    assert not (work / "raw/a.csv").exists() and (work / "raw").is_dir()
    ok(d.dispatch("storage.show", scope="work/q3"))  # the scope stays
    assert ok(d.dispatch("storage.trash", scope="work/q3", path="raw"))["kind"] == "folder"
    assert [r["relative_path"] for r in trash_rows(home)] == ["raw/a.csv", "raw"]


def test_a_dry_run_lists_what_would_go_and_moves_nothing(d, home, work):
    report = ok(d.dispatch("storage.trash", scope="work/q3", dry_run=True))
    assert report["dry_run"] is True and report["bytes"] == 5 and "trash_id" not in report
    report = ok(d.dispatch("storage.trash", scope="work/q3", path="raw/a.csv", dry_run=True))
    assert (report["kind"], report["dry_run"]) == ("file", True)
    assert (work / "raw/a.csv").exists() and trash_rows(home) == [] and slots(home) == []


def test_a_missing_path_suggests_the_closest(d, work):
    e = err(d.dispatch("storage.trash", scope="work/q3", path="raw/b.csv"), "FILE_NOT_FOUND")
    assert "Did you mean `a.csv`?" in e.hint and "b.csv" not in e.message


def test_the_scope_folder_itself_is_trashed_without_a_path(d, work):
    e = err(d.dispatch("storage.trash", scope="work/q3", path="."), "INVALID_PARAMS")
    assert "toft storage trash work/q3" in e.hint


def test_a_whole_modules_scope_is_refused(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="a.md"))
    e = err(d.dispatch("storage.trash", scope="notes"), "SCOPE_OWNED")
    assert "notes.call, notes.write" in e.hint
    assert (files / "notes/a.md").exists()


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("path", [None, "raw"])
def test_a_folder_that_cannot_be_listed_is_refused_and_nothing_moves(
    d, home, work, locked, path, dry_run
):
    locked(work / "raw")
    given = {"scope": "work/q3", "path": path, "dry_run": dry_run}
    e = err(d.dispatch("storage.trash", **given), "FOLDER_UNREADABLE")
    # the command that opens it, and nothing that the system said
    assert ("takeown" if sys.platform == "win32" else "chmod") in e.hint and "raw" in e.hint
    assert "elsewhere" not in str(e)
    assert (work / "raw/a.csv").exists() and trash_rows(home) == [] and slots(home) == []


def test_what_lies_too_deep_for_a_plain_path_counts_in_the_size(d, work, short_paths):
    """With Windows' long paths off a folder past the limit was empty, to toft."""
    deep = paths.long_form(work / "raw" / ("d" * 100) / ("e" * 100) / ("f" * 60))
    os.makedirs(deep)
    (deep / "b.csv").write_bytes(b"123")
    assert ok(d.dispatch("storage.trash", scope="work/q3", dry_run=True))["bytes"] == 8


def _hold_open(path):
    """Hold `path` open as Excel does: no sharing for delete (Python's open on Windows)."""
    return open(path, "rb")  # noqa: SIM115


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to move an open file")
@pytest.mark.parametrize("path", [None, "raw", "raw/a.csv"])
def test_a_file_held_open_on_windows_is_resource_busy_and_nothing_moves(d, home, work, path):
    with _hold_open(work / "raw/a.csv"):
        e = err(d.dispatch("storage.trash", scope="work/q3", path=path), "RESOURCE_BUSY")
        assert "Close the program" in e.hint and "nothing was changed" in e.hint
    assert (work / "raw/a.csv").read_bytes() == b"12345"
    assert trash_rows(home) == [] and slots(home) == []
    ok(d.dispatch("storage.show", scope="work/q3"))


def test_a_refused_move_is_resource_busy_and_nothing_moves(d, home, work, monkeypatch):
    def busy(src, dst):
        error = PermissionError(13, "The process cannot access the file")
        if sys.platform != "win32":
            error.winerror = 32  # what Windows says of a file another program holds open
        raise error

    if sys.platform == "win32":
        pytest.skip("covered with a file really held open")
    monkeypatch.setattr(os, "rename", busy)
    err(d.dispatch("storage.trash", scope="work/q3"), "RESOURCE_BUSY")
    monkeypatch.undo()
    assert (work / "raw/a.csv").exists() and trash_rows(home) == [] and slots(home) == []
    ok(d.dispatch("storage.show", scope="work/q3"))
