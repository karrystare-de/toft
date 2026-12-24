"""Others go on working while a level is backed up: what they do is in the backup as it was at one
moment, or it is named."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from toft.core import level_copy
from toft.session import Session

from .conftest import back_up, level, ok, place, restore, session, tree, write


@pytest.fixture
def meanwhile(monkeypatch, secrets):
    """`meanwhile(act, before)` calls `act(session)` once, in another session, right before the
    file whose path ends in `before` is copied; the backup has no part in it."""
    done = []

    def begin(act, before: str) -> list[int]:
        real = level_copy.open_plain

        def open_plain(path):
            if not done and path.as_posix().endswith(before) and "/files/" in path.as_posix():
                done.append(1)
                with session(secrets=secrets) as other:
                    act(other)
            return real(path)

        monkeypatch.setattr(level_copy, "open_plain", open_plain)
        return done

    return begin


@pytest.fixture
def two(s) -> Session:
    for scope in ("alpha", "middle", "omega"):
        ok(s.dispatch("storage.create", scope=scope))
        write(f"files/{scope}/a.txt", scope.encode())
    return s


@pytest.mark.parametrize("scope", ["alpha", "omega"])
def test_a_scope_renamed_meanwhile_is_there_by_its_new_name(two, secrets, meanwhile, scope):
    new = {"alpha": "z-new", "omega": "a-new"}[scope]
    done = meanwhile(
        lambda o: ok(o.dispatch("storage.rename", scope=scope, new=new)), "middle/a.txt"
    )
    name = back_up(two)
    assert done and tree(place() / name / "files") == tree(level() / "files")
    ok(two.dispatch("storage.trash", scope=new))
    ok(restore(two, name))
    assert new in [row["name"] for row in ok(two.dispatch("storage.list"))["scopes"]]
    assert (level() / f"files/{new}/a.txt").read_bytes() == scope.encode()
    assert two.dispatch("storage.doctor").warnings == ()


def test_a_file_taken_out_of_the_trash_meanwhile_is_there(two, meanwhile):
    trashed = ok(two.dispatch("storage.trash", scope="alpha", path="a.txt"))["trash_id"]
    done = meanwhile(lambda o: ok(o.dispatch("storage.restore", trash_id=trashed)), "middle/a.txt")
    name = back_up(two)
    assert done and (place() / name / "files/alpha/a.txt").read_bytes() == b"alpha"


@pytest.mark.parametrize("before", ["alpha/a.txt", "omega/a.txt"])
def test_a_document_and_a_query_saved_meanwhile_are_there_and_listed(two, meanwhile, before):
    """The catalogs are read once more when a file moved: none is restored that no list shows."""

    def work(other) -> None:
        ok(other.dispatch("docs.new", title="Made meanwhile", text="the owner's text"))
        ok(other.dispatch("query.save", name="q1", sql="select 1 from dual", engine="oracle"))

    done = meanwhile(work, before)
    name = back_up(two)
    made = tree(level() / "files")
    assert done and tree(place() / name / "files") == made
    ok(restore(two, name))
    (doc,) = ok(two.dispatch("docs.list"))["documents"]
    assert doc["title"] == "Made meanwhile"
    assert [q["name"] for q in ok(two.dispatch("query.list"))["queries"]] == ["q1"]
    assert "the owner's text" in str(ok(two.dispatch("docs.show", doc="Made meanwhile")))
    assert two.dispatch("artifacts.doctor").warnings == ()


def test_a_real_table_overwritten_and_vacuumed_meanwhile_can_be_read(s, meanwhile):
    import deltalake

    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    rows = pa.table({"id": [1, 2, 3]})
    ok(s.dispatch("dataset.write", rows, table="sales.orders"))
    path = level() / "files/sales/orders"

    def overwrite(other) -> None:
        ok(other.dispatch("dataset.write", rows, table="sales.orders", mode="overwrite"))
        table = deltalake.DeltaTable(str(path))
        assert table.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)

    done = meanwhile(overwrite, ".parquet")
    name = back_up(s)
    copy = deltalake.DeltaTable(str(place() / name / "files/sales/orders"))
    assert done and copy.file_uris() and all(Path(uri).exists() for uri in copy.file_uris())
    ok(restore(s, name))
    assert s.dispatch("dataset.fetch_all", table="sales.orders").value.num_rows == 3
