"""Reading a file outside toft (outside=): copied into the call's temp scope by main, read
there by the runtime, classified internal; and the paths outside= may not name."""

from __future__ import annotations

import sys
from pathlib import Path

import pyarrow as pa
import pytest

from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home

from .files_helpers import as_json, error, explain, ok, put, put_parquet


def temp_files(name: str) -> list[Path]:
    """Every file called `name` in the tenant's temp folders (staged copies)."""
    return list((toft_home() / "tenants" / "t" / "temp").rglob(name))


def copies(s) -> list[dict]:
    """The storage.copy_in runs, with the run each was a child of."""
    runs = ok(s.dispatch("runs.list", operation="storage.copy_in", all=True)).report["runs"]
    return [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]


def test_outside_staged_into_temp_and_classified_internal(s, tmp_path):
    source = tmp_path / "drop" / "orders.csv"
    source.parent.mkdir()
    source.write_bytes(b"id,amount\n001,1.50\n002,2\n")
    res = ok(s.dispatch("files.fetch_all", outside=str(source)))
    assert res.value.column("id").to_pylist() == ["001", "002"]
    assert res.classification == "internal"
    assert res.report["inputs"] == [{"outside": "orders.csv", "bytes": source.stat().st_size}]
    (warning,) = res.warnings
    assert warning.code == "READ_FROM_OUTSIDE"
    assert "classified internal" in warning.message
    assert "toft storage copy-in SCOPE PATH" in warning.hint
    assert source.read_bytes() == b"id,amount\n001,1.50\n002,2\n"  # the original is untouched
    # main copied it in with storage.copy_in, a child of the call, and the runtime read the copy
    (copy,) = copies(s)
    assert (copy["parent_run_id"], copy["status"]) == (res.run_id, "success")


def test_outside_not_copied_on_explain(s, tmp_path):
    source = tmp_path / "orders.csv"
    source.write_text("id\n1\n", encoding="utf-8")
    planned = ok(explain(s, outside=str(source)))
    assert planned.report["operation"] == "files.fetch_all"
    assert temp_files("orders.csv") == [] and copies(s) == []


def test_other_tenant_path_refused(s):
    other = toft_home() / "tenants" / "other" / "files" / "raw" / "a.csv"
    other.parent.mkdir(parents=True)
    other.write_text("id\n1\n", encoding="utf-8")
    assert error(s.dispatch("files.fetch_all", outside=str(other))).code == "OTHER_TENANT_PATH"
    assert error(explain(s, outside=str(other))).code == "OTHER_TENANT_PATH"
    assert copies(s) == []


def test_outside_may_not_name_this_tenant_s_scopes_or_toft_s_state(s):
    """Anywhere in TOFT_HOME that is not another tenant's (this tenant's scopes, its
    catalogs, tenants.sqlite) is INSIDE_TOFT_HOME, refused as the Dispatcher binds the path,
    before any plan: a scope's file is read by scope and name."""
    own = toft_home() / "tenants" / "t"
    inside = own / "files" / "raw" / "a.csv"
    inside.write_text("id\n1\n", encoding="utf-8")
    state = str(next((own / "catalogs").glob("*.sqlite")))
    for path in (str(inside), state, str(toft_home() / "tenants.sqlite")):
        for res in (
            s.dispatch("files.fetch_all", outside=path, format="csv"),
            explain(s, outside=path, format="csv"),
        ):
            e = error(res)
            assert (e.code, e.category) == ("INSIDE_TOFT_HOME", ErrorCategory.PERMISSION), path
    assert copies(s) == []


def test_outside_folder_is_refused(s, tmp_path):
    (tmp_path / "drop").mkdir()
    for res in (
        s.dispatch("files.fetch_all", outside=str(tmp_path / "drop"), format="csv"),
        explain(s, outside=str(tmp_path / "drop"), format="csv"),
        s.dispatch("files.fetch_all", outside=str(tmp_path / "drop")),  # before its format
    ):
        e = error(res)
        assert e.code == "OUTSIDE_NOT_A_FILE" and "copy-in" in e.hint


def test_outside_format_is_checked_before_copying(s, tmp_path):
    """What the format needs is checked before anything is copied: an XML file's records, a
    file's format, an Excel 97-2003 workbook."""
    source = tmp_path / "feed.xml"
    source.write_bytes(b"<a/>")
    e = error(s.dispatch("files.fetch_all", outside=str(source)))
    assert e.code == "INVALID_PARAMS" and "records" in e.message
    source = tmp_path / "old.xls"
    source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert error(s.dispatch("files.fetch_all", outside=str(source))).code == "XLS_NOT_SUPPORTED"
    source = tmp_path / "notes.txt"
    source.write_text("x", encoding="utf-8")
    assert error(s.dispatch("files.fetch_all", outside=str(source))).code == "FORMAT_REQUIRED"
    assert copies(s) == []


def test_outside_without_an_extension_reads_with_format(s, tmp_path):
    (tmp_path / "export").write_bytes(b"id\n1\n")
    e = error(s.dispatch("files.fetch_all", outside=str(tmp_path / "export")))
    assert e.code == "FORMAT_REQUIRED" and "format='csv'" in e.hint
    res = ok(s.dispatch("files.fetch_all", outside=str(tmp_path / "export"), format="csv"))
    assert res.value.num_rows == 1


def test_outside_to_is_checked_before_copying(s, tmp_path):
    """The call's own `to=` write is planned before the file is copied, so a refused write
    copies nothing: a missing lake, or a lake looser than the rows."""
    source = tmp_path / "orders.csv"
    source.write_text("id\n1\n", encoding="utf-8")
    e = error(s.dispatch("files.fetch_all", outside=str(source), to="nolake.orders"))
    assert e.code == "LAKE_NOT_FOUND"
    ok(s.dispatch("storage.create", scope="pub", kind="lake", classification="public"))
    e = error(s.dispatch("files.fetch_all", outside=str(source), to="pub.orders"))
    assert e.code == "CLASSIFICATION_BLOCKED"
    assert copies(s) == [] and temp_files("orders.csv") == []


def test_outside_is_written_to_a_lake_table_at_internal(s, tmp_path):
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    source = tmp_path / "orders.csv"
    source.write_text("id,amount\n1,1.50\n", encoding="utf-8")
    res = ok(s.dispatch("files.fetch_all", outside=str(source), to="sales.orders"))
    assert res.report["written"]["rows"] == 1 and res.classification == "internal"
    assert [w.code for w in res.warnings] == ["READ_FROM_OUTSIDE"]


def test_missing_outside_file_is_not_found(s, tmp_path):
    e = error(s.dispatch("files.fetch_all", outside=str(tmp_path / "gone.csv")))
    assert e.code == "FILE_NOT_FOUND"


def test_outside_is_no_side_door_into_a_scope(s, tmp_path, monkeypatch):
    """copy_in's SCOPE:PATH form never reaches outside=: a lake's raw Parquet (its tables'
    versions) and a scope's file are read through their scopes, at their levels."""
    monkeypatch.chdir(tmp_path)  # nothing there is called lakes/ or raw:...
    ok(s.dispatch("storage.create", scope="lakes/sales", kind="lake"))
    table = pa.table({"amount": [987654321]})
    put_parquet(s, "orders/part-0.parquet", table, scope="lakes/sales")
    put(s, "top_1.csv", "id\n1\n")
    for outside in ("lakes/sales:orders/part-0.parquet", "raw:top_1.csv"):
        res = s.dispatch("files.fetch_all", outside=outside)
        e = error(res)
        assert (e.code, e.category) == ("FILE_NOT_FOUND", ErrorCategory.NOT_FOUND), outside
        assert "read by scope and name: toft files fetch-all SCOPE DIR/NAME" in e.hint
        assert res.value is None
    assert copies(s) == []


@pytest.mark.skipif(sys.platform == "win32", reason="a colon in a file name is POSIX's")
def test_an_outside_file_named_like_scope_colon_path_is_read(s, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "raw:x.csv").write_bytes(b"id\n7\n")
    put(s, "x.csv", "id\n1\n")  # the scope's file of that name is not the one read
    res = ok(s.dispatch("files.fetch_all", outside="raw:x.csv"))
    assert res.value.column("id").to_pylist() == [7]
    assert res.report["inputs"][0]["outside"] == "raw_x.csv"  # its staged, safe name


@pytest.mark.parametrize(
    ("winerror", "code"),
    [(32, "RESOURCE_BUSY"), (None, "SOURCE_NOT_READABLE")],  # held open; not the user's to read
)
def test_an_outside_file_that_cannot_be_read_says_why(s, tmp_path, monkeypatch, winerror, code):
    """On Windows a CSV open in Excel is held with no sharing, the commonest outside read
    that fails: main's copy says so (RESOURCE_BUSY, naming Excel), as it says a file the user
    may not read is SOURCE_NOT_READABLE, never a bug in toft."""
    import errno
    import os

    source = tmp_path / "held.csv"
    source.write_bytes(b"id\n1\n")
    real_open = os.open

    def refuse(path, *args, **kw):  # how storage.copy_in's open of the source fails
        if isinstance(path, (str, os.PathLike)) and Path(path).name == "held.csv":
            exc = PermissionError(errno.EACCES, "Permission denied", os.fspath(path))
            if winerror is not None:
                exc.winerror = winerror
            raise exc
        return real_open(path, *args, **kw)

    monkeypatch.setattr(os, "open", refuse)
    e = error(s.dispatch("files.fetch_all", outside=str(source)))
    assert e.code == code
    assert "Excel" in e.hint if code == "RESOURCE_BUSY" else "readable to you" in e.hint
    assert temp_files("held.csv") == []


def test_an_outside_file_under_the_home_folder_leaves_the_user_s_name_out(
    s, tmp_path, monkeypatch
):
    """Run history keeps `outside` as it was given, with the home folder as `~`: the
    read's run and the copy_in child's both."""
    home = tmp_path / "Users" / "ann"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    source = home / "Downloads" / "orders.csv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"id\n1\n")
    res = ok(s.dispatch("files.fetch_all", outside=str(source)))
    history = as_json(s.dispatch("runs.list", all=True, limit=200))
    shown = [as_json(ok(s.dispatch("runs.show", run_id=c["run_id"]))) for c in copies(s)]
    assert "ann" not in as_json(res) and "ann" not in history and "ann" not in "".join(shown)
    (read,) = ok(s.dispatch("runs.list", operation="files.fetch_all", all=True)).report["runs"]
    params = ok(s.dispatch("runs.show", run_id=read["run_id"])).report["params"]
    assert params["outside"] == str(Path("~") / "Downloads" / "orders.csv")
