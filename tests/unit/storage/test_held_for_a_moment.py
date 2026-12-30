"""A file that another program holds for a blink (a virus scanner, a sync program, an indexer looks
at each new one) stops no write, move or deletion of storage's: it is waited for. One that is truly
open says so after two seconds in all, however many of them a call meets."""

from __future__ import annotations

import contextvars
import errno
import os
import shutil

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import Status
from toft.core import scoped_paths
from toft.core.paths import one_wait
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import copying
from toft.storage.template import CONTEXT_MARK

from .conftest import err, ok, on_windows


@pytest.fixture
def work(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work/raw").mkdir()
    (files / "work/raw/a.csv").write_bytes(b"12345")
    return files / "work"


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
    """`look(path)` opens a file as a scanner does: others may read and write it, not move it
    (`moves`: they may, but put nothing over it). Gives what closes it."""
    import _winapi

    opened = []

    def hold(path, moves=False):
        share = 1 | 2 | (4 if moves else 0)  # FILE_SHARE_READ, _WRITE, and _DELETE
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
@pytest.mark.parametrize(
    "held",
    ["the old one", "one that toft marked", "the new one", "an old Windows, by who lets it move"],
)
def test_an_overwriting_copy_waits_with_the_old_file_in_its_place(
    d, home, work, look, no_time, tmp_path, monkeypatch, held
):
    """Toft may be ended while it waits: the scope has the old file then, and nobody finds it with
    a second name, which toft refuses to read."""
    (tmp_path / "in").mkdir()
    (tmp_path / "in/a.csv").write_bytes(b"new")
    old, merge, at_the_wait = work / "raw/a.csv", copying.merge, []
    if "marked" in held:  # a project's context package: any other such file stays as it is
        old.write_bytes(CONTEXT_MARK.encode())
        old.chmod(0o400)
    was = old.read_bytes()
    if "Windows" in held:
        monkeypatch.setattr(scoped_paths, "rename_over", never)
    links, link = [], os.link
    monkeypatch.setattr(os, "link", lambda *names: (links.append(names), link(*names)))

    def merging(staged, *rest, **kw):
        path = (staged / "a.csv").os_path_to_read() if held == "the new one" else old
        let_go = look(path, moves="move" in held)

        def then() -> None:
            at_the_wait.append((old.read_bytes(), old.stat().st_nlink))
            if len(at_the_wait) == 3:
                let_go()

        no_time.then = then
        return merge(staged, *rest, **kw)

    monkeypatch.setattr(copying, "merge", merging)
    params = {"scope": "work", "source": str(tmp_path / "in"), "path": "raw"}
    ok(d.dispatch("storage.copy_in", **params, if_exists="overwrite"))
    assert at_the_wait == [(was, 1)] * 3
    # not one name, or on some disks a whole copy, for each try where Windows can tell before
    assert len(links) == (4 if "Windows" in held else 1)
    assert old.read_bytes() == b"new" and old.stat().st_nlink == 1


def never(source, to) -> None:
    """`rename_over` on a Windows, or a disk, that has no such rename."""
    raise OSError(errno.EINVAL, "never", os.fspath(source), 87, os.fspath(to))


@on_windows
@pytest.mark.parametrize("mode", [0o600, 0o400])
def test_an_overwriting_copy_goes_over_an_open_file_that_may_be_deleted(
    d, work, look, no_time, tmp_path, mode
):
    """As an editor has one open (VS Code), or a table (polars): it reads on in what it opened. So
    it does with a copy of toft's own, which toft marked read-only."""
    (tmp_path / "in").mkdir()
    (tmp_path / "in/a.csv").write_bytes(b"new")
    old = work / "raw/a.csv"
    old.write_bytes(CONTEXT_MARK.encode())
    old.chmod(mode)
    look(old, moves=True)
    with open(scoped_paths.open_shared(old), "rb") as reads:
        params = {"scope": "work", "source": str(tmp_path / "in"), "path": "raw"}
        ok(d.dispatch("storage.copy_in", **params, if_exists="overwrite"))
        assert reads.read() == CONTEXT_MARK.encode()
    assert no_time.waited == 0
    assert old.read_bytes() == b"new" and old.stat().st_nlink == 1
    assert not list((d.tenant.temp / "scopes").rglob("*.csv"))


@on_windows
def test_a_copy_that_fails_goes_back_over_a_new_file_that_is_looked_at(
    d, work, look, no_time, tmp_path, monkeypatch
):
    """A scanner reads each new one, and lets others delete it. The old one keeps a name of its
    own elsewhere."""
    (tmp_path / "in").mkdir()
    for name in ("a.csv", "b.csv"):
        (tmp_path / "in" / name).write_bytes(b"new")
    os.link(work / "raw/a.csv", tmp_path / "other.csv")
    replace_ = copying._replace

    def fails_at_b(into, source) -> None:
        if into.name == "b.csv":
            look(work / "raw/a.csv", moves=True)
            raise OSError(errno.EIO, "the disk failed")
        replace_(into, source)

    monkeypatch.setattr(copying, "_replace", fails_at_b)
    params = {"scope": "work", "source": str(tmp_path / "in"), "path": "raw"}
    err(d.dispatch("storage.copy_in", **params, if_exists="overwrite"), "UNEXPECTED_ERROR")
    assert [p.name for p in (work / "raw").iterdir()] == ["a.csv"]
    assert (work / "raw/a.csv").samefile(tmp_path / "other.csv")
    assert (work / "raw/a.csv").read_bytes() == b"12345" and no_time.waited == 0


@on_windows
def test_an_overwriting_copy_onto_an_open_file_changes_nothing(d, work, look, no_time, tmp_path):
    (tmp_path / "in").mkdir()
    for name in ("0.csv", "a.csv"):
        (tmp_path / "in" / name).write_bytes(b"new")
    (work / "raw/0.csv").write_bytes(b"0")
    look(work / "raw/a.csv")
    params = {"scope": "work", "source": str(tmp_path / "in"), "path": "raw"}
    e = err(d.dispatch("storage.copy_in", **params, if_exists="overwrite"), "RESOURCE_BUSY")
    assert e.message == "raw/a.csv is open in another program"
    assert 1.9 < no_time.waited < 2.1
    assert {p.name: p.read_bytes() for p in (work / "raw").iterdir()} == {
        "0.csv": b"0", "a.csv": b"12345",
    }  # fmt: skip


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
@pytest.mark.parametrize("since", ["before", "between the two ways"])
def test_a_read_only_file_too(d, home, work, look, no_time, monkeypatch, since):
    """Git writes its objects read-only: Windows refuses their plain deletion, and toft has
    another way. A scanner may come before both, or between them."""
    (work / "raw/a.csv").chmod(0o400)
    id_ = ok(d.dispatch("storage.trash", scope="work"))["trash_id"]
    (held,) = (home / "tenants/acme/temp/trash" / id_).rglob("a.csv")
    if since == "before":
        no_time.then = look(held)
    else:
        plain = os.unlink

        def comes_then(path, **kw) -> None:
            try:
                plain(path, **kw)
            except PermissionError:
                no_time.then = look(path)
                raise

        monkeypatch.setattr(os, "unlink", comes_then)
    assert d.dispatch("storage.gc", older_than="0s").warnings == ()
    assert no_time.waited > 0 and not held.exists()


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
def test_a_call_waits_whatever_a_stopped_one_left(d, work, look, no_time):
    """A notebook keeps its last error, and with it the blocks that a Ctrl-C ended half way in."""
    kept = one_wait(0)

    def after_it() -> None:
        kept.__enter__()
        look(work / "raw/a.csv")
        err(d.dispatch("storage.trash", scope="work"), "RESOURCE_BUSY")

    contextvars.copy_context().run(after_it)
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
