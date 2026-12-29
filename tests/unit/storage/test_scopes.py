"""Scopes: create, show, list, mark, rename and move, their names, and that no scope sits
inside another."""

from __future__ import annotations

import os
import sys

import pytest

from toft.core.tenant import TenantContext
from toft.storage.catalog import StorageCatalog

from .conftest import err, ok


def rows(home) -> list[dict]:
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        return [r.report() for r in cat.scopes()]


# -- create -----------------------------------------------------------------------------------


def test_create_makes_a_folder_scope_with_its_row_and_reports_its_scoped_path(d, home, files):
    report = ok(d.dispatch("storage.create", scope="work/2026-q3", purpose="Q3 numbers"))
    assert report["scoped_path"] == "work/2026-q3:"
    assert report["path"] == str(files / "work" / "2026-q3")
    assert (files / "work/2026-q3").is_dir()
    if sys.platform != "win32":
        assert (files / "work/2026-q3").stat().st_mode & 0o777 == 0o700
    (row,) = rows(home)
    assert {k: row[k] for k in ("name", "kind", "status", "classification", "purpose")} == {
        "name": "work/2026-q3",
        "kind": "folder",
        "status": "open",
        "classification": None,
        "purpose": "Q3 numbers",
    }
    assert row["owner"] is None and row["created_at"] == row["updated_at"]
    assert report["id"] == row["id"]


@pytest.mark.parametrize("kind", ["project", "lake"])
def test_create_makes_a_project_or_a_lake(d, files, kind):
    report = ok(d.dispatch("storage.create", scope="erp", kind=kind, classification="internal"))
    assert (report["kind"], report["classification"]) == (kind, "internal")
    assert (files / "erp").is_dir()


@pytest.mark.parametrize("kind", ["runtime", "store", "temp"])
def test_a_kind_toft_makes_itself_is_kind_reserved(d, files, kind):
    e = err(d.dispatch("storage.create", scope="py312", kind=kind), "KIND_RESERVED")
    if kind == "runtime":
        assert "toft runtimes create NAME" in e.hint
    assert not (files / "py312").exists()


def test_a_name_in_use_is_scope_exists_with_free_names(d):
    ok(d.dispatch("storage.create", scope="work"))
    e = err(d.dispatch("storage.create", scope="work"), "SCOPE_EXISTS")
    assert "work-2, work-3, work-4" in e.hint and "toft storage show work" in e.hint


@pytest.mark.parametrize(
    "asked",
    [
        {"scope": "work"},
        {"scope": "work/q3"},
        {"scope": "runtimes"},
        {"scope": "Raw"},
        {"scope": "file/x"},
        {"scope": "x", "kind": "temp"},
        {"scope": "x", "alias": "x"},
        {"scope": "x", "project": {"kind": "script"}},
        {"scope": "x", "purpose": "a\ud800b"},
        {"scope": "x", "purpose": "password: Zk4mTz9wQx1"},
        {"scope": "x/lake", "kind": "lake"},
        {"scope": "full", "kind": "lake"},
    ],
)
def test_a_dry_run_of_create_refuses_what_create_does_and_makes_nothing(d, home, files, asked):
    ok(d.dispatch("storage.create", scope="work"))
    ok(d.dispatch("storage.create", scope="lake", kind="lake"))
    (files / "file").write_bytes(b"x")
    (files / "full").mkdir()
    (files / "full/a.csv").write_bytes(b"x")
    before = rows(home)
    asked_first = d.dispatch("storage.create", dry_run=True, **asked)
    assert rows(home) == before and not (files / "x").exists()
    done = d.dispatch("storage.create", **asked)
    assert [(e.code, e.message) for e in asked_first.errors] == [
        (e.code, e.message) for e in done.errors
    ]
    assert done.errors


def test_a_dry_run_of_create_says_what_the_scope_would_be(d, home, files):
    report = ok(d.dispatch("storage.create", scope="work/raw", purpose="Rates", dry_run=True))
    assert report["dry_run"] is True and "id" not in report
    assert (report["name"], report["kind"], report["purpose"]) == ("work/raw", "folder", "Rates")
    assert rows(home) == [] and list(files.iterdir()) == []


def test_an_existing_folder_is_adopted_and_said_so(d, files):
    (files / "old").mkdir()
    (files / "old/a.csv").write_bytes(b"x")
    report = ok(d.dispatch("storage.create", scope="old"))
    assert "already existed" in report["note"]
    assert (files / "old/a.csv").read_bytes() == b"x"


def test_a_file_in_the_way_leaves_no_row(d, home, files):
    (files / "work").write_bytes(b"a file")
    err(d.dispatch("storage.create", scope="work/q3"), "FILE_IN_THE_WAY")
    assert rows(home) == []


def test_text_with_a_lone_surrogate_is_refused(d):
    err(d.dispatch("storage.create", scope="work", purpose="a\ud800b"), "INVALID_PARAMS")


# -- names ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["a", "work/2026-q3", "a.b/c_d/e-f", "/".join("abcdefgh"), "x" * 100, "com10"]
)
def test_a_scope_name_follows_the_rule(d, name):
    ok(d.dispatch("storage.create", scope=name))


@pytest.mark.parametrize(
    "name",
    [
        "/".join("abcdefghi"),  # 9 deep
        "Work",
        "work/",
        "/work",
        "work//q3",
        "_work",
        "x" * 101,
        "work/con",
        "nul.txt",
        "COM1",
        "lpt¹.log",
        "work.",
        "work/q3.",
        "..",
        "work/../beta",
        "C:\\x",
        "C:",
        "\\\\host\\share",
        "\\\\?\\C:\\x",
        "w\u2215x",
        "w\\x",
        "a:b",
        "",
    ],
)
def test_any_other_name_is_invalid_name_and_never_echoed(d, files, name):
    e = err(d.dispatch("storage.create", scope=name), "INVALID_NAME")
    if len(name) > 2:
        assert name not in e.message + e.hint
    assert os.listdir(files) == []


@pytest.mark.parametrize(
    ("first", "second", "where"),
    [("work", "work/q3", "inside"), ("work/q3", "work", "above"), ("a/b", "a/b/c/d", "inside")],
)
def test_a_scope_never_sits_inside_another_or_above_it(d, first, second, where):
    ok(d.dispatch("storage.create", scope=first))
    e = err(d.dispatch("storage.create", scope=second), "SCOPE_NESTED")
    assert where in e.message


def test_scopes_beside_each_other_in_a_group_are_fine(d):
    for name in ("work/q3", "work/q4", "work-old", "workers/a"):
        ok(d.dispatch("storage.create", scope=name))


def test_rename_or_move_into_or_above_a_scope_is_scope_nested(d):
    for name in ("work/q3", "work/q4", "solo", "a/b"):
        ok(d.dispatch("storage.create", scope=name))
    err(d.dispatch("storage.move", scope="solo", under="a/b"), "SCOPE_NESTED")  # inside
    err(d.dispatch("storage.move", scope="a/b", under="solo"), "SCOPE_NESTED")
    ok(d.dispatch("storage.create", scope="x/y"))
    err(d.dispatch("storage.move", scope="solo", under="x/y"), "SCOPE_NESTED")
    # a scope named like a group above others
    ok(d.dispatch("storage.create", scope="g/h/i"))
    err(d.dispatch("storage.rename", scope="solo", new="g"), "SCOPE_NESTED")  # above g/h/i
    ok(d.dispatch("storage.create", scope="top"))
    err(d.dispatch("storage.move", scope="top", under="g/h/i"), "SCOPE_NESTED")


def test_scope_name_params_refuse_paths_too(d):
    ok(d.dispatch("storage.create", scope="work"))
    for bad in ("..", "../beta", "C:\\x", "\\\\host\\share", "/etc"):
        err(d.dispatch("storage.rename", scope="work", new=bad), "INVALID_NAME")
        err(d.dispatch("storage.move", scope="work", under=bad), "INVALID_NAME")
        err(d.dispatch("storage.show", scope=bad), "INVALID_NAME")
        err(d.dispatch("storage.list", under=bad), "INVALID_NAME")


# -- show, list -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("under", "near"),
    [("wrok", "work"), ("work/q", "work/q3"), ("erp/", None), ("zzz", None)],
)
def test_a_group_that_nobody_is_in_says_so_with_the_closest(d, under, near):
    for name in ("work/q3/raw", "work/q3/clean", "solo"):
        ok(d.dispatch("storage.create", scope=name))
    listed = d.dispatch("storage.list", under=under)
    assert ok(listed)["scopes"] == []
    (said,) = listed.warnings
    assert said.code == "GROUP_NOT_FOUND" and repr(under.rstrip("/")) in said.message
    assert "toft storage list" in said.hint
    assert ("Did you mean" in said.hint) is (near is not None)
    if near is not None:
        assert f"Did you mean `{near}`?" in said.hint


def test_a_group_with_no_scope_of_the_kind_asked_for_is_no_wrong_name(d):
    ok(d.dispatch("storage.create", scope="work/q3"))
    itself = d.dispatch("storage.list", under="work/q3", kind="lake")  # the name of a scope
    assert ok(itself)["scopes"] == [] and itself.warnings == ()
    for narrowed in ({"kind": "lake"}, {"status": "archived"}, {"kind": "temp"}):
        listed = d.dispatch("storage.list", under="work", **narrowed)
        assert ok(listed)["scopes"] == [] and listed.warnings == ()
    assert d.dispatch("storage.list", kind="lake").warnings == ()


def test_show_gives_the_row_and_with_size_its_bytes(d, files):
    ok(d.dispatch("storage.create", scope="work", classification="confidential"))
    (files / "work/raw").mkdir()
    (files / "work/raw/a.csv").write_bytes(b"12345")
    (files / "work/b.txt").write_bytes(b"123")
    shown = ok(d.dispatch("storage.show", scope="work"))
    assert (shown["kind"], shown["classification"], "bytes" in shown) == (
        "folder",
        "confidential",
        False,
    )
    assert ok(d.dispatch("storage.show", scope="work", size=True))["bytes"] == 8


def test_show_of_a_missing_scope_suggests_the_closest(d):
    ok(d.dispatch("storage.create", scope="work"))
    e = err(d.dispatch("storage.show", scope="wrok"), "SCOPE_NOT_FOUND")
    assert "Did you mean `work`?" in e.hint


def test_list_filters_by_kind_status_and_group(d):
    ok(d.dispatch("storage.create", scope="work/q3"))
    ok(d.dispatch("storage.create", scope="work/q4", kind="project"))
    ok(d.dispatch("storage.create", scope="erp", kind="lake", classification="restricted"))
    ok(d.dispatch("storage.mark", scope="work/q3", status="done"))

    def names(**filters) -> list[str]:
        return [r["name"] for r in ok(d.dispatch("storage.list", **filters))["scopes"]]

    assert names() == ["erp", "work/q3", "work/q4"]
    assert names(kind="lake") == ["erp"]
    assert names(status="done") == ["work/q3"]
    assert names(under="work") == names(under="work/") == ["work/q3", "work/q4"]
    assert names(under="wor") == []  # a group is whole segments
    (erp,) = ok(d.dispatch("storage.list", kind="lake"))["scopes"]
    assert {"kind", "status", "classification", "updated_at"} <= erp.keys()
    assert (erp["classification"], erp["status"]) == ("restricted", "open")


def test_reads_make_no_catalog(d, home):
    assert ok(d.dispatch("storage.list")) == {"scopes": []}
    err(d.dispatch("storage.show", scope="work"), "SCOPE_NOT_FOUND")
    assert not (home / "tenants/acme/catalogs/storage.sqlite").exists()


# -- mark -------------------------------------------------------------------------------------


def test_mark_sets_status_classification_and_purpose(d):
    ok(d.dispatch("storage.create", scope="work", purpose="old"))
    for status in ("done", "archived", "open"):
        assert ok(d.dispatch("storage.mark", scope="work", status=status))["status"] == status
    marked = ok(d.dispatch("storage.mark", scope="work", classification="public", purpose=""))
    assert (marked["classification"], marked["purpose"]) == ("public", None)
    assert marked["updated_at"] >= marked["created_at"]
    err(d.dispatch("storage.mark", scope="work"), "INVALID_PARAMS")
    err(d.dispatch("storage.mark", scope="work", status="gone"), "INVALID_PARAMS")


def test_a_scopes_kind_never_changes(d):
    ok(d.dispatch("storage.create", scope="work"))
    e = err(d.dispatch("storage.mark", scope="work", kind="lake"), "KIND_FIXED")
    assert "--kind lake" in e.hint
    assert ok(d.dispatch("storage.show", scope="work"))["kind"] == "folder"


# -- rename, move -----------------------------------------------------------------------------


def test_rename_moves_the_folder_and_the_row(d, files):
    ok(d.dispatch("storage.create", scope="work/q3"))
    (files / "work/q3/a.csv").write_bytes(b"x")
    report = ok(d.dispatch("storage.rename", scope="work/q3", new="2026-q3"))
    assert (report["from"], report["to"]) == ("work/q3", "work/2026-q3")
    assert (files / "work/2026-q3/a.csv").read_bytes() == b"x"
    assert not (files / "work/q3").exists()
    ok(d.dispatch("storage.show", scope="work/2026-q3"))
    err(d.dispatch("storage.show", scope="work/q3"), "SCOPE_NOT_FOUND")


def test_rename_to_a_name_in_use_offers_free_names(d):
    ok(d.dispatch("storage.create", scope="work/a"))
    ok(d.dispatch("storage.create", scope="work/b"))
    e = err(d.dispatch("storage.rename", scope="work/a", new="b"), "SCOPE_EXISTS")
    assert "b-2, b-3, b-4" in e.hint and "toft storage rename work/a b-2" in e.hint


def test_a_dry_run_moves_nothing(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    report = ok(d.dispatch("storage.rename", scope="work", new="play", dry_run=True))
    assert report["dry_run"] is True and (files / "work").is_dir()
    assert not (files / "play").exists()


def test_move_puts_a_scope_in_another_group_or_the_top(d, files):
    ok(d.dispatch("storage.create", scope="work/q3"))
    assert ok(d.dispatch("storage.move", scope="work/q3", under="archive/2026"))["to"] == (
        "archive/2026/q3"
    )
    assert (files / "archive/2026/q3").is_dir()
    assert ok(d.dispatch("storage.move", scope="archive/2026/q3"))["to"] == "q3"
    assert (files / "q3").is_dir()


def test_a_move_that_fails_puts_the_row_back(d, files, monkeypatch):
    ok(d.dispatch("storage.create", scope="work"))

    def refuse(*args, **kwargs):
        raise OSError(5, "refused")

    monkeypatch.setattr(os, "rename", refuse)
    assert d.dispatch("storage.rename", scope="work", new="play").errors
    monkeypatch.undo()
    ok(d.dispatch("storage.show", scope="work"))
    assert (files / "work").is_dir() and not (files / "play").exists()


@pytest.mark.parametrize(
    ("operation", "args"), [("storage.rename", {"new": "play"}), ("storage.move", {"under": "big"})]
)
def test_a_scope_whose_folder_is_gone_gets_no_new_name(d, files, tmp_path, operation, args):
    """An empty folder under the new one would hide where it went."""
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work").rename(tmp_path / "work")
    for dry_run in (True, False):
        err(d.dispatch(operation, scope="work", dry_run=dry_run, **args), "SCOPE_FOLDER_MISSING")
    assert os.listdir(files) == [] and ok(d.dispatch("storage.show", scope="work"))
    tid = ok(d.dispatch("storage.trash", scope="work"))["trash_id"]  # as the hint says
    ok(d.dispatch("storage.restore", trash_id=tid))
    assert (files / "work").is_dir()  # it had none as it went


def test_a_scope_whose_folder_leads_elsewhere_is_refused(d, files, home, link, link_kind):
    ok(d.dispatch("storage.create", scope="work"))
    os.rmdir(files / "work")
    link(files / "work", home / "tenants/beta/files", link_kind)
    for result in (
        d.dispatch("storage.show", scope="work", size=True),
        d.dispatch("storage.path", scope="work"),
        d.dispatch("storage.rename", scope="work", new="play"),
        d.dispatch("storage.trash", scope="work"),
    ):
        err(result, "PATH_OUTSIDE_SCOPE")
    assert (home / "tenants/beta/files").is_dir()
