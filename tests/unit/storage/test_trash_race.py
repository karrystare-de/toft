"""Two at the trash at once: a restore never writes over what came to its place meanwhile, whoever
put it there, and an emptying goes on past what another one took, and says what it deleted."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage.catalog import StorageCatalog
from toft.testing import act_before, on_each_move

from .conftest import as_, err, ok
from .test_restore import restore, slots, trash, work  # noqa: F401


@pytest.fixture
def other(home, d):
    """Another program at the same tenant."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as made:
        made.register(STORAGE)
        yield made


def between(monkeypatch, act) -> None:
    """Run `act` once as the next restore, or emptying, begins with its change."""
    act_before(monkeypatch, StorageCatalog, "transaction", act)


def data(home, trash_id: str) -> Path:
    return home / "tenants/acme/temp/trash" / trash_id / "data"


# -- two restores ------------------------------------------------------------------------------


def test_of_two_files_of_one_name_one_comes_back_and_the_other_stays(
    d, other, home, work, monkeypatch  # noqa: F811
):  # fmt: skip
    first = trash(d, path="raw/a.csv")
    (work / "raw/a.csv").write_bytes(b"second")
    second = trash(d, path="raw/a.csv")
    between(monkeypatch, lambda: ok(restore(other, second)))
    e = err(restore(d, first), "RESTORE_CONFLICT")
    assert "work/q3:raw/a.csv is taken again, by a file of 6 B" in e.message
    assert (work / "raw/a.csv").read_bytes() == b"second"
    assert data(home, first).read_bytes() == b"12345" and slots(home) == [first]
    ok(restore(d, first, as_="a-2.csv"))
    assert (work / "raw/a-2.csv").read_bytes() == b"12345"


def test_nor_does_one_under_another_name_write_over_it(d, other, home, work, monkeypatch):  # noqa: F811
    (work / "raw/b.csv").write_bytes(b"b")
    a, b = trash(d, path="raw/a.csv"), trash(d, path="raw/b.csv")
    between(monkeypatch, lambda: ok(restore(other, b, as_="c.csv")))
    err(restore(d, a, as_="c.csv"), "RESTORE_CONFLICT")
    assert (work / "raw/c.csv").read_bytes() == b"b" and slots(home) == [a]


def test_of_two_folders_of_one_name_one_comes_back(d, other, home, work, monkeypatch):  # noqa: F811
    first = trash(d, path="raw")
    (work / "raw").mkdir()  # an empty one, which the rename of a folder takes the place of on POSIX
    second = trash(d, path="raw")
    between(monkeypatch, lambda: ok(restore(other, second)))
    err(restore(d, first), "RESTORE_CONFLICT")
    assert os.listdir(work / "raw") == [] and (data(home, first) / "a.csv").exists()


def test_of_two_scopes_of_one_name_one_comes_back(d, other, home, files, work, monkeypatch):  # noqa: F811
    first = trash(d)
    ok(d.dispatch("storage.create", scope="work/q3"))
    second = trash(d)
    between(monkeypatch, lambda: ok(restore(other, second)))
    e = err(restore(d, first), "RESTORE_CONFLICT")
    assert "scope 'work/q3' is taken again, by a scope" in e.message
    assert os.listdir(files / "work/q3") == [] and (data(home, first) / "raw/a.csv").exists()


def test_of_two_tables_of_one_name_one_comes_back(d, other, home, files, monkeypatch):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ids = []
    for text in ("one", "two"):
        ok(d.dispatch("dataset.write", scope="erp", relative=f"orders/{text}.parquet"))
        ids.append(ok(as_(d, "dataset", "storage.trash", scope="erp", path="orders"))["trash_id"])
    first, second = ids
    between(monkeypatch, lambda: ok(as_(d, "dataset", "storage.restore", trash_id=second)))
    err(as_(d, "dataset", "storage.restore", trash_id=first), "RESTORE_CONFLICT")
    assert os.listdir(files / "erp/orders") == ["two.parquet"]
    assert os.listdir(data(home, first)) == ["one.parquet"]


def test_one_entry_restored_twice_at_once_comes_back_once(d, other, work, monkeypatch):  # noqa: F811
    tid = trash(d, path="raw/a.csv")
    between(monkeypatch, lambda: ok(restore(other, tid)))
    e = err(restore(d, tid), "TRASH_NOT_FOUND")
    assert (work / "raw/a.csv").read_bytes() == b"12345"
    assert e.message == err(restore(d, tid), "TRASH_NOT_FOUND").message  # as one that is gone


def test_a_scope_restored_twice_at_once_makes_no_empty_one_beside_it(
    d, other, files, work, monkeypatch  # noqa: F811
):  # fmt: skip
    tid = trash(d)
    between(monkeypatch, lambda: ok(restore(other, tid)))
    err(restore(d, tid, as_="q3-2"), "TRASH_NOT_FOUND")
    assert os.listdir(files / "work") == ["q3"] and (work / "raw/a.csv").exists()


def test_what_another_program_saves_at_the_last_moment_stays(d, home, work, monkeypatch):  # noqa: F811
    tid = trash(d, path="raw/a.csv")

    def save(_source: str, target: str) -> None:
        if target == "a.csv":
            (work / "raw/a.csv").write_bytes(b"new work")

    with monkeypatch.context() as last:
        on_each_move(last, save)
        e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert f"toft storage restore {tid} --as a-2.csv" in e.hint
    assert (work / "raw/a.csv").read_bytes() == b"new work"
    assert data(home, tid).read_bytes() == b"12345"
    ok(restore(d, tid, as_="a-2.csv"))


def test_a_folder_made_in_a_scopes_place_at_the_last_moment_stays(
    d, home, files, work, monkeypatch  # noqa: F811
):  # fmt: skip
    tid = trash(d)

    def make(_source: str, target: str) -> None:
        if target == "q3":
            (files / "work/q3").mkdir(parents=True)
            (files / "work/q3/new.txt").write_bytes(b"new work")

    with monkeypatch.context() as last:
        on_each_move(last, make)
        e = err(restore(d, tid), "RESTORE_CONFLICT")
    assert "scope 'work/q3' is taken again, by a folder" in e.message
    assert os.listdir(files / "work/q3") == ["new.txt"]
    assert (data(home, tid) / "raw/a.csv").exists()
    ok(restore(d, tid, as_="q3-2"))


# -- two emptyings -----------------------------------------------------------------------------


@pytest.fixture
def three(d, work) -> list[str]:  # noqa: F811
    for name in ("b", "c"):
        (work / f"raw/{name}.csv").write_bytes(b"123")
    return [trash(d, path=f"raw/{name}.csv") for name in "abc"]


@pytest.mark.parametrize("asked", ["all of them", "by their ids"])
def test_an_emptying_goes_on_past_what_another_one_took(d, other, home, three, monkeypatch, asked):
    only = {} if asked == "all of them" else {"only": tuple(three)}
    real, waiting = StorageCatalog.trash_items, [three[1]]

    def listed(cat):
        found = real(cat)
        if waiting:  # the call has begun, and has not come to the second entry
            ok(other.dispatch("storage.gc", older_than="0s", only=(waiting.pop(),)))
        return found

    with monkeypatch.context() as last:
        last.setattr(StorageCatalog, "trash_items", listed)
        done = d.dispatch("storage.gc", older_than="0s", **only)
    report = ok(done)
    assert [i["trash_id"] for i in report["emptied"]] == [three[0], three[2]]
    assert report["total_bytes"] == 8 and report["skipped"] == 1
    assert done.warnings == () and slots(home) == []


def test_an_emptying_that_can_not_take_one_entry_says_what_it_took(d, home, three, monkeypatch):
    def fail(source: str, _target: str) -> None:
        if source == three[1]:
            raise OSError(errno.EIO, "the disk gave up")

    with monkeypatch.context() as last:
        on_each_move(last, fail)
        done = d.dispatch("storage.gc", older_than="0s")
    assert [i["trash_id"] for i in ok(done)["emptied"]] == [three[0], three[2]]
    (warning,) = done.warnings
    assert warning.code == "TRASH_NOT_EMPTIED" and three[1] in warning.message
    assert slots(home) == [three[1]]
