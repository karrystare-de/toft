"""Runtime locks (`toft.runtimes.locks`): calls and open cursors share a runtime, a change
has it alone. They hold between threads of one process and between processes. The files are
`toft.core.locks.LockFolder`'s: the module never touches them itself."""

from __future__ import annotations

import errno
import gc
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from toft.core import locks as core_locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder
from toft.core.tenant import TenantContext
from toft.runtimes import locks

WAIT_S = 60  # how long a test waits on a real signal before it fails


def busy(call) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        call()
    assert caught.value.code == "RUNTIME_BUSY" and caught.value.hint
    return caught.value


def where_in(tmp_path: Path, name: str = "default") -> LockFolder:
    return LockFolder(tmp_path, locks.FOLDER, name)


def test_uses_share_and_a_change_waits_for_them(tmp_path):
    where = where_in(tmp_path)
    first = locks.for_use(where, wait_s=1)
    second = locks.for_use(where, wait_s=1)  # two calls at once share the runtime
    gate = locks.for_change(where, wait_s=0.2)  # no new call starts while a change waits
    e = busy(lambda: locks.for_use(where, wait_s=0.2))
    assert "being changed" in e.message and "busy_wait_s" in e.hint
    e = busy(gate.drain)
    assert "in use (2 calls or open cursors)" in e.message
    assert "a notebook or another toft command using runtime default" in e.hint
    gate.release()
    first.release()
    first.release()  # a second release does nothing
    assert not first.held and second.held
    with locks.for_change(where, wait_s=0.2) as gate:
        busy(gate.drain)
    second.release()
    with locks.for_change(where, wait_s=0.2) as gate:
        gate.drain()
    assert sorted(p.name for p in where.path.iterdir()) == ["change.lock"]  # use files went too


def test_a_runtime_is_in_use_by_a_call_and_by_a_job_that_a_session_left(tmp_path):
    where = where_in(tmp_path)
    assert not locks.in_use(where, locks.Jobs)
    assert locks.in_use(where, lambda: locks.Jobs(["R1"]))
    assert locks.in_use(where, lambda: locks.Jobs(unsure=["R1"]))
    with locks.for_use(where, wait_s=1):
        assert locks.in_use(where, locks.Jobs)
    assert not locks.in_use(where, locks.Jobs)


def test_a_change_waits_for_a_call_on_another_thread_to_end(tmp_path):
    where = where_in(tmp_path)
    held, waiting = threading.Event(), threading.Event()

    def call():
        with locks.for_use(where, wait_s=1):
            held.set()
            waiting.wait(WAIT_S)  # until the change says it waits

    def say(what: str) -> None:
        assert what.startswith("waiting for 1 call or open cursor")
        waiting.set()

    worker = threading.Thread(target=call)
    worker.start()
    assert held.wait(WAIT_S)
    with locks.for_change(where, wait_s=WAIT_S, say=say) as gate:
        gate.drain()  # waits for the call, then has the runtime alone
        assert waiting.is_set()
        busy(lambda: locks.for_use(where, wait_s=0.1))  # no call starts meanwhile
    worker.join(WAIT_S)


def test_a_change_waits_for_a_job_whose_main_is_gone(tmp_path):
    """Its main's lock went with the main, so only the jobs table knows of it."""
    where, left, said = where_in(tmp_path), ["R1", "R2"], []

    def say(what: str) -> None:
        said.append(what)
        left.clear()  # they ended

    with locks.for_change(where, wait_s=WAIT_S, say=say, left=lambda: locks.Jobs(left)) as gate:
        gate.drain()
    assert said == [
        f"waiting for 2 jobs whose sessions are gone using it to end (up to {WAIT_S:g} s)"
    ]
    with locks.for_change(where, wait_s=0.1, left=lambda: locks.Jobs(["R3"], ["R4"])) as gate:
        error = busy(gate.drain)
    assert "run R3" in error.message and "toft runs cancel R3" in error.hint
    assert "goes on by itself" in error.hint and "R4" not in str(error) + error.hint


def test_a_job_whose_main_is_killed_as_a_change_looks_is_seen(tmp_path):
    """The locks are looked at first: the job is there by the time its main's lock is gone."""
    killed = []

    class Dies(LockFolder):
        def held_uses(self) -> int:
            killed[:] = ["R1"]
            return 0

    here = where_in(tmp_path)
    where = Dies(here.temp, here.area, here.name)
    with locks.for_change(where, wait_s=0.1, left=lambda: locks.Jobs(killed)) as gate:
        assert not gate.free()
        assert "run R1" in busy(gate.drain).message


@pytest.mark.parametrize("runs", [["R1"], ["R1", "R2"]])
def test_a_job_that_may_be_over_is_said_to_be_so_with_what_frees_the_runtime(tmp_path, runs):
    """Its process number may be another program's by now, which this process can't look at."""
    said = []
    left = locks.Jobs(unsure=runs)
    where = where_in(tmp_path)
    with locks.for_change(where, wait_s=0.1, say=said.append, left=lambda: left) as gate:
        assert not gate.free()
        error = busy(gate.drain)
    assert "may still" in error.message and "can't be told" in error.hint
    assert all(f"toft runs cancel {run}" in error.hint for run in runs)
    assert "by itself" not in error.hint and "by themselves" not in error.hint
    assert len(said) == 1 and "may still run" in said[0]


def test_a_change_is_exclusive_across_threads(tmp_path):
    where = where_in(tmp_path)
    got = []
    with locks.for_change(where, wait_s=1):
        other = threading.Thread(target=lambda: got.append(_try(where)))
        other.start()
        other.join(WAIT_S)
    assert got == ["RUNTIME_BUSY"]


def _try(where: LockFolder) -> str:
    try:
        locks.for_change(where, wait_s=0.1).release()
    except HandlerError as exc:
        return exc.code
    return "taken"


def test_a_use_lock_is_released_once_even_when_dropped(tmp_path):
    where = where_in(tmp_path)
    use = locks.for_use(where, wait_s=1)
    path = use.path
    assert path.is_file() and path.name.startswith("use-")
    del use  # a cursor dropped without close: the lock goes with it
    gc.collect()
    assert not path.exists()
    with locks.for_change(where, wait_s=0.2) as gate:
        gate.drain()


def test_a_use_left_by_a_process_that_died_is_cleaned_up(tmp_path):
    where = where_in(tmp_path)
    where.path.mkdir(parents=True)
    (where.path / "use-01JDEAD.lock").write_bytes(b"")  # its holder is gone: nobody locks it
    with locks.for_change(where, wait_s=0.2) as gate:
        gate.drain()
    assert not (where.path / "use-01JDEAD.lock").exists()


def test_downgrade_keeps_the_runtime_held_for_the_call(tmp_path):
    where = where_in(tmp_path)
    gate = locks.for_change(where, wait_s=0.2)
    gate.drain()
    use = gate.downgrade()  # built it; now the call runs in it
    assert not gate.held and use.held
    other = locks.for_change(where, wait_s=0.2)  # a second change may wait its turn...
    busy(other.drain)  # ...but never changes it while the call runs
    other.release()
    use.release()


def test_lock_folder_is_the_runtimes_folder_in_the_tenants_temp(tmp_path):
    tenant = TenantContext("acme", tmp_path / "acme", None, False)
    where = locks.folder(tenant, "default")
    assert where == LockFolder(tenant.temp, "runtimes", "default")
    assert where.path == tmp_path / "acme" / "temp" / "runtimes" / "default"
    for bad in ("../x", "com0", "store"):  # never a path, a device or the package store
        with pytest.raises(HandlerError) as refused:
            locks.folder(tenant, bad)
        assert refused.value.code == "INVALID_NAME"
        assert refused.value.category == ErrorCategory.INVALID_INPUT
    for bad in ("../x", "com0"):  # the core refuses them too, whoever asks
        with pytest.raises(HandlerError) as refused:
            LockFolder(tenant.temp, "runtimes", bad)
        assert refused.value.code == "INVALID_NAME"
    # no tenant folder: nothing is made above the tenant's temp folder
    with pytest.raises(HandlerError) as caught:
        locks.for_use(where, wait_s=0.1)
    assert caught.value.code == "RUNTIME_LOCK_FAILED" and not (tmp_path / "acme").exists()
    (tmp_path / "acme").mkdir()
    locks.for_use(where, wait_s=1).release()  # temp/ made again (someone deleted it)...
    if os.name != "nt":  # ...private, like every tenant folder
        for made in (tenant.temp, where.path.parent, where.path):
            assert stat.S_IMODE(made.stat().st_mode) == 0o700


def test_a_lock_that_cannot_be_opened_says_why_with_the_home_folder_as_a_tilde(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    where = where_in(tmp_path / "temp")
    where.path.parent.mkdir(parents=True)
    where.path.write_bytes(b"")  # a file where the lock folder goes
    with pytest.raises(HandlerError) as caught:
        locks.for_use(where, wait_s=0.1)
    e = caught.value
    assert e.code == "RUNTIME_LOCK_FAILED" and e.category == ErrorCategory.RESOURCE
    shown = str(Path("~") / "temp" / "runtimes" / "default")
    assert shown in e.hint and str(tmp_path) not in e.hint + e.message


def _win(code: int) -> OSError:
    """A Windows error `code`, on any system."""
    return type("WinError", (FileNotFoundError,), {"winerror": code})(errno.ENOENT, "not found")


def test_a_lock_path_too_long_says_path_too_long(tmp_path, monkeypatch):
    def too_long(path):
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    monkeypatch.setattr(core_locks, "try_lock", too_long)
    with pytest.raises(HandlerError) as caught:
        locks.for_use(where_in(tmp_path), wait_s=0.1)
    assert caught.value.code == "PATH_TOO_LONG" and "TOFT_HOME" in caught.value.hint
    monkeypatch.undo()

    monkeypatch.setattr("toft.core.paths._takes_long_paths", lambda: False)

    def not_found(self):  # what Windows says making a deep folder while long paths are off
        raise _win(3)

    monkeypatch.setattr(LockFolder, "make", not_found)
    deep = where_in(tmp_path.joinpath(*["y" * 50] * 6))  # past 260 characters
    with pytest.raises(HandlerError) as caught:
        locks.for_change(deep, wait_s=0.1)
    assert caught.value.code == "PATH_TOO_LONG" and "LongPathsEnabled" in caught.value.hint
    short = where_in(tmp_path)  # a short path really missing: not that
    with pytest.raises(HandlerError) as caught:
        locks.for_change(short, wait_s=0.1)
    assert caught.value.code == "RUNTIME_LOCK_FAILED"


def test_waits_say_what_they_wait_for(tmp_path):
    where = where_in(tmp_path)
    said: list[str] = []
    use = locks.for_use(where, wait_s=1, say=said.append)
    assert said == []  # nothing held it: no wait, nothing said
    gate = locks.for_change(where, wait_s=0.2, say=said.append)
    busy(gate.drain)
    busy(gate.drain)  # said once per wait, not once per look
    assert said == ["waiting for 1 call or open cursor using it to end (up to 0.2 s)"]
    said.clear()
    busy(lambda: locks.for_use(where, wait_s=0.2, say=said.append))
    assert said == ["waiting for another command changing it (up to 0.2 s)"]
    gate.release()
    use.release()


def test_a_change_whose_wait_is_over_before_it_drains_still_says_what_holds_it(tmp_path):
    # the deadline runs from taking the gate: on a loaded runner the change's own setup can
    # use it all up before `drain` first looks, and the wait line must still come first
    where = where_in(tmp_path)
    said: list[str] = []
    use = locks.for_use(where, wait_s=1)
    gate = locks.for_change(where, wait_s=0, say=said.append)
    busy(gate.drain)
    busy(gate.drain)  # said once per wait, not once per look
    assert said == ["waiting for 1 call or open cursor using it to end (up to 0 s)"]
    gate.release()
    use.release()


def test_a_lock_whose_folder_is_removed_meanwhile_makes_it_again(tmp_path, monkeypatch):
    """Something may delete the lock folder between a lock making it and opening its file
    there (ticket 28's remove does): the lock makes it again instead of failing."""
    where = where_in(tmp_path, "dev")
    real = core_locks.try_lock
    gone = []

    def removed_first(path):
        if not gone:
            gone.append(path)
            shutil.rmtree(where.path)  # another process's remove, just then
        return real(path)

    monkeypatch.setattr(core_locks, "try_lock", removed_first)
    with locks.for_change(where, wait_s=1) as gate:
        gate.drain()
    assert gone and (where.path / "change.lock").is_file()


# -- across processes ---------------------------------------------------------------------------

HOLDER = """
import sys
from pathlib import Path
from toft.core.locks import LockFolder
from toft.runtimes import locks
where = LockFolder(Path(sys.argv[1]), "runtimes", sys.argv[2])
kind, ready = sys.argv[3], Path(sys.argv[4])
held = locks.for_use(where, wait_s=5) if kind == "use" else locks.for_change(where, wait_s=5)
ready.write_text("held", encoding="utf-8")
sys.stdin.read()
held.release()
"""


def start_holder(where: LockFolder, kind: str, ready: Path) -> subprocess.Popen:
    """Another process that holds a `kind` lock on the runtime at `where` until its stdin
    closes (or it is killed); returned once it holds it."""
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(where.temp), where.name, kind, str(ready)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + WAIT_S
    while not ready.exists():
        if proc.poll() is not None or time.monotonic() >= deadline:
            proc.kill()
            proc.wait(timeout=WAIT_S)
            raise AssertionError("the lock holder did not start")
        time.sleep(0.05)
    return proc


def kill(proc: subprocess.Popen) -> None:
    """The holder dies at once, without releasing anything (a crash, a killed kernel)."""
    proc.kill()
    proc.wait(timeout=WAIT_S)
    proc.stdin.close()


@contextmanager
def held_by_another_process(where: LockFolder, kind: str, ready: Path) -> Iterator[None]:
    """Another process holds a `kind` lock on the runtime at `where` until the block ends."""
    proc = start_holder(where, kind, ready)
    try:
        yield
    finally:
        proc.stdin.close()
        proc.wait(timeout=WAIT_S)
    assert proc.returncode == 0


def test_locks_hold_across_processes(tmp_path):
    where = where_in(tmp_path)
    with held_by_another_process(where, "use", tmp_path / "a"):  # a notebook runs a call
        with locks.for_change(where, wait_s=0.3) as gate:
            busy(gate.drain)
        locks.for_use(where, wait_s=1).release()  # calls share it across processes too
    with locks.for_change(where, wait_s=1) as gate:  # that call ended
        gate.drain()
    with held_by_another_process(where, "change", tmp_path / "b"):  # another process changes it
        busy(lambda: locks.for_use(where, wait_s=0.3))
        busy(lambda: locks.for_change(where, wait_s=0.3))
    locks.for_use(where, wait_s=1).release()


def test_a_killed_holder_frees_the_runtime(tmp_path):
    """The OS drops a killed process's locks: its change no longer blocks anyone, and the use
    file it leaves is cleaned up by the next change."""
    where = where_in(tmp_path)
    builder = start_holder(where, "change", tmp_path / "a")
    busy(lambda: locks.for_use(where, wait_s=0.2))
    kill(builder)
    locks.for_use(where, wait_s=5).release()  # free again, without waiting out busy_wait_s
    call = start_holder(where, "use", tmp_path / "b")
    kill(call)
    with locks.for_change(where, wait_s=5) as gate:
        gate.drain()
    assert sorted(p.name for p in where.path.iterdir()) == ["change.lock"]
