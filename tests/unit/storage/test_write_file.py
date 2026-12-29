"""storage.write_file and storage.mkdir: every name tested first, then the gate, the level,
`if_exists` and the write itself, staged beside the target and moved into place; a dry run
takes every step but the last. A staged file comes only from a temp scope of the session."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

import toft
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.paths import LONG_PATHS_HINT
from toft.core.scoped_paths import ScopedPath
from toft.testing import act_as_looked_up, held_open, on_each_move

from .conftest import as_, err, ok
from .test_runtime_scopes import RUNTIMES, make_sealed

HELLO_SHA = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"  # b"hello"
CASE_BLIND = sys.platform in ("win32", "darwin")


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work"))
    return files / "work"


def write(d, value=b"hello", **params):
    return d.dispatch("storage.write_file", value, **{"scope": "work", **params})


def short_name(path: Path) -> str:
    """`path` in Windows' 8.3 form, or skip where the volume makes no short names."""
    if sys.platform != "win32":
        pytest.skip("only Windows has 8.3 names")
    get = ctypes.windll.kernel32.GetShortPathNameW
    buffer = ctypes.create_unicode_buffer(1024)
    if not get(str(path), buffer, 1024) or buffer.value == str(path):
        pytest.skip("this volume makes no 8.3 names")
    return buffer.value


# -- writing bytes -----------------------------------------------------------------------------


def test_bytes_are_written_whole_with_folders_made(d, work):
    report = ok(write(d, path="raw/2026/a.csv"))
    assert report == {
        "path": str(work / "raw" / "2026" / "a.csv"),
        "scope": "work",
        "rel_path": "raw/2026/a.csv",
        "size": 5,
        "sha256": HELLO_SHA,
        "action": "written",
        "dry_run": False,
    }
    assert (work / "raw/2026/a.csv").read_bytes() == b"hello"
    assert sorted(os.listdir(work / "raw/2026")) == ["a.csv"]  # no staged file left


@pytest.mark.parametrize(
    "name, free",
    [(".env", ".env-2"), ("archive.tar.gz", "archive-2.tar.gz"), ("-x.csv", None)],
)
def test_a_free_name_keeps_the_extensions_and_never_starts_with_a_dash(d, work, name, free):
    """The free names FILE_EXISTS suggests, which copy_in and restore suggest too: the stem
    numbered before every extension, and none at all for a name a command line reads as a
    flag."""
    ok(write(d, path=name))
    e = err(write(d, path=name), "FILE_EXISTS")
    if free is None:
        assert "free name" not in e.hint and "another name" in e.hint and "-x-2" not in e.hint
    else:
        names = e.hint.rpartition("free name: ")[2].rstrip(".").split(", ")
        assert names[0] == free and not any(n.startswith("-") for n in names)


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_read_only_file_is_called_so_and_not_open_in_a_program(d, work, dry_run):
    """Windows says "access denied" of both; on POSIX a rename asks the folder alone."""
    old = work / "a.csv"
    old.write_bytes(b"mine")
    old.chmod(0o400)
    try:
        assert ok(write(d, path="a.csv", if_exists="skip"))["action"] == "skipped"
        res = write(d, path="a.csv", if_exists="overwrite", dry_run=dry_run)
        if sys.platform != "win32":
            assert ok(res)["action"] == ("would_overwrite" if dry_run else "overwritten")
            return
        e = err(res, "FILE_READ_ONLY")
        assert "a.csv" in e.message and "read-only" in e.message and "open" not in e.message
        assert f'attrib -r "{old}"' in e.hint and "a-2.csv" in e.hint
        assert old.read_bytes() == b"mine" and not os.access(old, os.W_OK)
    finally:
        old.chmod(0o600)


def test_a_file_that_goes_as_it_is_looked_at_is_written_anew(d, work, monkeypatch):
    """Another program deletes it a moment after toft saw it."""
    (work / "a.csv").write_bytes(b"old")
    real = ScopedPath.exists

    def exists(path: ScopedPath) -> bool:
        there = real(path)
        if path.name == "a.csv":
            (work / "a.csv").unlink(missing_ok=True)
        return there

    monkeypatch.setattr(ScopedPath, "exists", exists)
    assert ok(write(d, path="a.csv", if_exists="overwrite"))["action"] == "written"
    assert (work / "a.csv").read_bytes() == b"hello"


def test_if_exists_fail_overwrite_and_skip(d, work):
    ok(write(d, path="a.csv"))
    e = err(write(d, b"other", path="a.csv"), "FILE_EXISTS")
    assert "a.csv" in e.message and "--if-exists overwrite" in e.hint and "a-2.csv" in e.hint
    report = ok(write(d, b"other", path="a.csv", if_exists="skip"))
    assert (report["action"], report["size"], report["sha256"]) == ("skipped", 5, HELLO_SHA)
    assert (work / "a.csv").read_bytes() == b"hello"
    report = ok(write(d, b"other", path="a.csv", if_exists="overwrite"))
    assert report["action"] == "overwritten" and (work / "a.csv").read_bytes() == b"other"
    assert report["sha256"] == hashlib.sha256(b"other").hexdigest()


@pytest.mark.skipif(not CASE_BLIND, reason="only Windows and macOS ignore a name's case")
def test_a_name_differing_only_in_case_exists(d, work):
    ok(write(d, path="raw/a.csv"))
    err(write(d, path="RAW/A.CSV"), "FILE_EXISTS")
    err(write(d, path="raw/A.csv", dry_run=True), "FILE_EXISTS")


def test_a_folder_at_the_name_is_file_exists_whatever_if_exists(d, work):
    (work / "a.csv").mkdir()
    for how in ("fail", "overwrite", "skip"):
        e = err(write(d, path="a.csv", if_exists=how), "FILE_EXISTS")
        assert "as a folder" in e.message


def test_the_scope_folder_itself_is_no_file(d, work):
    err(write(d, path=""), "INVALID_PARAMS")


def test_a_value_that_is_no_bytes_is_refused(d, work):
    e = err(write(d, "text", path="a.csv"), "INVALID_PARAMS")
    assert "encode" in e.hint
    e = err(write(d, None, path="a.csv"), "INVALID_PARAMS")
    assert "toft storage copy-in" in e.hint


# -- names ---------------------------------------------------------------------------------------

BAD_NAMES = ["b.csv:stream", "b?.csv", "a\x00b", "nul", "com0.txt", "x.", "x ", "a\\b.csv",
             "x" * 256]  # fmt: skip


@pytest.mark.parametrize("name", BAD_NAMES)
@pytest.mark.parametrize("dry_run", [False, True])
def test_a_name_windows_refuses_or_changes_is_invalid_name_first(d, work, name, dry_run):
    # tested before anything else: the scope does not exist, the name still answers
    for scope in ("work", "nowhere"):
        e = err(write(d, path=f"raw/{name}", scope=scope, dry_run=dry_run), "INVALID_NAME")
        assert WINDOWS_NAME_RULE in e.hint and name not in e.message
    e = err(d.dispatch("storage.mkdir", scope="nowhere", path=f"{name}/x"), "INVALID_NAME")
    assert WINDOWS_NAME_RULE in e.hint
    assert os.listdir(work) == []


@pytest.mark.parametrize("path", ["../a.csv", "raw/../../a.csv", "/a.csv", "C:/a.csv"])
def test_leaving_the_scope_is_the_gates(d, work, path):
    err(write(d, path=path), "PATH_OUTSIDE_SCOPE")
    err(write(d, path=path, dry_run=True), "PATH_OUTSIDE_SCOPE")


def test_a_link_out_of_the_scope_is_refused(d, work, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    link(work / "out", outside, link_kind)
    for dry_run in (False, True):
        err(write(d, path="out/a.csv", dry_run=dry_run), "PATH_OUTSIDE_SCOPE")
    err(d.dispatch("storage.mkdir", scope="work", path="out/x"), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(outside) == []


def test_a_short_name_of_a_link_out_is_refused_too(d, work, tmp_path, link):
    outside = tmp_path / "outside"
    outside.mkdir()
    link(work / "a-long-link-name", outside, "junction" if sys.platform == "win32" else "symlink")
    short = Path(short_name(work / "a-long-link-name")).name
    err(write(d, path=f"{short}/a.csv"), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(outside) == []


def test_a_short_name_inside_the_scope_writes_into_the_long_one(d, work):
    (work / "a-long-folder-name").mkdir()
    short = Path(short_name(work / "a-long-folder-name")).name
    ok(write(d, path=f"{short}/a.csv"))
    assert (work / "a-long-folder-name/a.csv").read_bytes() == b"hello"


def test_a_file_on_the_way_is_not_a_folder(d, work):
    ok(write(d, path="a.txt"))
    for dry_run in (False, True):
        e = err(write(d, path="a.txt/deeper/b.txt", dry_run=dry_run), "NOT_A_FOLDER")
        assert "deeper/b.txt" in e.message
    err(d.dispatch("storage.mkdir", scope="work", path="a.txt/deeper"), "NOT_A_FOLDER")
    assert sorted(os.listdir(work)) == ["a.txt"]


def too_long(*args, **kwargs):
    raise OSError(errno.ENAMETOOLONG, "File name too long")


def test_a_path_too_long_leaves_no_folder(d, work, monkeypatch):
    real = os.mkdir

    def mkdir(path, *args, **kwargs):  # the second folder is past the system's limit
        if Path(path).name == "deeper":
            too_long()
        real(path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", mkdir)
    for call in (write(d, path="raw/deeper/a.csv"),
                 d.dispatch("storage.mkdir", scope="work", path="raw/deeper/x")):  # fmt: skip
        e = err(call, "PATH_TOO_LONG")
        assert e.hint == LONG_PATHS_HINT and e.category == "RESOURCE"
    assert os.listdir(work) == []


def test_a_file_too_long_to_move_into_place_leaves_no_folder(d, work, monkeypatch):
    on_each_move(monkeypatch, too_long)
    err(write(d, path="raw/a.csv"), "PATH_TOO_LONG")
    assert os.listdir(work) == []


def test_a_file_another_program_holds_is_resource_busy(d, work, monkeypatch):
    ok(write(d, path="a.csv"))

    def busy(source, target):
        raise held_open()

    on_each_move(monkeypatch, busy)
    e = err(write(d, b"two", path="a.csv", if_exists="overwrite"), "RESOURCE_BUSY")
    assert "Close" in e.hint
    monkeypatch.undo()
    assert sorted(os.listdir(work)) == ["a.csv"] and (work / "a.csv").read_bytes() == b"hello"


@pytest.mark.parametrize("how", ["fail", "skip", "overwrite"])
@pytest.mark.parametrize("from_temp", [False, True], ids=["bytes", "staged"])
def test_a_file_that_came_since_the_test_is_replaced_only_by_overwrite(
    d, work, stage, monkeypatch, how, from_temp
):
    def comes(source, target):
        if target == "a.csv" and not (work / "a.csv").exists():
            (work / "a.csv").write_bytes(b"theirs")

    src = stage() if from_temp else None
    on_each_move(monkeypatch, comes)
    args = {"path": "a.csv", "if_exists": how}
    res = staged(d, src, **args) if from_temp else write(d, **args)
    if how == "overwrite":
        ok(res)
        assert (work / "a.csv").read_bytes() == b"hello"
        return
    e = err(res, "FILE_EXISTS")
    assert e.message == "a.csv already exists in scope 'work'" and "a-2.csv" in e.hint
    assert (work / "a.csv").read_bytes() == b"theirs" and os.listdir(work) == ["a.csv"]


@pytest.mark.parametrize("how", ["fail", "skip", "overwrite"])
def test_a_link_that_leads_nowhere_is_in_the_way(d, work, link, how):
    link(work / "a.csv", work / "gone.csv")
    e = err(write(d, path="a.csv", if_exists=how), "FILE_EXISTS")
    assert e.message == "a.csv already exists in scope 'work' as a link that leads nowhere"
    assert os.listdir(work) == ["a.csv"]


@pytest.mark.parametrize("winerror", [5, 32])
def test_a_folder_made_where_another_program_holds_one_is_resource_busy(
    d, work, monkeypatch, winerror
):
    real = os.mkdir

    def busy(path, *args, **kwargs):
        if os.fspath(path).endswith("held"):
            exc = PermissionError(13, "in use")
            exc.winerror = winerror
            raise exc
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", busy)
    e = err(d.dispatch("storage.mkdir", scope="work", path="raw/held"), "RESOURCE_BUSY")
    assert "raw/held" in e.message and "nothing was changed" in e.hint
    err(write(d, path="raw/held/a.csv"), "RESOURCE_BUSY")
    monkeypatch.undo()
    assert os.listdir(work) == []


# -- dry runs ------------------------------------------------------------------------------------


def test_a_dry_run_says_what_it_would_do_and_writes_nothing(d, work):
    report = ok(write(d, path="raw/a.csv", dry_run=True))
    assert (report["action"], report["dry_run"], report["rel_path"]) == (
        "would_write", True, "raw/a.csv",
    )  # fmt: skip
    assert os.listdir(work) == []
    ok(write(d, path="raw/a.csv"))
    report = ok(write(d, b"x", path="raw/a.csv", if_exists="overwrite", dry_run=True))
    assert report["action"] == "would_overwrite"
    report = ok(write(d, b"x", path="raw/a.csv", if_exists="skip", dry_run=True))
    assert (report["action"], report["sha256"], report["size"]) == ("would_skip", HELLO_SHA, 5)
    err(write(d, b"x", path="raw/a.csv", dry_run=True), "FILE_EXISTS")
    assert (work / "raw/a.csv").read_bytes() == b"hello"


def test_a_dry_run_with_no_source_checks_the_target_alone(d, work):
    assert ok(write(d, None, path="a.csv", dry_run=True))["action"] == "would_write"
    err(write(d, "text", path="a.csv", dry_run=True), "INVALID_PARAMS")


def test_run_history_keeps_action_and_dry_run(create):
    create("acme")
    with toft.init(tenant="acme") as s:
        ok(s.dispatch("storage.create", scope="work"))
        wrote = s.dispatch("storage.write_file", b"hi", scope="work", path="a.csv")
        tried = s.dispatch("storage.write_file", b"hi", scope="work", path="b.csv", dry_run=True)
        found = ok(s.dispatch("runs.list", where="dry_run=true"))["runs"]
        assert [r["run_id"] for r in found] == [tried.run_id]
        shown = ok(s.dispatch("runs.show", run_id=wrote.run_id))
        kept = json.dumps(shown)
        assert '"action": "written"' in kept and '"dry_run": false' in kept


# -- the gate ------------------------------------------------------------------------------------


def test_a_lake_and_a_modules_scope_are_refused(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    for dry_run in (False, True):
        err(write(d, scope="erp", path="t.csv", dry_run=dry_run), "LAKE_READ_ONLY")
    # the lake's own module writes its tables in place, never through write_file
    err(as_(d, "dataset", "storage.write_file", scope="erp", path="t.csv", dry_run=True),
        "LAKE_READ_ONLY")  # fmt: skip
    ok(d.dispatch("notes.write", scope="notes", relative="a.md"))
    e = err(write(d, scope="notes", path="b.md"), "SCOPE_OWNED")
    assert "notes" in e.hint
    err(d.dispatch("storage.mkdir", scope="notes", path="x"), "SCOPE_OWNED")
    assert not (files / "notes/b.md").exists() and not (files / "erp/t.csv").exists()


def test_a_module_writes_into_the_users_scope_through_write_file(d, work):
    report = ok(as_(d, "notes", "storage.write_file", scope="work", path="n.md", dry_run=True))
    assert report["action"] == "would_write"
    assert ok(as_(d, "notes", "storage.mkdir", scope="work", path="n"))["created"] is True


def test_classification_is_checked_and_an_override_recorded(d, work):
    ok(d.dispatch("storage.mark", scope="work", classification="public"))
    for dry_run in (False, True):
        e = err(write(d, path="a.csv", dry_run=dry_run), "CLASSIFICATION_BLOCKED")
        assert "--allow-classification internal" in e.hint and "public" in e.message
    report = ok(write(d, path="a.csv", allow_classification="internal"))
    assert report["classification_override"] == {
        "value": "internal", "scope": "public", "allowed": "internal",
    }  # fmt: skip
    e = err(
        as_(d, "notes", "storage.write_file", scope="work", path="b.csv",
            classification="restricted", allow_classification="confidential", dry_run=True),
        "CLASSIFICATION_BLOCKED",
    )  # fmt: skip
    assert "restricted" in e.message


def test_an_override_is_recorded_in_its_run(create):
    create("acme")
    with toft.init(tenant="acme") as s:
        ok(s.dispatch("storage.create", scope="work", classification="public"))
        res = s.dispatch(
            "storage.write_file", b"hi", scope="work", path="a.csv", allow_classification="internal"
        )
        shown = ok(s.dispatch("runs.show", run_id=res.run_id))
        assert '"allow_classification": "internal"' in json.dumps(shown)


@pytest.fixture
def sealed(d, files):
    d.register(RUNTIMES)
    make_sealed(d, files)
    return d


@pytest.mark.parametrize("scope", ["runtimes/dev", "runtimes/store"])
@pytest.mark.parametrize("who", [None, "notes", "runtimes"])
def test_a_runtime_or_the_store_is_runtime_managed_for_every_caller(
    sealed, files, stage, scope, who
):
    def call(op, **args):
        return sealed.dispatch(op, **args) if who is None else as_(sealed, who, op, **args)

    err(call("storage.write_file", scope=scope, path="x.txt", dry_run=True), "RUNTIME_MANAGED")
    if who is None:
        err(write(sealed, scope=scope, path="x.txt"), "RUNTIME_MANAGED")
    else:
        src = stage()
        err(call("storage.write_file", scope=scope, path="x.txt", staged=str(src)),
            "RUNTIME_MANAGED")  # fmt: skip
        assert src.exists()
    err(call("storage.mkdir", scope=scope, path="x"), "RUNTIME_MANAGED")
    assert not (files / scope / "x.txt").exists() and not (files / scope / "x").exists()


def test_runtimes_is_no_scope(d, files):
    for dry_run in (False, True):
        e = err(write(d, scope="runtimes", path="x.txt", dry_run=dry_run), "SCOPE_NOT_FOUND")
        assert "plain folder" in e.message
    err(d.dispatch("storage.mkdir", scope="runtimes", path="x"), "SCOPE_NOT_FOUND")
    assert not (files / "runtimes").exists()


def test_a_temp_scope_is_written_by_storage_only(d, home):
    made = as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id)
    name = made.report["scope"]
    err(write(d, scope=name, path="x.txt"), "TEMP_MANAGED")
    err(as_(d, "notes", "storage.write_file", scope=name, path="x.txt", dry_run=True),
        "TEMP_MANAGED")  # fmt: skip


# -- staged files --------------------------------------------------------------------------------


@pytest.fixture
def stage(d, home):
    """`stage(name, data)`: a file in a temp scope the notes module made in this session;
    gives its OS path."""
    made = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))
    folder = Path(made["path"])

    def put(name: str = "s.csv", data: bytes = b"hello") -> Path:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    return put


def staged(d, src, **params):
    args = {"scope": "work", "path": "a.csv", **params}
    return as_(d, "notes", "storage.write_file", staged=str(src), **args)


def test_a_staged_file_is_moved_into_place(d, work, stage):
    src = stage("deep/s.csv")
    report = ok(staged(d, src, path="in/a.csv"))
    assert (report["action"], report["sha256"], report["size"]) == ("written", HELLO_SHA, 5)
    assert (work / "in/a.csv").read_bytes() == b"hello" and not src.exists()


def test_a_staged_dry_run_moves_nothing(d, work, stage):
    src = stage()
    assert ok(staged(d, src, dry_run=True))["action"] == "would_write"
    assert src.exists() and not (work / "a.csv").exists()


def test_staged_comes_only_from_a_temp_scope_of_the_session(d, home, work, stage, tmp_path):
    loose = tmp_path / "loose.csv"
    loose.write_bytes(b"x")
    (work / "in-scope.csv").write_bytes(b"x")
    folder = stage().parent
    for path in (loose, work / "in-scope.csv", folder, home / "tenants/acme/temp/scopes"):
        for dry_run in (False, True):
            err(staged(d, path, dry_run=dry_run), "NOT_STAGED")
    err(staged(d, folder / ".." / ".." / ".." / "files" / "work" / "in-scope.csv"), "NOT_STAGED")
    (folder / "sub").mkdir()
    err(staged(d, folder / "sub"), "NOT_STAGED")
    err(staged(d, folder / "missing.csv"), "FILE_NOT_FOUND")
    assert loose.exists() and (work / "in-scope.csv").read_bytes() == b"x"


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_staged_file_that_goes_as_toft_looks_is_missing_not_elsewhere(
    d, work, stage, monkeypatch, after
):
    src = stage()
    act_as_looked_up(monkeypatch, src, src.unlink, after=after)
    err(staged(d, src), "FILE_NOT_FOUND")
    assert not src.exists() and not (work / "a.csv").exists()


def test_staged_is_internal(d, work, stage):
    err(write(d, None, path="a.csv", staged=str(stage())), "INVALID_PARAMS")


def test_staged_and_bytes_together_are_refused(d, work, stage):
    e = err(
        as_(d, "notes", "storage.write_file", scope="work", path="a.csv", staged=str(stage()),
            value=b"x"),
        "INVALID_PARAMS",
    )  # fmt: skip
    assert e


def test_a_staged_link_out_of_the_temp_scope_is_not_staged(d, work, stage, tmp_path, link):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "s.csv").write_bytes(b"x")
    folder = stage().parent
    link(folder / "out", outside)
    err(staged(d, folder / "out" / "s.csv"), "NOT_STAGED")
    assert (outside / "s.csv").exists()


def test_a_staged_file_by_its_short_name_is_still_staged(d, work, stage):
    src = stage("a-long-staged-name.csv")
    short = short_name(src)
    ok(staged(d, short))
    assert (work / "a.csv").read_bytes() == b"hello"


# -- mkdir ---------------------------------------------------------------------------------------


def test_mkdir_makes_folders_and_says_whether_it_did(d, work):
    report = ok(d.dispatch("storage.mkdir", scope="work", path="raw/2026"))
    assert (report["created"], report["rel_path"]) == (True, "raw/2026")
    assert (work / "raw/2026").is_dir()
    assert ok(d.dispatch("storage.mkdir", scope="work", path="raw"))["created"] is False
    ok(write(d, path="raw/a.csv"))
    err(d.dispatch("storage.mkdir", scope="work", path="raw/a.csv"), "FILE_EXISTS")
    err(d.dispatch("storage.mkdir", scope="work", path=""), "INVALID_PARAMS")


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("storage.write_file", {"path": "raw/a.csv"}),
        ("storage.write_file", {"path": "raw/a.csv", "dry_run": True}),
        ("storage.write_files", {"names": ("a.csv",), "dry_run": True}),
        ("storage.mkdir", {"path": "raw"}),
        ("storage.copy_in", {"source": __file__}),
    ],
)
def test_a_scope_whose_folder_is_gone_is_refused_not_made_again(d, work, operation, params):
    """Deleted, or moved, by hand: what was in it may be somewhere else, so it is the owner's
    to put back."""
    work.rmdir()
    value = b"hello" if operation == "storage.write_file" else None
    e = err(d.dispatch(operation, value, scope="work", **params), "SCOPE_FOLDER_MISSING")
    assert "'work'" in e.message and str(work) not in e.message
    assert "toft storage show work" in e.hint and "toft storage trash work" in e.hint
    assert not work.exists()
