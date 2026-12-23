"""Lake tables whose files were changed outside toft, or that another program keeps: each
operation that reads them says what is wrong, for its own cause, and nothing of the file."""

from __future__ import annotations

from pathlib import Path

import pytest

import toft_dataset
from toft.core.errors import ErrorCategory
from toft.session import Session
from toft.testing import inline_session, ok, tenant_cli

from .conftest import error, lake_folder, orders, write

FETCHES = ["fetch_one", "fetch_all", "fetch_many"]


def files(s: Session, table: str = "t") -> list[Path]:
    """The table's data files, the oldest first."""
    found = (lake_folder(s) / table).rglob("*.parquet")
    kept = [path for path in found if "_delta_log" not in path.parts]
    return sorted(kept, key=lambda path: path.stat().st_mtime_ns)


@pytest.fixture
def lost(s: Session) -> Session:
    """`s` with sales.t of two versions, the only file of the first one deleted."""
    ok(write(s, "sales.t", orders(2)))
    ok(write(s, "sales.t", orders(3)))
    files(s)[0].unlink()
    return s


@pytest.mark.parametrize("verb", FETCHES)
@pytest.mark.parametrize(("table", "version"), [("sales.t", 1), ("sales.t@1", 1), ("sales.t@0", 0)])
def test_a_fetch_of_a_table_whose_file_is_gone_says_so(lost, verb, table, version):
    e = error(lost.dispatch(f"dataset.{verb}", table=table))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == f"1 data file of sales.t (version {version}) is missing"
    assert "backup" in e.hint and "toft dataset history sales.t" in e.hint


@pytest.mark.parametrize("verb", ["fetch-one", "fetch-all", "fetch-many"])
def test_the_cli_says_so_too(capsys, monkeypatch, verb):
    cli = tenant_cli(capsys, monkeypatch, toft_dataset.MODULE)
    assert cli("storage", "create", "work/sales", "--kind", "lake")[0] == 0
    with inline_session("acme", modules=(toft_dataset.MODULE,)) as s:
        ok(write(s, "sales.t", orders(2)))
        ok(write(s, "sales.t", orders(3)))
        files(s)[0].unlink()
    for table, version in (("sales.t", 1), ("sales.t@0", 0)):
        code, out, err = cli("dataset", verb, table)
        assert code == 1 and f"1 data file of sales.t (version {version}) is missing" in out + err
        assert "TABLE_UNREADABLE" in out + err and "UNEXPECTED_ERROR" not in out + err
