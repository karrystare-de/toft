"""toft.core.paths: a scoped path never points outside its scope, an outside path never points
into TOFT_HOME, and a read-only path refuses every write. Each escape is tried on every
platform; a link is tried as a symlink and, on Windows, as a junction too."""

from __future__ import annotations

import contextlib
import errno
import gc
import itertools
import os
import shutil
import stat
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from toft.core import scoped_paths
from toft.core.errors import HandlerError
from toft.core.level_copy import open_plain
from toft.core.paths import one_wait
from toft.core.scoped_paths import (
    Outside,
    OutsidePath,
    ReadOnlyPath,
    ScopedPath,
    hard_link_refused,
    relative_parts,
)
from toft.testing import act_as_looked_up, ctrl_c_at

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="how Windows replaces a file")


@pytest.fixture
def home(seed) -> Path:
    return seed("acme", "beta", "personal")


@pytest.fixture
def work(home) -> Path:
    """Scope `work`'s folder in acme's files, holding `raw/a.csv`."""
    folder = home / "tenants/acme/files/work"
    (folder / "raw").mkdir(parents=True)
    (folder / "raw/a.csv").write_bytes(b"id\n1\n")
    return folder


@pytest.fixture
def outside(tmp_path) -> Path:
    """A folder outside TOFT_HOME, holding `secret.txt`."""
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "secret.txt").write_bytes(b"not toft's")
    return folder


def scoped(folder: Path, relative: str = "", *, writable: bool = True) -> ScopedPath:
    return ScopedPath(scope="work", folder=folder, relative=relative, writable=writable)


def refused(code: str, call, *args, **kwargs) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code, caught.value
    assert caught.value.hint
    return caught.value


def echoes(given: str, error: HandlerError) -> bool:
    """Whether the error repeats what was given (a name of three characters or more: `..` is
    also how the rule is said)."""
    return len(given) > 2 and given in error.message + error.hint


def listing(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


# -- resolving ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "relative"),
    [
        ("", ""),
        (".", ""),
        ("raw/a.csv", "raw/a.csv"),
        ("raw//./a.csv", "raw/a.csv"),
        ("raw\\a.csv", "raw/a.csv"),  # either separator, on every platform
        ("raw/", "raw"),
    ],
)
def test_a_path_inside_the_scope_resolves_to_its_folder(work, given, relative):
    path = scoped(work, given)
    assert (path.scope, path.relative) == ("work", relative)
    assert path.os_path_to_read() == Path(os.path.realpath(work.joinpath(*relative.split("/"))))
    assert str(path) == f"work:{relative}"


@pytest.mark.parametrize(
    "given",
    [
        "..",
        "../acme",
        "raw/../../x",
        "raw\\..\\..\\x",
        "/etc/passwd",
        "/",
        "\\",
        "\\\\host\\share\\x",
        "//host/share/x",
        "\\\\?\\C:\\x",
        "\\\\.\\CON",
        "C:\\x",
        "C:x",
        "c:",
        "C:/Windows",
    ],
)
def test_dot_dot_a_root_a_drive_or_unc_is_outside_the_scope(work, given):
    assert not echoes(given, refused("PATH_OUTSIDE_SCOPE", scoped, work, given))


@pytest.mark.parametrize(
    "given",
    [
        "CON",
        "raw/nul.txt",
        "com1",
        "LPT1/x",
        "ConIn$.txt",
        "a.csv.",
        "a.csv ",
        "a.csv:stream",
        "a.csv::$DATA",
        "a?.csv",
        "a\x00b",
    ],
)
def test_a_name_windows_refuses_or_changes_is_an_invalid_name(work, given):
    assert not echoes(given, refused("INVALID_NAME", scoped, work, given))


@pytest.mark.parametrize("name", ["会议记录：2026.docx", "Q＆A？.txt", "．．", "ＣＯＮ", "a∕b"])
def test_a_name_that_only_looks_like_a_refused_one_is_served(work, name):
    path = scoped(work, f"raw/{name}")
    path.write_text("kept")
    assert path.read_text() == "kept" and name in os.listdir(work / "raw")
    entries = list(scoped(work, "raw").iterdir())
    assert sorted(p.name for p in entries) == sorted(["a.csv", name])
    assert all(p.note is None for p in entries)


def test_names_are_kept_composed_so_two_spellings_of_one_never_both_exist(work):
    decomposed, composed = "cafe\u0301.txt", "caf\u00e9.txt"
    assert relative_parts(f"raw/{decomposed}") == ("raw", composed)
    scoped(work, f"raw/{decomposed}").write_text("one")
    scoped(work, f"raw/{composed}").write_text("two")
    assert sorted(os.listdir(work / "raw")) == ["a.csv", composed]
    assert scoped(work, f"raw/{decomposed}").read_text() == "two"


def test_a_listing_shows_every_name_and_notes_one_it_cannot_serve(work):
    raw = work / "raw"
    unservable = ["cafe\u0301.txt"]  # written decomposed by another program
    if sys.platform != "win32":
        unservable.append("b.csv:stream")  # a name Windows refuses, made on POSIX
    for name in unservable:
        (raw / name).write_bytes(b"theirs")
    entries = {p.name: p for p in scoped(work, "raw").iterdir()}
    assert sorted(entries) == sorted(["a.csv", *unservable])  # nothing left out
    assert entries["a.csv"].note is None and entries["a.csv"].read_bytes() == b"id\n1\n"
    for name in unservable:
        assert entries[name].note
        e = refused("INVALID_NAME", entries[name].read_bytes)
        assert name not in e.message + e.hint


def test_many_files_are_looked_at_with_one_look_at_their_folder(work, monkeypatch):
    (work / "raw/b.csv").write_bytes(b"id\n")
    (work / "c.csv").write_bytes(b"")
    names = [
        "raw/a.csv",
        "raw/b.csv",
        "c.csv",
        "raw",
        "raw/none.csv",
        "none/a.csv",
        "c.csv/a.csv",
        "",
    ]
    folder, looked, real = scoped(work), [], os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda *a, **k: looked.append(a) or real(*a, **k))
    found = folder.files_at(names)
    assert {name: its.st_size for name, its in found.items()} == {
        "raw/a.csv": 5, "raw/b.csv": 3, "c.csv": 0,
    }  # fmt: skip
    assert len(looked) == 2  # the scope's folder, and this one
    assert scoped(work, "gone").files_at(["a.csv"]) == {}
    refused("PATH_OUTSIDE_SCOPE", scoped(work).files_at, ["../a.csv"])


def test_every_file_of_the_folders_in_a_folder_is_found_with_one_look_at_it(work):
    (work / "raw/deep").mkdir()
    (work / "raw/deep/d.csv").write_bytes(b"d")
    (work / "done").mkdir()
    (work / "done/b.csv").write_bytes(b"id\n")
    (work / "empty").mkdir()
    (work / "c.csv").write_bytes(b"")
    found = dict(scoped(work).files_in_folders())
    assert {name: its.st_size for name, its in found.items()} == {"done/b.csv": 3, "raw/a.csv": 5}
    assert list(scoped(work, "gone").files_in_folders()) == []


def test_what_a_link_leads_to_is_none_of_the_files_that_are_looked_at(
    work, outside, link, link_kind
):
    (work / "late").mkdir()
    late = scoped(work, "late")
    for name, to in {"in": work / "raw", "out": outside}.items():
        link(work / name, to, link_kind)
    names = ["in/a.csv", "out/secret.txt", "in", "raw/a.csv"]
    assert list(scoped(work).files_at(names)) == ["raw/a.csv"]
    assert [name for name, _ in scoped(work).files_in_folders()] == ["raw/a.csv"]
    (work / "late").rmdir()
    link(work / "late", outside, link_kind)
    refused("PATH_OUTSIDE_SCOPE", late.files_at, ["secret.txt"])
    refused("PATH_OUTSIDE_SCOPE", lambda: list(late.files_in_folders()))


def test_a_link_inside_the_scope_that_stays_inside_is_followed(work, link, link_kind):
    link(work / "also", work / "raw", link_kind)
    assert scoped(work, "also/a.csv").read_bytes() == b"id\n1\n"


def test_a_link_that_leads_out_is_outside_the_scope(work, outside, link, link_kind):
    link(work / "out", outside, link_kind)
    for given in ("out", "out/secret.txt", "out/new/deeper.txt"):
        e = refused("PATH_OUTSIDE_SCOPE", scoped, work, given)
        assert str(outside) not in e.message + e.hint


def test_a_link_to_another_tenants_folder_is_outside_the_scope(home, work, link, link_kind):
    (home / "tenants/beta/files/theirs").mkdir()
    link(work / "beta", home / "tenants/beta/files/theirs", link_kind)
    refused("PATH_OUTSIDE_SCOPE", scoped, work, "beta/x.csv")
    link(work / "acme", home / "tenants/acme/files", link_kind)  # its own files: another scope
    refused("PATH_OUTSIDE_SCOPE", scoped, work, "acme/other/x.csv")


def test_case_differences_name_the_same_place_where_the_volume_ignores_case(work):
    path = scoped(work, "RAW/A.CSV")
    if (work / "RAW").exists():  # Windows, macOS: the same folder and file
        assert path.read_bytes() == b"id\n1\n"
    else:
        assert not path.exists()


# -- a link made after resolving: checked again at every use ---------------------------------


def test_a_link_swapped_in_after_resolving_is_refused_at_use(work, outside, link, link_kind):
    target = scoped(work, "raw/b.csv")
    reader = scoped(work, "raw/a.csv")
    shutil.rmtree(work / "raw")
    link(work / "raw", outside, link_kind)  # raw/ now leads out of the scope
    before = listing(outside)
    refused("PATH_OUTSIDE_SCOPE", target.write_bytes, b"sneaked")
    refused("PATH_OUTSIDE_SCOPE", target.open, "wb")
    refused("PATH_OUTSIDE_SCOPE", target.mkdir)
    refused("PATH_OUTSIDE_SCOPE", reader.read_bytes)
    refused("PATH_OUTSIDE_SCOPE", reader.os_path_to_read)
    refused("PATH_OUTSIDE_SCOPE", target.os_path_to_write)
    refused("PATH_OUTSIDE_SCOPE", lambda: list(scoped(work, "").iterdir())[0].read_bytes())
    assert listing(outside) == before


def test_a_scope_folder_replaced_by_a_link_after_resolving_is_refused(work, outside, link):
    path = scoped(work, "raw/a.csv")
    moved = work.with_name("moved")
    work.rename(moved)
    link(work, outside)
    e = refused("PATH_OUTSIDE_SCOPE", path.read_bytes)
    assert "work" in e.message


@pytest.mark.parametrize("act", ["unlink", "write_bytes", "mkdir"])
@pytest.mark.parametrize("swapped", ["the scope's folder", "the folder above it"])
def test_a_link_swapped_in_between_the_check_and_the_act_is_refused(
    work, outside, link, monkeypatch, swapped, act
):
    """The reviewer's race.py on POSIX: the scope's own folder, or a folder above it, made a
    link to a copy outside after a use checked the path and before it acted. Every folder
    from the root of the file system down is reached without following a link, so the act
    is refused and nothing outside changes."""
    gone = work if swapped == "the scope's folder" else work.parent
    copy = outside / "copy"
    shutil.copytree(gone, copy)  # what the act would reach through the link
    before = listing(outside)
    path = scoped(work, "raw/a.csv" if act != "mkdir" else "raw/new")
    check = ScopedPath._real

    def swapping(self: ScopedPath) -> Path:
        real = check(self)
        if not os.path.lexists(gone.with_name("moved")):
            gone.rename(gone.with_name("moved"))
            link(gone, copy)
        return real

    monkeypatch.setattr(ScopedPath, "_real", swapping)
    call = {"unlink": path.unlink, "mkdir": path.mkdir}.get(act, lambda: path.write_bytes(b"x"))
    refused("PATH_OUTSIDE_SCOPE", call)
    assert listing(outside) == before


def test_a_folder_moved_while_a_write_is_staged_never_takes_the_write_out(work, outside, link):
    staged = scoped(work, "raw/b.csv").open("wb")
    staged.write(b"half")
    try:
        os.rename(work / "raw", work / "raw-old")
    except PermissionError:  # Windows: a folder holding an open file can't be moved
        assert sys.platform == "win32"
        staged.close()
        assert (work / "raw/b.csv").read_bytes() == b"half"
        return
    link(work / "raw", outside)  # raw/ now leads out of the scope
    refused("PATH_OUTSIDE_SCOPE", staged.close)
    assert listing(outside) == ["secret.txt"]
    assert listing(work / "raw-old") == ["a.csv"]  # the staged file is gone too


# -- writing ---------------------------------------------------------------------------------


def test_writes_are_atomic_and_leave_no_staged_file(work):
    target = scoped(work, "raw/a.csv")
    target.write_text("id\n2\n")
    assert target.read_text() == "id\n2\n" and listing(work) == ["raw", "raw/a.csv"]
    with pytest.raises(RuntimeError), target.open("wb") as fh:
        fh.write(b"half")
        raise RuntimeError("the writer failed")
    assert target.read_bytes() == b"id\n2\n" and listing(work) == ["raw", "raw/a.csv"]


def test_text_mode_is_utf_8_on_every_platform_whatever_the_locale(work):
    # the review's enc.py: "café ✓" read back as "cafÃ© âœ“" where the locale is cp1252
    target = scoped(work, "notes.txt")
    with target.open("w") as fh:
        fh.write("café ✓")
    assert (work / "notes.txt").read_bytes() == "café ✓".encode()
    with target.open("r") as fh:
        assert fh.read() == "café ✓"
    with target.open("rt") as fh:
        assert fh.read() == "café ✓"
    assert target.read_text() == "café ✓"


@pytest.mark.parametrize("quicker", ["raw/new", "raw/new/deep"])
def test_a_folder_that_another_call_makes_just_before_is_there(work, monkeypatch, quicker):
    """Two calls find it missing, and one of them is the first to make it."""
    make = scoped_paths.make_private_folder

    def raced(path, *, dir_fd=None):
        if (work / quicker).parent.is_dir() and not (work / quicker).exists():
            (work / quicker).mkdir()
        make(path, dir_fd=dir_fd)

    monkeypatch.setattr(scoped_paths, "make_private_folder", raced)
    scoped(work, "raw/new/deep").mkdir(parents=True, exist_ok=True)
    assert (work / "raw/new/deep").is_dir()


def test_what_came_just_before_a_folder_is_made_is_still_refused(work, monkeypatch):
    """A file where the folder belongs; and a folder that the call was to be the first to make."""
    make, came = scoped_paths.make_private_folder, [Path.touch, Path.mkdir]

    def raced(path, *, dir_fd=None):
        came.pop(0)(work / "raw/new")
        make(path, dir_fd=dir_fd)

    monkeypatch.setattr(scoped_paths, "make_private_folder", raced)
    with pytest.raises(FileExistsError):
        scoped(work, "raw/new").mkdir(exist_ok=True)
    (work / "raw/new").unlink()
    with pytest.raises(FileExistsError):
        scoped(work, "raw/new").mkdir()


def test_mkdir_iterdir_unlink_and_rmdir_stay_in_the_scope(work):
    deeper = scoped(work, "made/deeper")
    deeper.mkdir(parents=True)
    (deeper / "x.txt").write_bytes(b"x")
    assert [p.relative for p in scoped(work, "made").iterdir()] == ["made/deeper"]
    assert [p.name for p in deeper.iterdir()] == ["x.txt"]
    (deeper / "x.txt").unlink()
    deeper.rmdir()
    assert not (work / "made/deeper").exists()
    refused("PATH_OUTSIDE_SCOPE", deeper.__truediv__, "../../..")
    refused("SCOPE_FOLDER", scoped(work).rmdir)


def test_replace_from_moves_a_staged_file_or_folder_into_place(work, tmp_path):
    staged = tmp_path / "staged.csv"
    staged.write_bytes(b"new")
    scoped(work, "raw/a.csv").replace_from(staged)  # replaces what is there
    assert (work / "raw/a.csv").read_bytes() == b"new" and not staged.exists()
    folder = tmp_path / "folder"
    (folder / "in").mkdir(parents=True)
    scoped(work, "copied").replace_from(folder)
    assert (work / "copied/in").is_dir() and not folder.exists()


@pytest.mark.parametrize("move", ["replace_from", "create_from"])
def test_a_move_never_leaves_the_scope_or_goes_into_a_path_given_to_read(
    work, outside, tmp_path, link, link_kind, move
):
    link(work / "out", outside, link_kind)
    staged = tmp_path / "staged.csv"
    staged.write_bytes(b"new")
    refused("PATH_OUTSIDE_SCOPE", getattr(scoped(work) / "out/x.csv", move), staged)
    refused("PATH_READ_ONLY", getattr(scoped(work, "raw/b.csv", writable=False), move), staged)
    assert staged.exists() and sorted(os.listdir(outside)) == ["secret.txt"]


def test_create_from_moves_only_where_nothing_is(work, tmp_path, link):
    staged = tmp_path / "staged.csv"
    staged.write_bytes(b"new")
    link(work / "nowhere.csv", work / "raw/gone.csv")
    (work / "folder").mkdir()
    for taken in ("raw/a.csv", "folder", "nowhere.csv"):
        with pytest.raises(FileExistsError):
            scoped(work, taken).create_from(staged)
    assert (work / "raw/a.csv").read_bytes() == b"id\n1\n" and staged.exists()
    scoped(work, "raw/b.csv").create_from(staged)
    assert (work / "raw/b.csv").read_bytes() == b"new" and not staged.exists()
    assert scoped(work, "raw/b.csv").read_bytes() == b"new"  # and it is no hard link
    folder = tmp_path / "made"
    (folder / "in").mkdir(parents=True)
    scoped(work, "copied").create_from(folder)
    assert (work / "copied/in").is_dir() and not folder.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows' rename never replaces")
def test_create_from_works_on_a_volume_without_hard_links(work, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "link", refuse)
    staged = tmp_path / "staged.csv"
    staged.write_bytes(b"new")
    with pytest.raises(FileExistsError):
        scoped(work, "raw/a.csv").create_from(staged)
    scoped(work, "raw/b.csv").create_from(staged)
    assert (work / "raw/b.csv").read_bytes() == b"new" and not staged.exists()


def test_a_file_opened_with_x_is_written_only_where_nothing_is(work, monkeypatch):
    with pytest.raises(FileExistsError):
        scoped(work, "raw/a.csv").open("xb")
    with scoped(work, "raw/b.csv").open("x") as fh:
        fh.write("new")
    assert (work / "raw/b.csv").read_bytes() == b"new"
    with (
        pytest.raises(FileExistsError),
        scoped(work, "raw/c.csv").open("xb") as fh,  # one comes while it is written
    ):
        fh.write(b"mine")
        (work / "raw/c.csv").write_bytes(b"theirs")
    assert (work / "raw/c.csv").read_bytes() == b"theirs"
    assert listing(work) == ["raw", "raw/a.csv", "raw/b.csv", "raw/c.csv"]


def test_a_file_opened_shared_can_be_removed_and_its_reader_reads_on(work):
    """As on POSIX: another process may discard a temp scope while its log is read."""
    (work / "logs").mkdir()
    scoped(work, "logs/a.log").write_bytes(b"one two")
    with scoped(work, "logs/a.log", writable=False).open("rb", shared=True) as log:
        assert log.read(3) == b"one"
        scoped(work, "logs/a.log").unlink()
        scoped(work, "logs").rmdir()
        assert log.read() == b" two"
    assert not (work / "logs").exists()


@pytest.mark.parametrize("shared", [False, True])
def test_what_can_t_be_opened_to_read_is_named(work, shared):
    """The OSError is Python's own for it, its file named, on Windows too."""
    with pytest.raises(FileNotFoundError) as gone:
        scoped(work, "gone.csv").open("rb", shared=shared)
    assert Path(str(gone.value.filename)).name == "gone.csv" and gone.value.errno == errno.ENOENT


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' read-only attribute")
def test_unlink_read_only_too_deletes_a_read_only_file_as_it_is(work, outside):
    """Windows refuses to delete a read-only file, and its read-only mark is one for every
    name of a hard-linked file: `read_only_too` deletes it as it is, so the file's other
    name, elsewhere, stays read-only. Without it the refusal stands."""
    other = outside / "kept.txt"
    other.write_text("kept", encoding="utf-8")
    other.chmod(stat.S_IREAD)
    os.link(other, work / "linked.txt")
    path = scoped(work, "linked.txt")
    with pytest.raises(PermissionError):
        path.unlink()
    path.unlink(read_only_too=True)
    assert not os.path.lexists(work / "linked.txt")
    assert other.read_text(encoding="utf-8") == "kept"
    assert not os.stat(other).st_mode & stat.S_IWRITE
    path.unlink(read_only_too=True, missing_ok=True)  # gone already: fine
    with pytest.raises(FileNotFoundError):
        path.unlink(read_only_too=True)
    (work / "empty").mkdir()
    with pytest.raises(PermissionError):  # unlink deletes no folder, as pathlib's does not
        scoped(work, "empty").unlink(read_only_too=True)
    assert (work / "empty").is_dir()


@on_windows
@pytest.mark.parametrize("disk", ["NTFS", "a memory card"])
def test_replace_from_read_only_too_goes_over_a_read_only_file(
    work, outside, tmp_path, monkeypatch, disk
):
    """Its other name stays read-only, where the disk can do that in one step. A folder stays."""
    if disk != "NTFS":
        monkeypatch.setattr(scoped_paths, "rename_over", cant)
    staged, target = tmp_path / "staged.csv", work / "raw/a.csv"
    staged.write_bytes(b"new")
    os.link(target, outside / "other.csv")
    target.chmod(stat.S_IREAD)
    with pytest.raises(PermissionError):
        scoped(work, "raw/a.csv").replace_from(staged)
    scoped(work, "raw/a.csv").replace_from(staged, read_only_too=True)
    assert target.read_bytes() == b"new" and os.stat(target).st_mode & stat.S_IWRITE
    assert (outside / "other.csv").read_bytes() == b"id\n1\n" and not staged.exists()
    is_read_only = not os.stat(outside / "other.csv").st_mode & stat.S_IWRITE
    assert is_read_only is (disk == "NTFS")

    staged.write_bytes(b"newer")
    with pytest.raises(PermissionError) as refused:
        scoped(work, "raw").replace_from(staged, read_only_too=True)
    assert refused.value.winerror == 5 and staged.exists() and target.exists()


@on_windows
@pytest.mark.parametrize("disk", ["NTFS", "a memory card"])
def test_what_nobody_may_replace_stays_as_it_was(work, tmp_path, monkeypatch, disk):
    if disk != "NTFS":
        monkeypatch.setattr(scoped_paths, "rename_over", cant)
    staged, target = tmp_path / "staged.csv", work / "raw/a.csv"
    staged.write_bytes(b"new")
    target.chmod(stat.S_IREAD)
    file = scoped(work, "raw/a.csv")
    # Python's own `open` lets nobody delete it meanwhile
    with open(target, "rb"), one_wait(0), pytest.raises(PermissionError) as refused:
        file.replace_from(staged, read_only_too=True)
    assert refused.value.winerror == 32 or disk != "NTFS"
    assert Path(refused.value.filename2 or refused.value.filename).name in ("a.csv", "staged.csv")
    assert not os.stat(target).st_mode & stat.S_IWRITE and staged.read_bytes() == b"new"
    target.chmod(stat.S_IWRITE)


@on_windows
@pytest.mark.parametrize("done", [True, False])
def test_a_press_as_a_read_only_file_is_replaced_leaves_no_mark_wrong(
    work, tmp_path, monkeypatch, done
):
    """On a disk where that takes three steps: the old file is read-only again, or the new one is
    there and is not."""
    staged, target, replace = tmp_path / "staged.csv", work / "raw/a.csv", os.replace
    staged.write_bytes(b"new")
    target.chmod(stat.S_IREAD)

    def pressed(source, to) -> None:
        if done or not os.stat(to).st_mode & stat.S_IWRITE:
            replace(source, to)
        raise KeyboardInterrupt

    monkeypatch.setattr(scoped_paths, "rename_over", cant)
    monkeypatch.setattr(os, "replace", lambda source, to, **_: pressed(source, to))
    with pytest.raises(KeyboardInterrupt):
        scoped(work, "raw/a.csv").replace_from(staged, read_only_too=True)
    assert bool(os.stat(target).st_mode & stat.S_IWRITE) is done
    assert target.read_bytes() == (b"new" if done else b"id\n1\n") and staged.exists() is not done
    target.chmod(stat.S_IWRITE)


@on_windows
def test_a_staged_link_goes_in_as_the_link(work, outside, tmp_path):
    """As `os.replace` moves one: never what it points at."""
    try:
        os.symlink(outside / "secret.txt", tmp_path / "link")
    except OSError:
        pytest.skip("this account may make no links to files")
    target = work / "raw/a.csv"
    target.chmod(stat.S_IREAD)
    scoped_paths.rename_over(tmp_path / "link", target)
    assert target.is_symlink() and not os.path.lexists(tmp_path / "link")


@on_windows
@pytest.mark.parametrize(
    "letters", ["\N{GRINNING FACE}", "\N{ROCKET}\N{GRINNING FACE}", "\u65e5", "\ud83d"]
)
def test_a_read_only_file_is_replaced_whatever_is_in_its_name(work, tmp_path, letters):
    """Windows counts an emoji as two letters. It reads a name up to the zero after it: without one
    the new file has what comes next in the memory in its name, and the old one stays. That is not
    zero at one length in four."""
    staged = tmp_path / "staged.csv"
    names = [f"{'x' * more}{letters}.csv" for more in range(4)]
    before = sorted(p.name for p in (work / "raw").iterdir())
    for name in names:
        staged.write_bytes(b"new")
        target = work / "raw" / name
        target.write_bytes(b"old")
        target.chmod(stat.S_IREAD)
        scoped_paths.rename_over(staged, target)
        assert target.read_bytes() == b"new" and not staged.exists()
    assert sorted(p.name for p in (work / "raw").iterdir()) == sorted([*before, *names])


def cant(source, to) -> None:
    """`rename_over` on a disk that has no such rename."""
    raise OSError(errno.EINVAL, "never", os.fspath(source), 87, os.fspath(to))


def test_a_file_past_the_limit_of_a_path_is_not_taken_for_gone(work, monkeypatch):
    """Windows says of one that it is not found, while its long paths are off."""

    def past(path, **_):
        raise FileNotFoundError(errno.ENAMETOOLONG, "File name too long", str(path))

    monkeypatch.setattr(os, "unlink", past)
    with pytest.raises(OSError) as refused:
        scoped(work, "a.csv").unlink(missing_ok=True)
    assert refused.value.errno == errno.ENAMETOOLONG


def test_a_path_given_to_read_refuses_every_write(work):
    reader = scoped(work, "raw/a.csv", writable=False)
    assert reader.read_bytes() == b"id\n1\n" and not reader.writable
    for call in (
        lambda: reader.write_bytes(b"x"),
        lambda: reader.open("w"),
        lambda: reader.unlink(),
        lambda: (reader.parent / "new").mkdir(),
        lambda: reader.parent.rmdir(),
    ):
        refused("PATH_READ_ONLY", call)
    raw = reader.os_path_to_read()  # what a library is given to read: it refuses writes too
    assert isinstance(raw, ReadOnlyPath)
    refused("PATH_READ_ONLY", raw.write_bytes, b"x")
    refused("PATH_READ_ONLY", reader.os_path_to_write)  # and no form to write is given
    assert (work / "raw/a.csv").read_bytes() == b"id\n1\n"


@pytest.mark.parametrize(
    "name", ["writable", "read_only", "scope", "relative", "note", "_folder", "_root", "_parts"]
)
def test_a_scoped_path_never_changes_once_made(work, name):
    """What storage gave is what the holder keeps: no flag turns a path to read into one to
    write, or moves it to another scope."""
    reader = scoped(work, "raw/a.csv", writable=False)
    before = repr(reader), reader.writable, reader.read_only, reader.scope, reader.relative
    refused("PATH_FIXED", setattr, reader, name, True)
    refused("PATH_FIXED", delattr, reader, name)
    child = reader.parent / "b.csv"  # one made from it is fixed too
    refused("PATH_FIXED", setattr, child, name, True)
    assert (repr(reader), reader.writable, reader.read_only, reader.scope, reader.relative) == (
        before
    )
    refused("PATH_READ_ONLY", reader.write_bytes, b"x")
    assert (work / "raw/a.csv").read_bytes() == b"id\n1\n"


def test_a_copy_of_a_scoped_path_is_the_path_itself(work):
    import copy

    reader = scoped(work, "raw/a.csv", writable=False)
    assert copy.copy(reader) is reader and copy.deepcopy(reader) is reader


def test_a_library_gets_one_form_to_read_and_one_to_write_only_where_it_may(work):
    real = Path(os.path.realpath(work / "raw/a.csv"))
    writer = scoped(work, "raw/a.csv")
    to_read, to_write = writer.os_path_to_read(), writer.os_path_to_write()
    assert to_read == real and isinstance(to_read, ReadOnlyPath)
    assert to_write == real and not isinstance(to_write, ReadOnlyPath)
    with open(to_write, "wb") as fh:  # a library writing by path, as it would
        fh.write(b"id\n3\n")
    assert scoped(work, "raw/a.csv").read_bytes() == b"id\n3\n"
    assert not hasattr(writer, "os_path")  # one form to read, one to write: no third


@pytest.mark.parametrize("mode", ["a", "ab", "r+", "w+b", "x+b"])
def test_an_update_in_place_is_refused(work, mode):
    refused("WRITE_MODE_UNSUPPORTED", scoped(work, "raw/a.csv").open, mode)


def test_a_path_in_a_read_only_level_refuses_every_write(home):
    folder = ReadOnlyPath(home / "tenants/personal/files/notes")
    Path(folder).mkdir()
    (Path(folder) / "mine.md").write_bytes(b"mine")
    note = ScopedPath(scope="notes", folder=folder, relative="mine.md", writable=True)
    assert note.read_only and not note.writable and note.read_bytes() == b"mine"
    for call in (
        lambda: note.write_bytes(b"sneaked"),
        lambda: note.open("wb"),
        lambda: note.unlink(),
        lambda: (note.parent / "sneaked").mkdir(),
        note.os_path_to_write,
        note.parent.os_path_to_write,
    ):
        e = refused("PERSONAL_READ_ONLY", call)
        assert "personal" in e.message
    assert listing(home / "tenants/personal/files") == ["notes", "notes/mine.md"]


def test_a_read_only_path_refuses_every_write_and_reads(home):
    root = ReadOnlyPath(home / "tenants/personal")
    (home / "tenants/personal/files/kept.txt").write_bytes(b"kept")
    for call in (
        lambda: (root / "sneaked.txt").write_text("x", encoding="utf-8"),
        lambda: (root / "sneaked.txt").write_bytes(b"x"),
        lambda: (root / "sneaked.txt").touch(),
        lambda: (root / "sneaked").mkdir(),
        lambda: (root / "files/kept.txt").unlink(),
        lambda: (root / "files").rmdir(),
        lambda: (root / "files/kept.txt").rename(root / "moved.txt"),
        lambda: (root / "files/kept.txt").replace(root / "moved.txt"),
        lambda: (root / "files/kept.txt").open("w"),
        lambda: (root / "files/kept.txt").open("a"),
        lambda: (root / "files/kept.txt").open("r+b"),
        lambda: (root / "files/kept.txt").chmod(0o777),
    ):
        refused("PATH_READ_ONLY", call)
    assert (root / "files/kept.txt").read_bytes() == b"kept"
    with (root / "files/kept.txt").open() as fh:
        assert fh.read() == "kept"
    assert sorted(p.name for p in root.iterdir()) == ["catalogs", "files", "temp"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="a pipe is a file on POSIX only")
def test_a_pipe_is_refused_without_waiting_for_its_writer(work):
    """Opened plainly, a pipe waits for a writer that may never come."""
    os.mkfifo(work / "a.csv")
    waited = []

    def write_nothing() -> None:  # lets a reader that waits go on, so this test ends
        waited.append(True)
        os.close(os.open(work / "a.csv", os.O_WRONLY | os.O_NONBLOCK))

    late = threading.Timer(10, write_nothing)
    late.start()
    try:
        refused("NOT_A_FILE", scoped(work, "a.csv").open, "rb")
    finally:
        late.cancel()
        late.join()
    assert not waited


def test_a_hard_linked_file_in_a_scope_is_not_read(home, work):
    theirs = home / "tenants/beta/files/theirs.csv"
    theirs.write_bytes(b"beta's")
    try:
        os.link(theirs, work / "raw/theirs.csv")
    except OSError:
        pytest.skip("this volume makes no hard links")
    e = refused("HARD_LINKED_FILE", scoped(work, "raw/theirs.csv").read_bytes)
    assert "theirs" not in e.message
    refused("HARD_LINKED_FILE", scoped(work, "raw/theirs.csv").os_path_to_read)
    refused("HARD_LINKED_FILE", scoped(work, "raw/theirs.csv").os_path_to_write)
    scoped(work, "raw/theirs.csv").write_bytes(b"acme's")  # replaced whole: beta's stays
    assert theirs.read_bytes() == b"beta's"


def write_it(path: ScopedPath) -> None:
    with path.open("wb") as file:
        file.write(b"id\n1\n")


def make_it(path: ScopedPath) -> None:
    with path.parent.held() as folder, folder.create(path.name) as file:
        file.write(b"id\n1\n")


def read_it(path: ScopedPath) -> None:
    with path.open("rb") as file:
        file.read()


def read_it_plain(path: ScopedPath) -> None:
    """As a copy of a level opens it."""
    with open_plain(path.os_path_to_read()) as file:
        file.read()


def left_open(folder: Path, before: int) -> bool:
    """Whether this process still holds `folder` or a file in it. Windows says so when they are
    to be moved (a scanner may hold a new file for a moment); elsewhere more is open than
    `before`."""
    for wait_s in (0, 0, *[0.05] * 19):  # at once again after the first collection: it was that
        time.sleep(wait_s)
        if sys.platform != "win32":
            if files_open() <= before:
                return False
        else:
            with contextlib.suppress(PermissionError):
                for name in os.listdir(folder):
                    os.rename(folder / name, folder / f"{name}-moved")
                os.rename(folder, folder.with_name(f"{folder.name}-moved"))
                return False
        gc.collect()  # what the press raised can hold it in a cycle
    return True


def staged(folder: Path) -> list[str]:
    """The staged files left in `folder`."""
    if any(name.endswith(".tmp") for name in os.listdir(folder)):
        gc.collect()  # as above
    return [name for name in os.listdir(folder) if name.endswith(".tmp")]


def files_open() -> int:
    return 0 if sys.platform == "win32" else len(os.listdir("/dev/fd"))


# outside a call Python drops a press that comes in a `__del__`, and says so
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
@pytest.mark.parametrize("act", [write_it, make_it, read_it, read_it_plain])
def test_ctrl_c_at_any_step_leaves_no_file_and_no_folder_open(
    work, act: Callable[[ScopedPath], None]
):
    """Nobody could delete or move them on Windows until toft ends. Nor is a staged file left."""
    for step in itertools.count():
        folder = work / str(step)
        folder.mkdir()
        if act in (read_it, read_it_plain):
            (folder / "a.csv").write_bytes(b"id\n1\n")
        path, before, steps = scoped(work, f"{step}/a.csv"), files_open(), itertools.count()
        with ctrl_c_at(lambda steps=steps, step=step: next(steps) == step) as got:
            act(path)
        assert not staged(folder), got.pressed
        assert not left_open(folder, before), got.pressed
        if not got.pressed:
            break
    assert step > 20


def test_a_write_that_can_not_begin_leaves_nothing(work):
    folder, before = work / "sub", files_open()
    folder.mkdir()
    with pytest.raises(LookupError, match="unknown encoding"):
        scoped(work, "sub/a.txt").open("w", encoding="nope")
    assert os.listdir(folder) == []
    assert not left_open(folder, before)


# -- outside paths -----------------------------------------------------------------------------


FOLDER_TO_WRITE = Outside(folder=True, write=True)


def test_an_outside_path_in_a_closed_folder_is_not_called_missing(home, tmp_path, close):
    """Each use would say that no such file is there."""
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "a.csv").write_bytes(b"a")
    assert bound(theirs / "a.csv").read_bytes() == b"a"
    close(theirs)
    e = refused("FOLDER_CLOSED", bound, theirs / "a.csv")
    assert e.message == "`source` is in a folder that your account may not look into"


def bound(given: str | Path, own: str = "acme", use: Outside = FOLDER_TO_WRITE) -> OutsidePath:
    from toft.core.tenant import toft_home

    return OutsidePath(given).bound(toft_home(), own, "source", use)


def test_an_outside_path_reads_and_writes_outside_toft_home(home, outside):
    found = bound(outside)
    assert [p.name for p in found.iterdir()] == ["secret.txt"]
    assert (found / "secret.txt").read_bytes() == b"not toft's"
    (found / "made.txt").write_bytes(b"made")
    assert (outside / "made.txt").read_bytes() == b"made"
    assert found.os_path_to_read() == Path(os.path.realpath(outside))
    assert OutsidePath(outside).given == str(outside)


def test_an_outside_file_is_exactly_what_was_given_and_only_read(home, outside):
    # the review's probe_outside.py: source.parent.parent / "unrelated/victim.txt" wrote, and
    # source.unlink() deleted the source
    given = bound(outside / "secret.txt", use=Outside())
    assert given.read_bytes() == b"not toft's" and given.name == "secret.txt"
    for call in (lambda: given.parent, lambda: given / "x"):
        e = refused("PATH_OUTSIDE_GIVEN", call)
        assert "`source`" in e.message and str(outside) not in e.message + e.hint
    for call in (lambda: given.write_bytes(b"x"), given.unlink, given.os_path_to_write):
        e = refused("PATH_READ_ONLY", call)
        assert "`source`" in e.message
    assert listing(outside) == ["secret.txt"]


def test_an_outside_folder_reaches_only_what_is_inside_it(home, outside, tmp_path):
    (tmp_path / "unrelated").mkdir()
    folder = bound(outside)
    assert (folder / "secret.txt").parent == folder
    refused("PATH_OUTSIDE_GIVEN", lambda: folder.parent)
    refused("PATH_OUTSIDE_GIVEN", lambda: (folder / "secret.txt").parent.parent)
    refused("PATH_OUTSIDE_SCOPE", folder.__truediv__, "../unrelated/victim.txt")
    read_only = bound(outside, use=Outside(folder=True))
    assert (read_only / "secret.txt").read_bytes() == b"not toft's"
    refused("PATH_READ_ONLY", (read_only / "made.txt").write_bytes, b"x")
    assert listing(tmp_path / "unrelated") == [] and listing(outside) == ["secret.txt"]


def test_a_link_in_an_outside_folder_that_leads_out_of_it_is_refused(
    home, outside, tmp_path, link, link_kind
):
    (tmp_path / "elsewhere").mkdir()
    link(outside / "door", tmp_path / "elsewhere", link_kind)
    folder = bound(outside)
    e = refused("PATH_OUTSIDE_GIVEN", (folder / "door" / "x.txt").write_bytes, b"x")
    assert str(tmp_path) not in e.message + e.hint
    refused("PATH_OUTSIDE_GIVEN", lambda: list((folder / "door").iterdir()))
    assert listing(tmp_path / "elsewhere") == []


def test_a_hard_link_outside_is_refused_only_on_toft_home_s_volume(outside):
    plain = os.stat(outside / "secret.txt")
    try:
        os.link(outside / "secret.txt", outside / "twin.txt")
    except OSError:
        pytest.skip("this volume makes no hard links")
    linked = os.stat(outside / "secret.txt")
    assert hard_link_refused(linked, linked.st_dev)
    # a hard link can't cross volumes: one elsewhere can't share a name with toft's files
    assert not hard_link_refused(linked, linked.st_dev + 1)
    assert not hard_link_refused(plain, plain.st_dev) and plain.st_nlink == 1
    assert not hard_link_refused(os.stat(outside), linked.st_dev)  # a folder is no file


def test_an_outside_path_in_another_tenants_folder_is_other_tenant_path(home):
    for given in (home / "tenants/beta/files", home / "tenants/beta"):
        e = refused("OTHER_TENANT_PATH", bound, given)
        assert "`source`" in e.message and str(given) not in e.message + e.hint
    refused("OTHER_TENANT_PATH", bound, home / "tenants/acme/files", own="personal")


def test_personal_s_folder_is_inside_toft_home_to_a_tenant(home):
    e = refused("INSIDE_TOFT_HOME", bound, home / "tenants/personal/files")
    assert "s.personal" in e.hint


def test_an_outside_path_linked_into_another_tenant_is_other_tenant_path(home, tmp_path, link):
    link(tmp_path / "door", home / "tenants/beta/files")
    e = refused("OTHER_TENANT_PATH", bound, tmp_path / "door" / "x.csv")
    assert str(tmp_path) not in e.message + e.hint


@pytest.mark.parametrize(
    "inside", ["", "tenants", "tenants/acme", "tenants/acme/files", "tenants/acme/catalogs"]
)
def test_an_outside_path_inside_toft_home_is_refused(home, inside):
    refused("INSIDE_TOFT_HOME", bound, home / inside if inside else home)
    refused("INSIDE_TOFT_HOME", bound, home.parent)  # it holds TOFT_HOME


def test_an_outside_folder_linked_into_toft_home_later_is_refused_at_use(
    home, outside, tmp_path, link, link_kind
):
    found = bound(outside)
    shutil.rmtree(outside)
    link(outside, home / "tenants/beta/files", link_kind)
    refused("OTHER_TENANT_PATH", lambda: list(found.iterdir()))
    refused("OTHER_TENANT_PATH", (found / "x.txt").write_bytes, b"sneaked")
    assert not (home / "tenants/beta/files/x.txt").exists()


def test_an_outside_hard_link_to_a_tenants_file_is_refused(home, outside):
    theirs = home / "tenants/beta/files/theirs.csv"
    theirs.write_bytes(b"beta's")
    try:
        os.link(theirs, outside / "door.csv")
    except OSError:
        pytest.skip("this volume makes no hard links")
    refused("HARD_LINKED_FILE", bound, outside / "door.csv")
    refused("HARD_LINKED_FILE", (bound(outside) / "door.csv").read_bytes)


def test_an_outside_path_is_used_only_once_bound(outside):
    refused("OUTSIDE_PATH_UNBOUND", OutsidePath(outside).read_bytes)
    refused("OUTSIDE_PATH_UNBOUND", OutsidePath(outside).holder_exists)
    refused("OUTSIDE_PATH_UNBOUND", OutsidePath(outside).in_git_worktree)


def test_an_outside_file_to_make_says_whether_its_folder_is_there(home, outside):
    to_make = Outside(write=True)
    assert bound(outside / "new.bin", use=to_make).holder_exists()
    assert not bound(outside / "missing" / "new.bin", use=to_make).holder_exists()
    assert bound(outside, use=to_make).holder_exists()  # a folder's holder too


@pytest.mark.parametrize("dot_git", ["folder", "file"])
def test_an_outside_path_says_whether_a_git_worktree_holds_it(home, outside, dot_git):
    """A `.git` folder (a clone) or file (a linked worktree, a submodule) in the folder that
    holds the path, or any folder above it."""
    deep = outside / "repo" / "a" / "b"
    deep.mkdir(parents=True)
    assert not bound(deep / "x.bin", use=Outside(write=True)).in_git_worktree()
    if dot_git == "folder":
        (outside / "repo" / ".git").mkdir()
    else:
        (outside / "repo" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    for given in (deep / "x.bin", outside / "repo" / "x.bin", deep):
        assert bound(given, use=Outside(write=True)).in_git_worktree()
    assert not bound(outside / "x.bin", use=Outside(write=True)).in_git_worktree()


def test_an_outside_path_linked_into_a_git_worktree_is_in_it(home, outside, tmp_path, link):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "out").mkdir()
    link(outside / "door", repo / "out")
    assert bound(outside / "door" / "x.bin", use=Outside(write=True)).in_git_worktree()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own forms of a path")
@pytest.mark.parametrize("prefix", ["\\\\?\\", "\\\\.\\"])
def test_a_device_or_long_form_of_a_path_in_another_tenant_is_refused(home, prefix):
    refused("OTHER_TENANT_PATH", bound, prefix + str(home / "tenants/beta/files"))


def test_relative_parts_are_the_names_of_a_path_inside_a_scope():
    assert relative_parts("a\\b//./c/") == ("a", "b", "c")
    assert relative_parts("") == ()


# the review's rel.py: each spelling is refused, without echoing it, or is one name inside the
# scope, in composed form; a look-alike of a refused name is a name like any other
REL_REFUSED = {
    "a/..\\..": "PATH_OUTSIDE_SCOPE",
    "C:": "PATH_OUTSIDE_SCOPE",
    "c:x": "PATH_OUTSIDE_SCOPE",
    "\\\\?\\UNC\\h\\s": "PATH_OUTSIDE_SCOPE",
    "CON": "INVALID_NAME",
    "con.txt": "INVALID_NAME",
    "nul .txt": "INVALID_NAME",
    "COM\u00b9": "INVALID_NAME",
    "LPT\u00b3.log": "INVALID_NAME",
    "a.txt:secret": "INVALID_NAME",
    "a.txt::$DATA": "INVALID_NAME",
    "a ": "INVALID_NAME",
    "CONIN$": "INVALID_NAME",
    "clock$": "INVALID_NAME",
    ".\u200b.": "INVALID_NAME",
}
REL_SERVED = {
    "\u2025": "\u2025",
    "\uff0e\uff0e": "\uff0e\uff0e",
    "a\u2215b": "a\u2215b",
    "PROGRA~1": "PROGRA~1",
    "con\u200b": "con\u200b",
    " a": " a",
    "a\u3000": "a\u3000",
    "\u212a": "K",  # the Kelvin sign is K, composed
    "a\u0338": "a\u0338",
    "..\u200b": "..\u200b",
    "\u0130": "\u0130",
    "e\u0301": "\u00e9",
    "a\u2024": "a\u2024",
    "\u2024\u2024": "\u2024\u2024",
    "x\ufe52": "x\ufe52",
    "\uff1a": "\uff1a",
    "\u2236": "\u2236",
    "a\u037e": "a;",  # the Greek question mark is ;, composed
    "\uff3c": "\uff3c",
    "\u00a5": "\u00a5",
    "\u20a9": "\u20a9",
    "AUX\u3002txt": "AUX\u3002txt",
}


@pytest.mark.parametrize(("given", "code"), REL_REFUSED.items())
def test_the_review_s_refused_spellings_are_refused_without_echoing_them(given, code):
    fixed_hint = refused(code, relative_parts, "CON" if code == "INVALID_NAME" else "..").hint
    e = refused(code, relative_parts, given)
    assert not echoes(given, HandlerError(e.category, e.code, e.message, ""))
    assert e.hint == fixed_hint  # the hint states the rule, the same for every name


@pytest.mark.parametrize(("given", "name"), REL_SERVED.items())
def test_the_review_s_served_spellings_are_one_composed_name(work, given, name):
    assert relative_parts(given) == (name,)
    scoped(work, given).write_bytes(b"kept")
    assert scoped(work, name).read_bytes() == b"kept"
    assert name in os.listdir(work)  # one name, in the scope's own folder


# -- a file that changes as toft looks where it is -----------------------------------------------

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
AFTER = pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])


def goes(file: Path, how: str):
    """What another program does with `file`: deletes it, or moves it out of the scope."""
    away = file.parents[4] / "gone.csv"
    return file.unlink if how == "deleted" else lambda: file.rename(away)


@on_windows
@AFTER
@pytest.mark.parametrize("how", ["deleted", "moved out"])
def test_a_file_that_goes_as_toft_looks_is_gone_not_outside(work, monkeypatch, how, after):
    path, file = scoped(work, "raw/a.csv"), work / "raw/a.csv"
    act_as_looked_up(monkeypatch, file, goes(file, how), after=after)
    with pytest.raises(FileNotFoundError):
        path.read_bytes()
    assert not path.exists() and not file.exists()


@on_windows
@AFTER
def test_a_scope_that_goes_as_toft_looks_is_gone_not_outside(work, monkeypatch, after):
    path = scoped(work, "raw")
    act_as_looked_up(monkeypatch, work, lambda: work.rename(work.parent / "old"), after=after)
    assert not path.exists() and not work.exists()


@on_windows
@AFTER
def test_a_write_over_a_file_that_goes_as_toft_looks_is_made(work, monkeypatch, after):
    file = work / "raw/a.csv"
    with scoped(work, "raw/a.csv").open("wb") as fh:
        fh.write(b"new")
        # the last look, before the staged file is moved into place
        act_as_looked_up(monkeypatch, file, lambda: file.rename(work / "raw/b.csv"), after=after)
    assert file.read_bytes() == b"new" and (work / "raw/b.csv").read_bytes() == b"id\n1\n"


@on_windows
@AFTER
def test_a_file_of_another_tenant_that_goes_as_toft_looks_is_refused_as_theirs(
    home, monkeypatch, after
):
    theirs, real = home / "tenants/beta/files/x.csv", scoped_paths.refuse_other_tenant
    theirs.write_bytes(b"x")

    def asked(*args):
        """It goes at the look that says whose it is: one outside TOFT_HOME would be let in."""
        with monkeypatch.context() as m:
            act_as_looked_up(m, theirs, theirs.unlink, after=after)
            return real(*args)

    monkeypatch.setattr(scoped_paths, "refuse_other_tenant", asked)
    refused("OTHER_TENANT_PATH", bound, theirs)
    assert not theirs.exists()


def as_opened(monkeypatch, act) -> None:
    """Run `act` once a file was opened to read, before toft checks which one it opened."""
    real, waiting = scoped_paths.final_path_of_file, [act]

    def looked(fd: int) -> str:
        if waiting:
            waiting.pop()()
        return real(fd)

    monkeypatch.setattr(scoped_paths, "final_path_of_file", looked)


@on_windows
@pytest.mark.parametrize("how", ["deleted", "moved out"])
def test_a_shared_file_that_goes_right_after_it_is_opened_is_gone(work, monkeypatch, how):
    as_opened(monkeypatch, goes(work / "raw/a.csv", how))
    with pytest.raises(FileNotFoundError):
        scoped(work, "raw/a.csv").open("rb", shared=True)


@on_windows
def test_a_shared_file_replaced_right_after_it_is_opened_is_read_as_the_new_one(work, monkeypatch):
    file, new = work / "raw/a.csv", work / "raw/new.csv"
    new.write_bytes(b"new")

    def replaced() -> None:
        file.rename(work / "raw/old.csv")
        new.rename(file)

    as_opened(monkeypatch, replaced)
    with scoped(work, "raw/a.csv").open("rb", shared=True) as fh:
        assert fh.read() == b"new"


@on_windows
def test_a_link_swapped_in_right_after_a_shared_file_is_opened_is_refused(
    work, outside, link, link_kind, monkeypatch
):
    (outside / "a.csv").write_bytes(b"theirs")

    def swapped() -> None:
        (work / "raw").rename(work / "parked")
        link(work / "raw", outside, link_kind)

    path = scoped(work, "raw/a.csv")
    # a folder with an open file in it can't be renamed: the file goes first
    as_opened(monkeypatch, lambda: ((work / "raw/a.csv").rename(work / "old.csv"), swapped()))
    refused("PATH_OUTSIDE_SCOPE", path.open, "rb", shared=True)


@on_windows
def test_a_shared_file_that_never_rests_is_refused_and_no_endless_wait(work, monkeypatch):
    opened = []
    monkeypatch.setattr(
        scoped_paths, "final_path_of_file", lambda fd: opened.append(fd) or "D:\\elsewhere"
    )
    refused("PATH_OUTSIDE_SCOPE", scoped(work, "raw/a.csv").open, "rb", shared=True)
    assert len(opened) < 50
