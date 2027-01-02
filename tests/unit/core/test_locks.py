"""OS file locks (`toft.core.locks`): storage holds each session's lock with them, and a
module keeps a folder of them in a tenant's temp folder (`LockFolder`: the runtimes module's
locks of each runtime)."""

from __future__ import annotations

import errno
import importlib
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.core import locks, paths
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder

from ..pressing import in_a_call, pressed_at_each_step


def test_a_second_handle_in_this_process_is_refused(tmp_path):
    """Two handles conflict even in one process, on one thread or two: Windows locks per
    handle, and POSIX `flock` per open file description (an fcntl lock would not)."""
    path = tmp_path / "a.lock"
    first = locks.try_lock(path)
    assert first is not None
    assert locks.try_lock(path) is None
    seen = []
    other = threading.Thread(target=lambda: seen.append(locks.try_lock(path)))
    other.start()
    other.join()
    assert seen == [None]
    locks.unlock(first)
    again = locks.try_lock(path)  # free at once once unlocked
    assert again is not None
    locks.unlock(again)


def test_a_lock_someone_holds_is_told_from_a_folder_that_locks_no_file(tmp_path, monkeypatch):
    path = tmp_path / "a.lock"
    first = locks.lock_or_say(path)
    assert first is not None and locks.lock_or_say(path) is None  # by the system's own refusal
    locks.unlock(first)

    def refused(*args: object) -> None:
        raise OSError(errno.ENOLCK, "No locks available")

    module, call = ("msvcrt", "locking") if sys.platform == "win32" else ("fcntl", "flock")
    monkeypatch.setattr(importlib.import_module(module), call, refused)
    with pytest.raises(locks.NoLocks) as said:
        locks.lock_or_say(path)
    assert said.value.errno == errno.ENOLCK
    assert locks.try_lock(path) is None


def test_a_press_as_a_lock_is_taken_gives_it_back(tmp_path):
    """Whoever shows what the press raised keeps it, as IPython does, and with it the open file."""
    folder, shown = LockFolder(tmp_path, "runtimes", "etl"), []

    def takes() -> None:
        gate = folder.take_gate()
        assert gate is not None
        locks.unlock(gate)

    def shows() -> None:
        try:
            in_a_call(takes)()
        except KeyboardInterrupt as stop:
            shown.append(stop)
            raise

    for got in pressed_at_each_step(shows):  # Windows frees it a moment after its handle closed
        free = locks.wait_for(lambda: not folder.gate_held() or None, wait_s=5)
        assert free, got.pressed


def test_drop_releases_the_lock_and_removes_its_file(tmp_path):
    path = tmp_path / "a.lock"
    fh = locks.try_lock(path)
    locks.drop(fh, path)
    assert not path.exists()
    fh = locks.try_lock(path)  # a new file, free
    assert fh is not None
    locks.drop(fh, path)


def test_wait_for_retries_until_the_lock_is_free_or_the_wait_ends(tmp_path):
    path = tmp_path / "a.lock"
    first = locks.try_lock(path)
    said: list[str] = []
    start = time.monotonic()
    got = locks.wait_for(lambda: locks.try_lock(path), wait_s=0.2, waiting=lambda: said.append("w"))
    assert got is None and time.monotonic() - start >= 0.2
    assert said == ["w"]  # said once, when it began to wait
    threading.Timer(0.2, locks.unlock, (first,)).start()  # another thread lets go meanwhile
    got = locks.wait_for(lambda: locks.try_lock(path), wait_s=10)
    assert got is not None
    locks.unlock(got)
    said.clear()
    got = locks.wait_for(lambda: locks.try_lock(path), wait_s=0, waiting=lambda: said.append("w"))
    assert got is not None and said == []  # free at once: no wait, nothing said
    locks.unlock(got)


def test_wait_for_says_what_it_waits_for_when_the_wait_is_over_at_the_first_try(tmp_path):
    # a slow first try (a loaded CI runner) can use up the whole wait: the person is still
    # told what held them up, before the caller refuses
    path = tmp_path / "a.lock"
    first = locks.try_lock(path)
    said: list[str] = []
    got = locks.wait_for(lambda: locks.try_lock(path), wait_s=0, waiting=lambda: said.append("w"))
    assert got is None and said == ["w"]
    locks.unlock(first)


def test_storage_uses_the_core_locks():
    from toft.storage import temp_locks

    assert temp_locks.try_lock is locks.try_lock and temp_locks.drop is locks.drop
    assert temp_locks.wait_for is locks.wait_for  # one poll loop for every lock wait


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows can't remove an open file")
@pytest.mark.parametrize("made_again", [True, False])
def test_a_lock_on_a_file_removed_meanwhile_is_no_lock(tmp_path, monkeypatch, made_again):
    """Between opening a lock file and locking it, another process may remove it (`drop`,
    a runtime's lock folder going) and another make it again: a lock on the old file locks
    nothing anyone else checks, so it is refused and the next try takes the new file."""
    import fcntl

    path = tmp_path / "a.lock"
    real = fcntl.flock

    def racing(fh, op):
        monkeypatch.setattr(fcntl, "flock", real)  # only the first lock races
        path.unlink()
        if made_again:
            path.touch()
        real(fh, op)

    monkeypatch.setattr(fcntl, "flock", racing)
    assert locks.try_lock(path) is None
    fh = locks.try_lock(path)
    assert fh is not None
    assert locks.try_lock(path) is None  # and it is a real lock
    locks.unlock(fh)


# takes and drops one lock over and over, as short-lived holders do; says each error it met
TAKER = """
import sys, time
from pathlib import Path
from toft.core import locks, paths

path, end, taken = Path(sys.argv[1]), time.monotonic() + 1.0, 0
while time.monotonic() < end:
    try:
        fh = locks.try_lock(path)
    except OSError as exc:
        print(type(exc).__name__)
        continue
    if fh is not None:
        taken += 1
        locks.drop(fh, path)
print("taken" if taken else "never taken")
"""


def test_a_lock_its_holder_is_removing_is_taken_or_held_never_an_error(tmp_path):
    """Three processes take and drop one lock: Windows refuses to open a file another
    process is removing just then (a PermissionError), which is the lock in use, no fault."""
    path = str(tmp_path / "a.lock")
    takers = [
        subprocess.Popen([sys.executable, "-c", TAKER, path], stdout=subprocess.PIPE, text=True)
        for _ in range(3)
    ]
    try:
        said = [taker.communicate(timeout=120)[0].split() for taker in takers]
    finally:
        for taker in takers:
            taker.kill()
            taker.wait()
    assert said == [["taken"]] * 3


@pytest.mark.parametrize("blocked", ["a folder", "a read-only file"])
def test_a_lock_that_can_never_be_opened_says_so_at_once(tmp_path, blocked):
    path = tmp_path / "a.lock"
    if blocked == "a folder":
        path.mkdir()
    elif sys.platform != "win32" and os.geteuid() == 0:
        pytest.skip("root opens a read-only file")
    else:
        path.touch()
        path.chmod(stat.S_IREAD)
    start = time.monotonic()
    with pytest.raises(OSError):
        locks.try_lock(path)
    assert time.monotonic() - start < paths.DENIED_S / 2
    if path.is_file():
        path.chmod(stat.S_IREAD | stat.S_IWRITE)  # for tmp_path's own removal


def test_a_lock_file_that_cannot_be_looked_at_is_not_trusted(tmp_path, monkeypatch):
    """Any OSError looking at the lock's path (a permission, its folder removed meanwhile),
    not only FileNotFoundError, means the lock can't be shown to be the file at the path: it
    counts as gone, and `try_lock` closes the handle and refuses it."""
    path = tmp_path / "a.lock"
    real = os.stat

    def refused(p, *args, **kwargs):
        if Path(p) == path:
            raise PermissionError(errno.EACCES, "denied")
        return real(p, *args, **kwargs)

    with open(path, "a+b") as fh:
        monkeypatch.setattr(locks.os, "stat", refused)
        assert locks._still_there(fh, path) is False
        monkeypatch.setattr(locks.os, "stat", real)
    if sys.platform != "win32":  # Windows can't remove an open file: it never looks
        monkeypatch.setattr(locks.os, "stat", refused)
        assert locks.try_lock(path) is None
        monkeypatch.setattr(locks.os, "stat", real)
        fh = locks.try_lock(path)  # the refused try held nothing
        assert fh is not None
        locks.unlock(fh)


# -- LockFolder: a module's folder of locks in a tenant's temp folder ----------------------------


def test_a_lock_folder_has_one_gate_and_many_uses(tmp_path):
    where = LockFolder(tmp_path / "temp", "area", "one")
    assert where.path == tmp_path / "temp" / "area" / "one"
    gate = where.take_gate()
    assert gate is not None and (where.path / "change.lock").is_file()
    assert where.take_gate() is None  # one holder at a time
    uses = [where.take_use() for _ in range(3)]  # many at once, each its own file
    assert all(u is not None for u in uses) and len({u[1] for u in uses}) == 3
    assert all(u[1].name.startswith("use-") for u in uses) and where.held_uses() == 3
    locks.unlock(uses[0][0])  # its holder let go without removing it (a process that died)
    assert where.held_uses() == 2 and not uses[0][1].exists()  # counted out, and removed
    for fh, path in uses[1:]:
        locks.drop(fh, path)
    locks.unlock(gate)
    again = where.take_gate()  # free once let go
    assert again is not None
    locks.unlock(again)


def test_a_use_can_be_named_and_the_held_ones_are_listed(tmp_path):
    where = LockFolder(tmp_path / "temp", "area", "one")
    assert where.uses() == []
    mine, gone = where.take_use("mine"), where.take_use("gone")
    assert mine is not None and gone is not None and mine[1].name == "use-mine.lock"
    assert where.uses() == ["gone", "mine"] and where.held_uses() == 2
    locks.unlock(gone[0])  # its process died
    assert where.uses() == ["mine"] and not gone[1].exists()
    locks.drop(*mine)
    with pytest.raises(HandlerError):
        where.take_use("../up")


def test_whether_a_gate_is_held_is_looked_at_with_nothing_made(tmp_path):
    folder = LockFolder(tmp_path / "temp", "runtimes", "dev")
    assert folder.gate_held() is False and not folder.temp.exists()
    folder.make()
    assert folder.gate_held() is False and list(folder.path.iterdir()) == []
    gate = folder.take_gate()
    assert folder.gate_held() is True
    locks.unlock(gate)
    assert folder.gate_held() is False
    locks.unlock(folder.take_gate())  # and the look kept none of it


def test_a_lock_folder_has_locks_of_other_names(tmp_path):
    where = LockFolder(tmp_path / "temp", "area", "one")
    first = where.take("write")
    assert first is not None and (where.path / "write.lock").is_file()
    assert where.take("write") is None
    gate, use = where.take_gate(), where.take_use()
    assert gate is not None and use is not None  # each lock is its own
    for fh, path in ((first, where.path / "write.lock"), (gate, where.path / locks.GATE), use):
        locks.drop(fh, path)
    assert where.remove() is None and not where.path.exists()


def test_a_lock_folder_takes_segments_never_paths(tmp_path):
    for area, name in (("area", "../x"), ("area", "com0"), ("a/b", "x"), ("", "x")):
        with pytest.raises(HandlerError) as refused:
            LockFolder(tmp_path, area, name)
        assert refused.value.code == "INVALID_NAME", (area, name)
        assert refused.value.category == ErrorCategory.INVALID_INPUT


def test_a_lock_folder_makes_what_is_missing_of_temp_privately_but_nothing_above(tmp_path):
    tenant = tmp_path / "acme"
    where = LockFolder(tenant / "temp", "area", "one")
    with pytest.raises(OSError):  # no tenant folder: an error, not a folder to make
        where.take_gate()
    assert not tenant.exists()
    tenant.mkdir()
    fh = where.take_gate()  # temp/ made again (someone deleted it), and the rest
    assert fh is not None
    locks.unlock(fh)
    if os.name != "nt":  # each private, like every tenant folder
        for made in (tenant / "temp", where.path.parent, where.path):
            assert stat.S_IMODE(made.stat().st_mode) == 0o700


def test_a_lock_folder_removed_meanwhile_is_made_again(tmp_path, monkeypatch):
    """Something may delete the folder between making it and opening a lock file there:
    the lock makes it again instead of failing, a few times at most."""
    where = LockFolder(tmp_path, "area", "one")
    real = locks.try_lock
    removed: list[Path] = []

    def removed_first(path):
        if len(removed) < locks.MAKE_TRIES - 1:
            removed.append(path)
            shutil.rmtree(where.path)  # another process's remove, just then
        return real(path)

    monkeypatch.setattr(locks, "try_lock", removed_first)
    fh = where.take_gate()
    assert fh is not None and len(removed) == locks.MAKE_TRIES - 1
    locks.unlock(fh)
    removed.clear()
    monkeypatch.setattr(locks, "MAKE_TRIES", 1)  # it gives up once its tries are spent

    def always_removed(path):
        shutil.rmtree(where.path)
        return real(path)

    monkeypatch.setattr(locks, "try_lock", always_removed)
    with pytest.raises(FileNotFoundError):
        where.take_gate()


def test_a_lock_folder_nobody_holds_is_removed(tmp_path):
    """`remove` deletes the folder once nobody holds a lock in it (a runtime removed: its
    lock folder goes), and says why one stays, never raising."""
    where = LockFolder(tmp_path, "area", "one")
    assert where.remove() is None  # none there: nothing to do
    fh, path = where.take_use()
    locks.unlock(fh)  # a use left by a process that died: nobody holds it
    assert where.remove() is None and not where.path.exists()
    fh, path = where.take_use()
    assert where.remove() == f"{path.name} is held by another process"
    assert where.remove(users="a call") == f"{path.name} is held by a call"  # the owner's words
    assert where.path.is_dir() and path.exists()
    locks.drop(fh, path)
    gate = where.take_gate()
    assert where.remove() == "another process holds its change lock"
    locks.unlock(gate)
    assert where.remove() is None and not where.path.exists()


def test_a_lock_folder_that_cannot_be_removed_says_why(tmp_path, monkeypatch):
    where = LockFolder(tmp_path, "area", "one")
    where.make()

    def refused(self):
        raise PermissionError(errno.EACCES, "in use")

    monkeypatch.setattr(Path, "rmdir", refused)
    assert where.remove() == (
        "it can't be deleted (PermissionError): another process has a file in it open"
    )
    monkeypatch.undo()
    monkeypatch.setattr(locks, "try_lock", lambda path: (_ for _ in ()).throw(OSError("bad")))
    assert where.remove() == "its locks can't be looked at (OSError)"


def test_the_lock_folders_of_an_area_are_listed_by_name(tmp_path):
    """`in_area`: the lock folders an area holds, for a module to delete those of things that
    are gone; a folder no lock folder could be named (not a segment) is never one."""
    tenant = SimpleNamespace(temp=tmp_path / "temp")  # a TenantContext's temp folder
    assert LockFolder.in_area(tenant, "area") == []
    for name in ("b", "a", "com0", "has space"):
        (tenant.temp / "area" / name).mkdir(parents=True)
    (tenant.temp / "area" / "file.txt").write_text("not a folder", encoding="utf-8")
    found = LockFolder.in_area(tenant, "area")
    assert [w.name for w in found] == ["a", "b"] and found[0] == LockFolder.of(tenant, "area", "a")
