"""A file that another program holds for a blink (a virus scanner, a sync program, an indexer looks
at each new one) stops no write, move or deletion of storage's: it is waited for. One that is truly
open says so after two seconds in all, however many of them a call meets."""

from __future__ import annotations

import errno
import os
import shutil
import sys
import time
from types import SimpleNamespace

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import Status
from toft.core import paths
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE

from .conftest import err, ok

on_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="only Windows refuses to move an open file"
)


@pytest.fixture
def work(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work/raw").mkdir()
    (files / "work/raw/a.csv").write_bytes(b"12345")
    return files / "work"


@pytest.fixture
def no_time(monkeypatch):
    """A clock that only a wait moves: how long toft waited for a file, and not one second of it
    is waited here. `no_time.then` is done at the first wait."""
    clock = SimpleNamespace(now=1000.0, waited=0.0, then=lambda: None)

    def sleep(seconds: float) -> None:
        clock.then()
        clock.now += seconds
        clock.waited += seconds

    own = {**vars(time), "monotonic": lambda: clock.now, "sleep": sleep}
    monkeypatch.setattr(paths, "time", SimpleNamespace(**own))
    return clock


@pytest.fixture
def scanner(monkeypatch, no_time):
    """Windows, while a scanner looks at each file once: the first time that a file or folder is
    moved, replaced or deleted it is refused, and the next time it goes. Gives what it refused."""
    looked_at: set[tuple[str, str]] = set()

    def once_refused(name: str) -> None:
        real = getattr(os, name)

        def act(path, *rest, **kw):
            key = (name, os.fspath(path))
            if key not in looked_at and os.path.lexists(path):
                looked_at.add(key)
                exc = PermissionError(errno.EACCES, "in use", os.fspath(path))
                exc.winerror = 32
                raise exc
            return real(path, *rest, **kw)

        monkeypatch.setattr(os, name, act)

    for name in ("rename", "replace", "unlink", "rmdir"):
        once_refused(name)
    return looked_at


@on_windows
def test_a_day_of_work_goes_on_while_each_file_is_looked_at_once(d, work, scanner, tmp_path):
    (tmp_path / "in").mkdir()
    for n in range(3):
        (tmp_path / f"in/{n}.csv").write_bytes(b"id\n1\n")
    done = [
        ("storage.create", {"scope": "lk", "kind": "lake"}),
        ("storage.mkdir", {"scope": "work", "path": "new"}),
        ("storage.copy_in", {"scope": "work", "source": str(tmp_path / "in"), "path": "in"}),
        ("storage.copy_in", {"scope": "work", "source": "work:in", "path": "again"}),
        ("storage.rename", {"scope": "work", "new": "work2"}),
        ("storage.move", {"scope": "work2", "under": "group"}),
        ("storage.trash", {"scope": "group/work2", "path": "in"}),
        ("storage.trash", {"scope": "lk"}),
    ]
    trashed = []
    for operation, params in done:
        result = d.dispatch(operation, **params)
        report = ok(result)
        assert result.warnings == (), (operation, result.warnings)
        if "trash_id" in report:
            trashed.append(report["trash_id"])
    for id_ in trashed:
        ok(d.dispatch("storage.restore", trash_id=id_))
    assert (work.parent / "group/work2/in/2.csv").read_bytes() == b"id\n1\n"
    ok(d.dispatch("storage.write_file", b"1", scope="group/work2", path="b.txt"))
    ok(d.dispatch("storage.write_file", b"2", scope="group/work2", path="b.txt",
                  if_exists="overwrite"))  # fmt: skip
    assert (work.parent / "group/work2/b.txt").read_bytes() == b"2"
    ok(d.dispatch("storage.trash", scope="group/work2"))
    emptied = d.dispatch("storage.gc", older_than="0s")
    assert len(ok(emptied)["emptied"]) == 1 and emptied.warnings == ()
    assert {name for name, _ in scanner} >= {"rename", "replace", "unlink", "rmdir"}


# -- a file that is really open -----------------------------------------------------------------


@pytest.fixture
def look():
    """`look(path)` opens a file as a scanner does: others may read and write it, not move it.
    Gives what closes it."""
    import _winapi

    opened = []

    def hold(path):
        share = 1 | 2  # FILE_SHARE_READ and FILE_SHARE_WRITE, and no FILE_SHARE_DELETE
        handle = _winapi.CreateFile(
            str(path), _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0
        )
        opened.append(handle)

        def close() -> None:
            if handle in opened:
                opened.remove(handle)
                _winapi.CloseHandle(handle)

        return close

    yield hold
    for handle in opened:
        _winapi.CloseHandle(handle)


@on_windows
@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("storage.rename", {"scope": "work", "new": "work2"}),
        ("storage.trash", {"scope": "work"}),
        ("storage.trash", {"scope": "work", "path": "raw"}),
        ("storage.trash", {"scope": "work", "path": "raw/a.csv"}),
        ("storage.write_file", {"scope": "work", "path": "raw/a.csv", "if_exists": "overwrite"}),
    ],
)
def test_what_is_held_for_a_moment_is_waited_for(d, work, look, no_time, operation, params):
    no_time.then = look(work / "raw/a.csv")
    value = b"new" if operation == "storage.write_file" else None
    ok(d.dispatch(operation, value, **params))
    assert no_time.waited > 0
    if value:
        assert (work / "raw/a.csv").read_bytes() == value


@on_windows
def test_so_is_what_comes_back_from_the_trash_and_what_is_emptied(d, home, work, look, no_time):
    slots = home / "tenants/acme/temp/trash"
    for path in (None, "raw"):
        id_ = ok(d.dispatch("storage.trash", scope="work", path=path))["trash_id"]
        (held,) = (slots / id_).rglob("a.csv")
        no_time.then, no_time.waited = look(held), 0
        ok(d.dispatch("storage.restore", trash_id=id_))
        assert no_time.waited > 0 and (work / "raw/a.csv").read_bytes() == b"12345"
    id_ = ok(d.dispatch("storage.trash", scope="work"))["trash_id"]
    (held,) = (slots / id_).rglob("a.csv")
    no_time.then, no_time.waited = look(held), 0
    result = d.dispatch("storage.gc", older_than="0s")
    assert [e["trash_id"] for e in ok(result)["emptied"]] == [id_] and result.warnings == ()
    assert no_time.waited > 0 and not (slots / f"{id_}.deleting").exists()


@on_windows
def test_what_is_truly_open_is_said_after_two_seconds(d, home, work, look, no_time):
    look(work / "raw/a.csv")
    e = err(d.dispatch("storage.rename", scope="work", new="work2"), "RESOURCE_BUSY")
    assert "nothing was changed" in e.hint
    assert 1.9 < no_time.waited < 2.1
    assert (work / "raw/a.csv").exists() and not (work.parent / "work2").exists()


@on_windows
def test_a_call_that_meets_many_open_files_waits_once(d, home, work, look, no_time):
    """gc goes on past each: two seconds in all, not two for each."""
    for n in range(30):
        (work / f"raw/{n}.csv").write_bytes(b"1")
        ok(d.dispatch("storage.trash", scope="work", path=f"raw/{n}.csv"))
    slots = home / "tenants/acme/temp/trash"
    for held in slots.rglob("data"):
        look(held)
    no_time.waited = 0
    result = d.dispatch("storage.gc", older_than="0s")
    assert result.status is Status.SUCCESS and len(result.warnings) == 30
    assert 1.9 < no_time.waited < 2.1
    look(work / "raw/a.csv")  # the next call has two seconds of its own
    no_time.waited = 0
    err(d.dispatch("storage.trash", scope="work"), "RESOURCE_BUSY")
    assert 1.9 < no_time.waited < 2.1


@on_windows
@pytest.mark.parametrize("shut", ["read-only", "folder"])
def test_what_no_wait_changes_is_told_at_once(d, work, no_time, shut):
    """Windows says "access denied" of these too, as of a file that is open."""
    place = work / "raw/a.csv"
    if shut == "read-only":
        place.chmod(0o400)
    else:
        place.unlink()
        place.mkdir()
    params = {"scope": "work", "path": "raw/a.csv", "if_exists": "overwrite"}
    result = d.dispatch("storage.write_file", b"1", **params)
    assert result.status is Status.FAILED and no_time.waited == 0
    if shut == "read-only":
        place.chmod(0o600)


@on_windows
def test_a_process_that_is_killed_while_it_waits_began_nothing(
    d, home, work, look, no_time, tmp_path, monkeypatch
):
    """Its note and its rows are written by then, and nothing has moved (`toft.storage.moves`)."""
    let_go, left = look(work / "raw/a.csv"), tmp_path / "left"

    def kill() -> None:
        if not left.exists():  # what a process has locked nobody can copy
            shutil.copytree(home, left, ignore=shutil.ignore_patterns("*.sqlite-shm", "*.lock"))
        let_go()

    no_time.then = kill
    ok(d.dispatch("storage.trash", scope="work"))
    monkeypatch.setenv("TOFT_HOME", str(left))
    with Dispatcher(TenantContext.at(left, "acme"), {}, NullRunStore()) as after:
        for spec in (STORAGE, ARTIFACTS):
            after.register(spec)
        assert [s["name"] for s in ok(after.dispatch("storage.list"))["scopes"]] == ["work"]
        assert ok(after.dispatch("storage.trash_list"))["trash"] == []
        assert (left / "tenants/acme/files/work/raw/a.csv").read_bytes() == b"12345"
        assert os.listdir(left / "tenants/acme/temp/moves") == []
        ok(after.dispatch("storage.trash", scope="work"))
