"""A trash, a restore and a scope's new name, each ended between the rename and the commit of its
rows (a process killed, a power cut): the next call finishes it, or it was never begun.

`cut` runs a call and gives a Dispatcher on TOFT_HOME as that process would have left it; `killed`
ends a real one."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, HandlerContext, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import moves, trash
from toft.storage.catalog import StorageCatalog
from toft.testing import (
    ENDED,
    act_before,
    folder_link,
    inline_session,
    killed_in_a_move,
    on_each_move,
)

from .conftest import DATASET, NOTES, as_, err, ok, on_windows

Cut = Callable[..., Dispatcher]


@pytest.fixture
def cut(d, monkeypatch) -> Iterator[Cut]:
    """`cut("storage.trash", scope="work")`: a Dispatcher on TOFT_HOME, from then on, as a process
    leaves it that is killed in that call, right before the commit (or the `rename`)."""
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as spare:
        opened = [spare]

        def run(operation: str, before: str = "commit", by: str = "", **params) -> Dispatcher:
            with killed_in_a_move(monkeypatch, before=before) as left:
                ok(as_(d, by, operation, **params) if by else d.dispatch(operation, **params))
            monkeypatch.setenv("TOFT_HOME", str(left))
            after = Dispatcher(TenantContext.at(left, "acme"), {}, NullRunStore())
            for spec in (STORAGE, ARTIFACTS, NOTES, DATASET):
                after.register(spec)
            opened.append(after)
            return after

        yield run
        for one in opened[1:]:
            one.close()


@pytest.fixture
def work(d, files) -> Path:
    """Scope work/q3 with raw/a.csv, and a lake `lk` with a table."""
    ok(d.dispatch("storage.create", scope="work/q3", purpose="Q3", classification="confidential"))
    (files / "work/q3/raw").mkdir()
    (files / "work/q3/raw/a.csv").write_bytes(b"12345")
    ok(d.dispatch("storage.create", scope="lk", kind="lake"))
    (files / "lk/orders/_delta_log").mkdir(parents=True)
    (files / "lk/orders/_delta_log/0.json").write_bytes(b"{}")
    return files / "work/q3"


def there(path: str = "") -> Path:
    return toft_home() / "tenants/acme/files" / path


def notes() -> list[str]:
    folder = toft_home() / "tenants/acme/temp/moves"
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def slots() -> list[str]:
    folder = toft_home() / "tenants/acme/temp/trash"
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def in_trash(d) -> list[tuple[str, str | None]]:
    return [(i["scope"], i["path"]) for i in ok(d.dispatch("storage.trash_list"))["trash"]]


def trash_id(d) -> str:
    (item,) = ok(d.dispatch("storage.trash_list"))["trash"]
    return item["trash_id"]


def listed(d) -> list[str]:
    return [s["name"] for s in ok(d.dispatch("storage.list"))["scopes"]]


# what goes to the trash: how it is trashed, by which module, and a file that is in it
WHAT = {
    "a file": ({"scope": "work/q3", "path": "raw/a.csv"}, "", "work/q3/raw/a.csv"),
    "a folder": ({"scope": "work/q3", "path": "raw"}, "", "work/q3/raw/a.csv"),
    "a scope": ({"scope": "work/q3"}, "", "work/q3/raw/a.csv"),
    "a table": ({"scope": "lk", "path": "orders"}, "dataset", "lk/orders/_delta_log/0.json"),
    "a lake": ({"scope": "lk"}, "", "lk/orders/_delta_log/0.json"),
}
each_thing = pytest.mark.parametrize(("args", "by", "file"), WHAT.values(), ids=WHAT.keys())


def restored(d, by: str, tid: str, **args):
    args["trash_id"] = tid
    return as_(d, by, "storage.restore", **args) if by else d.dispatch("storage.restore", **args)


# -- a trash ----------------------------------------------------------------------------------


@each_thing
def test_a_trash_that_was_cut_short_is_finished_and_comes_back(cut, work, args, by, file):
    held = there(file).read_bytes()
    after = cut("storage.trash", by=by, **args)
    assert not there(file).exists()
    assert in_trash(after) == [(args["scope"], args.get("path"))]
    assert (args["scope"] in listed(after)) is ("path" in args)
    assert notes() == [] or "path" not in args  # what is left there is of its artifact
    ok(restored(after, by, trash_id(after)))
    assert there(file).read_bytes() == held
    assert in_trash(after) == [] and slots() == []


@each_thing
def test_the_same_trash_again_says_that_it_is_gone(cut, work, args, by, file):
    after = cut("storage.trash", by=by, **args)
    again = as_(after, by, "storage.trash", **args) if by else after.dispatch(
        "storage.trash", **args
    )  # fmt: skip
    err(again, "FILE_NOT_FOUND" if "path" in args else "SCOPE_NOT_FOUND")
    assert in_trash(after) == [(args["scope"], args.get("path"))]


@each_thing
def test_a_trash_ended_before_the_rename_was_never_begun(cut, work, args, by, file):
    held = there(file).read_bytes()
    after = cut("storage.trash", before="rename", by=by, **args)
    assert notes() != []  # it was about to
    assert in_trash(after) == [] and args["scope"] in listed(after)
    assert there(file).read_bytes() == held and notes() == [] and slots() == []
    ok(as_(after, by, "storage.trash", **args) if by else after.dispatch("storage.trash", **args))
    assert in_trash(after) == [(args["scope"], args.get("path"))]


def test_what_is_finished_is_emptied_as_anything_in_the_trash(cut, work):
    after = cut("storage.trash", scope="work/q3")
    emptied = ok(after.dispatch("storage.gc", older_than="0s"))["emptied"]
    assert [i["scope"] for i in emptied] == ["work/q3"] and slots() == []


def test_a_scope_that_is_there_again_keeps_its_row(cut, work):
    """A backup's restore puts files/ back as it was, and leaves the trash as it is."""
    after = cut("storage.trash", scope="work/q3")
    there("work/q3").mkdir()
    assert "work/q3" in listed(after) and in_trash(after) == [("work/q3", None)]


# -- a restore --------------------------------------------------------------------------------


@each_thing
def test_a_restore_that_was_cut_short_is_finished(d, cut, work, args, by, file):
    held = there(file).read_bytes()
    tid = ok(as_(d, by, "storage.trash", **args) if by else d.dispatch("storage.trash", **args))[
        "trash_id"
    ]
    after = cut("storage.restore", by=by, trash_id=tid)
    assert in_trash(after) == [] and args["scope"] in listed(after)
    assert there(file).read_bytes() == held and slots() == []
    err(restored(after, by, tid), "TRASH_NOT_FOUND")
    assert there(file).read_bytes() == held


@each_thing
def test_a_restore_ended_before_the_rename_was_never_begun(d, cut, work, args, by, file):
    tid = ok(as_(d, by, "storage.trash", **args) if by else d.dispatch("storage.trash", **args))[
        "trash_id"
    ]
    after = cut("storage.restore", before="rename", by=by, trash_id=tid)
    assert in_trash(after) == [(args["scope"], args.get("path"))] and notes() == []
    assert not there(file).exists()
    ok(restored(after, by, tid))
    assert there(file).exists() and in_trash(after) == []


def test_a_restore_under_another_name_is_finished_under_it(d, cut, work):
    tid = ok(d.dispatch("storage.trash", scope="lk"))["trash_id"]
    ok(d.dispatch("storage.create", scope="other", kind="lake", alias="lk"))
    after = cut("storage.restore", trash_id=tid, as_="lk-2")
    toml = there("lk-2/lake.toml")  # which is written after the rename
    toml.write_text(toml.read_text(encoding="utf-8").replace("lk-2", "lk"), encoding="utf-8")
    (lake,) = (s for s in ok(after.dispatch("storage.list"))["scopes"] if s["name"] == "lk-2")
    assert lake["alias"] == "lk-2"  # as the restore chose it: its own was taken
    assert 'alias = "lk-2"' in toml.read_text(encoding="utf-8")
    assert in_trash(after) == [] and there("lk-2/orders/_delta_log/0.json").exists()
    assert ok(after.dispatch("storage.doctor"))["lake_toml_drift"] == []


def test_a_file_that_has_both_its_names_yet_is_back(d, cut, work, monkeypatch):
    """POSIX gives a file its new name before it takes the old one away."""
    tid = ok(d.dispatch("storage.trash", scope="work/q3", path="raw/a.csv"))["trash_id"]
    after = cut("storage.restore", trash_id=tid)
    slot = toft_home() / "tenants/acme/temp/trash" / tid
    slot.mkdir(exist_ok=True)
    os.link(there("work/q3/raw/a.csv"), slot / "data")
    assert in_trash(after) == [] and slots() == []
    assert there("work/q3/raw/a.csv").read_bytes() == b"12345"


@on_windows
def test_the_name_it_had_or_the_note_goes_once_it_is_let_go(d, cut, work, request, no_time):
    """The call that finishes the move does not wait for that, nor does any after it."""
    tid = ok(d.dispatch("storage.trash", scope="work/q3", path="raw/a.csv"))["trash_id"]
    after = cut("storage.restore", trash_id=tid)
    slot = toft_home() / "tenants/acme/temp/trash" / tid
    slot.mkdir(exist_ok=True)
    os.link(there("work/q3/raw/a.csv"), slot / "data")
    request.getfixturevalue("scanner")
    while slot.exists():
        assert in_trash(after) == [] and len(notes()) == 1
    assert in_trash(after) == [] and notes() == [] and no_time.waited == 0


OTHERS = {"its name": ("lk", None), "its alias": ("other", "lk"), "a name in it": ("lk/x", None)}


@pytest.mark.parametrize(("name", "alias"), OTHERS.values(), ids=OTHERS.keys())
def test_nothing_is_finished_into_what_another_scope_took(d, cut, work, name, alias):
    """An older toft may have run meanwhile, which finishes nothing."""
    tid = ok(d.dispatch("storage.trash", scope="lk"))["trash_id"]
    after = cut("storage.restore", trash_id=tid)
    taken_by_q3(name, alias)
    assert in_trash(after) == [("lk", None)] and notes() == []
    assert there("lk/orders/_delta_log/0.json").exists()
    assert [name] == listed(after)


def taken_by_q3(name: str, alias: str | None = None) -> None:
    with StorageCatalog(toft_home() / "tenants/acme/catalogs/storage.sqlite") as cat:
        cat.execute("UPDATE scopes SET name = ?, alias = ? WHERE name = 'work/q3'", (name, alias))


# -- a new name -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("scope", "args", "new"),
    [
        ("work/q3", {"new": "q4"}, "work/q4"),
        ("lk", {"new": "lake2"}, "lake2"),
        ("lk", {"under": "big"}, "big/lk"),
        ("work/q3", {"under": ""}, "q3"),
    ],
)
def test_a_rename_that_was_cut_short_is_finished(d, cut, work, scope, args, new):
    before = {s["name"]: s for s in ok(d.dispatch("storage.list"))["scopes"]}[scope]
    operation = "storage.move" if "under" in args else "storage.rename"
    after = cut(operation, scope=scope, **args)
    now = {s["name"]: s for s in ok(after.dispatch("storage.list"))["scopes"]}
    assert scope not in now and now[new]["id"] == before["id"]
    assert now[new]["alias"] == before["alias"]  # a lake's tables keep their names
    assert there(new).is_dir() and not there(scope).exists()
    err(after.dispatch(operation, scope=scope, **args), "SCOPE_NOT_FOUND")
    sweep(after)  # as the next command's session does
    ok(after.dispatch("storage.create", scope=scope))  # its old name is free


def test_a_project_s_too(d, cut, work):
    made = ok(d.dispatch("storage.create", scope="p", kind="project"))
    after = cut("storage.rename", scope="p", new="shop")
    (now,) = (s for s in ok(after.dispatch("storage.list"))["scopes"] if s["kind"] == "project")
    assert (now["name"], now["id"]) == ("shop", made["id"])
    assert (there("shop") / "pyproject.toml").exists() and not there("p").exists()
    found = ok(after.dispatch("storage.doctor"))
    assert found["project_gaps"] == [] == found["folders_missing"]


def test_a_rename_ended_before_it_was_made_was_never_begun(cut, work):
    after = cut("storage.rename", before="rename", scope="lk", new="lake2")
    assert "lk" in listed(after) and "lake2" not in listed(after) and notes() == []
    ok(after.dispatch("storage.rename", scope="lk", new="lake2"))
    assert there("lake2/orders/_delta_log/0.json").exists()


def test_a_note_that_another_toft_wrote_is_left_to_it(cut, work):
    after = cut("storage.rename", scope="work/q3", new="q4")
    (name,) = notes()
    note = toft_home() / "tenants/acme/temp/moves" / name
    note.write_text(json.dumps(json.loads(note.read_text("utf-8")) | {"schema": 2}), "utf-8")
    assert "work/q3" in listed(after) and notes() == [name]


def test_a_folder_that_came_to_the_new_name_is_not_the_scopes(cut, work):
    after = cut("storage.rename", before="rename", scope="lk", new="lake2")
    there("lake2").mkdir()
    there("lake2/mine.txt").write_bytes(b"mine")
    assert "lk" in listed(after) and "lake2" not in listed(after)
    assert there("lake2/mine.txt").read_bytes() == b"mine"
    assert there("lk/orders/_delta_log/0.json").exists() and notes() == []


def test_nor_is_a_rename_into_a_name_that_another_scope_took(cut, work):
    after = cut("storage.rename", scope="lk", new="lake2")
    taken_by_q3("lake2")
    assert listed(after) == ["lake2", "lk"] and notes() == []
    assert there("lake2/orders/_delta_log/0.json").exists()  # as it is, for the owner to see


def test_what_was_renamed_before_the_lock_was_taken_is_seen(d, home, work, monkeypatch):
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as other:
        for spec in (STORAGE, ARTIFACTS):
            other.register(spec)

        def take() -> None:
            ok(other.dispatch("storage.trash", scope="work/q3"))

        act_before(monkeypatch, StorageCatalog, "transaction", take)
        err(d.dispatch("storage.rename", scope="work/q3", new="q4"), "SCOPE_NOT_FOUND")
    assert in_trash(d) == [("work/q3", None)] and not work.parent.joinpath("q4").exists()


# -- who finishes it, and when ----------------------------------------------------------------


def test_a_move_under_way_in_another_process_is_left_alone(d, home, work, monkeypatch):
    """A read meanwhile waits a moment, says what was there before, and changes nothing."""
    monkeypatch.setattr(moves, "WAIT_MS", 50)
    said, seen = [], []

    def look() -> None:
        with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as other:
            other.register(STORAGE)
            said.append(in_trash(other))

    real = moves.Mover.make

    def making(self, *args) -> None:
        real(self, *args)
        seen.extend(notes())
        reader = threading.Thread(target=look)
        reader.start()
        reader.join(30)

    monkeypatch.setattr(moves.Mover, "make", making)
    tid = ok(d.dispatch("storage.trash", scope="work/q3"))["trash_id"]
    assert said == [[]] and len(seen) == 1 and notes() == []
    assert in_trash(d) == [("work/q3", None)]
    monkeypatch.setattr(moves.Mover, "make", real)
    ok(d.dispatch("storage.restore", trash_id=tid))


def test_what_moved_before_the_lock_was_taken_is_seen(d, home, work, monkeypatch):
    """Another program renames the scope after this trash looked at it, and before its lock."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as other:
        for spec in (STORAGE, ARTIFACTS):
            other.register(spec)

        def rename() -> None:
            ok(other.dispatch("storage.rename", scope="work/q3", new="q4"))

        act_before(monkeypatch, StorageCatalog, "transaction", rename)
        err(d.dispatch("storage.trash", scope="work/q3"), "SCOPE_NOT_FOUND")
    assert in_trash(d) == [] and "work/q4" in listed(d) and slots() == []
    assert (work.parent / "q4/raw/a.csv").exists() and notes() == []


def test_one_who_moves_next_finishes_it_first(d, cut, work, monkeypatch):
    """Its catalog was open already as the other process ended."""
    after = cut("storage.trash", scope="work/q3")
    with StorageCatalog(toft_home() / "tenants/acme/catalogs/storage.sqlite") as cat:
        tenant = TenantContext.at(toft_home(), "acme")
        with moves.moving(cat, tenant):
            assert [r.scope for r in cat.trash_items()] == ["work/q3"]
            assert cat.scope("work/q3") is None
    assert in_trash(after) == [("work/q3", None)]


@pytest.mark.parametrize("path", [None, "raw"])
def test_a_note_whose_rows_are_committed_writes_none_again(d, work, monkeypatch, path):
    """Its toft was ended before it took the note away: of a whole scope it is there until the
    artifact followed (`test_ended_in_a_wait.py`), of a path it goes."""
    kept = []
    monkeypatch.setattr(moves.Mover, "over", lambda self: kept.extend(notes()))
    tid = ok(d.dispatch("storage.trash", scope="work/q3", path=path))["trash_id"]
    for trashed in (True, False):
        assert len(kept) == 1 and notes() == kept
        assert (in_trash(d) == [("work/q3", path)]) is trashed
        assert ("work/q3" in listed(d)) is (path is not None or not trashed)
        assert notes() == ([] if path else [kept[0].replace(".json", ".done.json")])
        sweep(d)
        assert notes() == []
        kept.clear()
        if trashed:
            ok(d.dispatch("storage.restore", trash_id=tid))


def test_personal_read_from_a_tenant_is_left_as_it_is(home, monkeypatch, tmp_path):
    personal = TenantContext.at(home, "personal")
    with Dispatcher(personal, {}, NullRunStore()) as p:
        for spec in (STORAGE, ARTIFACTS):
            p.register(spec)
        ok(p.dispatch("storage.create", scope="own"))
        with killed_in_a_move(monkeypatch, before="commit") as left:
            ok(p.dispatch("storage.trash", scope="own"))
    monkeypatch.setenv("TOFT_HOME", str(left))
    folder = left / "tenants/personal/temp/moves"
    kept = os.listdir(folder)
    with StorageCatalog.for_tenant(TenantContext.at(left, "personal", read_only=True)) as cat:
        assert cat.scope("own") is not None and os.listdir(folder) == kept != []
    with StorageCatalog.for_tenant(TenantContext.at(left, "personal")) as cat:
        assert cat.scope("own") is None and [r.scope for r in cat.trash_items()] == ["own"]


# -- what it may not do -----------------------------------------------------------------------


def test_a_note_that_is_none_of_toft_stops_no_read(d, work, home, monkeypatch):
    ok(d.dispatch("storage.trash", scope="work/q3", path="raw/a.csv"))
    folder = home / "tenants/acme/temp/moves"
    names = {
        "01MAZMRM21KDB3QQJYAVY83DCQ.json": b"not json",
        "01MAZMRM21KDB3QQJYAVY83DCR.json": b"[]",
        "01MAZMRM21KDB3QQJYAVY83DCS.json": json.dumps({"schema": 99}).encode(),
        "01MAZMRM21KDB3QQJYAVY83DCT.json": json.dumps({"schema": 1, "what": "trash"}).encode(),
        "notes.txt": b"mine",
    }
    for name, data in names.items():
        (folder / name).write_bytes(data)
    monkeypatch.setattr(moves, "_settle_in", None)  # none of them is worth a lock
    assert in_trash(d) == [("work/q3", "raw/a.csv")] and "work/q3" in listed(d)
    assert sorted(names) == notes()


@pytest.mark.parametrize("name", ["moves", "trash"])
def test_a_link_in_temp_is_not_followed(cut, work, tmp_path, link_kind, name):
    after = cut("storage.trash", scope="work/q3")
    place = toft_home() / "tenants/acme/temp" / name
    outside = tmp_path / "outside"
    os.rename(place, outside)
    folder_link(place, outside, link_kind)
    before = sorted(str(p.relative_to(outside)) for p in outside.rglob("*"))
    assert "work/q3" in listed(after) and in_trash(after) == []  # the rows as they were
    assert sorted(str(p.relative_to(outside)) for p in outside.rglob("*")) == before


def test_a_catalog_that_is_locked_is_read_as_it_is(cut, work, monkeypatch):
    monkeypatch.setattr(moves, "WAIT_MS", 50)
    after = cut("storage.trash", scope="work/q3")
    path = toft_home() / "tenants/acme/catalogs/storage.sqlite"
    with StorageCatalog(path) as cat:
        locked, free = threading.Event(), threading.Event()

        def hold() -> None:
            with StorageCatalog(path) as holder, holder.transaction():
                locked.set()
                free.wait(30)

        holding = threading.Thread(target=hold)
        holding.start()
        locked.wait(30)
        try:
            assert in_trash(after) == [] and len(notes()) == 1
        finally:
            free.set()
            holding.join(30)
        assert cat.scope("work/q3") is not None
    assert in_trash(after) == [("work/q3", None)]


# -- a move that fails ------------------------------------------------------------------------


def commit_fails(monkeypatch) -> None:
    from toft.core import catalog

    real = catalog._Transaction._run

    def run(self, statement: str) -> None:
        if statement == "COMMIT" and self._catalog.NAME == "storage":
            monkeypatch.setattr(catalog._Transaction, "_run", real)
            raise self._catalog._unavailable(13, "SQLITE_FULL")
        real(self, statement)

    monkeypatch.setattr(catalog._Transaction, "_run", run)


@each_thing
def test_a_commit_that_fails_puts_it_back(d, work, args, by, file, monkeypatch):
    commit_fails(monkeypatch)
    res = as_(d, by, "storage.trash", **args) if by else d.dispatch("storage.trash", **args)
    err(res, "CATALOG_UNAVAILABLE")
    assert there(file).exists() and in_trash(d) == [] and args["scope"] in listed(d)
    assert notes() == [] and slots() == []


@on_windows
def test_it_is_put_back_though_a_scanner_holds_it(d, work, monkeypatch, scanner):
    commit_fails(monkeypatch)
    err(d.dispatch("storage.trash", scope="work/q3"), "CATALOG_UNAVAILABLE")
    assert there("work/q3/raw/a.csv").exists() and in_trash(d) == [] and notes() == []


def test_a_restore_and_a_rename_whose_commit_fails_are_put_back(d, work, monkeypatch):
    commit_fails(monkeypatch)
    err(d.dispatch("storage.rename", scope="lk", new="lake2"), "CATALOG_UNAVAILABLE")
    assert there("lk/orders").is_dir() and not there("lake2").exists() and "lk" in listed(d)
    for args in ({"scope": "work/q3", "path": "raw/a.csv"}, {"scope": "work/q3"}):
        tid = ok(d.dispatch("storage.trash", **args))["trash_id"]
        commit_fails(monkeypatch)
        err(d.dispatch("storage.restore", trash_id=tid), "CATALOG_UNAVAILABLE")
        assert in_trash(d) == [("work/q3", args.get("path"))] and slots() == [tid]
        assert notes() == []
        ok(d.dispatch("storage.restore", trash_id=tid))
    assert there("work/q3/raw/a.csv").read_bytes() == b"12345"


def test_what_is_refused_is_put_back_before_anybody_else_looks(d, work, monkeypatch):
    """Its folder has moved, and its note is there: who comes then would finish it."""
    tid = ok(d.dispatch("storage.trash", scope="lk"))["trash_id"]
    seen, late = [], moves.Mover.not_committed

    def refused(*_args) -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "NOT_NOW", "no lake.toml", "Try again.")

    def look_first(self) -> None:
        seen.append((in_trash(d), notes()))
        late(self)

    monkeypatch.setattr(trash, "write_lake_toml", refused)
    monkeypatch.setattr(moves.Mover, "not_committed", look_first)
    err(d.dispatch("storage.restore", trash_id=tid), "NOT_NOW")
    assert seen == [([("lk", None)], [])]
    assert in_trash(d) == [("lk", None)] and slots() == [tid] and not there("lk").exists()


def test_what_can_not_be_put_back_the_next_call_finishes(d, work, monkeypatch):
    real = os.rename

    def once(source, target) -> None:
        if Path(source).name == "data":
            raise PermissionError(13, "it is held open")
        real(source, target)

    with monkeypatch.context() as patched:
        commit_fails(patched)
        patched.setattr(os, "rename", once)
        e = err(d.dispatch("storage.trash", scope="work/q3"), "MOVE_STRANDED")
    assert "toft storage trash" in e.hint
    assert in_trash(d) == [("work/q3", None)] and "work/q3" not in listed(d)
    ok(d.dispatch("storage.restore", trash_id=trash_id(d)))
    assert there("work/q3/raw/a.csv").read_bytes() == b"12345"


# -- its artifact -----------------------------------------------------------------------------


def artifact(d, id_: str) -> tuple[str, str]:
    found = ok(d.dispatch("artifacts.get", id=id_))
    return found["name"], found["status"]


def sweep(d) -> None:
    ok(d.session_call("storage.temp_sweep", session=d.session_id, closing=False))


def test_the_next_session_brings_the_artifact_in_step(d, cut, work):
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    after = cut("storage.rename", scope="lk", new="lake2")
    sweep(after)
    assert artifact(after, ids["lk"]) == ("lake2", "active") and notes() == []
    assert ok(after.dispatch("artifacts.doctor"))["findings"] == []


def test_also_when_another_call_finished_the_move(d, cut, work):
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    after = cut("storage.trash", scope="lk")
    assert "lk" not in listed(after)
    assert artifact(after, ids["lk"]) == ("lk", "active") and len(notes()) == 1
    sweep(after)
    assert artifact(after, ids["lk"]) == ("lk", "archived") and notes() == []


@on_windows
def test_a_note_that_is_held_waits_for_the_next_session(d, cut, work, request, no_time):
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    after = cut("storage.trash", scope="lk")
    assert "lk" not in listed(after)
    request.getfixturevalue("scanner")  # which refuses to delete it once
    sweep(after)
    assert artifact(after, ids["lk"]) == ("lk", "archived") and len(notes()) == 1
    sweep(after)
    assert notes() == [] and no_time.waited == 0


def test_and_makes_it_active_again_after_a_restore(d, cut, work):
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    tid = ok(d.dispatch("storage.trash", scope="lk"))["trash_id"]
    assert artifact(d, ids["lk"]) == ("lk", "archived")
    after = cut("storage.restore", trash_id=tid, as_="lk-2")
    sweep(after)
    assert artifact(after, ids["lk"]) == ("lk-2", "active") and notes() == []


# a whole scope's moves: what is called, and the name and status that its artifact has then
WHOLE = {
    "rename": ("storage.rename", {"scope": "lk", "new": "lake2"}, ("lake2", "active")),
    "trash": ("storage.trash", {"scope": "lk"}, ("lk", "archived")),
    "restore": ("storage.restore", {"as_": "lk-2"}, ("lk-2", "active")),
}
each_whole = pytest.mark.parametrize(("operation", "args", "after"), WHOLE.values(), ids=WHOLE)


def stopped_before_its_artifact(d, monkeypatch, operation: str, args: dict[str, str]) -> None:
    """The rows are committed, and Ctrl-C is pressed before the artifact is asked to follow."""

    def pressed() -> None:
        raise KeyboardInterrupt

    if operation == "storage.restore":
        args = {**args, "trash_id": ok(d.dispatch("storage.trash", scope="lk"))["trash_id"]}
    act_before(monkeypatch, HandlerContext, "dispatch", pressed)
    with contextlib.suppress(KeyboardInterrupt):
        assert not d.dispatch(operation, **args).ok


@each_whole
def test_a_stop_after_the_commit_leaves_the_artifact_to_the_next_session(
    d, work, monkeypatch, operation, args, after
):
    """Its note went at the commit, and only `toft artifacts doctor --repair` mended it."""
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    stopped_before_its_artifact(d, monkeypatch, operation, args)
    assert artifact(d, ids["lk"]) != after
    assert listed(d) and len(notes()) == 1  # no look takes it away
    sweep(d)
    assert artifact(d, ids["lk"]) == after and notes() == []
    assert ok(d.dispatch("artifacts.doctor"))["findings"] == []


@each_whole
def test_what_was_done_to_it_since_is_what_its_artifact_says(
    d, work, monkeypatch, operation, args, after
):
    """The one that was stopped is caught up last, and is of what was once so."""
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    stopped_before_its_artifact(d, monkeypatch, operation, args)
    name, status = after
    if status == "archived":
        ok(d.dispatch("storage.restore", trash_id=trash_id(d), as_="last"))
    else:
        ok(d.dispatch("storage.rename", scope=name, new="last"))
    sweep(d)
    assert artifact(d, ids["lk"]) == ("last", "active") and notes() == []
    assert ok(d.dispatch("artifacts.doctor"))["findings"] == []


def test_the_session_it_was_stopped_in_brings_it_in_step_as_it_closes(create, monkeypatch):
    create("acme")
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="work").raise_for_error()
        id_ = s.dispatch("storage.show", scope="work").raise_for_error().report["id"]
        with monkeypatch.context() as patched:
            stopped_before_its_artifact(s, patched, "storage.rename", {"scope": "work", "new": "q"})
        assert s.dispatch("artifacts.get", id=id_).report["name"] == "work" and len(notes()) == 1
    assert notes() == []
    with inline_session("acme") as s:
        assert s.dispatch("artifacts.get", id=id_).report["name"] == "q"


def test_an_archived_tenant_s_artifacts_wait(d, cut, work):
    """Nothing changes there; the rows are finished, as each look needs them."""
    ids = {s["name"]: s["id"] for s in ok(d.dispatch("storage.list"))["scopes"]}
    after = cut("storage.trash", scope="lk")
    archived = replace(TenantContext.at(toft_home(), "acme"), archived=True)
    with Dispatcher(archived, {}, NullRunStore()) as old:
        for spec in (STORAGE, ARTIFACTS):
            old.register(spec)
        sweep(old)
        assert in_trash(old) == [("lk", None)] and len(notes()) == 1
    sweep(after)
    assert artifact(after, ids["lk"]) == ("lk", "archived") and notes() == []


# -- real processes ---------------------------------------------------------------------------

KILLED = """
import sys
from toft.core.tenant import TenantContext, toft_home
from toft.artifacts import MODULE as ARTIFACTS
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.testing import end_before_commit

operation, *rest = sys.argv[1:]
with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
    d.register(STORAGE)
    d.register(ARTIFACTS)
    end_before_commit()
    print(d.dispatch(operation, **dict(zip(rest[::2], rest[1::2]))).to_dict())
"""


def killed(operation: str, **params: str) -> None:
    rest = [text for one in params.items() for text in one]
    ran = subprocess.run(
        [sys.executable, "-c", KILLED, operation, *rest],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert ran.returncode == ENDED, ran.stdout + ran.stderr


def test_a_process_that_is_killed_leaves_nothing_half_done(d, work):
    killed("storage.trash", scope="work/q3", path="raw/a.csv")
    assert not there("work/q3/raw/a.csv").exists()
    assert in_trash(d) == [("work/q3", "raw/a.csv")]
    killed("storage.restore", trash_id=trash_id(d))
    assert in_trash(d) == [] and there("work/q3/raw/a.csv").read_bytes() == b"12345"
    killed("storage.rename", scope="work/q3", new="q4")
    assert "work/q4" in listed(d) and "work/q3" not in listed(d)
    killed("storage.trash", scope="lk")
    assert in_trash(d) == [("lk", None)] and "lk" not in listed(d)
    killed("storage.restore", trash_id=trash_id(d))
    assert in_trash(d) == [] and "lk" in listed(d)
    assert there("lk/orders/_delta_log/0.json").read_bytes() == b"{}"
    assert slots() == []


def test_the_note_is_on_the_disk_before_anything_moves(d, work, monkeypatch):
    """After a power cut too the next call can tell what was begun."""
    done: list[str] = []
    flush = os.fsync
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", lambda fd: (flush(fd), done.append("flushed"))[0])
        on_each_move(patched, lambda source, _: done.append(Path(source).name), calls=("rename",))
        ok(d.dispatch("storage.rename", scope="lk", new="lake2"))
    assert done[: done.index("lk") + 1] == ["flushed", "lk"]


def test_a_note_that_can_not_be_kept_stops_the_move(d, work, monkeypatch):
    def full(*_args, **_kwargs) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(moves, "write_atomic", full)
    assert not d.dispatch("storage.rename", scope="lk", new="lake2").ok
    assert there("lk/orders").is_dir() and not there("lake2").exists() and "lk" in listed(d)
    assert notes() == []


@on_windows
@pytest.mark.parametrize("operation", ["storage.rename", "storage.trash"])
def test_a_move_takes_its_own_note_away_though_a_scanner_looks_at_it(
    d, work, request, no_time, operation
):
    """Each new file is looked at, and nobody else is to find a note of what is over."""
    looked_at = request.getfixturevalue("scanner")
    ok(d.dispatch(operation, scope="lk", **({"new": "l2"} if "rename" in operation else {})))
    assert notes() == [] and no_time.waited > 0
    assert any(name == "unlink" and "moves" in Path(at).parts for name, at in looked_at)


@on_windows
@pytest.mark.parametrize("its_scope_is_there", [False, True])
def test_an_open_note_of_a_killed_move_holds_up_no_session(
    create, monkeypatch, no_time, its_scope_is_there
):
    """The move is finished, and the note goes once it is let go. `its_scope_is_there`: it is that
    of a scope whose artifact alone has yet to follow."""
    create("acme")
    with inline_session("acme") as s:
        s.dispatch("storage.create", scope="work").raise_for_error()
        with killed_in_a_move(monkeypatch, before="commit") as left:
            s.dispatch("storage.rename", scope="work", new="new").raise_for_error()
    monkeypatch.setenv("TOFT_HOME", str(left))
    folder = left / "tenants/acme/temp/moves"
    if its_scope_is_there:
        moves.settle(TenantContext.at(left, "acme"))
    (note,) = folder.iterdir()
    with note.open("rb"):
        with inline_session("acme") as s:
            assert s.dispatch("storage.show", scope="new").ok
        assert no_time.waited == 0
    with inline_session("acme") as s:
        assert list(folder.iterdir()) == []
        assert s.dispatch("artifacts.doctor").raise_for_error().report["findings"] == []
