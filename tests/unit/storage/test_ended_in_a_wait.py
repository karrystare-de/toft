"""Toft is ended by force (killed, the power goes) while it waits for a file that another program
holds: at each wait of each operation that moves, replaces or deletes. What was there is there, or
what was to come, and the next toft goes on from that with nothing for the doctor to find."""

from __future__ import annotations

import errno
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import copying

from .conftest import ok, on_windows

pytestmark = on_windows  # nowhere else does a program that has a file open stop these


@pytest.fixture
def outside(tmp_path) -> Path:
    """What is copied or moved in: one file that the scope has too, and a new one."""
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "a.csv").write_bytes(b"new a")
    (folder / "c.csv").write_bytes(b"new c")
    return folder


@pytest.fixture
def work(d, files) -> Path:
    for scope, kind in (("work", "folder"), ("lk", "lake")):
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
    for name in ("a", "b"):
        (files / "work/raw").mkdir(exist_ok=True)
        (files / f"work/raw/{name}.csv").write_bytes(f"old {name}".encode())
    return files / "work"


@pytest.fixture
def ended(d, home, scanner, no_time, tmp_path, monkeypatch) -> Iterator[Callable[..., Any]]:
    """`ended(operation, value, **params)`: a Dispatcher for each wait of that call, on a copy of
    TOFT_HOME (and of the tests' outside folder beside it) as a toft that is killed right then
    leaves them; by then nothing is held any more. A program lets go of each file after the first
    try. The call itself ends well."""

    def leave() -> None:
        at = tmp_path / f"killed-{len(left)}"
        unread = shutil.ignore_patterns("*.sqlite-shm", "*.lock")  # what a process has locked
        shutil.copytree(home, at / home.name, ignore=unread)
        shutil.copytree(tmp_path / "outside", at / "outside")
        left.append(at / home.name)

    left: list[Path] = []

    def run(operation: str, value: Any = None, **params: Any) -> Iterator[Dispatcher]:
        no_time.then = leave
        ok(d.dispatch(operation, value, **params))
        no_time.then = lambda: None
        scanner.gone = True
        assert left, "it waited for nothing"
        for at in left:
            monkeypatch.setenv("TOFT_HOME", str(at))
            with Dispatcher(TenantContext.at(at, "acme"), {}, NullRunStore()) as after:
                for spec in (STORAGE, ARTIFACTS):
                    after.register(spec)
                ok(after.session_call("storage.temp_sweep", session=after.session_id))
                yield after
                assert after.dispatch("storage.doctor").warnings == ()
                assert ok(after.dispatch("artifacts.doctor"))["findings"] == []
                assert list((at / "tenants/acme/temp").glob("moves/*.json")) == []

    yield run


def texts(d: Dispatcher) -> dict[str, bytes]:
    """Every file of the level's scopes and its trash, by its place."""
    level = d.tenant.files_root.parent
    return {
        path.relative_to(level).as_posix(): path.read_bytes()
        for folder in ("files", "temp/trash", "temp/scopes")
        for path in sorted((level / folder).rglob("*"))
        if path.suffix == ".csv" or path.name == "data" and path.is_file()
    }


@pytest.mark.parametrize(
    ("operation", "params", "trashed"),
    [
        ("storage.rename", {"scope": "work", "new": "work2"}, None),
        ("storage.rename", {"scope": "lk", "new": "lake2"}, None),
        ("storage.move", {"scope": "work", "under": "group"}, None),
        ("storage.trash", {"scope": "work"}, None),
        ("storage.trash", {"scope": "work", "path": "raw"}, None),
        ("storage.trash", {"scope": "work", "path": "raw/a.csv"}, None),
        ("storage.restore", {}, {"scope": "work"}),
        ("storage.restore", {}, {"scope": "lk"}),
        ("storage.restore", {}, {"scope": "work", "path": "raw/a.csv"}),
    ],
)
def test_what_moves_is_where_it_was_or_where_it_goes(d, work, outside, ended, operation, params,
                                                     trashed):  # fmt: skip
    if trashed:
        params = {"trash_id": ok(d.dispatch("storage.trash", **trashed))["trash_id"]}
    for after in ended(operation, **params):
        assert sorted(texts(after).values()) == [b"old a", b"old b"]


def test_what_is_emptied_is_in_the_trash_or_gone(d, work, outside, ended):
    for path in ("raw/a.csv", None):
        ok(d.dispatch("storage.trash", scope="work", path=path))
    for after in ended("storage.gc", older_than="0s"):
        there = [place for place in texts(after) if ".deleting/" not in place]
        assert len(there) == len(ok(after.dispatch("storage.trash_list"))["trash"])
        ok(after.dispatch("storage.gc", older_than="0s"))
        assert texts(after) == {}


@pytest.mark.parametrize("how", ["write_file", "copy_in", "copy_in of a file"])
def test_what_is_written_over_is_the_old_or_the_new(d, work, outside, ended, how):
    params: dict[str, Any] = {"scope": "work", "path": "raw", "source": str(outside)}
    if how == "write_file":
        params, value = {"scope": "work", "path": "raw/a.csv"}, b"new a"
    elif how != "copy_in":
        params |= {"source": str(outside / "a.csv"), "path": "raw/a.csv"}
    operation, value = f"storage.{how.split()[0]}", b"new a" if how == "write_file" else None
    for after in ended(operation, value, **params, if_exists="overwrite"):
        there = texts(after)
        assert there.pop("files/work/raw/a.csv") in (b"old a", b"new a")
        assert there.pop("files/work/raw/b.csv") == b"old b"
        assert there in ({}, {"files/work/raw/c.csv": b"new c"})


@pytest.mark.parametrize("disks", ["one disk", "two disks"])
def test_what_is_moved_in_is_outside_or_in_the_scope(d, work, outside, ended, monkeypatch, disks):
    if disks == "two disks":

        def elsewhere(source, dest) -> None:
            raise OSError(errno.EXDEV, "Invalid cross-device link")

        monkeypatch.setattr(copying, "rename", elsewhere)
    for after in ended("storage.copy_in", scope="work", source=str(outside), path="new",
                       mode="move"):  # fmt: skip
        beside = after.tenant.files_root.parents[2].with_name("outside")
        for name in ("a.csv", "c.csv"):
            places = [beside / name, after.tenant.files_root / "work/new" / name]
            there = [place.read_bytes() for place in places if place.exists()]
            assert there and set(there) == {f"new {name[0]}".encode()}
