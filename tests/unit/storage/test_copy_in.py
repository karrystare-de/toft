"""storage.copy_in: a file or folder streamed into a scope from outside or from another scope
(SCOPE:PATH), never as a link; what is there is refused, replaced, merged or kept; a copy past
the cap is refused and a large one asks first in a terminal."""

from __future__ import annotations

import contextlib
import errno
import itertools
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import fields
from functools import partial
from pathlib import Path

import pytest

import toft
from toft.core import scoped_paths
from toft.core.paths import home_hidden
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import copying
from toft.storage.configs import StorageConfig
from toft.storage.template import CONTEXT_MARK, context_head
from toft.testing import ENDED, fill_disk, inline_session

from .conftest import ARTIFACTS, DATASET, NOTES, as_, err, ok, on_windows
from .test_runtime_scopes import RUNTIMES, make_sealed

WINDOWS = sys.platform == "win32"


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work"))
    return files / "work"


@pytest.fixture
def outside(tmp_path) -> Path:
    """An outside folder `drop`: `a.csv`, `raw/b.csv`, `raw/deep/c.csv`, and a `.git`."""
    folder = tmp_path / "outside" / "drop"
    (folder / "raw/deep").mkdir(parents=True)
    (folder / "a.csv").write_bytes(b"a" * 10)
    (folder / "raw/b.csv").write_bytes(b"b" * 20)
    (folder / "raw/deep/c.csv").write_bytes(b"c" * 30)
    (folder / ".git").mkdir()
    (folder / ".git/HEAD").write_bytes(b"ref")
    return folder


def copy(d, source, scope="work", **args):
    return d.dispatch("storage.copy_in", scope=scope, source=str(source), **args)


def tree(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def regular(path: Path) -> bool:
    found = os.lstat(path)
    return (
        stat.S_ISREG(found.st_mode)
        and not getattr(found, "st_reparse_tag", 0)
        and found.st_nlink == 1
    )


@pytest.fixture
def with_config(home) -> Iterator:
    """`with_config(**storage_config)`: a Dispatcher on acme whose StorageConfig says so."""
    made: list[Dispatcher] = []

    def make(**config) -> Dispatcher:
        tenant = TenantContext.at(home, "acme")
        d = Dispatcher(tenant, {"storage": StorageConfig(**config)}, NullRunStore())
        for spec in (STORAGE, ARTIFACTS, NOTES, DATASET):
            d.register(spec)
        made.append(d)
        return d

    yield make
    for d in made:
        d.close()


# -- a file, a folder --------------------------------------------------------------------------


def test_a_file_is_copied_in_as_a_regular_file_and_the_original_stays(d, work, outside):
    report = ok(copy(d, outside / "a.csv", path="in/a.csv"))
    assert (report["scope"], report["path"], report["files"], report["bytes"]) == (
        "work", "in/a.csv", 1, 10,
    )  # fmt: skip
    assert (report["size"], report["classification"], report["mode"]) == (
        "10 B",
        "internal",
        "copy",
    )
    assert report["to"] == str(work / "in" / "a.csv")
    assert (work / "in/a.csv").read_bytes() == b"a" * 10 and regular(work / "in/a.csv")
    assert (outside / "a.csv").read_bytes() == b"a" * 10
    assert ok(copy(d, outside / "a.csv"))["path"] == "a.csv"  # its own name by default


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_path_that_ends_in_a_slash_is_the_folder_to_put_it_in(d, work, outside, mode):
    """The source keeps its own name there: a file, a folder, in a folder there is or is not."""
    (work / "2026").mkdir()
    for source, path, to in (
        (outside / "a.csv", "2026/", "2026/a.csv"),
        (outside / "raw", "new/deep/", "new/deep/raw"),
    ):
        would = ok(copy(d, source, path=path, mode=mode, dry_run=True))
        assert (would["path"], would["dry_run"], source.exists()) == (to, True, True)
        assert ok(copy(d, source, path=path, mode=mode))["path"] == to
        assert source.exists() is (mode == "copy")
    assert set(tree(work)) == {"2026/a.csv", "new/deep/raw/b.csv", "new/deep/raw/deep/c.csv"}


def test_a_folder_to_put_it_in_says_what_is_there_already(d, work, outside):
    ok(copy(d, outside / "a.csv", path="in/"))
    e = err(copy(d, outside / "a.csv", path="in/"), "FILE_EXISTS")
    assert "a.csv" in e.message
    assert ok(copy(d, outside / "a.csv", path="in/", if_exists="overwrite"))["path"] == "in/a.csv"
    e = err(copy(d, outside / "a.csv", path="in/a.csv/"), "NOT_A_FOLDER")
    assert "a.csv is a file, not a folder" in e.message
    e = err(copy(d, outside / "a.csv", path="in"), "FILE_EXISTS")  # no slash: the target itself
    assert "--path in/" in e.hint
    ok(d.dispatch("storage.create", scope="raw"))
    ok(copy(d, outside / "a.csv", scope="raw"))
    assert ok(copy(d, "raw:a.csv", path="from raw/"))["path"] == "from raw/a.csv"
    assert ok(copy(d, "raw:", path="all of/"))["path"] == "all of/raw"


@pytest.mark.parametrize("path", ["/", "//", "../", "out/", "C:/", "a/../../"])
def test_a_folder_to_put_it_in_never_leaves_the_scope(d, work, outside, tmp_path, link, path):
    away = tmp_path / "away"
    away.mkdir()
    link(work / "out", away)
    for dry_run in (True, False):
        err(copy(d, outside / "a.csv", path=path, dry_run=dry_run), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(away) == [] and sorted(os.listdir(work)) == ["out"]


def test_a_folder_is_streamed_in_without_rebuildable_folders(d, work, outside):
    report = ok(copy(d, outside))
    assert (report["path"], report["files"], report["bytes"]) == ("drop", 3, 60)
    copied = {k: v for k, v in tree(outside).items() if not k.startswith(".git/")}
    assert tree(work / "drop") == copied and not (work / "drop/.git").exists()
    assert all(regular(p) for p in (work / "drop").rglob("*") if p.is_file())
    assert tree(outside)[".git/HEAD"] == b"ref"  # the original stays whole


def test_a_link_in_a_folder_is_never_copied_as_a_link(d, work, outside, tmp_path, link, link_kind):
    away = tmp_path / "away"
    away.mkdir()
    (away / "secret.txt").write_bytes(b"secret")
    link(outside / "out", away, link_kind)  # a folder link out: left out
    link(outside / "loop", outside / "raw", link_kind)  # a folder link in: never entered
    # a file link inside: its bytes (file symlinks need developer mode on Windows)
    with contextlib.suppress(OSError):
        os.symlink(outside / "a.csv", outside / "same.csv")
    report = ok(copy(d, outside))
    assert {"out", "loop"} <= set(report["skipped_links"])
    held = tree(work / "drop")
    assert "out/secret.txt" not in held and not any(k.startswith("loop/") for k in held)
    if (outside / "same.csv").is_symlink():
        assert held["same.csv"] == b"a" * 10 and regular(work / "drop/same.csv")
    for p in (work / "drop").rglob("*"):
        assert not p.is_symlink() and not p.is_junction()


# -- where a source may be ---------------------------------------------------------------------


def test_a_source_inside_toft_home_or_another_tenant_is_refused(d, work, home):
    (home / "tenants/beta/files/x.csv").write_bytes(b"x")
    err(copy(d, home / "tenants/beta/files/x.csv"), "OTHER_TENANT_PATH")
    err(copy(d, home / "tenants/acme/catalogs"), "INSIDE_TOFT_HOME")
    err(copy(d, home), "INSIDE_TOFT_HOME")
    assert os.listdir(work) == []


def test_a_source_that_is_not_there_is_file_not_found(d, work, tmp_path):
    e = err(copy(d, tmp_path / "nothing.csv"), "FILE_NOT_FOUND")
    assert "SCOPE:PATH" in e.hint


@pytest.mark.parametrize("name", ["*.csv", "a|b.csv", "x" * 300 + ".csv", "a?.csv"])
def test_a_source_that_no_file_can_be_is_file_not_found_too(d, work, outside, name):
    """Windows refuses such a name with other words than those for a file that is not there."""
    e = err(copy(d, f"{outside}{os.sep}{name}"), "FILE_NOT_FOUND")
    pattern = "*" in name or "?" in name
    assert ("pattern" in e.hint) is pattern
    if pattern and sys.platform == "win32":
        assert "Windows' terminals" in e.hint


def test_a_source_in_a_folder_closed_to_you_is_not_said_to_be_missing(d, work, outside, close):
    close(outside)
    e = err(copy(d, f"{outside}{os.sep}a.csv"), "FOLDER_CLOSED")
    assert "your account may not look into" in e.message


def test_nor_is_one_in_a_closed_folder_of_a_scope(d, work, files, close):
    (files / "work/shut").mkdir()
    (files / "work/shut/a.csv").write_bytes(b"a")
    close(files / "work/shut")
    e = err(copy(d, "work:shut/a.csv"), "SOURCE_NOT_READABLE")
    assert "no permission to read it" in e.message


@pytest.mark.skipif(sys.platform != "win32", reason="a quote is a letter of a name elsewhere")
@pytest.mark.parametrize("pasted", ['"{}"', '{}"'], ids=["as Explorer copies it", 'after "...\\"'])
def test_a_pasted_path_loses_its_quotes(d, work, outside, pasted):
    """Explorer copies a path in quotes, and cmd leaves the last one of `"C:\\my data\\"`."""
    ok(copy(d, pasted.format(outside)))
    assert (work / "drop/a.csv").read_bytes() == b"a" * 10


def test_scope_path_copies_from_another_scope_at_its_level(d, work, files):
    ok(d.dispatch("storage.create", scope="secret", classification="confidential"))
    (files / "secret/raw").mkdir()
    (files / "secret/raw/s.csv").write_bytes(b"s")
    e = err(copy(d, "secret:raw/s.csv"), "CLASSIFICATION_BLOCKED")
    assert "--allow-classification confidential" in e.hint
    report = ok(copy(d, "secret:raw/s.csv", allow_classification="confidential"))
    assert report["classification"] == "confidential" and report["path"] == "s.csv"
    assert report["classification_override"]["value"] == "confidential"
    assert (work / "s.csv").read_bytes() == b"s"
    assert ok(copy(d, "secret:raw", allow_classification="restricted"))["path"] == "raw"
    err(copy(d, "secret:../work"), "PATH_OUTSIDE_SCOPE")


def test_scope_path_is_read_in_its_scope_whatever_the_working_folder(
    d, work, files, home, monkeypatch
):
    """SCOPE:PATH is recognised before the field is bound as an outside path, so a working
    folder inside TOFT_HOME (a scope's own folder, say) changes nothing."""
    ok(d.dispatch("storage.create", scope="sec"))
    (files / "sec/secret.txt").write_bytes(b"s")
    for where in (work, home):
        monkeypatch.chdir(where)
        ok(copy(d, "sec:secret.txt", path=f"from-{where.name}.txt"))
    assert (work / "from-work.txt").read_bytes() == (work / "from-toft_home.txt").read_bytes()
    err(copy(d, "work"), "INSIDE_TOFT_HOME")  # a relative outside path is still checked


def test_a_mistyped_scope_or_name_says_which_one_was_meant(d, work, files):
    ok(d.dispatch("storage.create", scope="raw"))
    (files / "raw/2026").mkdir()
    (files / "raw/2026/a.csv").write_bytes(b"a")
    e = err(copy(d, "rwa:2026/a.csv"), "SCOPE_NOT_FOUND")
    assert "Did you mean `raw`?" in e.hint
    e = err(copy(d, "raw:2026/a.cvs"), "FILE_NOT_FOUND")
    assert "Did you mean `a.csv`?" in e.hint and "toft storage show raw" in e.hint
    assert os.listdir(work) == []


def test_scope_path_reads_lakes_and_module_scopes(d, work, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    ok(copy(d, "erp:orders"))
    ok(copy(d, "notes:today.md"))
    assert (work / "orders/part-0.parquet").exists() and (work / "today.md").exists()


# -- what is there -----------------------------------------------------------------------------


def test_what_is_there_is_refused_replaced_or_kept(d, work, outside):
    ok(copy(d, outside / "a.csv"))
    (outside / "a.csv").write_bytes(b"new")
    e = err(copy(d, outside / "a.csv"), "FILE_EXISTS")
    assert "--if-exists overwrite" in e.hint and "a-2.csv, a-3.csv, a-4.csv" in e.hint
    kept = ok(copy(d, outside / "a.csv", if_exists="skip"))
    assert (kept["files"], kept["bytes"], kept["skipped"]) == (0, 0, ["a.csv"])
    assert (work / "a.csv").read_bytes() == b"a" * 10
    ok(copy(d, outside / "a.csv", if_exists="overwrite"))
    assert (work / "a.csv").read_bytes() == b"new"
    assert sorted(os.listdir(work)) == ["a.csv"]  # nothing staged is left beside it


def test_overwrite_merges_a_folder_and_skip_keeps_its_files(d, work, outside):
    (work / "drop/raw").mkdir(parents=True)
    (work / "drop/raw/b.csv").write_bytes(b"old")
    (work / "drop/mine.txt").write_bytes(b"mine")
    err(copy(d, outside), "FILE_EXISTS")
    report = ok(copy(d, outside, if_exists="skip"))
    assert report["skipped"] == ["drop/raw/b.csv"] and report["files"] == 2
    assert (work / "drop/raw/b.csv").read_bytes() == b"old"
    ok(copy(d, outside, if_exists="overwrite"))
    held = tree(work / "drop")
    assert held["raw/b.csv"] == b"b" * 20 and held["mine.txt"] == b"mine"


def test_a_merge_that_fails_puts_the_folder_back_as_it_was(d, work, outside, monkeypatch):
    (work / "drop/raw").mkdir(parents=True)
    (work / "drop/raw/b.csv").write_bytes(b"old")
    before = tree(work / "drop")
    real, calls = copying._replace, []

    def fail_late(into, source):
        calls.append(into.relative)
        if len(calls) == 3:
            raise OSError("disk full")
        real(into, source)

    monkeypatch.setattr(copying, "_replace", fail_late)
    result = copy(d, outside, if_exists="overwrite")
    assert result.errors[0].code == "UNEXPECTED_ERROR" or not result.ok
    monkeypatch.undo()
    assert tree(work / "drop") == before
    assert sorted(p.relative_to(work).as_posix() for p in work.rglob("*")) == [
        "drop", "drop/raw", "drop/raw/b.csv",
    ]  # fmt: skip


# -- the old file, until the new one is there -----------------------------------------------------


@pytest.fixture
def over(d, work, outside) -> Path:
    """A file of the scope that a copy of `outside` replaces."""
    (work / "drop").mkdir()
    (work / "drop/a.csv").write_bytes(b"old, the only one")
    return work / "drop/a.csv"


NEW = b"a" * 10
NEW_ONES = {"a.csv": (NEW, 1), "b.csv": (b"b" * 20, 1), "c.csv": (b"c" * 30, 1)}


@pytest.mark.parametrize("links", [True, False])
def test_the_scope_has_the_old_file_or_the_new_one_at_every_step(
    d, over, outside, monkeypatch, links
):
    """Toft may be ended at any of them (`test_a_copy_that_is_killed_...`)."""
    seen: list[bytes] = []

    def step(name: str):
        real = getattr(os, name)

        def act(*args, **kwargs) -> None:
            seen.append(over.read_bytes())
            if name == "link" and not links:
                raise OSError(1, "this disk makes none")
            real(*args, **kwargs)
            seen.append(over.read_bytes())

        return act

    with monkeypatch.context() as patched:
        for name in ("replace", "rename", "link", "unlink"):
            patched.setattr(os, name, step(name))
        ok(copy(d, outside, if_exists="overwrite"))
    assert seen[0] == b"old, the only one" and seen[-1] == NEW == over.read_bytes()
    assert seen == sorted(seen, reverse=True) and set(seen) == {seen[0], NEW}
    assert over.stat().st_nlink == 1


DISKS = {  # what a disk can't do, and the system's error for it
    "all": {},
    **({"an old Windows": {"rename_over": 87}} if WINDOWS else {}),
    "a memory card": {"link": 1, "rename_over": 87},
}
ASKS = {  # what a merge asks of the system
    **dict.fromkeys(("link", "replace", "unlink", "chmod"), os),
    **dict.fromkeys(("copyfileobj", "copystat"), shutil),
    "rename_over": scoped_paths,
}


@pytest.mark.parametrize("disk", list(DISKS))
@pytest.mark.parametrize(
    ("end", "after"), [(KeyboardInterrupt, True), (OSError, False), (OSError, True)]
)
def test_a_merge_that_ends_at_any_step_leaves_all_as_it_was(
    d, work, outside, over, monkeypatch, disk, end, after
):
    """A press, or an error of the disk, at each thing that it asks of the system. Of what it
    replaces one is read-only, a copy of toft's own; the last file is a new one, so both of the
    others go back too."""
    (work / "drop/raw").mkdir()
    old = {over: 0o400, work / "drop/raw/b.csv": 0o600}
    new = work / "drop/raw/deep/c.csv"
    real, merge, calls = {name: getattr(of, name) for name, of in ASKS.items()}, copying.merge, []
    names: list[int] = []  # how many each old file has as the merge ends

    def held() -> dict[str, tuple[bytes, int, int, int]]:
        files = [path for path in (*old, new) if path.exists()]
        assert len(files) == len(tree(work / "drop"))  # and nothing beside them
        looked = [(path, path.stat()) for path in files]
        return {p.name: (p.read_bytes(), s.st_mode, s.st_mtime_ns, s.st_nlink) for p, s in looked}

    def asked(name: str, last: int, *args, **kwargs):
        calls.append(name)
        if len(calls) == last and not after:
            raise end(errno.EIO, "here")
        if name in DISKS[disk]:
            raise OSError(errno.EINVAL, "never", str(over), DISKS[disk][name], str(over))
        done = real[name](*args, **kwargs)
        if len(calls) == last:
            raise end(errno.EIO, "here")
        return done

    def merging(last: int, *args):
        with monkeypatch.context() as patched:
            for name, of in ASKS.items():
                patched.setattr(of, name, partial(asked, name, last))
            try:
                return merge(*args)
            finally:
                names.extend(path.stat().st_nlink for path in old)

    for last in itertools.count(1):
        for path, mode in old.items():
            path.write_bytes(CONTEXT_MARK.encode() + path.name.encode())
            path.chmod(mode)
            os.utime(path, ns=(10**18, 10**18))
        new.unlink(missing_ok=True)
        before = held()
        calls.clear()
        with monkeypatch.context() as patched:
            patched.setattr(copying, "merge", partial(merging, last))
            try:
                came = copy(d, outside, if_exists="overwrite")
            except KeyboardInterrupt:
                came = None
        where, now = (last, calls[last - 1 :][:1]), held()
        assert not list((d.tenant.temp / "scopes").rglob("*.csv")), where
        if came is not None and came.ok:
            assert {name: (found[0], found[3]) for name, found in now.items()} == NEW_ONES, where
        else:
            assert now == before, where
            if came is not None:  # the disk's error, and none of the way back
                assert came.errors[0].code in ("UNEXPECTED_ERROR", "HARD_LINKED_FILE"), where
        over.chmod(0o600)
        if len(calls) < last:  # it went through them all
            break
    assert last > 8 and came.ok and set(names) == {1}


KILLED = """
import os, signal, sys
from toft.session import Session

source, replace = sys.argv[1], os.replace

def names_of(path, folder):
    try:
        return os.stat(path, dir_fd=folder).st_nlink
    except FileNotFoundError:
        return 0

def last(one, to, *, src_dir_fd=None, dst_dir_fd=None):  # by its bare name on Linux and a Mac
    if str(to).endswith("a.csv") and names_of(to, dst_dir_fd) == 2:
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
    replace(one, to, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

os.replace = last
with Session("acme") as s:
    print(s.dispatch("storage.copy_in", scope="work", source=source, if_exists="overwrite"))
"""


def test_a_copy_that_is_killed_right_before_the_new_file_goes_in_leaves_the_old(d, over, outside):
    """The old one has a second name then, which toft refuses to read (HARD_LINKED_FILE). The next
    toft takes it away as it starts, before it reads anything."""
    ran = subprocess.run(
        [sys.executable, "-c", KILLED, str(outside)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert ran.returncode == ENDED, ran.stdout + ran.stderr
    assert over.read_bytes() == b"old, the only one" and over.stat().st_nlink == 2
    with inline_session("acme") as s:
        read = s.dispatch("storage.path", scope="work", relative="drop/a.csv")
        assert read.ok and read.value.read_bytes() == b"old, the only one"
        found = s.dispatch("storage.doctor")
        assert found.ok and found.warnings == ()
        ok(s.dispatch("storage.copy_in", scope="work", source=str(outside), if_exists="overwrite"))
    assert over.read_bytes() == NEW and over.stat().st_nlink == 1


def test_a_second_ctrl_c_does_not_stop_the_way_back(d, work, outside, over, monkeypatch):
    """The first comes when one file is replaced, the second as that one goes back."""
    (work / "drop/raw").mkdir()
    (work / "drop/raw/b.csv").write_bytes(b"old too")
    before, real, calls = tree(work / "drop"), copying._replace, []

    def pressed(into, source) -> None:
        real(into, source)
        calls.append(into.relative)
        if len(calls) == 2:
            raise KeyboardInterrupt

    def pressed_again(self, source, _real=ScopedPath.replace_from, **how) -> None:
        if len(calls) == 2:
            calls.append("back")
            signal.raise_signal(signal.SIGINT)
        _real(self, source, **how)

    monkeypatch.setattr(copying, "_replace", pressed)
    monkeypatch.setattr(ScopedPath, "replace_from", pressed_again)
    with pytest.raises(KeyboardInterrupt):
        copy(d, outside, if_exists="overwrite")
    assert "back" in calls and tree(work / "drop") == before


@pytest.fixture
def marked(work) -> Iterator[Callable[..., list[Path]]]:
    """`marked(rel, ...)`: files of the scope `work` that hold b"mine" and are marked read-only."""
    made: list[Path] = []

    def make(*rels: str) -> list[Path]:
        for path in (work / rel for rel in rels):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"mine")
            path.chmod(0o400)
            made.append(path)
        return made

    yield make
    for path in made:
        path.chmod(0o600)


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("folder", [False, True])
def test_a_read_only_file_stays_as_it_is(d, work, outside, marked, folder, dry_run):
    """On Windows, as `write_file` says it: the mark is what a person has there to say so. On POSIX
    a rename asks the folder alone."""
    (old,) = marked("drop/a.csv")
    source, path = (outside, "drop") if folder else (outside / "a.csv", "drop/a.csv")
    if folder:
        ok(copy(d, source, path=path, if_exists="skip", dry_run=True))
    res = copy(d, source, path=path, if_exists="overwrite", dry_run=dry_run)
    if not WINDOWS:
        ok(res)
        assert old.read_bytes() == (b"mine" if dry_run else b"a" * 10)
        return
    e = err(res, "FILE_READ_ONLY")
    assert e.message == "drop/a.csv in scope 'work' is read-only, and stays as it is"
    assert f'attrib -r "{old}"' in e.hint and ("a-2.csv" in e.hint) is not folder
    assert tree(work) == {"drop/a.csv": b"mine"} and not os.access(old, os.W_OK)


@on_windows
@pytest.mark.parametrize("dry_run", [True, False])
def test_many_read_only_files_are_named_at_once_with_one_command(
    d, work, tmp_path, marked, dry_run
):
    names = [f"x/{n:02}.csv" for n in range(11)] + ["y/z/11.csv"]
    for name in ["free.csv", *names]:
        (tmp_path / "in" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "in" / name).write_bytes(b"new")
    marked(*(f"to/{name}" for name in names))
    before = tree(work)
    e = err(copy(d, tmp_path / "in", path="to", if_exists="overwrite", dry_run=dry_run),
            "FILE_READ_ONLY")  # fmt: skip
    first = ", ".join(f"to/{name}" for name in names[:10])
    assert e.message == (
        f"12 files in scope 'work' are read-only, and stay as they are: {first} and 2 more"
    )
    assert tree(work) == before
    command = re.search(r'attrib -r "[^"]+" /s', e.hint)[0]
    assert "--if-exists skip" in e.hint and str(work / "to") in command
    subprocess.run(command, shell=True, check=True, timeout=60)
    ok(copy(d, tmp_path / "in", path="to", if_exists="overwrite"))
    assert tree(work) == {f"to/{name}": b"new" for name in ["free.csv", *names]}


@on_windows
def test_a_file_that_is_marked_during_the_copy_stays_and_the_others_go_back(
    d, work, over, outside, monkeypatch
):
    late = work / "drop/raw/b.csv"
    late.parent.mkdir()
    late.write_bytes(b"old too")
    real = copying._replace

    def replace(into, source) -> None:
        real(into, source)
        if into.name == over.name:
            late.chmod(0o400)

    before = tree(work)
    monkeypatch.setattr(copying, "_replace", replace)
    err(copy(d, outside, if_exists="overwrite"), "FILE_READ_ONLY")
    assert tree(work) == before and not os.access(late, os.W_OK)
    assert over.stat().st_nlink == late.stat().st_nlink == 1
    late.chmod(0o600)


@on_windows
def test_a_copy_of_tofts_own_is_replaced_and_comes_back_read_only(d, over, outside, monkeypatch):
    """A project's context package: toft marks each file so that an editor says so, and writes them
    all anew when it is asked."""
    own = context_head("work").encode()
    over.write_bytes(own)
    over.chmod(0o400)
    ok(copy(d, outside, if_exists="overwrite"))
    assert over.read_bytes() == NEW and os.access(over, os.W_OK)
    over.write_bytes(own)
    over.chmod(0o400)
    real = copying._replace

    def fail_late(into, source) -> None:
        if into.name == "c.csv":
            raise OSError("disk full")
        real(into, source)

    with monkeypatch.context() as patched:
        patched.setattr(copying, "_replace", fail_late)
        assert not copy(d, outside, if_exists="overwrite").ok
    assert over.read_bytes() == own and not os.access(over, os.W_OK)
    over.chmod(0o600)


def test_another_kind_in_the_way_is_refused_whatever_if_exists_says(d, work, outside):
    (work / "a.csv").mkdir()
    for how in ("fail", "overwrite", "skip"):
        e = err(copy(d, outside / "a.csv", if_exists=how), "FILE_EXISTS")
        assert "another kind" in e.message
    (work / "drop").mkdir()
    (work / "drop/raw").write_bytes(b"a file where the source has a folder")
    e = err(copy(d, outside, if_exists="overwrite"), "FILE_EXISTS")
    assert "raw is a file or a link" in e.message
    assert sorted(os.listdir(work / "drop")) == ["raw"]


# -- names and the gate ------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["in/a:b.csv", "x\\y.csv", "nul.csv", "a.csv.", "a.csv "])
def test_a_name_windows_refuses_is_invalid_name_first(d, work, outside, path):
    for dry_run in (True, False):
        err(copy(d, outside / "a.csv", path=path, dry_run=dry_run), "INVALID_NAME")
        err(copy(d, outside / "a.csv", scope="nowhere", path=path), "INVALID_NAME")


def _make_odd(folder: Path, name: str) -> None:
    where = folder / name
    if sys.platform == "win32":  # only the long form makes a name Windows would change
        where = Path("\\\\?\\" + str(folder.resolve()) + "\\" + name)
    where.write_bytes(b"odd")


def test_a_name_in_a_copied_folder_is_tested_and_named_by_its_path(d, work, outside):
    _make_odd(outside / "raw", "b.csv.")
    e = err(copy(d, outside, path="in"), "INVALID_NAME")
    assert e.message.startswith("in/raw/b.csv.: ")
    assert os.listdir(work) == []


NFC, NFD = "caf\u00e9.csv", "cafe\u0301.csv"


@pytest.mark.parametrize("mode", ["copy", "move"])
@pytest.mark.parametrize("names", [(NFC, NFD), (NFD,)], ids=["twins", "alone"])
def test_a_decomposed_name_in_a_copied_folder_is_refused_before_anything_is_copied(
    d, work, tmp_path, mode, names
):
    """Another program may write a name decomposed (NFD), beside its composed twin or alone:
    toft spells every name composed, so it would copy the twin twice or find nothing. It is
    refused, named by its path, before anything is copied, and a dry run says the same."""
    folder = tmp_path / "outside" / "twins"
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_bytes(name.encode())
    if len(os.listdir(folder)) != len(names):
        pytest.skip("this file system makes one name of both spellings")
    for dry_run in (True, False):
        e = err(copy(d, folder, path="in", mode=mode, dry_run=dry_run), "INVALID_NAME")
        assert e.message.startswith(f"in/{NFD}: ") and "composed" in e.message
    assert os.listdir(work) == [] and sorted(os.listdir(folder)) == sorted(names)


def test_a_lake_a_modules_scope_and_a_runtime_are_refused(d, work, files, outside):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    err(copy(d, outside / "a.csv", scope="erp"), "LAKE_READ_ONLY")
    err(as_(d, "dataset", "storage.copy_in", scope="erp", source=str(outside / "a.csv")),
        "LAKE_READ_ONLY")  # fmt: skip
    err(copy(d, outside / "a.csv", scope="notes"), "SCOPE_NOT_FOUND")  # not made yet
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    err(copy(d, outside / "a.csv", scope="notes"), "SCOPE_OWNED")
    ok(as_(d, "notes", "storage.copy_in", scope="notes", source=str(outside / "a.csv")))
    assert (files / "notes/a.csv").exists()


@pytest.mark.parametrize("scope", ["runtimes/dev", "runtimes/store"])
@pytest.mark.parametrize("who", [None, "notes", "runtimes"])
def test_a_runtime_or_the_store_is_runtime_managed_for_every_file(d, files, outside, scope, who):
    d.register(RUNTIMES)
    make_sealed(d, files)
    before = sorted(os.listdir(files / scope))
    for source in (outside / "a.csv", outside):
        args = {"scope": scope, "source": str(source)}
        for dry_run in (True, False):
            got = (
                d.dispatch("storage.copy_in", dry_run=dry_run, **args)
                if who is None
                else as_(d, who, "storage.copy_in", dry_run=dry_run, **args)
            )
            err(got, "RUNTIME_MANAGED")
    assert sorted(os.listdir(files / scope)) == before
    err(copy(d, outside, scope="runtimes"), "SCOPE_NOT_FOUND")


def test_a_temp_scope_takes_a_copy_from_its_module_only(d, outside):
    made = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))
    name = made["scope"]
    err(copy(d, outside / "a.csv", scope=name), "TEMP_MANAGED")
    err(as_(d, "dataset", "storage.copy_in", scope=name, source=str(outside / "a.csv")),
        "SCOPE_OWNED")  # fmt: skip
    report = ok(as_(d, "notes", "storage.copy_in", scope=name, source=str(outside / "a.csv")))
    assert Path(report["to"]).read_bytes() == b"a" * 10


# -- the cap, the prompt, progress -------------------------------------------------------------


@pytest.mark.parametrize(
    "given", [{"max_copy_bytes": 0}, {"copy_warn_bytes": -1}, {"trash_days": -1}]
)
def test_a_storage_config_below_its_lowest_is_invalid_config(given):
    from toft.core.errors import HandlerError

    with pytest.raises(HandlerError) as caught:
        StorageConfig(**given)
    assert caught.value.code == "INVALID_CONFIG" and next(iter(given)) in caught.value.message
    StorageConfig(max_copy_bytes=1, copy_warn_bytes=0, trash_days=0)  # each lowest is taken


def test_a_copy_past_the_cap_is_too_large_with_sizes_people_read(with_config, work, outside):
    d = with_config(max_copy_bytes=2048)
    big = outside / "big.bin"
    big.write_bytes(b"x" * 3 * 1024)
    e = err(copy(d, big), "COPY_TOO_LARGE")
    assert e.message == f"{home_hidden(str(big))} holds 3.0 KiB, over the 2.0 KiB copy limit"
    assert "2.0 KiB now" in e.hint
    e = err(copy(d, outside, dry_run=True), "COPY_TOO_LARGE")
    assert "copy a smaller folder" in e.hint.lower()
    big.write_bytes(b"x" * 2049)
    e = err(copy(d, big), "COPY_TOO_LARGE")  # both would read 2.0 KiB: bytes instead
    assert "holds 2,049 B, over the 2,048 B copy limit" in e.message
    assert os.listdir(work) == []


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_full_disk_is_said_and_nothing_of_the_copy_stays(d, work, outside, monkeypatch, mode):
    monkeypatch.setattr(copying, "same_disk", lambda *_: False)  # a move copies then
    before = tree(outside)
    fill_disk(monkeypatch, "b.csv")
    e = err(copy(d, outside, mode=mode), "DISK_FULL")
    assert "b.csv" in e.message and "Free space" in e.hint
    assert tree(work) == {} and tree(outside) == before


def test_a_source_in_a_folder_whose_name_is_no_text_is_copied(d, work, tmp_path):
    folder = tmp_path / "caf\udce9"  # Linux takes any bytes as a name
    try:
        folder.mkdir()
    except (OSError, UnicodeError):
        pytest.skip("this disk takes no such name")
    (folder / "a.csv").write_bytes(b"a")
    ok(copy(d, folder / "a.csv"))
    assert tree(work) == {"a.csv": b"a"}


@pytest.fixture
def terminal(monkeypatch):
    """A terminal that answers `answers` in turn; `asked` holds the questions."""
    asked: list[str] = []
    answers: list[str] = []

    def ask(question: str) -> str:
        asked.append(question)
        return answers.pop(0)

    monkeypatch.setattr(copying, "interactive", lambda: True)
    monkeypatch.setattr(copying, "ask", ask)
    return asked, answers


def test_the_words_are_the_glossarys(with_config, outside, terminal):
    """A temp scope is a temp scope, never a temp folder; a check is a test of data against
    rules, so the dry runs' help says test."""
    from toft.storage.writing import WriteFileParams

    d = with_config(copy_warn_bytes=4)
    made = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))
    asked, answers = terminal
    answers.append("y")
    ok(as_(d, "notes", "storage.copy_in", scope=made["scope"], source=str(outside / "a.csv")))
    assert "temp scope" in asked[0] and "temp folder" not in asked[0]
    for params in (copying.CopyInParams, WriteFileParams):
        (dry,) = [f for f in fields(params) if f.name == "dry_run"]
        assert "check" not in dry.metadata["help"].lower()


def test_a_large_copy_asks_first_in_a_terminal(with_config, work, outside, terminal):
    d = with_config(copy_warn_bytes=40)
    asked, answers = terminal
    answers.append("n")
    e = err(copy(d, outside), "COPY_NOT_CONFIRMED")
    assert "--confirm" in e.hint and "--dry-run" in e.hint
    assert asked == [f"Copy 60 B from {home_hidden(str(outside))} into work:drop? [y/N] "]
    assert os.listdir(work) == []
    answers.append("y")
    ok(copy(d, outside))
    ok(copy(d, outside, path="again", confirm=True))  # never asked
    ok(copy(d, outside / "a.csv"))  # 10 B: under the line
    assert len(asked) == 2


def test_a_dry_run_asks_nothing_and_says_what_would_happen(with_config, work, outside, terminal):
    d = with_config(copy_warn_bytes=40)
    asked, _ = terminal
    report = ok(copy(d, outside, dry_run=True))
    assert (report["files"], report["bytes"], report["size"]) == (3, 60, "60 B")
    assert (report["would_prompt"], report["mode"], report["dry_run"]) == (True, "copy", True)
    assert asked == [] and os.listdir(work) == []
    assert ok(copy(d, outside, dry_run=True, confirm=True))["would_prompt"] is False


def test_off_a_terminal_nobody_is_asked(with_config, work, outside, monkeypatch):
    d = with_config(copy_warn_bytes=40)

    def never(question: str) -> str:
        raise AssertionError("asked off a terminal")

    monkeypatch.setattr(copying, "ask", never)
    assert not copying.interactive()  # pytest's stdin is no terminal
    ok(copy(d, outside))
    assert ok(copy(d, outside, path="x", dry_run=True))["would_prompt"] is False
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    with open(os.devnull, encoding="utf-8") as null:  # `< NUL`: a tty to Windows, no console
        monkeypatch.setattr(sys, "stdin", null)
        assert not copying.interactive()
        ok(copy(d, outside, path="y"))


def test_progress_is_shown_only_above_an_eighth_of_the_warning(
    with_config, work, outside, monkeypatch
):
    made: list[int] = []

    class Seen(copying.Progress):
        def __init__(self, total: int, **kwargs) -> None:
            made.append(total)
            super().__init__(total, **kwargs)

    monkeypatch.setattr(copying, "Progress", Seen)
    ok(copy(with_config(copy_warn_bytes=80 * 8), outside))  # 60 B: not above 80 B
    ok(copy(with_config(copy_warn_bytes=40 * 8), outside, path="again"))
    assert made == [60]


def test_progress_goes_to_stderr_only_on_a_terminal(capsys):
    from toft.core.sizes import Progress

    progress = Progress(100)
    progress.add(100)
    progress.finish()
    out, err_ = capsys.readouterr()
    assert out == "" and err_ == ""  # pytest's stderr is no terminal


# -- run history -------------------------------------------------------------------------------


def test_run_history_keeps_files_bytes_level_and_mode_never_the_content(create, tmp_path):
    create("acme")
    marker = "MARKER-7f3a9c-in-the-file"
    source = tmp_path / "outside" / "m.csv"
    source.parent.mkdir()
    source.write_bytes(marker.encode())
    with toft.init(tenant="acme") as s:
        ok(s.dispatch("storage.create", scope="work"))
        done = s.dispatch("storage.copy_in", scope="work", source=str(source))
        refused = s.dispatch("storage.copy_in", scope="work", source=str(source))
        assert refused.errors[0].code == "FILE_EXISTS"
        shown = json.dumps(ok(s.dispatch("runs.show", run_id=done.run_id)))
        for kept in ('"files": 1', f'"bytes": {len(marker)}', '"classification": "internal"',
                     '"mode": "copy"'):  # fmt: skip
            assert kept in shown
        for run in (done, refused):
            assert marker not in json.dumps(ok(s.dispatch("runs.show", run_id=run.run_id)))
            assert marker not in str(run.errors) and marker not in json.dumps(dict(run.report))
            log = s.dispatch("runs.log", run_id=run.run_id)
            assert marker not in json.dumps(dict(log.report))
    home = Path(os.environ["TOFT_HOME"])
    found = [p for p in home.rglob("*") if p.is_file() and marker.encode() in p.read_bytes()]
    assert [p.relative_to(home).as_posix() for p in found] == ["tenants/acme/files/work/m.csv"]


def test_a_dry_run_of_a_write_a_copy_or_gc_is_found_in_run_history(create, tmp_path):
    create("acme")
    source = tmp_path / "outside" / "m.csv"
    source.parent.mkdir()
    source.write_bytes(b"m")
    with toft.init(tenant="acme") as s:
        ok(s.dispatch("storage.create", scope="work"))
        dry = {
            "storage.write_file": ((b"a",), {"scope": "work", "path": "a.txt"}),
            "storage.copy_in": ((), {"scope": "work", "source": str(source)}),
            "storage.gc": ((), {}),
        }
        ran = {
            op: ok_run(s.dispatch(op, *value, dry_run=True, **args))
            for op, (value, args) in dry.items()
        }
        ok(s.dispatch("storage.copy_in", scope="work", source=str(source)))
        found = ok(s.dispatch("runs.list", where="dry_run=true"))["runs"]
        assert sorted(r["run_id"] for r in found) == sorted(ran.values())
        assert {r["operation"] for r in found} == set(dry)


def ok_run(result) -> str:
    ok(result)
    return result.run_id


# -- a target that leaves its scope -------------------------------------------------------------


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_target_that_leaves_the_scope_is_refused(
    d, work, outside, tmp_path, link, link_kind, mode
):
    away = tmp_path / "away"
    away.mkdir()
    link(work / "out", away, link_kind)
    for path in ("../x.csv", "out/x.csv", "/x.csv", "C:/x.csv"):
        for dry_run in (True, False):
            got = copy(d, outside / "a.csv", path=path, mode=mode, dry_run=dry_run)
            err(got, "PATH_OUTSIDE_SCOPE")
    assert os.listdir(away) == [] and (outside / "a.csv").exists()


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_short_name_of_a_link_out_is_refused_too(d, work, outside, tmp_path, link, mode):
    from .test_write_file import short_name

    away = tmp_path / "away"
    away.mkdir()
    link(work / "a-long-link-name", away, "junction" if sys.platform == "win32" else "symlink")
    short = Path(short_name(work / "a-long-link-name")).name
    err(copy(d, outside / "a.csv", path=f"{short}/a.csv", mode=mode), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(away) == [] and (outside / "a.csv").exists()


def test_a_source_scope_path_never_leads_out_of_its_scope(d, work, files, tmp_path, link):
    away = tmp_path / "away"
    away.mkdir()
    (away / "secret.txt").write_bytes(b"secret")
    ok(d.dispatch("storage.create", scope="raw"))
    link(files / "raw/out", away)
    for source in ("raw:../work", "raw:out/secret.txt", "raw:out"):
        err(copy(d, source, path="x"), "PATH_OUTSIDE_SCOPE")
    assert os.listdir(work) == []


def test_a_link_inside_the_scope_at_the_target_is_never_written_through(d, work, outside, link):
    (work / "real").mkdir()
    (work / "real/a.csv").write_bytes(b"real")
    link(work / "drop", work / "real")  # a folder link that stays inside the scope
    for how in ("fail", "overwrite", "skip"):
        e = err(copy(d, outside, if_exists=how), "FILE_EXISTS")
        assert "another kind" in e.message
    assert sorted(os.listdir(work / "real")) == ["a.csv"]


def test_a_source_under_the_home_folder_is_named_with_the_home_folder_hidden(
    d, work, tmp_path, monkeypatch
):
    """A path under the home folder holds the user's name: messages name it from `~`."""
    home = tmp_path / "Users" / "ann"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    drop = home / "Downloads"
    e = err(copy(d, drop / "nothing.csv"), "FILE_NOT_FOUND")
    assert "ann" not in e.message and str(Path("~") / "Downloads" / "nothing.csv") in e.message
    drop.mkdir(parents=True)
    (drop / "a.csv").write_bytes(b"a")
    real_open = os.open

    def held(path, *args, **kwargs):
        if Path(path).name == "a.csv":  # on POSIX it is opened by name, next to its folder
            exc = PermissionError(13, "in use", os.fspath(path))
            exc.winerror = 32
            raise exc
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", held)
    e = err(copy(d, drop / "a.csv"), "RESOURCE_BUSY")
    assert "ann" not in e.message and str(Path("~") / "Downloads" / "a.csv") in e.message


# -- a repository, which a copy leaves out ---------------------------------------------------------


def test_a_copy_says_that_it_left_a_repository_out_and_names_the_way_to_take_it_over(
    d, work, outside
):
    for given in ({"dry_run": True}, {}):
        result = copy(d, outside, **given)
        (left,) = result.warnings
        assert left.code == "REPOSITORY_LEFT_OUT" and "drop" in left.message
        assert "toft storage create drop --kind project" in left.hint
        assert "clone" in left.hint and "tenants/acme/files/drop" in left.hint.replace("\\", "/")
    assert ok(result)["files"] == 3 and not (work / "drop/.git").exists()


def test_a_repository_deeper_in_the_folder_is_named_too(d, work, outside):
    (outside / ".git").rename(outside / "raw/.git")
    (left,) = copy(d, outside).warnings
    assert "raw" in left.message
    # it is the repository, and not the folder around it, that can be cloned
    assert "toft storage create raw --kind project" in left.hint and "acme/files/raw" in (
        left.hint.replace("\\", "/")
    )


def test_of_several_repositories_in_a_folder_one_shows_the_way(d, work, outside):
    (outside / ".git").rename(outside / "raw/.git")
    shutil.copytree(outside / "raw", outside / "Second One")
    (left,) = copy(d, outside).warnings
    assert "raw" in left.message and "Second One" in left.message
    assert "Each" in left.hint and "For Second One, clone it" in left.hint
    assert "toft storage create second-one --kind project" in left.hint


def test_a_copy_without_a_repository_and_a_move_with_one_say_nothing_of_it(d, work, outside):
    assert not copy(d, outside / "raw").warnings
    result = copy(d, outside, path="moved", mode="move")
    assert "REPOSITORY_LEFT_OUT" not in {w.code for w in result.warnings}
    assert (work / "moved/.git/HEAD").is_file()


def test_the_help_of_create_says_how_to_go_on_with_a_project_that_exists():
    (create,) = [h for h in STORAGE.handlers if h.name == "storage.create"]
    assert "clone" in create.__doc__ and "--kind project" in create.__doc__
