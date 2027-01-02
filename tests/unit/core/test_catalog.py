"""toft.core.catalog: a module's private SQLite file, migrated in numbered steps."""

from __future__ import annotations

import contextlib
import errno
import functools
import importlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import IO, NamedTuple

import pytest

from toft.core import catalog as catalog_module
from toft.core import locks, paths
from toft.core.catalog import Catalog, held_catalog, read_only_uri
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes, interruptible
from toft.core.scoped_paths import ReadOnlyPath
from toft.testing import ctrl_c_at, held_open, on_each_move

from ..pressing import in_a_call, pressed_at_each_step
from .conftest import (
    DELETE,
    READ,
    SHARE_ALL,
    SHARE_READ,
    held_by_another,
    refused_while_mapped,
    still_mapped,
)

MARKER = "s3cr3t-marker-7f9c"


class Probe(Catalog):
    NAME = "probe"
    MIGRATIONS = (
        "CREATE TABLE a (id INTEGER PRIMARY KEY, v TEXT)",
        "CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER NOT NULL REFERENCES a (id))",
    )


def with_migrations(*migrations: str) -> type[Catalog]:
    """A catalog class whose migrations are `migrations`."""
    return type("Probe", (Catalog,), {"NAME": "probe", "MIGRATIONS": migrations})


def home() -> Path:
    return Path(os.environ["TOFT_HOME"])


def user_version(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def tables(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        con.close()


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def assert_chained_to_nothing(error: BaseException) -> None:
    """A catalog error carries no SQLite error with it: SQLite's text can hold a value."""
    assert error.__cause__ is None and error.__context__ is None


@pytest.fixture
def path() -> Path:
    return home() / "tenants" / "acme" / "catalogs" / "probe.sqlite"


@pytest.fixture
def quick_busy(monkeypatch):
    """Wait 50 ms, not 5 s, for a lock another connection holds; and to migrate no longer."""
    monkeypatch.setattr(catalog_module, "BUSY_TIMEOUT_MS", 50)
    monkeypatch.setattr(catalog_module, "MIGRATE_WAIT_S", 0)


@contextmanager
def holding_the_write_lock(path: Path) -> Iterator[None]:
    """Another connection holding the catalog's write lock."""
    other = sqlite3.connect(path, autocommit=True)
    try:
        other.execute("BEGIN IMMEDIATE")
        yield
    finally:
        other.close()


# -- opening ---------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX modes")
def test_a_new_catalog_makes_its_folder_0700_and_its_files_0600(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")
        modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in path.parent.iterdir()}

    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert modes["probe.sqlite"] == 0o600
    assert set(modes.values()) == {0o600}  # its -wal and -shm files too


def test_a_catalog_opens_with_wal_a_busy_timeout_and_foreign_keys_on(path):
    with Probe(path) as cat:
        assert cat.one("PRAGMA journal_mode") == {"journal_mode": "wal"}
        assert cat.one("PRAGMA busy_timeout") == {"timeout": 5000}
        assert cat.one("PRAGMA foreign_keys") == {"foreign_keys": 1}
        with pytest.raises(HandlerError) as caught:
            cat.execute("INSERT INTO b (a_id) VALUES (42)")

    assert caught.value.code == "CATALOG_CONSTRAINT"
    assert "SQLITE_CONSTRAINT_FOREIGNKEY" in caught.value.message


# What a refused open finds: nothing, or a file an older toft made and then was killed. It may
# leave neither a new catalog nor, as Windows shows by refusing to delete it, an open handle.
THERE = pytest.mark.parametrize("there", [False, True], ids=["a new catalog", "an empty file"])


def left_nothing(path: Path, there: bool) -> bool:
    if there:
        path.unlink()
    return names(path.parent) == []


@THERE
def test_a_file_system_without_wal_is_refused(path, monkeypatch, there):
    class NoWal(sqlite3.Connection):
        """A connection on a file system without shared memory: SQLite keeps the old mode."""

        def execute(self, sql, *args):
            if sql == "PRAGMA journal_mode = WAL":
                sql = "PRAGMA journal_mode"
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=NoWal, **k))
    path.parent.mkdir(parents=True)
    if there:
        path.touch()

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_WAL_UNAVAILABLE"
    assert error.category is ErrorCategory.UNSUPPORTED
    assert "probe.sqlite" in error.message and "WAL mode" in error.message
    assert "local disk" in error.hint
    assert left_nothing(path, there)


def test_each_migration_is_recorded_in_user_version_and_runs_once(path):
    first = "CREATE TABLE applied (step INTEGER); INSERT INTO applied VALUES (1)"
    with with_migrations(first)(path) as cat:
        assert cat.one("PRAGMA user_version") == {"user_version": 1}

    more = with_migrations(
        first, "INSERT INTO applied VALUES (2)", "INSERT INTO applied VALUES (3)"
    )
    for _ in range(2):  # the second open finds nothing left to do
        with more(path) as cat:
            assert cat.one("PRAGMA user_version") == {"user_version": 3}
            assert cat.query("SELECT step FROM applied ORDER BY rowid") == [
                {"step": 1},
                {"step": 2},
                {"step": 3},
            ]


def test_a_migration_does_in_python_what_sql_cant_say_in_its_own_transaction(path):
    with with_migrations("CREATE TABLE words (v TEXT); INSERT INTO words VALUES ('Ab'), ('Cd')")(
        path
    ):
        pass
    fails = [True]

    class Turned(with_migrations("SELECT 1", "CREATE TABLE turned (v TEXT)", "SELECT 1")):
        def migrated(self, version: int) -> None:
            if version != 2:
                return
            for row in self.query("SELECT v FROM words"):
                self.execute("INSERT INTO turned VALUES (?)", (row["v"].swapcase(),))
            if fails:
                raise RuntimeError("stopped here")

    with pytest.raises(RuntimeError), Turned(path):
        pass
    with closing(sqlite3.connect(path)) as con:  # the step's tables are gone with it
        assert con.execute("PRAGMA user_version").fetchone() == (1,)
        assert con.execute("SELECT name FROM sqlite_master").fetchall() == [("words",)]
    fails.clear()
    for _ in range(2):
        with Turned(path) as cat:
            assert cat.query("SELECT v FROM turned") == [{"v": "aB"}, {"v": "cD"}]
            assert cat.one("PRAGMA user_version") == {"user_version": 3}


def test_a_damaged_page_that_is_read_beside_keeps_no_transaction_from_writing(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES (?)", ("x" * 9000 + "marked" + "x" * 9000,))
    data = bytearray(path.read_bytes())
    at = data.index(b"marked") // 4096 * 4096
    data[at : at + 4096] = bytes(4096)
    path.write_bytes(data)
    with Probe(path) as cat:
        with cat.transaction(), cat.beside() as other:
            cat.execute("INSERT INTO a (v) VALUES ('new')")
            assert other.one("SELECT count(*) AS n FROM a") == {"n": 1}  # as it was before
            with pytest.raises(HandlerError) as caught:
                other.query("SELECT v FROM a")
            assert caught.value.code == "CATALOG_CORRUPT"
            with pytest.raises(HandlerError) as caught:
                other.execute("INSERT INTO a (v) VALUES ('no')")
            assert caught.value.code == "CATALOG_READ_ONLY"
            cat.execute("INSERT INTO a (v) VALUES ('newer')")
        assert cat.one("SELECT count(*) AS n FROM a") == {"n": 3}


def test_opening_an_up_to_date_catalog_never_waits_for_a_writer(path, quick_busy):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")

    with holding_the_write_lock(path), Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]


def test_an_open_that_must_migrate_waits_for_the_write_lock(path, quick_busy):
    with with_migrations(*Probe.MIGRATIONS[:1])(path):
        pass

    with holding_the_write_lock(path), pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_BUSY"
    assert user_version(path) == 1 and tables(path) == {"a"}


def test_an_open_waits_longer_than_any_write_for_a_process_that_migrates_the_file(
    path, monkeypatch
):
    """A long run history takes seconds to migrate. Whoever opens it meanwhile waits for it: an
    open that gave up would lose the record of its run."""
    monkeypatch.setattr(catalog_module, "BUSY_TIMEOUT_MS", 50)
    with with_migrations(*Probe.MIGRATIONS[:1])(path):
        pass
    in_it, opened = threading.Event(), []

    class Slow(Probe):
        def migrated(self, version):
            in_it.set()
            time.sleep(0.5)  # ten times as long as a write waits for another

    def later() -> None:
        assert in_it.wait(10)
        with Probe(path) as cat:
            cat.execute("INSERT INTO a (v) VALUES ('kept')")
            opened.append(cat.query("SELECT v FROM a"))

    with ThreadPoolExecutor(4) as pool:
        waiting = [pool.submit(later) for _ in range(3)]
        with Slow(path):
            pass
        for one in waiting:
            one.result()
    assert len(opened) == 3 and user_version(path) == 2


def test_an_open_that_waited_for_a_migration_in_vain_says_how_long(path, quick_busy, monkeypatch):
    monkeypatch.setattr(catalog_module, "MIGRATE_WAIT_S", 0.2)
    with with_migrations(*Probe.MIGRATIONS[:1])(path):
        pass
    with holding_the_write_lock(path), pytest.raises(HandlerError) as caught:
        began = time.monotonic()
        Probe(path).open()
    assert 0.2 <= time.monotonic() - began < 5
    assert caught.value.code == "CATALOG_BUSY" and "after 0.2 s" in caught.value.message
    assert "another toft is bringing it up to date" in (caught.value.hint or "")


def test_a_terminal_is_told_once_what_an_open_waits_for(path, quick_busy, monkeypatch, capsys):
    monkeypatch.setattr(catalog_module, "MIGRATE_WAIT_S", 0.4)
    with with_migrations(*Probe.MIGRATIONS[:1])(path):
        pass
    for tty in (True, False):
        monkeypatch.setattr(sys.stderr, "isatty", lambda tty=tty: tty)
        with holding_the_write_lock(path), pytest.raises(HandlerError):
            Probe(path).open()
        told = capsys.readouterr().err
        assert told.count("waiting for probe.sqlite: another toft is bringing it up to date") == tty


def test_a_new_file_another_connection_holds_is_busy_and_gets_nothing(path, quick_busy):
    path.parent.mkdir(parents=True)
    with holding_the_write_lock(path), pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_BUSY"
    assert user_version(path) == 0 and tables(path) == set()


# A process that waits for the others, then opens the catalog `path` with the steps it is given.
# Its disk takes `flush` seconds to flush a file. It prints the version it finds and how often it
# waited for the disk.
OPENER = """
import json, sys, time
from pathlib import Path
from toft.core.catalog import Catalog
from toft.testing import SlowDisk

path, folder, migrations = Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3])
disk = SlowDisk(setattr, float(sys.argv[5]))
Logged = type("Logged", (Catalog,), {"MIGRATIONS": tuple(migrations)})
(folder / f"ready-{sys.argv[4]}").touch()
while not (folder / "go").exists():
    time.sleep(0.001)
with Logged(path) as cat:
    print(cat.one("PRAGMA user_version")["user_version"], disk.flushes)
"""


def open_at_once(
    path: Path, folder: Path, steps: Sequence[str], count: int, flush: float = 0.0
) -> list[tuple[int, str, str]]:
    """What `count` processes that open the catalog at `path` at the same moment end with:
    each one's exit code, output and errors. `folder` is where they wait for each other."""
    openers = [
        subprocess.Popen(
            [
                *(sys.executable, "-c", OPENER, str(path), str(folder)),
                *(json.dumps(steps), str(n), str(flush)),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for n in range(count)
    ]
    try:
        deadline = time.monotonic() + 60
        while len(list(folder.glob("ready-*"))) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        (folder / "go").touch()  # every opener is waiting for it: they start at once
        outputs = [opener.communicate(timeout=120) for opener in openers]
    finally:
        for opener in openers:
            opener.kill()
    return [(o.returncode, out, err) for o, (out, err) in zip(openers, outputs, strict=True)]


def steps_applied(path: Path, steps: Sequence[str]) -> list[int]:
    """The steps the catalog at `path` logged, in the order they ran."""
    with with_migrations(*steps)(path) as cat:
        return [r["step"] for r in cat.query("SELECT step FROM applied ORDER BY rowid")]


# Each migration logs its step. The second one is slow (a 50,000-row insert), so the openers'
# migrations overlap and any that ran without the write lock would show twice, or fail.
LOGGED = (
    "CREATE TABLE applied (step INTEGER); INSERT INTO applied VALUES (1)",
    "CREATE TABLE filler (n INTEGER); "
    "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 50000) "
    "INSERT INTO filler SELECT n FROM c; INSERT INTO applied VALUES (2)",
    "INSERT INTO applied VALUES (3)",
)


def test_processes_opening_a_new_catalog_at_once_apply_each_migration_exactly_once(path, tmp_path):
    for code, out, err in open_at_once(path, tmp_path, LOGGED, 6):
        assert code == 0, err
        assert out.split()[0] == "3"
    assert steps_applied(path, LOGGED) == [1, 2, 3]


def test_processes_bringing_an_older_catalog_up_to_date_at_once_apply_each_step_once(
    path, tmp_path
):
    """One an older toft made holds what was saved in it, so it is migrated where it is, under
    the lock."""
    with with_migrations(*LOGGED[:1])(path) as cat:
        cat.execute("CREATE TABLE kept AS SELECT 'mine' AS v")

    for code, out, err in open_at_once(path, tmp_path, LOGGED, 6):
        assert code == 0, err
        assert out.split()[0] == "3"
    assert steps_applied(path, LOGGED) == [1, 2, 3]
    with with_migrations(*LOGGED)(path) as cat:
        assert cat.query("SELECT v FROM kept") == [{"v": "mine"}]


def test_a_new_catalog_on_a_slow_disk_keeps_no_process_waiting_for_another(path, tmp_path):
    """Each of three processes opens a new catalog at the same moment, on a disk that takes a
    second to flush. Migrated in place, one flush a step, it was locked for longer than
    the others wait (CATALOG_BUSY). Now each makes it whole beside its place, with one flush,
    and the first one moved in is the catalog."""
    steps = (LOGGED[0], *(f"INSERT INTO applied VALUES ({n})" for n in range(2, 9)))
    flush = 1.0
    assert len(steps) * flush * 1000 > catalog_module.BUSY_TIMEOUT_MS

    done = open_at_once(path, tmp_path, steps, 3, flush)

    assert [err.splitlines()[-1] for code, _, err in done if code] == []
    assert [out.split()[0] for _, out, _ in done] == [str(len(steps))] * 3
    assert max(int(out.split()[1]) for _, out, _ in done) == 1  # how often one waited for it
    assert steps_applied(path, steps) == list(range(1, 9))
    assert names(path.parent) == ["probe.sqlite"]


# A process that dies just before step number `last` of opening the catalog `path`. What changes
# a file is a step: an SQL statement (but a PRAGMA that only sets or reads), and a file or folder
# opened, made, moved or deleted, as the interpreter's audit events tell. With `last` 0 it lives,
# and prints what was on disk before each step: each file's name, but for the id in it, and a sum
# of its bytes.
DYING = """
import functools, json, os, re, sqlite3, sys, zlib
from pathlib import Path
from toft.core.catalog import Catalog

CHANGES = {"open", "sqlite3.connect"} | {
    f"os.{call}" for call in ("mkdir", "chmod", "rename", "link", "remove", "rmdir")
}
path, migrations, last = Path(sys.argv[1]), json.loads(sys.argv[2]), int(sys.argv[3])
steps, seen, looking = 0, [], False


def step():
    global steps, looking
    if looking:
        return
    steps += 1
    if steps == last:
        os._exit(9)
    if not last:
        looking = True
        there = sorted(path.parent.iterdir()) if path.parent.is_dir() else None
        seen.append(there and [
            (re.sub("new-[0-9a-f]+", "new", file.name), file.suffix != ".lock" and
             zlib.crc32(file.read_bytes()))  # a lock's file is empty, and Windows locks its bytes
            for file in there
        ])
        looking = False


class Stepped(sqlite3.Connection):
    def execute(self, sql, *args):
        if not sql.startswith("PRAGMA") or "wal" in sql.lower():
            step()
        return super().execute(sql, *args)

    def executescript(self, script):
        step()
        return super().executescript(script)


sqlite3.connect = functools.partial(sqlite3.connect, factory=Stepped)
Logged = type("Logged", (Catalog,), {"MIGRATIONS": tuple(migrations)})
sys.addaudithook(lambda event, args: step() if event in CHANGES else None)
Logged(path).open()
print(json.dumps(seen))
"""
SHORT = (LOGGED[0], "INSERT INTO applied VALUES (2)")


def dies_at(path: Path, last: int) -> subprocess.CompletedProcess[str]:
    """A process opening a catalog of the SHORT steps, that dies at its step `last` (0: it
    lives, and prints what was on disk before each)."""
    return subprocess.run(
        [sys.executable, "-c", DYING, str(path), json.dumps(SHORT), str(last)],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_process_killed_at_any_step_of_making_a_catalog_leaves_nothing_half_made(tmp_path):
    """A kill leaves what is on disk at that moment and nothing else, so of the steps that find
    the same there, one says it for all."""
    lived = dies_at(tmp_path / "0" / "probe.sqlite", 0)
    assert lived.returncode == 0, lived.stderr
    seen = json.loads(lived.stdout)
    steps = [n for n, there in enumerate(seen, 1) if there not in seen[: n - 1]]
    assert len(steps) >= 8  # no folder, an empty one, a lock, a file, each change to it, moved
    paths = [tmp_path / str(n) / "probe.sqlite" for n in steps]
    with ThreadPoolExecutor(4) as pool:
        killed = list(pool.map(dies_at, paths, steps))

    assert {k.returncode for k in killed} == {9}
    left = {p: names(p.parent) if p.parent.is_dir() else [] for p in paths}
    assert any(p.exists() for p in paths) and any(not p.exists() and left[p] for p in paths)
    for path in paths:
        if path.exists():
            assert (user_version(path), tables(path)) == (2, {"applied"})
        assert steps_applied(path, SHORT) == [1, 2]  # the next one to open it goes on
        assert names(path.parent) == ["probe.sqlite"], left[path]


def image(path: Path, made: type[Catalog] = Probe) -> bytes:
    """The bytes of a catalog that holds one row, its log folded in, as a backup copies it."""
    with made(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('one')")
        cat.empty_log()
    return path.read_bytes()


def test_a_catalog_in_memory_is_what_its_files_bytes_hold(path):
    """WAL mode is in the file's header, and SQLite opens no such file from memory by itself."""
    held = image(path)
    assert held[18:20] == b"\x02\x02"
    before = names(path.parent)
    with Probe.in_memory(held) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "one"}]
        cat.execute("INSERT INTO a (v) VALUES ('two')")
    assert path.read_bytes() == held and names(path.parent) == before
    with Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "one"}]


def test_an_older_catalog_is_brought_up_to_date_in_memory(path):
    held = image(path, with_migrations(*Probe.MIGRATIONS[:1]))
    with Probe.in_memory(held) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "one"}] and cat.query("SELECT * FROM b") == []


def test_a_catalog_in_memory_that_is_opened_again_is_as_it_was(path, tmp_path, monkeypatch):
    """What was written to it is gone, and no file is made where its name would lead."""
    monkeypatch.chdir(tmp_path)
    with Probe.in_memory(image(path)) as cat:
        cat.execute("DELETE FROM a")
    assert cat.query("SELECT v FROM a") == [{"v": "one"}]
    cat.close()
    assert not (tmp_path / "probe.sqlite").exists()


@pytest.mark.parametrize("held", [b"", b"no catalog", b"SQLite format 3\0" + b"\1" * 5000])
def test_bytes_that_are_no_catalog_are_said_to_be_damaged(held):
    with pytest.raises(HandlerError) as failed, Probe.in_memory(held) as cat:
        cat.query("SELECT v FROM a")
    assert failed.value.code == "CATALOG_CORRUPT" and "toft backup list" in failed.value.hint
    assert "aside" not in failed.value.hint  # the level's own file is another, and may be good


def test_a_newer_tofts_catalog_in_memory_is_too_new(path):
    newer = with_migrations(*Probe.MIGRATIONS, "CREATE TABLE c (id INTEGER)")
    with pytest.raises(HandlerError) as failed, Probe.in_memory(image(path, newer)):
        pass
    assert failed.value.code == "CATALOG_TOO_NEW"
    # an update may be what did it: what runs on from before it is the older toft
    assert "upgrade toft" in failed.value.hint
    assert "start this console or kernel again" in failed.value.hint


def test_what_a_killed_process_left_goes_when_a_catalog_beside_it_opens(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('kept')")
    other = path.with_name("other.sqlite")
    assert dies_at(other, 8).returncode == 9
    assert not other.exists() and len(names(path.parent)) > 1  # half of it is there

    with Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "kept"}]

    assert names(path.parent) == ["probe.sqlite"]


def test_a_catalog_that_came_first_is_kept_with_what_it_holds(path, monkeypatch):
    came: list[str] = []

    def another_comes_first(source: str, target: str) -> None:
        if not came:
            came.append(target)
            # it looks for what dead processes left, too, and lets this live one's be
            with Probe(path) as other:
                other.execute("INSERT INTO a (v) VALUES ('theirs')")

    on_each_move(monkeypatch, another_comes_first)
    with Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "theirs"}]

    assert came == ["probe.sqlite"]
    assert names(path.parent) == ["probe.sqlite"]


def test_a_catalog_another_thread_made_just_now_is_opened_by_sqlite_alone(path, monkeypatch):
    """POSIX drops every lock a process has on a file when it closes any handle to it: with
    its locks gone, another process folds in and deletes the -wal file this one writes to."""
    opened: list[str] = []
    system_open = os.open

    def watched(file, *args, **kwargs):
        fd = system_open(file, *args, **kwargs)
        opened.append(Path(file).name)
        return fd

    theirs = Probe(path)

    class MadeMeanwhile(type(path)):
        def exists(self, **kwargs):
            assert not super().exists(**kwargs)  # the look was a moment too early
            theirs.execute("INSERT INTO a (v) VALUES ('one')")
            opened.clear()
            return False

    monkeypatch.setattr(os, "open", watched)
    with contextlib.closing(theirs):  # it opens only once the other has looked
        with Probe(MadeMeanwhile(path)) as ours:
            assert ours.query("SELECT v FROM a") == [{"v": "one"}]
        assert opened == []

        read = (
            "import sqlite3, sys; sqlite3.connect(sys.argv[1]).execute('SELECT * FROM a').close()"
        )
        subprocess.run([sys.executable, "-c", read, str(path)], check=True, timeout=60)
        assert path.with_name("probe.sqlite-wal").exists()  # it saw that this process has it
        theirs.execute("INSERT INTO a (v) VALUES ('two')")
        con = sqlite3.connect(path)
        assert con.execute("SELECT v FROM a").fetchall() == [("one",), ("two",)]
        con.close()


@pytest.mark.parametrize(("setting", "order"), [("FULL", ["flushed", "moved"]), ("OFF", ["moved"])])
def test_a_new_catalog_is_flushed_whole_before_it_is_moved_into_place(
    path, monkeypatch, setting, order
):
    """After a power cut the name must never lead to a file the disk does not have whole."""
    happened: list[str] = []
    fsync = os.fsync

    def flush(fd: int) -> None:
        happened.append("flushed")
        sizes.append(os.fstat(fd).st_size)
        assert not list(path.parent.glob("*-wal"))  # which would hold a part of it
        fsync(fd)

    sizes: list[int] = []
    monkeypatch.setattr(catalog_module, "SYNCHRONOUS", setting)
    monkeypatch.setattr(os, "fsync", flush)
    on_each_move(monkeypatch, lambda source, target: happened.append("moved"))
    with Probe(path):
        pass

    assert happened == order
    assert sizes == [path.stat().st_size] * (len(order) - 1)
    assert tables(path) == {"a", "b"}


def test_a_new_catalog_is_one_file_at_every_step_until_it_is_moved(path, monkeypatch):
    """The move takes one file. SQLite says nothing when it can't fold a -wal file in as it
    closes (a full disk), and what that file still held would be missing from the catalog.
    A -journal file would only cost time: nobody goes on with what a maker leaves."""
    beside: list[list[str]] = []

    class Watched(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "COMMIT":  # what the migration wrote is in the file, or in one beside it
                beside.append([n for n in names(path.parent) if not n.endswith(".lock")])
            return super().execute(sql, *args)

    monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect, factory=Watched))
    with Probe(path) as cat:
        assert cat.one("PRAGMA journal_mode") == {"journal_mode": "wal"}

    assert len(beside) == len(Probe.MIGRATIONS) + 1  # and the look under the lock that ends it
    assert all(len(made) == 1 and made[0].startswith(".new-") for made in beside)


def test_a_file_that_cannot_be_deleted_now_goes_when_a_catalog_beside_it_opens(path, monkeypatch):
    """A scanner may hold a file the maker is done with (another process's came first). Its
    lock's file has to stay with it: by that one, and nothing else, a leftover is found."""
    system_unlink = os.unlink

    def scanned(file, **kwargs):
        name = Path(file).name
        if name.startswith(".new-") and not name.endswith(".lock"):
            raise held_open()
        system_unlink(file, **kwargs)

    def another_comes_first(source: str, target: str) -> None:
        shutil.copy(path.parent / source, path)

    with monkeypatch.context() as held:
        held.setattr(os, "unlink", scanned)
        on_each_move(held, another_comes_first)
        with Probe(path) as cat:
            assert cat.query("SELECT * FROM a") == []
        (made, lock, _) = names(path.parent)
        assert lock == f"{made}.lock" and made.startswith(".new-")

    with Probe(path.with_name("other.sqlite")):
        pass
    assert names(path.parent) == ["other.sqlite", "probe.sqlite"]


def test_a_new_catalog_that_cannot_be_flushed_is_unavailable_and_leaves_nothing(path, monkeypatch):
    def full(fd: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(catalog_module, "SYNCHRONOUS", "FULL")
    monkeypatch.setattr(os, "fsync", full)

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert "No space left" in caught.value.message
    assert_chained_to_nothing(caught.value)
    assert names(path.parent) == []


def test_a_new_catalog_whose_migration_fails_is_not_made(path):
    broken = with_migrations("CREATE TABLE a (id INTEGER)", "CREATE TABLE b (id INTEGER); NOT SQL")

    with pytest.raises(HandlerError) as caught:
        broken(path).open()

    assert caught.value.code == "CATALOG_MIGRATION_FAILED"
    assert "migration 2" in caught.value.message
    assert_chained_to_nothing(caught.value)
    assert names(path.parent) == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX modes")
def test_a_new_catalog_is_private_before_it_is_moved_into_place(path, monkeypatch):
    modes: dict[str, int] = {}

    def look(source: str, target: str) -> None:
        modes[source] = stat.S_IMODE((path.parent / source).stat().st_mode)

    before = os.umask(0)  # every bit a mode asks for is given
    try:
        on_each_move(monkeypatch, look)
        with Probe(path):
            pass
    finally:
        os.umask(before)

    assert list(modes.values()) == [0o600] and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def linked(path: Path, folder: Path) -> Path:
    """Make `path` a link to a file in `folder` that is not made yet, and return that file."""
    kept = folder / "elsewhere" / "kept.sqlite"
    kept.parent.mkdir()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(kept)
    except OSError:
        pytest.skip("this Windows user may not make a link")
    return kept


def test_a_catalog_that_is_a_link_to_a_file_not_made_yet_is_made_where_it_leads(path, tmp_path):
    kept = linked(path, tmp_path)
    for _ in range(2):
        with Probe(path) as cat:
            cat.execute("INSERT INTO a (v) VALUES ('x')")

    assert path.is_symlink() and tables(kept) == {"a", "b"}
    assert names(kept.parent) == ["kept.sqlite"] and names(path.parent) == ["probe.sqlite"]

    if sys.platform != "win32":
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600

    kept.unlink()  # made in its place, so a killed process leaves a part for the next to go on
    assert dies_at(path, 5).returncode == 9
    assert kept.exists() and user_version(kept) < len(SHORT)
    assert steps_applied(path, SHORT) == [1, 2]
    assert names(kept.parent) == ["kept.sqlite"] and names(path.parent) == ["probe.sqlite"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows moves a file without a hard link")
@pytest.mark.parametrize("comes_first", [False, True], ids=["alone", "another comes first"])
def test_a_new_catalog_on_a_volume_without_hard_links_is_made_in_its_place(
    path, monkeypatch, comes_first
):
    """There, a move could replace a catalog another process made a moment before, and what
    it wrote into it: so it is made in place, where SQLite's own lock keeps it whole."""

    def no_links(*args: object, **kwargs: object) -> None:
        if comes_first and not path.exists():
            con = sqlite3.connect(path, autocommit=True)
            for step, migration in enumerate(Probe.MIGRATIONS, 1):
                con.executescript(f"{migration}; PRAGMA user_version = {step};")
            con.execute("INSERT INTO a (v) VALUES ('theirs')")
            con.close()
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "link", no_links)
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('ours')")
        rows = [r["v"] for r in cat.query("SELECT v FROM a")]

    assert rows == (["theirs", "ours"] if comes_first else ["ours"])
    assert tables(path) == {"a", "b"}
    assert names(path.parent) == ["probe.sqlite"]
    assert comes_first or stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX moves a file that is open")
@pytest.mark.parametrize("bound", [paths.DENIED_S, 0.0], ids=["in a call", "at a start"])
def test_a_new_catalog_a_scanner_reads_for_a_moment_is_moved_once_it_is_let_go(
    path, monkeypatch, bound
):
    """Also at a session's start, which waits for no other file: it can't go on without this."""
    refused: list[str] = []

    def scanned(source: str, target: str) -> None:
        if len(refused) < 3:
            refused.append(target)
            raise held_open()

    on_each_move(monkeypatch, scanned)
    with paths.one_wait(bound), Probe(path) as cat:
        assert cat.query("SELECT * FROM a") == []

    assert refused == ["probe.sqlite"] * 3
    assert names(path.parent) == ["probe.sqlite"]


def test_a_new_catalog_whose_move_is_refused_is_unavailable_at_once(path, monkeypatch):
    """Only a file someone holds open is worth a second try: access denied stays so."""
    refused: list[str] = []

    def denied(source: str, target: str) -> None:
        refused.append(target)
        exc = PermissionError(errno.EACCES, "Permission denied")
        exc.winerror = 5
        raise exc

    on_each_move(monkeypatch, denied)
    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert refused == ["probe.sqlite"] and names(path.parent) == []


# who moves a file holds it so, a moment longer than it takes to be there
MOVES = (DELETE, SHARE_ALL)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes")
@pytest.mark.parametrize("bound", [paths.DENIED_S, 0.0], ids=["in a call", "at a start"])
@pytest.mark.parametrize("held", [MOVES, (READ, SHARE_READ)], ids=["moves it", "reads it"])
def test_a_catalog_someone_holds_for_a_moment_can_be_written_once_it_is_open(path, held, bound):
    """Such as one that another process made at the same time. SQLite opens a file it may not write
    just then to read it only, says nothing, and refuses each write to come."""
    with Probe(path):
        pass
    with paths.one_wait(bound), held_by_another(path, *held) as let_go:
        threading.Timer(0.1, let_go).start()
        with Probe(path) as cat, cat.transaction():
            cat.execute("INSERT INTO a (v) VALUES ('x')")
    with Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' sharing modes")
def test_a_catalog_nobody_may_write_can_still_be_read(path, monkeypatch):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")
    monkeypatch.setattr("toft.core.catalog.DENIED_S", 0.05)
    with held_by_another(path, READ, SHARE_READ), Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]
        with pytest.raises(HandlerError) as caught:
            cat.execute("INSERT INTO a (v) VALUES ('y')")
    assert caught.value.code == "CATALOG_UNAVAILABLE"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows empties no file that is mapped")
@pytest.mark.parametrize("read_only", [False, True])
def test_a_catalog_of_a_process_that_is_just_dying_opens_once_it_is_gone(path, read_only):
    with Probe(path):
        pass
    with still_mapped(path) as mapped:
        threading.Timer(0.1, mapped.close).start()
        with Probe(path, read_only=read_only) as cat:
            assert cat.query("SELECT v FROM a") == []


def test_an_open_that_is_refused_for_a_mapped_file_is_tried_again(path, monkeypatch):
    looks = refused_while_mapped(monkeypatch, Probe, "_prepare", times=3)
    with Probe(path) as cat:
        assert cat.query("SELECT v FROM a") == [] and len(looks) == 3


def test_a_catalog_that_stays_mapped_is_refused_as_ever(path, monkeypatch):
    looks = refused_while_mapped(monkeypatch, Probe, "_prepare")
    monkeypatch.setattr(catalog_module, "DENIED_S", 0.05)
    with pytest.raises(HandlerError) as caught:
        Probe(path).open()
    assert caught.value.code == "CATALOG_UNAVAILABLE" and len(looks) > 1
    monkeypatch.setattr(catalog_module, "DENIED_S", 60)
    looks.clear()
    with catalog_module.brief_waits(0), pytest.raises(HandlerError) as caught:
        Probe(path).open()  # for one that waits for nothing, at once
    assert caught.value.code == "CATALOG_UNAVAILABLE" and len(looks) == 1


def test_a_catalog_that_is_refused_for_anything_else_is_not_tried_again():
    """One that is busy, say, was waited for already."""
    looks = []

    def busy() -> None:
        looks.append(time.monotonic())
        exc = sqlite3.OperationalError("database is locked")
        exc.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise exc

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        catalog_module.once_it_died(busy)
    assert len(looks) == 1


@contextmanager
def no_new_files(folder: Path) -> Iterator[None]:
    """`folder` as one this user may read and not write in."""
    if sys.platform == "win32":
        everyone, add_file = "*S-1-1-0", "(WD)"
        subprocess.run(
            ["icacls", str(folder), "/deny", f"{everyone}:{add_file}"],
            check=True,
            capture_output=True,
        )
    else:
        folder.chmod(0o500)
    try:
        yield
    finally:
        if sys.platform == "win32":
            subprocess.run(
                ["icacls", str(folder), "/remove:d", everyone], check=True, capture_output=True
            )
        else:
            folder.chmod(0o700)


@pytest.mark.skipif(
    sys.platform != "win32" and os.geteuid() == 0, reason="root may write in every folder"
)
def test_a_folder_that_cannot_be_written_is_unavailable_at_once(path):
    path.parent.mkdir(parents=True)
    with no_new_files(path.parent):
        start = time.monotonic()
        with pytest.raises(HandlerError) as caught:
            Probe(path).open()
        took = time.monotonic() - start

    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert str(path.parent) in caught.value.hint and names(path.parent) == []
    assert took < paths.DENIED_S / 2


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX opens a file that is held open")
def test_a_leftover_that_cannot_be_looked_at_keeps_no_open_waiting(path):
    """A virus scanner may hold what a dead process left, with no sharing. Each such file
    was waited for, at every open of a catalog in the folder."""
    import _winapi

    path.parent.mkdir(parents=True)
    left = [path.with_name(f".new-0000000{n}.lock") for n in range(3)]
    share_nothing, alone = 0, []
    for file in left:
        file.touch()
        alone.append(
            _winapi.CreateFile(
                str(file), _winapi.GENERIC_READ, share_nothing, 0, _winapi.OPEN_EXISTING, 0, 0
            )
        )
    try:
        start = time.monotonic()
        with Probe(path):
            pass
        took = time.monotonic() - start
    finally:
        for handle in alone:
            _winapi.CloseHandle(handle)

    assert took < paths.DENIED_S / 2
    with Probe(path):  # let go: they are removed now
        pass
    assert names(path.parent) == ["probe.sqlite"]


def test_a_new_catalog_is_made_while_others_open_theirs_beside_it(path, monkeypatch):
    """Each open looks for leftovers in the folder. One that came between the maker's open of its
    lock's file and its lock took both: after three such looks, which eight opens at once
    can give it, toft said that no file can be locked there, and to move TOFT_HOME."""
    opened, looks = locks._opened, []

    def looked_at(file: Path, denied_s: float) -> IO[bytes]:
        fh = opened(file, denied_s)
        if len(looks) < 50:
            looks.append(file)
            with monkeypatch.context() as other:
                other.setattr(locks, "_opened", opened)
                if sys.platform == "win32":  # it can't take an open file away: it has the lock
                    held.append(locks.try_lock(file))
                else:
                    catalog_module._remove_abandoned(path.parent)
        return fh

    held: list[IO[bytes] | None] = []
    monkeypatch.setattr(locks, "_opened", looked_at)
    try:
        with Probe(path) as cat:
            assert cat.query("SELECT * FROM a") == []
    finally:
        for lock in held:
            assert lock is not None
            locks.unlock(lock)
    assert len(looks) == 50
    with Probe(path):  # Windows: what those looks held goes now
        pass
    assert names(path.parent) == ["probe.sqlite"]


@pytest.mark.parametrize(
    ("times", "why"),
    [(1, errno.ENOLCK), (None, errno.ENOLCK), (None, errno.EACCES)],
    ids=["once", "always", "always, as if held"],
)
def test_a_new_catalog_needs_a_folder_whose_files_can_be_locked(path, monkeypatch, times, why):
    """A share or a mounted folder may take no locks at all, and more disk space is no help. Most
    say so, and are not asked for long."""
    monkeypatch.setattr(catalog_module, "_BEGIN_WAIT_S", 60 if why == errno.ENOLCK else 0.2)
    module, call = ("msvcrt", "locking") if sys.platform == "win32" else ("fcntl", "flock")
    system = importlib.import_module(module)
    real, refused = getattr(system, call), []

    def lock(*args):
        if times is None or len(refused) < times:
            refused.append(args)
            raise OSError(why, os.strerror(why))
        return real(*args)

    monkeypatch.setattr(system, call, lock)
    if times is not None:
        with Probe(path) as cat:
            assert cat.query("SELECT * FROM a") == []
        assert names(path.parent) == ["probe.sqlite"]
        return
    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert "local disk" in caught.value.hint and "TOFT_HOME" in caught.value.hint
    assert "space" not in caught.value.hint
    assert names(path.parent) == []
    assert why == errno.EACCES or len(refused) == locks.MAKE_TRIES


@pytest.mark.parametrize("link", [False, True], ids=["a file", "a link"])
@pytest.mark.parametrize("left", ["-wal", "-journal"])
def test_a_new_catalog_takes_nothing_from_what_an_old_one_left_beside_it(
    path, tmp_path, link, left
):
    """A catalog moved aside alone can leave its -wal file (or its -journal file, when an older
    toft was killed making it). SQLite would write the old one's pages from it into a whole
    file put in its place."""
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES (?)", ("old" * 5000,))
    con = sqlite3.connect(path, autocommit=True)
    con.execute(f"PRAGMA journal_mode = {'WAL' if left == '-wal' else 'DELETE'}")
    con.execute("PRAGMA cache_size = 1")  # so it writes before the transaction ends
    con.execute("BEGIN")
    con.execute("UPDATE a SET v = replace(v, 'old', 'new')")
    if left == "-wal":
        con.execute("COMMIT")
    shutil.copy(f"{path}{left}", tmp_path / "left")  # as a process killed now leaves it
    con.close()
    path.unlink()
    kept = linked(path, tmp_path) if link else path
    for at in {path, kept}:  # Windows looks for a link's beside it, Linux beside what it leads to
        shutil.copy(tmp_path / "left", f"{at}{left}")

    other = with_migrations("CREATE TABLE z (v TEXT); INSERT INTO z VALUES ('new')")
    with other(path) as cat:
        assert cat.query("SELECT v FROM z") == [{"v": "new"}]
        assert cat.one("PRAGMA integrity_check") == {"integrity_check": "ok"}
    assert tables(path) == {"z"} and (link or names(path.parent) == ["probe.sqlite"])


@pytest.mark.parametrize("made", [0, 1], ids=["an empty file", "one of its migrations"])
def test_a_catalog_an_older_toft_was_killed_making_is_completed_in_its_place(path, made):
    """It made the file first and then switched it to WAL and migrated it, step by step."""
    path.parent.mkdir(parents=True)
    con = sqlite3.connect(path, autocommit=True)
    for step in range(made):
        con.executescript(f"{Probe.MIGRATIONS[step]}; PRAGMA user_version = {step + 1};")
    con.close()
    path.touch()

    with Probe(path) as cat:
        assert cat.one("PRAGMA journal_mode") == {"journal_mode": "wal"}
        assert cat.one("PRAGMA user_version") == {"user_version": 2}
    assert tables(path) == {"a", "b"}


def test_open_is_lazy_and_idempotent_and_a_closed_catalog_reopens(path):
    cat = Probe(path)
    assert not path.exists()

    assert cat.query("SELECT * FROM a") == []  # opens on first use
    cat.open()
    cat.open()
    cat.close()
    cat.close()
    assert cat.query("SELECT * FROM a") == []
    cat.close()


def test_a_closed_catalog_holds_no_file_open(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")

    shutil.rmtree(path.parent)  # Windows refuses to delete a file still open

    assert not path.parent.exists()


def test_a_kept_catalog_is_opened_once_and_locks_nothing_between_its_uses(path, quick_busy):
    with Probe(path).kept() as kept:
        assert not path.exists()  # from its first use on
        kept.execute("INSERT INTO a (v) VALUES ('mine')")
        connection = kept._con
        with Probe(path) as other:  # another connection sees each write at once, and writes
            assert other.query("SELECT v FROM a") == [{"v": "mine"}]
            with other.transaction():
                other.execute("INSERT INTO a (v) VALUES ('theirs')")
        assert [r["v"] for r in kept.query("SELECT v FROM a ORDER BY id")] == ["mine", "theirs"]
        assert kept._con is connection
    assert kept._con is None
    path.rename(path.with_name("moved"))  # Windows refuses while it is open


def test_who_moves_a_kept_catalog_closes_it_and_its_next_use_opens_it_again(path):
    elsewhere = []
    with Probe(path).kept() as kept, pytest.raises(RuntimeError):
        kept.execute("INSERT INTO a (v) VALUES ('old')")
        thread = threading.Thread(target=lambda: elsewhere.append(catalog_module.close_kept()))
        thread.start()
        thread.join()
        assert elsewhere and kept._con is not None  # each thread's own
        catalog_module.close_kept()
        path.rename(path.with_name("old"))
        assert kept.query("SELECT v FROM a") == []  # the one that is there now
        raise RuntimeError
    assert kept._con is None and not catalog_module._held.kept


def test_the_base_catalog_holds_no_domain_tables(path):
    with Catalog(path) as cat:
        assert cat.query("SELECT name FROM sqlite_master") == []
        assert cat.one("PRAGMA user_version") == {"user_version": 0}


@dataclass(frozen=True)
class Tenant:
    """What `for_tenant` reads of a tenant: where its catalogs are."""

    root: Path

    def catalog_path(self, module: str) -> Path:
        return self.root / "catalogs" / f"{module}.sqlite"


def test_a_subclass_adds_its_tables_as_migrations_at_the_tenants_catalogs_folder():
    class RunsCatalog(Catalog):
        NAME = "runs"
        MIGRATIONS = ("CREATE TABLE runs (id TEXT PRIMARY KEY)",)

    with RunsCatalog.for_tenant(Tenant(home() / "tenants" / "acme")) as cat:
        cat.execute("INSERT INTO runs (id) VALUES ('r1')")
        assert cat.query("SELECT id FROM runs") == [{"id": "r1"}]

    assert tables(home() / "tenants" / "acme" / "catalogs" / "runs.sqlite") == {"runs"}


def test_an_existing_catalog_is_none_until_its_file_is_made_and_is_never_opened():
    acme = Tenant(home() / "tenants" / "acme")
    assert Probe.existing(acme) is None
    assert not acme.catalog_path("probe").parent.exists()  # a read makes nothing
    with Probe.for_tenant(acme):
        pass
    found = Probe.existing(acme)
    assert isinstance(found, Probe) and found.path == acme.catalog_path("probe")
    assert found._con is None  # the caller opens it


def test_one_in_a_closed_folder_is_closed_not_missing(close):
    acme = Tenant(home() / "tenants" / "acme")
    with Probe.for_tenant(acme):
        pass
    close(acme.catalog_path("probe").parent)
    with pytest.raises(HandlerError) as caught:
        Probe.existing(acme)
    assert caught.value.code == "FOLDER_CLOSED"


def test_a_subclass_without_a_name_has_no_tenant_path():
    class Nameless(Catalog):
        MIGRATIONS = ("CREATE TABLE t (id INTEGER)",)

    with pytest.raises(HandlerError) as caught:
        Nameless.for_tenant(Tenant(home()))

    assert caught.value.code == "CATALOG_NAME_MISSING"
    assert caught.value.category is ErrorCategory.INTERNAL
    assert "NAME" in caught.value.hint


def test_the_synchronous_setting_is_applied_when_a_catalog_opens(path, monkeypatch):
    for setting, pragma in (("FULL", 2), ("OFF", 0)):
        monkeypatch.setattr(catalog_module, "SYNCHRONOUS", setting)
        with Probe(path.with_name(f"{setting}.sqlite")) as cat:
            assert cat.one("PRAGMA synchronous") == {"synchronous": pragma}


def test_a_new_catalog_applies_the_synchronous_setting_before_it_writes(path, monkeypatch):
    """Turning WAL on writes the file. With the setting applied after it, that write was
    flushed to disk whatever SYNCHRONOUS said: most of what a new catalog cost the tests."""
    ran: list[str] = []

    class Recorded(sqlite3.Connection):
        def execute(self, sql, *args):
            ran.append(sql)
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Recorded, **k))

    with Probe(path):
        pass

    assert ran.index("PRAGMA synchronous = OFF") < ran.index("PRAGMA journal_mode = WAL")


def test_outside_the_tests_a_catalog_flushes_every_commit(path):
    """The root conftest.py turns fsync off for the tests; toft itself keeps FULL."""
    script = (
        "import sys; from pathlib import Path; from toft.core.catalog import Catalog\n"
        "with Catalog(Path(sys.argv[1])) as cat:\n"
        "    print(cat.one('PRAGMA synchronous')['synchronous'])\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", script, str(path)], capture_output=True, text=True, check=True
    )

    assert out.stdout.strip() == "2"  # FULL


# -- refusals --------------------------------------------------------------------------------


def test_a_file_migrated_by_a_newer_toft_is_refused(path):
    path.parent.mkdir(parents=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 9")
    con.close()

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_TOO_NEW"
    assert error.category is ErrorCategory.UNSUPPORTED
    assert "probe.sqlite" in error.message and "9" in error.message
    assert "upgrade toft" in error.hint.lower()
    assert user_version(path) == 9
    path.unlink()  # the refused open left no handle behind


def test_a_failed_migration_rolls_back_and_leaves_the_file_at_its_earlier_version(path):
    broken = with_migrations("CREATE TABLE a (id INTEGER)", "CREATE TABLE b (id INTEGER); NOT SQL")
    with with_migrations(*broken.MIGRATIONS[:1])(path):
        pass

    with pytest.raises(HandlerError) as caught:
        broken(path).open()

    error = caught.value
    assert error.code == "CATALOG_MIGRATION_FAILED"
    assert error.category is ErrorCategory.INTERNAL
    assert error.message == "probe.sqlite migration 2 failed (SQLITE_ERROR)"
    assert "sqlite3 shell" in error.hint
    assert_chained_to_nothing(error)
    assert user_version(path) == 1 and tables(path) == {"a"}
    path.unlink()


def test_a_failed_data_migration_quotes_none_of_its_data(path):
    leaky = with_migrations(
        f"CREATE TABLE j (x TEXT); INSERT INTO j VALUES ('{MARKER}'); "
        "SELECT json_extract('{}', (SELECT x FROM j))"
    )

    with pytest.raises(HandlerError) as caught:
        leaky(path).open()

    assert caught.value.code == "CATALOG_MIGRATION_FAILED"
    assert MARKER not in f"{caught.value.message} {caught.value.hint}"
    assert_chained_to_nothing(caught.value)


def test_a_catalog_still_locked_after_the_busy_timeout_is_catalog_busy(path, quick_busy):
    with Probe(path) as cat:

        def begin() -> None:
            with cat.transaction():
                pass

        attempts = {
            "a write": lambda: cat.execute("INSERT INTO a (v) VALUES ('x')"),
            "a transaction": begin,
        }
        with holding_the_write_lock(path):
            for what, attempt in attempts.items():
                with pytest.raises(HandlerError) as caught:
                    attempt()
                error = caught.value
                assert error.code == "CATALOG_BUSY", what
                assert error.category is ErrorCategory.RESOURCE
                assert "probe.sqlite" in error.message and error.hint
                assert_chained_to_nothing(error)
            assert cat.query("SELECT * FROM a") == []  # WAL: a read never waits for a writer

        cat.execute("INSERT INTO a (v) VALUES ('x')")  # the lock is gone, so the write goes in
        assert cat.query("SELECT v FROM a") == [{"v": "x"}]


def test_a_file_that_is_not_a_catalog_is_catalog_corrupt(path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"this is not a sqlite database at all" * 100)

    with pytest.raises(HandlerError) as caught:
        Probe(path).open()

    error = caught.value
    assert error.code == "CATALOG_CORRUPT"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message
    assert str(path) in error.hint and "toft backup restore" in error.hint
    path.unlink()


def damage_first_table(path: Path) -> None:
    """Overwrite page 2, where the first table's rows live, with bytes SQLite cannot read."""
    raw = bytearray(path.read_bytes())
    size = int.from_bytes(raw[16:18], "big")  # the page size, from the file's header
    raw[size : 2 * size] = b"\xff" * size
    path.write_bytes(bytes(raw))


def test_a_damaged_page_found_by_a_query_is_catalog_corrupt(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('x')")
    damage_first_table(path)

    with Probe(path) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT * FROM a")

    assert caught.value.code == "CATALOG_CORRUPT" and caught.value.hint
    assert_chained_to_nothing(caught.value)
    path.unlink()


# A process that changes every row of the catalog `path` in place, and is killed before it closes.
CHANGES_THEN_DIES = """
import os, sqlite3, sys

con = sqlite3.connect(sys.argv[1], autocommit=True)
con.execute("UPDATE a SET v = replace(v, 'kept', 'lost')")
os._exit(9)
"""


def test_a_backup_put_back_as_the_corrupt_hint_says_is_whole_after_a_kill(path, tmp_path):
    """A killed process leaves the catalog's -wal file, and one that only reads (a tenant
    session, personal's catalogs) can't fold it in. SQLite reads it into whatever file has the
    catalog's name next, a backup put there too, so the hint has to name it."""
    with Probe(path) as cat, cat.transaction():
        for n in range(400):
            cat.execute("INSERT INTO a (v) VALUES (?)", (f"kept {n} " + "x" * 200,))
    backup = shutil.copy(path, tmp_path / "backup")
    with Probe(path) as cat, cat.transaction():
        cat.execute("DELETE FROM a WHERE id % 2 = 0")
        cat.execute("INSERT INTO b (a_id) SELECT id FROM a")
    killed = subprocess.run([sys.executable, "-c", CHANGES_THEN_DIES, str(path)], timeout=60)
    assert killed.returncode == 9
    damage_first_table(path)  # its root page, which no change in place writes to the -wal

    with Probe(path, read_only=True) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT v FROM a")
    assert caught.value.code == "CATALOG_CORRUPT"
    aside = tmp_path / "aside"
    aside.mkdir()
    for name in re.findall(r"probe\.sqlite[-\w]*", caught.value.hint):
        if path.with_name(name).exists():
            shutil.move(path.with_name(name), aside)
    shutil.copy(backup, path)

    with Probe(path) as cat:
        assert cat.query("PRAGMA integrity_check") == [{"integrity_check": "ok"}]
        kept = "SELECT count(*) AS n FROM a WHERE v LIKE 'kept %'"
        assert cat.one(kept) == {"n": 400} and cat.query("SELECT * FROM b") == []


@THERE
def test_a_resource_error_while_opening_is_catalog_unavailable(path, there):
    read_only = with_migrations("PRAGMA query_only = 1; CREATE TABLE a (id INTEGER)")
    path.parent.mkdir(parents=True)
    if there:
        path.touch()

    with pytest.raises(HandlerError) as caught:
        read_only(path).open()

    error = caught.value
    assert error.code == "CATALOG_UNAVAILABLE"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message and "SQLITE_READONLY" in error.message and error.hint
    assert left_nothing(path, there)


@pytest.mark.parametrize("blocker", ["a file where its folder goes", "a folder where it goes"])
def test_a_catalog_that_cannot_be_made_is_catalog_unavailable(tmp_path, blocker):
    if blocker == "a file where its folder goes":
        (tmp_path / "catalogs").write_text("", encoding="utf-8")
    else:
        (tmp_path / "catalogs" / "probe.sqlite").mkdir(parents=True)

    with pytest.raises(HandlerError) as caught:
        Probe(tmp_path / "catalogs" / "probe.sqlite").open()

    error = caught.value
    assert error.code == "CATALOG_UNAVAILABLE"
    assert error.category is ErrorCategory.RESOURCE
    assert "probe.sqlite" in error.message and error.hint
    assert_chained_to_nothing(error)


# -- transactions, queries and writes ---------------------------------------------------------


def test_a_transaction_commits_all_its_writes(path):
    with Probe(path) as cat:
        with cat.transaction():
            cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
            cat.execute("INSERT INTO b (a_id) VALUES (1)")

        assert cat.query("SELECT v FROM a") == [{"v": "x"}]
        assert cat.query("SELECT a_id FROM b") == [{"a_id": 1}]


def test_a_transaction_that_raises_writes_nothing(path):
    with Probe(path) as cat:
        with pytest.raises(ValueError, match="stop"), cat.transaction():
            cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
            cat.execute("INSERT INTO b (a_id) VALUES (1)")
            raise ValueError("stop")

        assert cat.query("SELECT * FROM a") == []
        assert cat.query("SELECT * FROM b") == []
        with cat.transaction():  # the next one starts clean
            cat.execute("INSERT INTO a (v) VALUES ('y')")
        assert cat.query("SELECT v FROM a") == [{"v": "y"}]


def test_a_nested_transaction_is_refused_and_the_outer_one_writes_nothing(path):
    with Probe(path) as cat:
        with pytest.raises(HandlerError) as caught, cat.transaction():
            cat.execute("INSERT INTO a (v) VALUES ('x')")
            with cat.transaction():
                pass

        assert caught.value.code == "NESTED_TRANSACTION"
        assert caught.value.category is ErrorCategory.INTERNAL and caught.value.hint
        assert cat.query("SELECT * FROM a") == []


def test_a_press_at_any_step_of_a_transaction_leaves_none_open(path):
    """What the clean-up after it writes is kept. In a transaction left open it would be a part of
    that one, and go with it."""
    within = False

    @finishes
    @interruptible
    def change(cat: Catalog, id_: int) -> None:
        nonlocal within
        within = True
        try:
            with cat.transaction():
                cat.execute("INSERT INTO a (v) VALUES ('x')")
        finally:
            within = False
            cat.execute("INSERT INTO a (id, v) VALUES (?, 'said')", (id_,))

    for step in itertools.count():
        left, id_ = itertools.count(), 1_000_000 - step

        def at(left=left, step=step) -> bool:
            return within and next(left) == step

        with Probe(path) as cat, ctrl_c_at(at, contextlib) as got:
            change(cat, id_)
        with Probe(path) as cat:
            said = cat.query("SELECT v FROM a WHERE id = ?", (id_,))
        assert said == [{"v": "said"}] and held_catalog() is None, got.pressed
        if not got.pressed:
            break
        assert got.stopped, got.pressed
    assert step > 10  # it has that many, so they were tried


def test_a_press_at_any_step_of_a_brief_wait_leaves_this_thread_as_patient_as_ever(path):
    """Left there, a catalog that is locked for a moment would be CATALOG_BUSY at once from then
    on."""

    def look() -> None:
        with catalog_module.brief_waits(0):
            pass

    for got in pressed_at_each_step(in_a_call(look)):
        with Probe(path) as cat:
            assert cat.one("PRAGMA busy_timeout") == {"timeout": 5000}, got.pressed


@dataclass(frozen=True)
class ARow:
    id: int
    v: str | None


def test_query_and_one_give_dicts_or_the_row_type_asked_for(path):
    with Probe(path) as cat:
        cat.execute("INSERT INTO a (id, v) VALUES (?, ?)", (1, "x"))
        cat.execute("INSERT INTO a (id, v) VALUES (?, ?)", (2, None))

        assert cat.query("SELECT id, v FROM a ORDER BY id") == [
            {"id": 1, "v": "x"},
            {"id": 2, "v": None},
        ]
        assert cat.query("SELECT id, v FROM a ORDER BY id", row=ARow) == [
            ARow(1, "x"),
            ARow(2, None),
        ]
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (1,)) == {"id": 1, "v": "x"}
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (2,), row=ARow) == ARow(2, None)
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (3,)) is None
        assert cat.one("SELECT id, v FROM a WHERE id = ?", (3,), row=ARow) is None


class Pair(NamedTuple):
    a: int
    b: str = "none"


@pytest.mark.parametrize(
    ("columns", "pair"),
    [("1 AS a, 'x' AS b", Pair(1, "x")), ("'x' AS b, 1 AS a", Pair(1, "x")), ("1 AS a", Pair(1))],
)
def test_a_row_is_a_plain_tuple_by_the_names_of_its_columns(path, columns, pair):
    """Whatever their order is: the one of its fields is only the quicker."""
    with Probe(path) as cat:
        assert cat.query(f"SELECT {columns}", row=Pair) == [pair]
        assert cat.one(f"SELECT {columns}", row=Pair) == pair
        assert cat.query(f"SELECT {columns} WHERE false", row=Pair) == []


def test_of_two_columns_with_one_name_a_row_has_the_first(path):
    with Probe(path) as cat:
        assert cat.query("SELECT 1 AS a, 2 AS a") == [{"a": 1}]


def test_execute_gives_the_rows_a_write_returns(path):
    with Probe(path) as cat:
        assert cat.execute("INSERT INTO a (v) VALUES ('x')") == []
        assert cat.execute("INSERT INTO a (v) VALUES (?) RETURNING id, v", ("y",)) == [
            {"id": 2, "v": "y"}
        ]
        changed = cat.execute("UPDATE a SET v = upper(v) RETURNING id, v", row=ARow)

    assert sorted(changed, key=lambda r: r.id) == [ARow(1, "X"), ARow(2, "Y")]


# -- no bound value in any error -------------------------------------------------------------


class Holder:
    """A value SQLite cannot bind, whose text holds the marker."""

    def __repr__(self) -> str:
        return f"Holder({MARKER})"

    __str__ = __repr__


class Strict(Catalog):
    NAME = "probe"
    MIGRATIONS = (
        *Probe.MIGRATIONS,
        "CREATE TABLE s (n INTEGER NOT NULL CHECK (n > 0), name TEXT UNIQUE) STRICT",
        "CREATE VIRTUAL TABLE f USING fts5(body)",
        "CREATE TABLE guarded (v TEXT); CREATE TRIGGER guard BEFORE INSERT ON guarded "
        "BEGIN SELECT RAISE(ABORT, 'refused: ' || NEW.v); END",
    )


# What each failing statement binding the marker raises. SQLite's own text quotes the marker in
# the last four (an FTS5 query, a JSON path, a trigger's RAISE, a value it cannot encode).
FAILING = {
    "a duplicate key": ("INSERT INTO a (id, v) VALUES (1, ?)", (MARKER,), "CATALOG_DUPLICATE"),
    "a unique column": ("INSERT INTO s (n, name) VALUES (1, ?)", (MARKER,), "CATALOG_DUPLICATE"),
    "a strict type": ("INSERT INTO s (n) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a check": ("INSERT INTO s (n, name) VALUES (-1, ?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a foreign key": ("INSERT INTO b (a_id) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "too many values": (
        "SELECT * FROM a WHERE v = ?",
        (MARKER, MARKER),
        "CATALOG_STATEMENT_FAILED",
    ),
    "no such table": ("SELECT * FROM nowhere WHERE v = ?", (MARKER,), "CATALOG_STATEMENT_FAILED"),
    "a value it cannot bind": (
        "INSERT INTO a (v) VALUES (?)",
        (Holder(),),
        "CATALOG_STATEMENT_FAILED",
    ),
    "an fts5 query": (
        "SELECT * FROM f WHERE f MATCH ?",
        (f"pw-{MARKER}",),
        "CATALOG_STATEMENT_FAILED",
    ),
    "a json path": ("SELECT json_extract('{}', ?)", (MARKER,), "CATALOG_STATEMENT_FAILED"),
    "a trigger's raise": ("INSERT INTO guarded (v) VALUES (?)", (MARKER,), "CATALOG_CONSTRAINT"),
    "a lone surrogate": (
        "INSERT INTO a (v) VALUES (?)",
        (f"{MARKER}\ud800",),
        "CATALOG_STATEMENT_FAILED",
    ),
}


def assert_no_marker(error: BaseException) -> None:
    """Neither the error nor anything chained to it quotes the marker."""
    seen: BaseException | None = error
    while seen is not None:
        text = "".join(traceback.format_exception_only(seen)) + repr(seen) + repr(seen.args)
        if isinstance(seen, HandlerError):
            text += f"{seen.message} {seen.hint}"
        assert MARKER not in text
        seen = seen.__cause__ or seen.__context__


@pytest.mark.parametrize("what", FAILING)
def test_a_failing_statement_quotes_no_bound_value(path, what):
    sql, args, code = FAILING[what]
    with Strict(path) as cat:
        cat.execute("INSERT INTO a (id, v) VALUES (1, 'x')")
        cat.execute("INSERT INTO s (n, name) VALUES (1, ?)", (MARKER,))
        cat.execute("INSERT INTO f (body) VALUES ('some text')")
        for attempt in (lambda: cat.execute(sql, args), lambda: cat.query(sql, args)):
            with pytest.raises(HandlerError) as caught:
                attempt()
            assert caught.value.code == code
            assert "probe.sqlite" in caught.value.message and caught.value.hint
            assert_no_marker(caught.value)
            assert_chained_to_nothing(caught.value)
        with pytest.raises(HandlerError) as caught, cat.transaction():
            cat.execute(sql, args)
        assert caught.value.code == code
        assert_no_marker(caught.value)


def test_a_busy_or_damaged_catalog_quotes_no_bound_value(path, quick_busy):
    with (
        Probe(path) as cat,
        holding_the_write_lock(path),
        pytest.raises(HandlerError) as caught,
    ):
        cat.execute("INSERT INTO a (v) VALUES (?)", (MARKER,))
    assert caught.value.code == "CATALOG_BUSY"
    assert_no_marker(caught.value)

    damage_first_table(path)
    with Probe(path) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT * FROM a WHERE v = ?", (MARKER,))
    assert caught.value.code == "CATALOG_CORRUPT"
    assert_no_marker(caught.value)


# -- read-only: personal as a tenant session reads it ------------------------------------------


def personal(read_only: bool = True) -> Tenant:
    root = home() / "tenants" / "personal"
    return Tenant(ReadOnlyPath(root) if read_only else root)


def test_a_read_only_catalog_reads_and_never_changes_the_file():
    with Probe.for_tenant(personal(read_only=False)) as cat:
        cat.execute("INSERT INTO a (v) VALUES ('kept')")
    path = personal().catalog_path("probe")
    before = path.read_bytes()

    # read-only comes with the path, however the catalog is made
    for made in (Probe.for_tenant(personal()), Probe(path), Probe(path.parent / path.name)):
        with made as cat:
            assert cat.query("SELECT v FROM a") == [{"v": "kept"}]
            with pytest.raises(HandlerError) as caught:
                cat.execute("INSERT INTO a (v) VALUES ('changed')")
        assert caught.value.code == "CATALOG_READ_ONLY"
        assert caught.value.category is ErrorCategory.PERMISSION and caught.value.hint
    assert path.read_bytes() == before


def test_a_read_only_catalog_is_never_made_nor_migrated():
    with pytest.raises(HandlerError) as missing:
        Probe.for_tenant(personal()).open()
    assert missing.value.code == "CATALOG_MISSING" and missing.value.hint
    assert not (personal().root / "catalogs").exists()

    class Older(Catalog):
        NAME = "probe"
        MIGRATIONS = Probe.MIGRATIONS[:1]

    with Older.for_tenant(personal(read_only=False)):
        pass
    path = personal().catalog_path("probe")
    before = path.read_bytes()
    with pytest.raises(HandlerError) as outdated:
        Probe.for_tenant(personal()).open()
    assert outdated.value.code == "CATALOG_OUTDATED"
    assert outdated.value.category is ErrorCategory.UNSUPPORTED
    assert "personal session" in outdated.value.hint
    assert path.read_bytes() == before
    assert user_version(path) == 1


def test_a_read_that_sqlite_cannot_recover_read_only_is_not_called_a_refused_write(monkeypatch):
    """SQLITE_READONLY_RECOVERY and its kin come from a read, not a write: they are
    CATALOG_UNAVAILABLE, never CATALOG_READ_ONLY."""
    with Probe.for_tenant(personal(read_only=False)):
        pass

    class Recovering(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("SELECT"):
                error = sqlite3.OperationalError("cannot recover")
                error.sqlite_errorcode = sqlite3.SQLITE_READONLY_RECOVERY
                error.sqlite_errorname = "SQLITE_READONLY_RECOVERY"
                raise error
            return super().execute(sql, *args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Recovering, **k))
    with Probe.for_tenant(personal()) as cat, pytest.raises(HandlerError) as caught:
        cat.query("SELECT v FROM a")
    assert caught.value.code == "CATALOG_UNAVAILABLE"
    assert "SQLITE_READONLY_RECOVERY" in caught.value.message


@pytest.mark.parametrize(
    ("path", "uri"),
    [
        (PureWindowsPath(r"\\host\share\toft\c.sqlite"), "file:////host/share/toft/c.sqlite"),
        (PureWindowsPath(r"C:\Users\a b\#1\c.sqlite"), "file:///C:/Users/a%20b/%231/c.sqlite"),
        (PurePosixPath("/home/ü/50%?/c.sqlite"), "file:///home/%C3%BC/50%25%3F/c.sqlite"),
    ],
    ids=["unc", "drive", "posix"],
)
def test_the_read_only_uri_reaches_every_kind_of_path(path, uri):
    assert read_only_uri(path) == f"{uri}?mode=ro"
    assert read_only_uri(path, immutable=True) == f"{uri}?mode=ro&immutable=1"


def test_a_read_only_catalog_opens_under_a_folder_with_odd_names():
    odd = home() / "a b" / "#1 50%" / "ü"
    with Probe(odd / "probe.sqlite") as cat:
        cat.execute("INSERT INTO a (v) VALUES ('kept')")
    with Probe(ReadOnlyPath(odd / "probe.sqlite")) as cat:
        assert cat.query("SELECT v FROM a") == [{"v": "kept"}]


@contextmanager
def held_whole(*paths: Path) -> Iterator[None]:
    """Each of these is locked for readers too, as a database viewer or a backup program does it."""
    with contextlib.ExitStack() as stack:
        for path in paths:
            con = stack.enter_context(closing(sqlite3.connect(path, isolation_level=None)))
            con.execute("PRAGMA locking_mode = EXCLUSIVE")
            con.execute("BEGIN EXCLUSIVE")
        yield


def test_a_look_that_waits_briefly_waits_once_for_all_the_catalogs_that_are_held(tmp_path):
    paths = [tmp_path / f"{n}.sqlite" for n in range(3)]
    for path in paths:
        with Probe(path):
            pass
    began = time.monotonic()
    with held_whole(*paths), catalog_module.brief_waits(100):
        for path in paths:
            with pytest.raises(HandlerError) as caught:
                Probe(path, read_only=True).open()
            assert caught.value.code == "CATALOG_BUSY"
        assert "after 0 ms" in caught.value.message
    assert time.monotonic() - began < catalog_module.BUSY_TIMEOUT_MS / 1000
    with catalog_module.brief_waits(100), Probe(paths[0], read_only=True) as cat:
        assert cat.one("PRAGMA busy_timeout") == {"timeout": 100}
    with Probe(paths[0]) as cat:  # and all others wait as ever
        assert cat.one("PRAGMA busy_timeout") == {"timeout": catalog_module.BUSY_TIMEOUT_MS}
