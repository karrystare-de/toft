"""storage.path: a ScopedPath into a scope, to read for anyone and to write for its owner.
Every path param refuses `..`, a drive, an absolute path or a root, a link or junction that
leads out, and another tenant's folder: `relative` of storage.path and `path` of
storage.trash, each case on every platform (junctions on Windows too)."""

from __future__ import annotations

import shutil

import pytest

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath

from .conftest import as_, err, ok

ESCAPES = [
    "..",
    "../beta",
    "raw/../../x",
    "raw\\..\\..\\x",
    "/etc/passwd",
    "/",
    "\\",
    "\\\\host\\share\\x",
    "//host/share/x",
    "\\\\?\\C:\\x",
    "\\\\.\\C:\\x",
    "C:\\Windows",
    "C:x",
    "c:",
]
BAD_NAMES = ["CON", "raw/nul.txt", "a.csv.", "a.csv ", "a.csv:stream"]


@pytest.fixture
def work(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work/raw").mkdir()
    (files / "work/raw/a.csv").write_bytes(b"id\n1\n")
    return files / "work"


def path_of(d, scope: str, relative: str = "", **more) -> ScopedPath:
    result = d.dispatch("storage.path", scope=scope, relative=relative, **more)
    ok(result)
    return result.value


def test_path_gives_a_scoped_path_to_read(d, work):
    result = d.dispatch("storage.path", scope="work", relative="raw/a.csv")
    report = ok(result)
    assert (report["scope"], report["relative"], report["writable"]) == (
        "work",
        "raw/a.csv",
        False,
    )
    assert report["path"] == str(work.resolve() / "raw" / "a.csv")
    path = result.value
    assert isinstance(path, ScopedPath) and path.read_bytes() == b"id\n1\n"
    with pytest.raises(HandlerError) as caught:
        path.write_bytes(b"x")
    assert caught.value.code == "PATH_READ_ONLY"


def test_path_says_the_level_of_its_scope_and_of_what_is_under_it(d, files):
    """A reader rates rows by where a file is: no scope lies inside another, so what is
    under a path has its scope's level, and a scope nobody classified is internal."""
    ok(d.dispatch("storage.create", scope="hr", classification="confidential"))
    ok(d.dispatch("storage.create", scope="work"))
    (files / "hr/a.csv").write_bytes(b"id\n1\n")
    report = ok(d.dispatch("storage.path", scope="hr", relative="a.csv"))
    assert (report["scope"], report["kind"]) == ("hr", "folder")
    assert (report["scope_level"], report["level"]) == ("confidential", "confidential")
    report = ok(d.dispatch("storage.path", scope="work", relative="raw"))
    assert (report["scope_level"], report["level"]) == ("internal", "internal")


def test_the_user_gets_a_path_to_write_in_their_own_scope(d, work):
    path = path_of(d, "work", "raw/b.csv", write=True)
    assert path.writable
    path.write_bytes(b"b")
    assert (work / "raw/b.csv").read_bytes() == b"b"


def test_a_module_gets_no_path_to_write_in_a_users_scope(d, work):
    e = err(as_(d, "notes", "storage.path", scope="work", relative="x", write=True), "SCOPE_OWNED")
    assert "storage.write_file" in e.hint
    assert ok(as_(d, "notes", "storage.path", scope="work", relative="raw/a.csv"))  # reads


@pytest.mark.parametrize("relative", ESCAPES)
def test_every_escape_in_relative_is_outside_the_scope(d, work, relative):
    for write in (False, True):
        e = err(d.dispatch("storage.path", scope="work", relative=relative, write=write),
                "PATH_OUTSIDE_SCOPE")  # fmt: skip
        assert len(relative) <= 2 or relative not in e.message + e.hint


@pytest.mark.parametrize("path", ESCAPES)
def test_every_escape_in_trashs_path_is_outside_the_scope(d, work, path):
    for dry_run in (True, False):
        err(d.dispatch("storage.trash", scope="work", path=path, dry_run=dry_run),
            "PATH_OUTSIDE_SCOPE")  # fmt: skip
    assert (work / "raw/a.csv").exists()


@pytest.mark.parametrize("name", BAD_NAMES)
def test_a_name_windows_refuses_is_invalid_in_every_path_param(d, work, name):
    err(d.dispatch("storage.path", scope="work", relative=name), "INVALID_NAME")
    err(d.dispatch("storage.trash", scope="work", path=name), "INVALID_NAME")


def test_a_link_that_leads_out_is_outside_the_scope_in_every_path_param(
    d, work, home, tmp_path, link, link_kind
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"not toft's")
    link(work / "out", outside, link_kind)
    link(work / "beta", home / "tenants/beta/files", link_kind)
    for relative in ("out/secret.txt", "out/new.txt", "beta/x.csv"):
        err(d.dispatch("storage.path", scope="work", relative=relative), "PATH_OUTSIDE_SCOPE")
        err(d.dispatch("storage.path", scope="work", relative=relative, write=True),
            "PATH_OUTSIDE_SCOPE")  # fmt: skip
        err(d.dispatch("storage.trash", scope="work", path=relative), "PATH_OUTSIDE_SCOPE")
    # the link itself is the scope's: trashing it takes the link, never what it leads to
    trashed = ok(d.dispatch("storage.trash", scope="work", path="out"))
    assert trashed["kind"] == "link" and (outside / "secret.txt").read_bytes() == b"not toft's"


def test_a_link_planted_after_the_path_was_given_is_refused_at_use(
    d, work, tmp_path, link, link_kind
):
    outside = tmp_path / "outside"
    outside.mkdir()
    path = path_of(d, "work", "raw/b.csv", write=True)
    shutil.rmtree(work / "raw")
    link(work / "raw", outside, link_kind)
    with pytest.raises(HandlerError) as caught:
        path.write_bytes(b"sneaked")
    assert caught.value.code == "PATH_OUTSIDE_SCOPE"
    assert list(outside.iterdir()) == []


def test_an_unknown_scope_is_scope_not_found(d, work):
    e = err(d.dispatch("storage.path", scope="wrok"), "SCOPE_NOT_FOUND")
    assert "`work`" in e.hint


def test_a_path_to_write_on_an_archived_tenant_is_refused(d, work, home):
    from dataclasses import replace

    from toft.core.tenant import TenantContext
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.storage import MODULE

    archived = replace(TenantContext.at(home, "acme"), archived=True)
    with Dispatcher(archived, {}, NullRunStore()) as old:
        old.register(MODULE)
        err(old.dispatch("storage.path", scope="work", relative="x", write=True),
            "TENANT_ARCHIVED")  # fmt: skip
        assert ok(old.dispatch("storage.path", scope="work", relative="raw/a.csv"))


def test_an_archived_tenant_makes_no_module_scope(home):
    from dataclasses import replace

    from toft.core.config import ModuleConfig
    from toft.core.tenant import TenantContext
    from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome
    from toft.storage import MODULE

    class Read(Handler):
        name, module, safety_tier = "notes.read", "notes", "S0"

        def on_handle(self, request):
            return Outcome(report=self.context.dispatch("storage.path", scope="notes").report)

    archived = replace(TenantContext.at(home, "acme"), archived=True)
    with Dispatcher(archived, {}, NullRunStore()) as old:
        old.register(MODULE)
        old.register(ModuleSpec("notes", ModuleConfig, (Read,), owns_scope=True))
        err(old.dispatch("notes.read"), "SCOPE_NOT_FOUND")
    assert not (home / "tenants/acme/files/notes").exists()
    assert not (home / "tenants/acme/catalogs/storage.sqlite").exists()


def test_no_path_to_write_where_the_scope_s_folder_is_gone(d, work, files, tmp_path):
    """Made again, an empty folder would hide where the scope's went (moved by hand)."""
    ok(d.dispatch("storage.create", scope="lk", kind="lake"))
    for scope, by in (("work", ""), ("lk", "dataset")):
        (files / scope).rename(tmp_path / scope)
        args = {"scope": scope, "relative": "x", "write": True}
        res = as_(d, by, "storage.path", **args) if by else d.dispatch("storage.path", **args)
        e = err(res, "SCOPE_FOLDER_MISSING")
        assert f"toft storage show {scope}" in e.hint and not (files / scope).exists()
        ok(d.dispatch("storage.path", scope=scope, relative="x"))  # a read says what is there
        (tmp_path / scope).rename(files / scope)
        ok(as_(d, by, "storage.path", **args) if by else d.dispatch("storage.path", **args))


def test_a_module_s_own_scope_is_made_again(d, files):
    ok(d.dispatch("notes.write", scope="notes", relative="a.txt"))
    (files / "notes").rename(files / "away")
    ok(d.dispatch("notes.write", scope="notes", relative="b.txt"))
    assert (files / "notes/b.txt").exists()
