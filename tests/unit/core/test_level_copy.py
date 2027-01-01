"""A level's folder copied whole and put back (`toft.core.level_copy`): what a backup is made of."""

from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from toft.core import catalog, level_copy
from toft.core.catalog import Catalog
from toft.core.errors import HandlerError
from toft.core.level_copy import (
    ROUNDS,
    CatalogCopy,
    Copying,
    Files,
    Listed,
    Skips,
    one_moment,
    put_back,
)

from .conftest import READ, SHARE_READ, held_by_another, refused_while_mapped, still_mapped

WINDOWS = sys.platform == "win32"
FOLDS = sys.platform in ("win32", "darwin")  # `A` and `a` are one name there
NONE = Skips()


class Notes(Catalog):
    NAME = "notes"
    MIGRATIONS = ("CREATE TABLE notes (text TEXT)", "ALTER TABLE notes ADD COLUMN at TEXT")


def write(path: Path, data: bytes = b"data") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def link_folder(link: Path, target: Path) -> None:
    """A folder link any user may make: a junction on Windows."""
    if WINDOWS:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True,
                       capture_output=True)  # fmt: skip
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.fixture
def level(tmp_path) -> Path:
    folder = tmp_path / "level"
    folder.mkdir()
    return folder


def copied(level: Path, target: Path, skips: Skips = NONE) -> tuple[Files, list[Listed]]:
    """The level copied as a backup copies it: what the copy has, and its listing."""
    copying, listing = Copying(level, target, skips), io.StringIO()
    for n in range(1, ROUNDS + 1):
        if not copying.round(last=n == ROUNDS):
            break
    else:
        copying.look()
    copying.write(listing)
    lines = list(level_copy.read_listing(listing.getvalue().splitlines()))
    # whatever happened meanwhile, the listing is what is there
    there = {p.relative_to(target).as_posix(): p for p in target.rglob("*")}
    assert {line.path for line in lines} == set(there)
    for line in lines:
        assert line.folder == there[line.path].is_dir()
        assert line.folder or line.sha256 == level_copy.sha256_of(there[line.path])
    assert not target.with_name(level_copy.SPARE).exists()
    return copying.files(), lines


def copy_catalog(folder: Path, name: str, target: Path) -> CatalogCopy:
    with one_moment(folder) as moment:
        copies = {made.name: made for made in moment.copy(target)}
    return copies[name]


def tree(folder: Path) -> dict[str, bytes | None]:
    """Everything below `folder`: a file's bytes, None for a folder."""
    return {
        p.relative_to(folder).as_posix(): None if p.is_dir() else p.read_bytes()
        for p in folder.rglob("*")
    }


# -- files ---------------------------------------------------------------------------------------


def test_files_come_back_as_they_were(level, tmp_path):
    write(level / "raw/2026/a.csv", b"1,2\r\n")
    write(level / "raw/empty.txt", b"")
    (level / "raw/nothing here").mkdir()
    os.utime(level / "raw/2026/a.csv", ns=(10**18, 10**18))
    held, listing = copied(level, tmp_path / "copy")
    assert (held.files, held.bytes, held.left_out, held.skipped) == (2, 5, [], [])
    assert tree(tmp_path / "copy") == tree(level)
    put_back(tmp_path / "copy", listing, tmp_path / "back")
    assert tree(tmp_path / "back") == tree(level)
    assert (tmp_path / "back/raw/2026/a.csv").stat().st_mtime_ns == 10**18


def test_what_is_made_again_is_skipped_and_each_runtime_toml_is_kept(level, tmp_path):
    write(level / "runtimes/default/runtime.toml", b"features = []")
    write(level / "runtimes/default/.venv/pyvenv.cfg")
    write(level / "runtimes/store/index/x.whl")
    write(level / "app/src/main.py")
    write(level / "app/.git/HEAD")
    write(level / "app/.venv/pyvenv.cfg")
    write(level / "app/web/node_modules/x/index.js")
    write(level / "app/src/__pycache__/main.pyc")
    write(level / "raw/node_modules/data.csv")  # no project: it may be the owner's own
    write(level / "kits/cache/uv/uv.exe")
    write(level / "kits/dist/demo.zip")
    write(level / "raw/kits/cache/data.csv")
    skips = Skips(
        runtimes=frozenset({"runtimes/default"}),
        stores=frozenset({"runtimes/store"}),
        projects=frozenset({"app"}),
        made_again=frozenset({"kits/cache", "kits/gone"}),
    )
    held, _ = copied(level, tmp_path / "copy", skips)
    files = {name for name, data in tree(tmp_path / "copy").items() if data is not None}
    assert files == {
        "runtimes/default/runtime.toml",
        "app/src/main.py",
        "app/.git/HEAD",
        "raw/node_modules/data.csv",
        "raw/kits/cache/data.csv",
        "kits/dist/demo.zip",
    }
    assert (tmp_path / "copy/runtimes/store").is_dir()  # the scope is there, its files are not
    assert sorted(held.skipped) == [
        "app/.venv", "app/src/__pycache__", "app/web/node_modules", "kits/cache",
        "runtimes/default", "runtimes/store",
    ]  # fmt: skip
    assert held.left_out == []
    measured = level_copy.measure_files(level, skips)
    assert (measured.files, measured.bytes, measured.skipped) == (
        held.files, held.bytes, held.skipped,
    )  # fmt: skip


def test_a_link_is_never_followed_out_and_is_named(level, tmp_path):
    write(tmp_path / "outside/secret.txt", b"another level's")
    write(level / "raw/a.txt")
    link_folder(level / "raw/out", tmp_path / "outside")
    held, _ = copied(level, tmp_path / "copy")
    assert [entry.path for entry in held.left_out] == ["raw/out"]
    assert "a link" in held.left_out[0].why
    assert tree(tmp_path / "copy") == {"raw": None, "raw/a.txt": b"data"}
    assert [e.path for e in level_copy.measure_files(level, Skips()).left_out] == ["raw/out"]


def test_a_hard_linked_file_is_named_and_not_copied(level, tmp_path):
    os.link(write(tmp_path / "other level.txt", b"another level's"), level / "mine.txt")
    held, _ = copied(level, tmp_path / "copy")
    assert [entry.path for entry in held.left_out] == ["mine.txt"]
    assert tree(tmp_path / "copy") == {}


@pytest.mark.skipif(not WINDOWS, reason="only Windows refuses to read a file another holds")
def test_a_file_another_program_locks_is_named(level, tmp_path):
    import _winapi

    path = write(level / "raw/book.xlsx")
    write(level / "raw/z.txt")
    alone = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        held, _ = copied(level, tmp_path / "copy")
    finally:
        _winapi.CloseHandle(alone)
    assert [entry.path for entry in held.left_out] == ["raw/book.xlsx"]
    assert "another program holds it open" in held.left_out[0].why
    assert (tmp_path / "copy/raw/z.txt").exists()  # it breaks only itself


def test_a_file_that_keeps_changing_is_named(level, tmp_path, monkeypatch):
    path = write(level / "log.txt")
    real = level_copy._stream

    def stream(source, target, report):
        done = real(source, target, report)
        with open(path, "ab") as fh:
            fh.write(b"more")
        return done

    monkeypatch.setattr(level_copy, "_stream", stream)
    held, _ = copied(level, tmp_path / "copy")
    assert [entry.path for entry in held.left_out] == ["log.txt"]
    assert "changed while it was copied" in held.left_out[0].why
    assert not (tmp_path / "copy/log.txt").exists()


def test_a_file_deleted_meanwhile_is_no_loss(level, tmp_path, monkeypatch):
    write(level / "a.txt")
    gone = write(level / "b.txt")
    real = level_copy._stream

    def stream(*args):
        gone.unlink(missing_ok=True)
        return real(*args)

    monkeypatch.setattr(level_copy, "_stream", stream)
    held, listing = copied(level, tmp_path / "copy")
    assert held.left_out == [] and [e.path for e in listing] == ["a.txt"]


@pytest.mark.parametrize("linked", ["a", "a/b"])
def test_a_file_behind_a_linked_folder_is_not_opened(tmp_path, linked):
    """Not only the file itself: a folder above it may be swapped for a link as well."""
    write(tmp_path / "real/b/c.txt")
    with level_copy.open_plain(tmp_path / "real/b/c.txt") as plain:
        assert plain.read() == b"data"
    if linked == "a":
        link_folder(tmp_path / "a", tmp_path / "real")
    else:
        (tmp_path / "a").mkdir()
        link_folder(tmp_path / "a/b", tmp_path / "real/b")
    with pytest.raises(PermissionError):
        level_copy.open_plain(tmp_path / "a/b/c.txt")


# -- others go on working while it is copied -------------------------------------------------------


@pytest.fixture
def meanwhile(monkeypatch) -> Callable[[Callable[[int], None]], None]:
    """`meanwhile(act)` calls `act(n)` right before the nth file is opened to be copied."""

    def begin(act: Callable[[int], None]) -> None:
        real, opened = Copying._file, itertools.count(1)

        def file(copying, lines, found):
            act(next(opened))
            return real(copying, lines, found)

        monkeypatch.setattr(Copying, "_file", file)

    return begin


@pytest.fixture
def opened(monkeypatch) -> Callable[[Callable[[Path], None]], None]:
    """`opened(act)` calls `act(path)` right before a file is opened, to be copied or to be read
    again."""

    def begin(act: Callable[[Path], None]) -> None:
        real = level_copy.open_plain

        def open_plain(path):
            act(path)
            return real(path)

        monkeypatch.setattr(level_copy, "open_plain", open_plain)

    return begin


def once(act: Callable[[], object], at: int = 1) -> Callable[[int], None]:
    return lambda n: act() if n == at else None


def files_in(folder: Path) -> dict[str, bytes]:
    return {name: data for name, data in tree(folder).items() if data is not None}


@pytest.mark.parametrize("n", [1, 2, 3, 4])
@pytest.mark.parametrize(
    ("old", "new"), [("m/b.txt", "a/b.txt"), ("m/b.txt", "z/b.txt"), ("m", "a2"), ("m", "z2")]
)
def test_what_moves_while_it_is_copied_is_copied_where_it_went(
    level, tmp_path, meanwhile, old, new, n
):
    """To a place that was gone over already, or to one that comes later."""
    for name in ("a/1.txt", "m/b.txt", "m/c.txt", "z/9.txt"):
        write(level / name, name.encode())
    meanwhile(once(lambda: (level / old).rename(level / new), at=n))
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def test_what_comes_and_changes_while_it_is_copied_is_in_the_copy(level, tmp_path, meanwhile):
    for name in ("a.txt", "b.txt", "c.txt"):
        write(level / name, b"then")
    os.chmod(level / "a.txt", 0o400)

    def work() -> None:
        os.chmod(level / "a.txt", 0o600)
        write(level / "a.txt", b"now, and longer")
        os.chmod(level / "a.txt", 0o400)
        write(level / "0/new.txt", b"new")
        (level / "c.txt").unlink()
        (level / "c.txt").mkdir()  # and one that is another kind of thing by now
        write(level / "c.txt/d", b"d")

    meanwhile(once(work, at=3))
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)
    os.chmod(level / "a.txt", 0o600)


def test_a_save_that_puts_a_new_file_in_the_old_one_s_place(level, tmp_path, meanwhile):
    """As Office saves: the old one is renamed away, and the new one renamed in."""
    write(level / "budget.xlsx", b"v0"), write(level / "z.txt")

    def save(n: int) -> None:
        if n <= 2:
            write(level / "budget.tmp", b"v%d" % n)
            os.replace(level / "budget.xlsx", level / "budget.old")
            os.replace(level / "budget.tmp", level / "budget.xlsx")

    meanwhile(save)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def save_at_once(path: Path, data: bytes, how: str = "in place") -> None:
    """Save as many bytes within the tick of the disk's clock in which `path` was saved last: its
    time stays the same."""
    then = path.stat()
    assert len(data) == then.st_size and data != path.read_bytes()
    if how == "replaced":
        write(path.with_name("saving.tmp"), data)
        os.replace(path.with_name("saving.tmp"), path)
    else:
        with open(path, "r+b") as fh:
            fh.write(data)
    os.utime(path, ns=(then.st_atime_ns, then.st_mtime_ns))
    assert path.stat().st_mtime_ns == then.st_mtime_ns


@pytest.fixture
def at_rest(monkeypatch) -> None:
    """Every file was saved long before it is copied."""
    real = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real() + 3600 * 1_000_000_000)


HOW = pytest.mark.parametrize("how", ["in place", "replaced"])


@HOW
def test_a_second_save_within_a_tick_of_the_clock_is_in_the_copy(level, tmp_path, meanwhile, how):
    write(level / "budget.xlsx", b"v1"), write(level / "z.txt")
    meanwhile(once(lambda: save_at_once(level / "budget.xlsx", b"v2", how), at=2))
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


@HOW
def test_a_second_save_after_the_last_round_is_named(level, tmp_path, how):
    write(level / "a.txt", b"v1"), write(level / "z.txt")
    copying = Copying(level, tmp_path / "copy", NONE)
    copying.round(last=True)
    copying.look()
    assert copying.files().left_out == []  # both were just saved, and are what was copied
    save_at_once(level / "a.txt", b"v2", how)
    copying.look()
    assert [left.path for left in copying.files().left_out] == ["a.txt"]


@pytest.mark.parametrize("last", [False, True])
def test_a_file_saved_again_while_it_is_read_is_never_taken_torn(level, tmp_path, last):
    """Half of the first save and half of the second, all within one tick."""
    first, second = (letter * 2 * level_copy.CHUNK for letter in (b"1", b"2"))
    path, read = write(level / "a.bin", first), []

    def report(size: int) -> None:
        read.append(size)
        if len(read) == 1:
            save_at_once(path, second)

    copying = Copying(level, tmp_path / "copy", NONE, report)
    assert copying.round(last=last)
    if last:
        copying.look()
        assert [left.path for left in copying.files().left_out] == ["a.bin"]
    else:
        assert copying.round() and not copying.round()
        copying.look()
        assert copying.files().left_out == []
        assert (tmp_path / "copy/a.bin").read_bytes() == second


def test_a_file_that_was_at_rest_only_once_it_was_read_is_read_again(level, tmp_path, monkeypatch):
    """A large one takes longer to read than its time needs to grow old: what counts is how old it
    was as the reading began."""
    first, second = (letter * 2 * level_copy.CHUNK for letter in (b"1", b"2"))
    path, read, real = write(level / "a.bin", first), [], time.time_ns

    def report(size: int) -> None:
        read.append(size)
        if len(read) == 1:
            save_at_once(path, second)
            monkeypatch.setattr(time, "time_ns", lambda: real() + 3600 * 1_000_000_000)

    copying = Copying(level, tmp_path / "copy", NONE, report)
    assert copying.round() and copying.round() and not copying.round()
    assert (tmp_path / "copy/a.bin").read_bytes() == second


def test_a_file_that_only_got_a_new_time_has_it_in_the_copy(level, tmp_path):
    path = write(level / "a.txt")
    copying = Copying(level, tmp_path / "copy", NONE)
    copying.round()
    then = path.stat().st_mtime_ns - 7200 * 1_000_000_000
    os.utime(path, ns=(then, then))
    assert copying.round()
    listing = io.StringIO()
    copying.write(listing)
    assert json.loads(listing.getvalue())["modified_ns"] == then
    assert (tmp_path / "copy/a.txt").stat().st_mtime_ns == then


def test_a_file_at_rest_is_read_once_and_one_of_another_day_costs_no_more_than_that(
    level, tmp_path, opened, at_rest
):
    """One that is dated in the future is read again each time, as no later write need show in its
    time, and is no moved one for that."""
    write(level / "a.txt"), write(level / "b/old.txt"), write(level / "future.txt")
    tomorrow = time.time_ns() + 24 * 3600 * 1_000_000_000
    os.utime(level / "future.txt", ns=(tomorrow, tomorrow))
    read: list[Path] = []
    opened(read.append)
    copying = Copying(level, tmp_path / "copy", NONE)
    assert copying.round() and len(read) == 3
    assert not copying.round() and len(read) == 4
    copying.look()
    assert [path.name for path in read[3:]] == ["future.txt"] * 2
    assert copying.files().left_out == []


def test_a_fresh_file_is_read_again_until_it_is_at_rest(level, tmp_path, opened, monkeypatch):
    write(level / "a.txt")
    read: list[Path] = []
    opened(read.append)
    copying = Copying(level, tmp_path / "copy", NONE)
    assert copying.round() and not copying.round() and len(read) == 2
    real = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real() + 60 * 1_000_000_000)
    assert not copying.round() and len(read) == 3  # read at rest: from now on its time tells
    assert not copying.round() and len(read) == 3


def test_a_file_saved_and_then_moved_as_others_are_read_again_is_in_the_copy(
    level, tmp_path, opened
):
    """The round has listed it, and it is gone when its turn comes."""
    write(level / "a.txt"), write(level / "b.txt", b"then")
    read: list[str] = []

    def work(path: Path) -> None:
        read.append(path.name)
        if read == ["a.txt", "b.txt", "a.txt"]:  # the second round
            write(level / "b.txt", b"now, and longer")
            (level / "b.txt").rename(level / "0.txt")

    opened(work)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and (level / "0.txt").exists()
    # with its old name too, maybe: the last round drops nothing
    assert files_in(tmp_path / "copy").items() >= files_in(level).items()


def test_a_file_that_goes_during_the_last_look_is_named(level, tmp_path, opened):
    """Nobody knows what it was by then, nor where it is."""
    write(level / "a.txt"), write(level / "b.txt")
    copying = Copying(level, tmp_path / "copy", NONE)
    copying.round(last=True)
    opened(lambda _: (level / "b.txt").rename(level / "0.txt") if (level / "b.txt").exists() else 0)
    copying.look()
    assert [left.path for left in copying.files().left_out] == ["b.txt"]


@pytest.mark.parametrize(
    "how",
    ["replaced", pytest.param("in place", marks=pytest.mark.skipif(
        WINDOWS, reason="Windows' stat has no change time"))],
)  # fmt: skip
def test_another_text_with_the_old_time_is_in_the_copy(level, tmp_path, meanwhile, at_rest, how):
    """As a program that sets the time back does (a sync, an unzip)."""
    write(level / "a.txt", b"v1"), write(level / "z.txt")
    meanwhile(once(lambda: save_at_once(level / "a.txt", b"v2", how), at=2))
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def test_a_fresh_file_that_is_locked_once_it_was_copied_is_named(level, tmp_path, monkeypatch):
    """Nothing tells whether what was copied is what it is now."""
    write(level / "a.txt"), write(level / "z.txt")
    copying = Copying(level, tmp_path / "copy", NONE)
    copying.round()
    real = level_copy.open_plain

    def locked(path):
        if path.name == "a.txt":
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(level_copy, "open_plain", locked)
    assert not copying.round()
    ((name, why),) = [(left.path, left.why) for left in copying.files().left_out]
    assert name == "a.txt" and "can't be read" in why


def test_a_file_that_is_still_open_is_seen_to_change(level, tmp_path, meanwhile):
    """Windows' list of its folder has its old size until it is closed."""
    write(level / "a.log", b"1"), write(level / "z.txt")
    with open(level / "a.log", "ab", buffering=0) as log:
        meanwhile(once(lambda: log.write(b"2"), at=2))
        held, _ = copied(level, tmp_path / "copy")
        assert held.left_out == [] and files_in(tmp_path / "copy")["a.log"] == b"12"


def test_what_moves_all_the_time_is_named_and_never_lost(level, tmp_path, meanwhile):
    for n in range(20):
        write(level / f"in/{n}", b"%d" % n)
    (level / "out").mkdir()
    write(level / "still.txt")

    def swap(n: int) -> None:  # from in/ to out/ and back, one after the other
        name = str(n % 20)
        there = level / ("in" if (level / "in" / name).exists() else "out")
        (there / name).rename(level / ("out" if there.name == "in" else "in") / name)

    meanwhile(swap)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out and all("moved or changed" in left.why for left in held.left_out)
    copy = files_in(tmp_path / "copy")
    here, named = set(files_in(level)), {left.path for left in held.left_out}
    assert here <= {*copy, *named}  # each one there is in the copy, or named
    assert "still.txt" in copy


def test_a_file_that_changes_all_the_time_is_kept_as_it_was_last(level, tmp_path, meanwhile):
    path = write(level / "a.log", b"0")
    write(level / "z.txt")

    def log(n: int) -> None:
        if path.stat().st_size < 9 and n % 2 == 0 or n > 2:
            with open(path, "ab") as fh:
                fh.write(b"%d" % n)

    write(level / "y.txt")
    meanwhile(log)
    held, _ = copied(level, tmp_path / "copy")
    kept = files_in(tmp_path / "copy")["a.log"]
    assert path.read_bytes().startswith(kept)
    assert held.left_out == [] or [left.path for left in held.left_out] == ["a.log"]


def test_a_file_that_is_let_go_of_meanwhile_is_no_loss(level, tmp_path, monkeypatch):
    write(level / "a.txt"), write(level / "b.txt")
    real, refused = level_copy.open_plain, []

    def held_at_first(path):
        if path.name == "a.txt" and not refused:
            refused.append(path)
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(level_copy, "open_plain", held_at_first)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and len(files_in(tmp_path / "copy")) == 2


# -- a lake's table --------------------------------------------------------------------------------


def commit(table: Path, version: int, *, add: Sequence[str] = (), gone: Sequence[str] = ()) -> None:
    """A commit as Delta makes one: its files first, then the log's entry."""
    for name in add:
        write(table / unquote(name), name.encode())
    actions = [{"remove": {"path": n}} for n in gone] + [{"add": {"path": n}} for n in add]
    lines = "".join(json.dumps(action) + "\n" for action in ({"commitInfo": {}}, *actions))
    write(table / f"_delta_log/{version:020}.json", lines.encode())


def made_of(table: Path) -> dict[str, bytes]:
    """The files of the version its log ends at: a KeyError for one that is not there."""
    names: set[str] = set()
    for path in sorted((table / "_delta_log").glob("*.json")):
        for line in path.read_text("utf-8").splitlines():
            action = json.loads(line)
            names -= {action["remove"]["path"]} if "remove" in action else set()
            names |= {action["add"]["path"]} if "add" in action else set()
    there = files_in(table)
    return {name: there[unquote(name)] for name in names}


def test_a_table_overwritten_and_vacuumed_meanwhile_is_there_at_one_version(
    level, tmp_path, meanwhile
):
    table = level / "lake/sales"
    commit(table, 0, add=["v0-a.parquet", "v0-b.parquet"])

    def overwrite(n: int) -> None:
        if n in (2, 6):  # once its log is copied, and once more in the next try
            last = max(int(p.stem) for p in (table / "_delta_log").glob("*.json"))
            old = [f"v{last}-a.parquet", f"v{last}-b.parquet"]
            commit(table, last + 1, add=[f"v{last + 1}-{x}.parquet" for x in "ab"], gone=old)
            for name in old:
                (table / name).unlink()

    meanwhile(overwrite)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == []
    assert made_of(tmp_path / "copy/lake/sales") == made_of(table)


def test_a_table_that_others_append_to_all_the_time_is_whole(level, tmp_path, meanwhile):
    """At the version it had: a pipeline that writes on is no reason for "not whole"."""
    table, versions = level / "lake/sales", itertools.count(1)
    commit(table, 0, add=["day=a%20b/v0.parquet"])

    def append(_: int) -> None:
        n = next(versions)
        commit(table, n, add=[f"day={n}/v{n}.parquet"])

    meanwhile(append)
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == []
    assert len(made_of(tmp_path / "copy/lake/sales")) >= 1


def test_a_table_written_faster_than_it_is_copied_is_named(level, tmp_path, meanwhile):
    table, versions = level / "lake/sales", itertools.count(1)
    commit(table, 0, add=["v0.parquet"])
    write(level / "raw/a.txt")

    def overwrite(_: int) -> None:
        n = next(versions)
        commit(table, n, add=[f"v{n}.parquet"], gone=[f"v{n - 1}.parquet"])
        (table / f"v{n - 1}.parquet").unlink()

    meanwhile(overwrite)
    held, _ = copied(level, tmp_path / "copy")
    assert [left.path for left in held.left_out] == ["lake/sales"]
    assert "written faster" in held.left_out[0].why
    assert files_in(tmp_path / "copy")["raw/a.txt"] == b"data"


def test_a_table_whose_log_was_cleaned_up_is_read_from_its_checkpoint(level, tmp_path, meanwhile):
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = level / "lake/sales"
    commit(table, 11, add=["v11.parquet"], gone=["v9.parquet"])
    for name in ("v9.parquet", "v10.parquet"):
        write(table / name, name.encode())
    added = [{"path": "v9.parquet", "size": 1}, {"path": "v10.parquet", "size": 1}, None]
    checkpoint = table / f"_delta_log/{10:020}.checkpoint.parquet"
    pq.write_table(pa.table({"add": added}), checkpoint)
    write(table / "_delta_log/_last_checkpoint", b'{"version": 10, "size": 3}')

    def overwrite() -> None:
        commit(table, 12, add=["v12.parquet"], gone=["v10.parquet"])
        (table / "v10.parquet").unlink()

    meanwhile(once(overwrite, at=4))  # once its log is copied
    held, _ = copied(level, tmp_path / "copy")
    copy = files_in(tmp_path / "copy/lake/sales")
    assert held.left_out == []
    assert (f"_delta_log/{12:020}.json" in copy) and {"v11.parquet", "v12.parquet"} <= set(copy)


def test_a_table_whose_old_commit_was_cleaned_up_meanwhile_is_not_copied_again(level, tmp_path):
    """The copy has a version of it whole, and what that is made of may be gone by now."""
    table = level / "lake/sales"
    commit(table, 0, add=["v0.parquet"])
    commit(table, 1, add=["v1.parquet"], gone=["v0.parquet"])
    copying = Copying(level, tmp_path / "copy", NONE)
    copying.round()
    (table / f"_delta_log/{0:020}.json").unlink()
    assert not copying.round()
    copying.look()
    assert copying.files().left_out == []
    assert made_of(tmp_path / "copy/lake/sales") == {"v1.parquet": b"v1.parquet"}


@pytest.mark.parametrize("log", [b"", b"nonsense", b'{"add": 7}', b"[" * 100_000])
def test_a_table_whose_log_can_t_be_read_is_files_like_others(level, tmp_path, meanwhile, log):
    table = level / "lake/sales"
    write(table / f"_delta_log/{0:020}.json", log), write(table / "part-0.parquet")
    meanwhile(once(lambda: write(table / "part-1.parquet"), at=2))
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def test_a_table_that_lacks_a_file_in_the_level_too_is_copied_as_it_is(level, tmp_path):
    table = level / "lake/sales"
    commit(table, 0, add=["a.parquet", "b.parquet"])
    (table / "b.parquet").unlink()
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def test_a_table_dropped_and_made_again_is_the_new_one(level, tmp_path, meanwhile):
    table = level / "lake/sales"
    for n in range(3):
        commit(table, n, add=[f"old{n}.parquet"])
    write(level / "z.txt")

    def again() -> None:
        shutil.rmtree(table)
        commit(table, 0, add=["new.parquet"])

    meanwhile(once(again, at=7))  # once all of it is copied
    held, _ = copied(level, tmp_path / "copy")
    assert held.left_out == [] and files_in(tmp_path / "copy") == files_in(level)


def test_a_file_put_beside_a_table_meanwhile_is_copied(level, tmp_path, meanwhile):
    commit(level / "lake/sales", 0, add=["v0.parquet"])
    write(level / "z.txt")
    meanwhile(once(lambda: write(level / "lake/sales/notes.txt", b"mine"), at=3))
    copied(level, tmp_path / "copy")
    assert files_in(tmp_path / "copy") == files_in(level)


@pytest.mark.skipif(not WINDOWS, reason="only Windows refuses to read a file another holds")
def test_a_table_with_a_file_that_is_locked_is_not_whole(level, tmp_path):
    import _winapi

    commit(level / "lake/sales", 0, add=["a.parquet", "b.parquet"])
    path = str(level / "lake/sales/a.parquet")
    alone = _winapi.CreateFile(path, _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        held, _ = copied(level, tmp_path / "copy")
    finally:
        _winapi.CloseHandle(alone)
    assert [left.path for left in held.left_out] == ["lake/sales/a.parquet"]


def test_a_lake_written_meanwhile_holds_every_file_its_copied_log_names(
    level, tmp_path, monkeypatch
):
    """Delta writes a table's files first, then the log that names them. So the log is copied
    first: a commit made while the copy runs is in it with its files, or not at all."""
    table = level / "lake/sales"
    write(table / "part-0.parquet")
    write(table / "_delta_log/00.json", b'{"add": "part-0.parquet"}')
    write(table / "_delta_log/_last_checkpoint", b"{}")
    commits = iter(range(1, 4))
    real = level_copy._stream
    opened = []

    def stream(*args):  # before each file is copied, another process commits
        opened.append(Path(args[0].name) if isinstance(args[0].name, str) else args[1])
        if (n := next(commits, None)) is not None:
            write(table / f"part-{n}.parquet")
            write(table / f"_delta_log/0{n}.json", b'{"add": "part-%d.parquet"}' % n)
        return real(*args)

    monkeypatch.setattr(level_copy, "_stream", stream)
    held, listing = copied(level, tmp_path / "copy")
    assert held.left_out == []
    copy = tmp_path / "copy/lake/sales"
    named = [json.loads(p.read_bytes())["add"] for p in (copy / "_delta_log").glob("0*.json")]
    assert named and all((copy / name).exists() for name in named)
    assert opened[0].name == "_last_checkpoint"  # before the checkpoint it names is listed


def test_a_path_past_260_characters_is_copied_and_comes_back(level, tmp_path):
    deep = "/".join(["d" * 60] * 5) + "/file.txt"
    place = level_copy.long_form(level) / Path(deep)
    os.makedirs(place.parent)
    place.write_bytes(b"deep")
    held, listing = copied(level, tmp_path / "copy")
    assert (held.files, held.left_out) == (1, [])
    put_back(tmp_path / "copy", listing, tmp_path / "back")
    assert (level_copy.long_form(tmp_path / "back") / Path(deep)).read_bytes() == b"deep"


def test_a_full_disk_stops_the_copy(level, tmp_path, monkeypatch):
    import errno

    write(level / "a.txt")

    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(level_copy, "_stream", full)
    with pytest.raises(OSError) as stopped:
        copied(level, tmp_path / "copy")
    assert level_copy.is_full(stopped.value)


# -- what is put back ----------------------------------------------------------------------------


def test_a_file_changed_in_the_backup_is_refused(level, tmp_path):
    write(level / "a.txt", b"good")
    _, listing = copied(level, tmp_path / "copy")
    (tmp_path / "copy/a.txt").write_bytes(b"evil")
    with pytest.raises(HandlerError) as refused:
        put_back(tmp_path / "copy", listing, tmp_path / "back")
    assert refused.value.code == "BACKUP_DAMAGED" and "a.txt" in refused.value.message


def test_a_file_gone_from_the_backup_is_given_back_by_its_name(level, tmp_path):
    write(level / "a.txt"), write(level / "sub/b.txt")
    _, listing = copied(level, tmp_path / "copy")
    (tmp_path / "copy/a.txt").unlink()
    looked = level_copy.look_through(tmp_path / "copy", listing)
    short = put_back(tmp_path / "copy", listing, tmp_path / "back")
    assert short == looked and [one.path for one in short.gone] == ["a.txt"]
    assert short.unheld == () and (tmp_path / "back/sub/b.txt").exists()
    assert not (tmp_path / "back/a.txt").exists()


def test_a_backup_whose_folder_of_files_is_gone_is_refused(level, tmp_path):
    write(level / "a.txt")
    _, listing = copied(level, tmp_path / "copy")
    with pytest.raises(HandlerError) as refused:
        put_back(tmp_path / "nowhere", listing, tmp_path / "back")
    assert refused.value.code == "BACKUP_DAMAGED"


@pytest.mark.skipif(not WINDOWS, reason="elsewhere each is the name of a file")
@pytest.mark.parametrize("path", ["..\\a", "{here}/a", "{here}\\a", "a:b", "a\\..\\..\\a"])
def test_what_is_a_path_to_windows_alone_is_no_name_here(tmp_path, path):
    """A listing may come from a system where it is one: nothing is read or made by it."""
    source, here = tmp_path / "in/copy", tmp_path.as_posix()
    source.mkdir(parents=True)
    (tmp_path / "a").write_bytes(b"mine")  # where each of them leads, from one folder or the other
    (tmp_path / "in/a").write_bytes(b"mine")
    (tmp_path / "to").mkdir()
    listing = [
        Listed(path=path.format(here=here), sha256=hashlib.sha256(b"mine").hexdigest(), bytes=4)
    ]
    assert level_copy.look_through(source, listing) == put_back(source, listing, tmp_path / "to/x")
    (one,) = put_back(source, listing, tmp_path / "to/y").unheld
    assert "Windows allows no name with" in one.why
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["a", "a", "copy", "in", "to", "x", "y"]


def listed(path: str, data: bytes) -> Listed:
    return Listed(path=path, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))


@pytest.mark.skipif(not FOLDS, reason="this system tells the two names apart")
@pytest.mark.parametrize("kept", [b"upper", b"lower"])
@pytest.mark.parametrize("inside", ["", "in folders that differ too"])
def test_of_two_names_that_are_one_here_the_one_whose_bytes_are_there_comes_back(
    tmp_path, kept, inside
):
    """A disk that takes them for one kept the file that was copied to it first, or last."""
    source, back = tmp_path / "copy", tmp_path / "back"
    source.mkdir()
    listing = [listed("A.TXT", b"upper"), listed("a.txt", b"lower")]
    if inside:
        folders = [Listed(path="IN", folder=True), Listed(path="in", folder=True)]
        files = [listed("IN/A.TXT", b"upper"), listed("in/a.txt", b"lower")]
        listing = [folders[0], files[0], folders[1], files[1]]
    write(source / ("in/a.txt" if inside else "a.txt"), kept)
    short = put_back(source, listing, back)
    came = [path.read_bytes() for path in back.rglob("*") if path.is_file()]
    if inside and kept == b"lower":  # its folder is the one that stays out
        assert came == [] and {one.path for one in short.unheld} == {"IN/A.TXT", "in"}
    else:
        assert came == [kept] and len(short.unheld) == 1
    write(source / ("in/a.txt" if inside else "a.txt"), b"neither of them")
    with pytest.raises(HandlerError) as refused:
        put_back(source, listing, tmp_path / "again")
    assert refused.value.code == "BACKUP_DAMAGED"


def test_a_disk_that_takes_two_names_for_one_though_the_system_does_not(tmp_path, monkeypatch):
    """A folder of another system's, say: only the disk itself can tell."""
    source, mkdir = tmp_path / "copy", os.mkdir
    write(source / "a.txt", b"one"), write(source / "other/c.txt", b"two")
    folders = [Listed(path=path, folder=True) for path in ("folder", "other")]
    listing = [listed("a.txt", b"one"), *folders, listed("other/c.txt", b"two")]

    def folds(path, *args, **kwargs) -> None:
        mkdir(Path(path).parent / "folder" if Path(path).name == "other" else path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", folds)
    short = put_back(source, listing, tmp_path / "back")
    assert [one.path for one in short.unheld] == ["other"] and short.gone == ()
    assert "this disk" in short.unheld[0].why and (tmp_path / "back/a.txt").exists()


HOSTILE = ["../a", "a/../../b", "/etc/x", "a//b", "", ".", "a\0b"]


@pytest.mark.parametrize("path", HOSTILE)
def test_a_listing_never_leads_out_of_its_folder(path):
    line = json.dumps({"path": path, "bytes": 0, "sha256": "0" * 64})
    with pytest.raises(HandlerError) as refused:
        list(level_copy.read_listing([line]))
    assert refused.value.code == "BACKUP_DAMAGED"


@pytest.mark.parametrize("line", ["", "nonsense", "[]", "{}", "1", '{"path": 1}', "[" * 100_000])
def test_a_listing_that_is_none_is_refused(line):
    with pytest.raises(HandlerError) as refused:
        list(level_copy.read_listing([line]))
    assert refused.value.code == "BACKUP_DAMAGED"


# -- catalogs ------------------------------------------------------------------------------------


def test_a_catalog_is_copied_while_it_is_open_and_written(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 200)  # its writer never lets go: not 5 s
    (tmp_path / "copy").mkdir()
    with Notes(tmp_path / "catalogs/notes.sqlite") as notes:
        notes.execute("INSERT INTO notes (text) VALUES (?)", ("kept",))
        with notes.transaction():
            notes.execute("INSERT INTO notes (text) VALUES (?)", ("not committed",))
            made = copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    assert (made.name, made.version) == ("notes", 2)
    copy = tmp_path / "copy/notes.sqlite"
    assert made.sha256 == level_copy.sha256_of(copy) and made.bytes == copy.stat().st_size
    assert [p.name for p in (tmp_path / "copy").iterdir()] == ["notes.sqlite"]  # one file
    with Notes(copy) as back:
        assert [r["text"] for r in back.query("SELECT text FROM notes")] == ["kept"]


def left_in_its_wal_file(path: Path) -> None:
    """A catalog with a table `t` that holds 7, all of it in the -wal file of a killed process."""
    script = (
        "import os, sys, sqlite3; con = sqlite3.connect(sys.argv[1], autocommit=True);"
        "con.execute('PRAGMA journal_mode = WAL'); con.execute('CREATE TABLE t (x)');"
        "con.execute('INSERT INTO t VALUES (7)'); os._exit(9)"
    )
    path.parent.mkdir()
    assert subprocess.run([sys.executable, "-c", script, str(path)]).returncode == 9
    assert Path(f"{path}-wal").stat().st_size > 0


def test_what_a_killed_writer_left_in_its_wal_file_is_copied(tmp_path):
    (tmp_path / "copy").mkdir()
    left_in_its_wal_file(tmp_path / "catalogs/notes.sqlite")
    copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    con = sqlite3.connect(tmp_path / "copy/notes.sqlite")
    assert con.execute("SELECT x FROM t").fetchall() == [(7,)]
    con.close()


@pytest.mark.parametrize("damage", ["no catalog at all", "a page in the middle", "a table lost"])
def test_a_damaged_catalog_is_refused(tmp_path, damage):
    (tmp_path / "copy").mkdir()
    path = tmp_path / "catalogs/notes.sqlite"
    with Notes(path) as notes:
        for n in range(2000):
            notes.execute("INSERT INTO notes (text) VALUES (?)", (f"row {n} MARKER",))
    if damage == "a table lost":  # its rows are in pages that nobody has
        with contextlib.closing(sqlite3.connect(path)) as con, con:
            con.execute("PRAGMA writable_schema = ON")
            con.execute("DELETE FROM sqlite_schema WHERE name = 'notes'")
    elif damage == "a page in the middle":
        data = bytearray(path.read_bytes())
        data[8192:12288] = b"\xff" * 4096
        path.write_bytes(data)
    else:
        path.write_bytes(b"nonsense" * 1000)
    with pytest.raises(HandlerError) as refused:
        copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    assert refused.value.code == "CATALOG_CORRUPT"
    assert "MARKER" not in str(refused.value) and refused.value.__context__ is None


class Searched(Catalog):
    """Notes with a search index, which holds nothing of its own."""

    NAME = "notes"
    MIGRATIONS = (
        "CREATE TABLE notes (num INTEGER PRIMARY KEY, text TEXT)",
        "CREATE VIRTUAL TABLE found USING fts5(text, content = 'notes', content_rowid = 'num')",
    )


BROKEN_INDEXES = {
    "its words are gone": "DELETE FROM found_data",
    "its words are damaged": "UPDATE found_data SET block = zeroblob(400)",
    "a table of it is gone": "DELETE FROM sqlite_schema WHERE name = 'found_data'",
    "the table of its format is gone": "DELETE FROM sqlite_schema WHERE name = 'found_config'",
    "it has no format": "DELETE FROM found_config",
    "it is of another format": "UPDATE found_config SET v = 99",
}


def searched(folder: Path, broken: str) -> Path:
    path = folder / "notes.sqlite"
    with Searched(path) as notes:
        for n in range(2000):
            notes.execute("INSERT INTO notes (text) VALUES (?)", (f"row {n} MARKER",))
        notes.execute("INSERT INTO found (found) VALUES ('rebuild')")
    with contextlib.closing(sqlite3.connect(path)) as con, con:
        con.execute("PRAGMA writable_schema = ON")
        con.execute(BROKEN_INDEXES[broken])
    return path


@pytest.mark.parametrize("broken", BROKEN_INDEXES)
def test_a_broken_search_index_alone_is_no_damage(tmp_path, broken):
    """Its module makes it again from the rows. Refused, the level had no backup at all, and was
    told to move the catalog aside."""
    (tmp_path / "copy").mkdir()
    searched(tmp_path / "catalogs", broken)
    copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    with contextlib.closing(sqlite3.connect(tmp_path / "copy/notes.sqlite")) as con:
        assert con.execute("SELECT count(*) FROM notes").fetchone() == (2000,)


@pytest.mark.parametrize("broken", BROKEN_INDEXES)
def test_a_damaged_row_beside_a_broken_search_index_is_refused(tmp_path, broken):
    (tmp_path / "copy").mkdir()
    path = searched(tmp_path / "catalogs", broken)
    data = bytearray(path.read_bytes())
    at = data.index(b"row 1000 MARKER") // 4096 * 4096
    data[at : at + 4096] = b"\xff" * 4096
    path.write_bytes(data)
    with pytest.raises(HandlerError) as refused:
        copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    assert refused.value.code == "CATALOG_CORRUPT"
    assert "MARKER" not in str(refused.value) and refused.value.__context__ is None
    assert "toft doctor" in refused.value.hint  # before anything is moved aside


def test_only_catalogs_are_named_one(tmp_path):
    for name in ("vault.sqlite", "vault.sqlite-wal", "vault.sqlite.bad", ".new-x.sqlite", "notes"):
        write(tmp_path / name)
    (tmp_path / "folder.sqlite").mkdir()
    assert level_copy.catalog_names(tmp_path) == ["vault"]
    assert level_copy.catalog_names(tmp_path / "missing") == []


COUNTS = """
import sqlite3, sys
cons = [sqlite3.connect(p, isolation_level=None, timeout=30) for p in sys.argv[1:]]
for con in cons:
    con.execute("PRAGMA journal_mode = WAL"), con.execute("PRAGMA synchronous = OFF")
    con.execute("CREATE TABLE n (x)"), con.execute("INSERT INTO n VALUES (0)")
print("ready", flush=True)
while True:
    for con in cons:
        con.execute("UPDATE n SET x = x + 1")
"""


def test_the_catalogs_are_copied_as_they_all_were_at_one_moment(tmp_path):
    """A writer counts in one after the other, so no two of them are ever more than one apart."""
    (tmp_path / "catalogs").mkdir()
    paths = [str(tmp_path / f"catalogs/{name}.sqlite") for name in ("a", "b", "c")]
    writer = subprocess.Popen([sys.executable, "-c", COUNTS, *paths], stdout=subprocess.PIPE)
    try:
        assert writer.stdout.readline().strip() == b"ready"
        for n in range(20):
            with one_moment(tmp_path / "catalogs") as moment:
                time.sleep(0.01)  # it goes on meanwhile
                (tmp_path / str(n)).mkdir()
                assert [c.name for c in moment.copy(tmp_path / str(n))] == ["a", "b", "c"]
    finally:
        writer.kill(), writer.wait(60), writer.stdout.close()
    seen = []
    for n in range(20):
        counts = []
        for name in "abc":
            with contextlib.closing(sqlite3.connect(tmp_path / str(n) / f"{name}.sqlite")) as con:
                counts += con.execute("SELECT x FROM n").fetchone()
        assert counts == sorted(counts, reverse=True) and counts[0] - counts[-1] <= 1, counts
        seen.append(counts[0])
    assert seen[-1] > seen[0]  # it did write


def test_no_writer_waits_for_what_a_backup_waits_for(tmp_path, monkeypatch):
    """While one catalog is busy, no other one is held, but in the backup's first try. So whoever
    writes to one needs not wait at all, however often the backup tries again."""
    folder = tmp_path / "catalogs"
    for name in ("a", "b", "z"):
        with Notes(folder / f"{name}.sqlite"):
            pass
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 120_000)  # it waits for as long as this writes
    tries, tried, said = [], threading.Event(), []

    def rest(seconds: float) -> None:
        tries.append(seconds)
        tried.set()
        time.sleep(seconds)

    monkeypatch.setattr(level_copy, "time", SimpleNamespace(monotonic=time.monotonic, sleep=rest))

    def back_up() -> None:
        with one_moment(folder):
            pass

    backup = threading.Thread(target=back_up)
    with contextlib.closing(sqlite3.connect(folder / "z.sqlite", autocommit=True)) as busy:
        busy.execute("BEGIN IMMEDIATE")
        backup.start()
        try:
            assert tried.wait(30)
            while len(tries) < 6:
                said.append(write_meanwhile(folder))
        finally:
            busy.execute("ROLLBACK")
            backup.join()
    assert said == [{"a": "written", "b": "written", "z": "SQLITE_BUSY"}] * len(said)


def write_meanwhile(folder: Path) -> dict[str, str]:
    """What SQLite says to a write of each catalog in `folder`, in turn, that waits for no lock."""
    said = {}
    for path in sorted(folder.glob("*.sqlite")):
        with contextlib.closing(sqlite3.connect(path, autocommit=True, timeout=0)) as con:
            try:
                con.execute("INSERT INTO notes (text) VALUES ('meanwhile')")
                said[path.stem] = "written"
            except sqlite3.Error as exc:
                said[path.stem] = exc.sqlite_errorname
    return said


@pytest.mark.skipif(not WINDOWS, reason="Windows' sharing modes")
def test_catalogs_someone_held_as_they_were_opened_are_copied_as_they_all_were(
    tmp_path, monkeypatch
):
    """SQLite opens a file it may not write just then to read it only, says nothing, and then
    "locks" it without keeping anybody out: a write of two of them came between their reads."""
    folder, copy, names = tmp_path / "catalogs", tmp_path / "copy", ("a", "b", "c")
    for name in names:
        with Notes(folder / f"{name}.sqlite"):
            pass
    copy.mkdir()
    said, begin = [], level_copy._begin_reading

    def begin_reading(reader: sqlite3.Connection) -> None:
        let_go_of_b(), let_go_of_c()  # by now, whatever the catalogs were opened as
        said.append(write_meanwhile(folder))
        begin(reader)

    monkeypatch.setattr(level_copy, "_begin_reading", begin_reading)
    with (
        held_by_another(folder / "b.sqlite", READ, SHARE_READ) as let_go_of_b,
        held_by_another(folder / "c.sqlite", READ, SHARE_READ) as let_go_of_c,
    ):
        for let_go in (let_go_of_b, let_go_of_c):
            threading.Timer(0.1, let_go).start()
        with one_moment(folder) as moment:
            moment.copy(copy)
    counts = []
    for name in names:
        with contextlib.closing(sqlite3.connect(copy / f"{name}.sqlite")) as con:
            counts += con.execute("SELECT count(*) FROM notes").fetchone()
    assert (counts, said) == ([0, 0, 0], [dict.fromkeys(names, "SQLITE_BUSY")] * 3)


@pytest.mark.skipif(not WINDOWS, reason="Windows' sharing modes")
def test_a_catalog_nobody_may_write_is_copied_as_it_is(tmp_path, monkeypatch):
    """Nobody writes to it either, for as long as it is held so."""
    monkeypatch.setattr("toft.core.catalog.DENIED_S", 0.05)
    (tmp_path / "copy").mkdir()
    path = tmp_path / "catalogs/notes.sqlite"
    with Notes(path) as notes:
        notes.execute("INSERT INTO notes (text) VALUES ('kept')")
    with held_by_another(path, READ, SHARE_READ):
        copy_catalog(tmp_path / "catalogs", "notes", tmp_path / "copy")
    with Notes(tmp_path / "copy/notes.sqlite") as back:
        assert [r["text"] for r in back.query("SELECT text FROM notes")] == ["kept"]


@pytest.mark.skipif(not WINDOWS, reason="Windows' sharing modes")
def test_a_catalog_someone_holds_for_a_moment_is_settled_and_not_called_damaged(tmp_path):
    path = tmp_path / "catalogs/notes.sqlite"
    left_in_its_wal_file(path)
    with held_by_another(path, READ, SHARE_READ) as let_go:
        threading.Timer(0.1, let_go).start()
        made = level_copy.settle_catalog(tmp_path / "catalogs", "notes")
    assert made.sha256 == level_copy.sha256_of(path)
    assert [p.name for p in path.parent.iterdir()] == ["notes.sqlite"]  # one file
    with contextlib.closing(sqlite3.connect(path)) as con:
        assert con.execute("SELECT x FROM t").fetchall() == [(7,)]


@pytest.mark.skipif(not WINDOWS, reason="Windows empties no file that is mapped")
@pytest.mark.parametrize("act", ["copied", "settled"])
def test_a_catalog_of_a_process_that_is_just_dying_is_waited_for(tmp_path, act):
    folder, copy = tmp_path / "catalogs", tmp_path / "copy"
    copy.mkdir()
    left_in_its_wal_file(folder / "notes.sqlite")
    with still_mapped(folder / "notes.sqlite") as mapped:
        threading.Timer(0.1, mapped.close).start()
        if act == "copied":
            copy_catalog(folder, "notes", copy)
        else:
            level_copy.settle_catalog(folder, "notes")
    made = copy if act == "copied" else folder
    with contextlib.closing(sqlite3.connect(made / "notes.sqlite")) as con:
        assert con.execute("SELECT x FROM t").fetchall() == [(7,)]


def test_a_catalog_that_is_refused_for_a_mapped_file_is_settled_once_it_is_not(
    tmp_path, monkeypatch
):
    folder = tmp_path / "catalogs"
    left_in_its_wal_file(folder / "notes.sqlite")
    looks = refused_while_mapped(monkeypatch, level_copy, "_one_file", times=3)
    made = level_copy.settle_catalog(folder, "notes")
    assert made.sha256 == level_copy.sha256_of(folder / "notes.sqlite") and len(looks) == 3


def test_a_catalog_that_stays_mapped_is_not_called_damaged(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "DENIED_S", 0.05)
    left_in_its_wal_file(tmp_path / "catalogs/notes.sqlite")
    refused_while_mapped(monkeypatch, level_copy, "_begin_reading")
    with pytest.raises(HandlerError) as refused:
        copy_catalog(tmp_path / "catalogs", "notes", tmp_path)
    assert refused.value.code == "CATALOG_UNAVAILABLE" and "aside" not in refused.value.hint


@pytest.mark.skipif(not WINDOWS, reason="Windows' sharing modes")
@pytest.mark.parametrize(
    ("act", "part", "share"),
    [
        ("copied", "", 0), ("copied", "-wal", SHARE_READ), ("settled", "", 0),
        ("settled", "", SHARE_READ), ("settled", "-wal", SHARE_READ),
    ],
)  # fmt: skip
def test_a_catalog_another_program_holds_is_not_called_damaged(
    tmp_path, monkeypatch, act, part, share
):
    """Who is told so moves it aside, and it was sound."""
    monkeypatch.setattr("toft.core.catalog.DENIED_S", 0.05)
    folder, copy = tmp_path / "catalogs", tmp_path / "copy"
    copy.mkdir()
    left_in_its_wal_file(folder / "notes.sqlite")
    with (
        held_by_another(folder / f"notes.sqlite{part}", READ, share),
        pytest.raises(HandlerError) as refused,
    ):
        if act == "copied":
            copy_catalog(folder, "notes", copy)
        else:
            level_copy.settle_catalog(folder, "notes")
    assert refused.value.code == "CATALOG_UNAVAILABLE" and refused.value.__context__ is None
    assert "another program holds it open" in refused.value.message
    assert "aside" not in refused.value.hint
    copy_catalog(folder, "notes", copy)  # once it is let go of: nothing of it is lost
    with contextlib.closing(sqlite3.connect(copy / "notes.sqlite")) as con:
        assert con.execute("SELECT x FROM t").fetchall() == [(7,)]


@pytest.mark.skipif(WINDOWS or os.geteuid() == 0, reason="the modes of a file, for no root")
def test_a_catalog_its_owner_may_not_read_is_not_called_damaged(tmp_path):
    path = tmp_path / "catalogs/notes.sqlite"
    with Notes(path):
        pass
    path.chmod(0)
    with pytest.raises(HandlerError) as refused, one_moment(path.parent):
        pass
    assert refused.value.code == "CATALOG_UNAVAILABLE" and str(path) in refused.value.hint


# -- catalogs: back ------------------------------------------------------------------------------


class Trash(Catalog):
    """A catalog with rows about `temp/`, which a restore leaves as it is."""

    NAME = "trash"
    MIGRATIONS = ("CREATE TABLE trash (id TEXT PRIMARY KEY, name TEXT)",)

    def carry_over(self, today):
        if today is not None:
            self.execute("DELETE FROM trash")
            self.take_rows(today, "trash")

    def forget_gone(self, temp):
        for (thing,) in [tuple(row.values()) for row in self.query("SELECT id FROM trash")]:
            if not (temp / thing).exists():
                self.execute("DELETE FROM trash WHERE id = ?", (thing,))


@pytest.fixture
def backed_up(tmp_path) -> Path:
    """A backup's folder with one catalog in it, an older toft's (its first migration only)."""

    class Old(Catalog):
        NAME, MIGRATIONS = "notes", Notes.MIGRATIONS[:1]

    with Old(tmp_path / "old/notes.sqlite") as notes:
        notes.execute("INSERT INTO notes (text) VALUES ('kept')")
    for name in ("backup", "stage", "today"):
        (tmp_path / name).mkdir()
    return tmp_path / "backup"


def test_a_catalog_comes_back_at_this_toft_s_version(backed_up, tmp_path):
    held = copy_catalog(tmp_path / "old", "notes", backed_up)
    level_copy.put_catalog_back(backed_up, held, tmp_path / "stage")
    level_copy.migrate_catalogs(tmp_path / "stage", {"notes": Notes})
    con = sqlite3.connect(tmp_path / "stage/notes.sqlite")
    assert con.execute("SELECT text, at FROM notes").fetchall() == [("kept", None)]
    con.close()


def test_a_newer_toft_s_catalog_is_refused_and_an_unknown_one_stays(backed_up, tmp_path):
    held = copy_catalog(tmp_path / "old", "notes", backed_up)
    level_copy.put_catalog_back(backed_up, held, tmp_path / "stage")
    level_copy.migrate_catalogs(tmp_path / "stage", {})  # no installed module has it
    assert level_copy.verify_catalog(tmp_path / "stage/notes.sqlite") == 1

    class Older(Catalog):
        NAME, MIGRATIONS = "notes", ()

    with pytest.raises(HandlerError) as refused:
        level_copy.migrate_catalogs(tmp_path / "stage", {"notes": Older})
    assert refused.value.code == "CATALOG_TOO_NEW"


@pytest.mark.parametrize("change", ["gone", "another"])
def test_a_catalog_changed_in_the_backup_is_refused(backed_up, tmp_path, change):
    held = copy_catalog(tmp_path / "old", "notes", backed_up)
    if change == "gone":
        (backed_up / "notes.sqlite").unlink()
    else:
        with Notes(backed_up / "notes.sqlite") as notes:
            notes.execute("INSERT INTO notes (text) VALUES ('MARKER')")
    with pytest.raises(HandlerError) as refused:
        level_copy.put_catalog_back(backed_up, held, tmp_path / "stage")
    assert refused.value.code == "BACKUP_DAMAGED" and "MARKER" not in str(refused.value)


@pytest.mark.skipif(not WINDOWS, reason="Windows' sharing modes")
def test_a_catalog_someone_holds_as_it_comes_back_is_not_called_damaged(
    backed_up, tmp_path, monkeypatch
):
    """A virus scanner opens each new file, and so the copy that SQLite is to test."""
    held, verify = copy_catalog(tmp_path / "old", "notes", backed_up), level_copy.verify_catalog

    def verify_catalog(path: Path) -> int:
        with held_by_another(path, READ, 0):
            return verify(path)

    monkeypatch.setattr(level_copy, "verify_catalog", verify_catalog)
    with pytest.raises(HandlerError) as refused:
        level_copy.put_catalog_back(backed_up, held, tmp_path / "stage")
    assert refused.value.code == "BACKUP_IN_USE" and "notes.sqlite" in refused.value.message


def rows(path: Path) -> list[str]:
    with Trash(path) as trash:
        return [r["id"] for r in trash.query("SELECT id FROM trash ORDER BY id")]


def test_what_is_about_temp_stays_today_s(tmp_path):
    stage, today = tmp_path / "stage", tmp_path / "today"
    for folder, thing in ((stage, "then"), (today, "now")):
        with Trash(folder / "trash.sqlite") as trash:
            trash.execute("INSERT INTO trash (id) VALUES (?)", (thing,))
    assert level_copy.carry_over(stage, today, {"trash": Trash, "notes": Notes}) == []
    assert rows(stage / "trash.sqlite") == rows(today / "trash.sqlite") == ["now"]
    (stage / "trash.sqlite").unlink()  # a backup older than the catalog
    level_copy.carry_over(stage, today, {"trash": Trash})
    assert rows(stage / "trash.sqlite") == ["now"]


def test_where_the_level_is_gone_nothing_is_about_temp(tmp_path):
    with Trash(tmp_path / "stage/trash.sqlite") as trash:
        trash.execute("INSERT INTO trash (id) VALUES ('then')")
    assert level_copy.carry_over(tmp_path / "stage", tmp_path / "today", {"trash": Trash}) == []
    assert rows(tmp_path / "stage/trash.sqlite") == []


def test_today_s_catalog_may_be_damaged(tmp_path):
    """The very reason for many a restore: it is told, and of what the backup says about `temp/`
    that holds which is still there."""
    with Trash(tmp_path / "stage/trash.sqlite") as trash:
        trash.execute("INSERT INTO trash (id) VALUES ('then'), ('emptied since')")
    write(tmp_path / "temp/then", b"")
    write(tmp_path / "today/trash.sqlite", b"nonsense" * 1000)
    named = level_copy.carry_over(tmp_path / "stage", tmp_path / "today", {"trash": Trash})
    assert named == ["trash"] and rows(tmp_path / "stage/trash.sqlite") == ["then"]
