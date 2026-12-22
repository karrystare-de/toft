"""What toft keeps of a show, a write, a pack and an unpack: never a value of the file. Each
runs with a marker in its data, ending well and failing, and then every byte under TOFT_HOME
(run history, artifacts, logs, temp files) is searched, but for the scopes' own files, which
the user asked for."""

from __future__ import annotations

import io
import json
import os
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pyarrow as pa
import pytest

from .files_helpers import error, folder, ok, put, temp_scopes, zipped

MARKER = "hunter2-marker"
ROW = {"id": 1, "note": MARKER}
TABLE = pa.table({"id": [1], "note": [MARKER]})


@pytest.fixture
def work(s) -> Path:
    ok(s.dispatch("storage.create", scope="work"))
    return folder(s, "work")


def assert_nothing_kept(s, capfd) -> None:
    """Closes the session first: it holds locks no one may read while it is open."""
    assert temp_scopes(s) == []
    scopes = [folder(s), folder(s, "work")]
    s.close()
    out, err = capfd.readouterr()
    assert MARKER not in out + err
    looked = 0
    for file in Path(os.environ["TOFT_HOME"]).rglob("*"):
        if file.is_file() and not any(file.is_relative_to(scope) for scope in scopes):
            data = file.read_bytes()
            looked += 1
            for form in (MARKER.encode(), MARKER.encode("utf-16-le")):
                assert form not in data, file
    assert looked  # run history at least


def failing() -> pa.RecordBatchReader:
    """One batch, then a producer that fails with the value in its own words."""

    def batches() -> Iterator[pa.RecordBatch]:
        yield from TABLE.to_batches()
        raise ValueError(f"cannot read {MARKER}")

    return pa.RecordBatchReader.from_batches(TABLE.schema, batches())


@pytest.mark.parametrize("fmt", ["parquet", "csv", "json", "jsonl", "xml", "xlsx"])
def test_a_write_keeps_no_value(s, work, capfd, fmt):
    target = {"format": fmt, "to_scope": "work", "to_name": f"a.{fmt}"}
    ok(s.dispatch("files.write", TABLE, **target))
    ok(s.dispatch("files.write", TABLE, **target, if_exists="skip"))
    assert error(s.dispatch("files.write", TABLE, **target)).code == "FILE_EXISTS"
    res = s.dispatch("files.write", failing(), **{**target, "to_name": f"b.{fmt}"})
    assert error(res).code == "VALUE_STREAM_FAILED"
    assert MARKER not in json.dumps(res.to_dict(), default=str)
    assert_nothing_kept(s, capfd)


@pytest.mark.parametrize(
    ("fmt", "value"),
    [
        ("xml", f"{MARKER}\x01"),  # a character XML has no way to write
        ("xlsx", MARKER * 3_000),  # longer than a cell holds
    ],
)
def test_a_value_a_format_refuses_is_not_kept(s, work, capfd, fmt, value):
    table = pa.table({"note": [value]})
    res = s.dispatch("files.write", table, format=fmt, to_scope="work", to_name=f"a.{fmt}")
    error(res)
    assert MARKER not in json.dumps(res.to_dict(), default=str)
    assert_nothing_kept(s, capfd)


def test_a_show_keeps_no_preview(s, work, capfd):
    put(s, "a.csv", f"id,note\n1,{MARKER}\n")
    put(s, "a.jsonl", json.dumps(ROW))
    put(s, "bad.json", '{"note": "' + MARKER)
    put(s, "a.txt", MARKER)
    put(s, "a.zip", zipped({f"{MARKER}.csv": MARKER}))
    for name in ("a.csv", "a.jsonl", "bad.json", "a.txt", "a.zip"):
        ok(s.dispatch("files.show", scope="raw", name=name))
    assert_nothing_kept(s, capfd)


def test_a_pack_and_an_unpack_keep_no_value_and_no_member_s_name(s, work, capfd):
    """Run history has how many members there were, never their names."""
    put(s, f"in/{MARKER}.csv", MARKER)
    ok(s.dispatch("files.pack", scope="raw", dir="", names=["in"], to_scope="work"))
    unpack = {"scope": "work", "name": "raw.zip", "to_scope": "raw", "to_dir": "back"}
    ok(s.dispatch("files.unpack", **unpack, dry_run=True))
    ok(s.dispatch("files.unpack", **unpack))
    assert_nothing_kept(s, capfd)


def test_a_refused_unpack_keeps_no_value(s, work, capfd):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as z:
        z.writestr("a.csv", MARKER)
        z.writestr("b.csv", MARKER * 2)
    data = bytearray(body.getvalue())
    data[data.index(MARKER.encode())] ^= 1  # its checksum is wrong now
    put(s, "a.zip", bytes(data))
    res = s.dispatch("files.unpack", scope="raw", name="a.zip", to_scope="work")
    assert error(res).code == "ARCHIVE_CORRUPT"
    assert MARKER not in json.dumps(res.to_dict(), default=str)
    assert_nothing_kept(s, capfd)
