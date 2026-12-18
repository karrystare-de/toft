"""Values between a worker and main: Arrow IPC files in the call's temp scope, written and read
through a `ScopedPath`, so a value file never lands outside it."""

from __future__ import annotations

import errno
import gc
import os
from pathlib import Path

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import values
from toft.dispatch.values import read_value, ticket_temp, value_file, write_value, write_value_in


def table(n: int = 3) -> pa.Table:
    return pa.table({"id": list(range(n)), "name": [f"row {i}" for i in range(n)]})


def scope(folder: Path) -> ScopedPath:
    """The call's temp scope, as storage gives it in main."""
    folder.mkdir(exist_ok=True)
    return ScopedPath(scope=folder.name, folder=folder, writable=True)


@pytest.fixture
def temp(tmp_path) -> ScopedPath:
    return scope(tmp_path / "01jtemp")


def test_value_round_trip_as_an_ipc_file(temp, tmp_path):
    name = write_value(table(), temp)
    folder = tmp_path / "01jtemp"
    assert name.endswith(".arrow") and (folder / name).is_file()
    assert [p.name for p in folder.iterdir()] == [name]  # nothing half-written left over
    with pa.OSFile(str(folder / name), "rb") as f:  # the IPC file format, not the stream
        assert pa.ipc.open_file(f).read_all().equals(table())
    got = read_value(temp, name)
    assert got.equals(table())
    del got
    gc.collect()


def test_a_record_batch_is_written_as_a_table(temp):
    name = write_value(table().to_batches()[0], temp)
    assert read_value(temp, name).equals(table())


def test_each_value_gets_its_own_file(temp):
    assert write_value(table(), temp) != write_value(table(), temp)


def test_read_value_is_memory_mapped(temp):
    big = pa.table({"x": pa.array(range(500_000), pa.int64())})  # 4 MB
    name = write_value(big, temp)
    before = pa.total_allocated_bytes()
    got = read_value(temp, name)
    assert got.num_rows == 500_000
    assert pa.total_allocated_bytes() - before < 1_000_000  # read in place, not copied
    del got
    gc.collect()


def test_write_value_refuses_what_is_not_arrow(temp, tmp_path):
    with pytest.raises(HandlerError) as e:
        write_value({"rows": [1, 2]}, temp)
    assert e.value.code == "VALUE_NOT_ARROW"
    assert "dict" in e.value.message and "pyarrow.Table" in e.value.hint
    assert list((tmp_path / "01jtemp").iterdir()) == []


def test_write_value_in_refuses_a_reader_with_how_to_read_it(temp):
    reader = pa.RecordBatchReader.from_batches(table().schema, table().to_batches())
    with pytest.raises(HandlerError) as e:
        write_value_in(reader, temp)
    assert e.value.code == "VALUE_NOT_ARROW" and "read_all()" in e.value.hint
    assert read_value(temp, write_value_in(table(), temp)).equals(table())


def test_read_value_missing_or_unreadable_is_a_hinted_error(temp, tmp_path):
    with pytest.raises(HandlerError) as e:
        read_value(temp, "gone.arrow")
    assert e.value.code == "VALUE_NOT_FOUND" and e.value.hint
    (tmp_path / "01jtemp" / "junk.arrow").write_bytes(b"not arrow at all")
    with pytest.raises(HandlerError) as e:
        read_value(temp, "junk.arrow")
    assert e.value.code == "VALUE_UNREADABLE" and e.value.hint


def test_a_temp_scope_that_is_gone_is_value_not_written(tmp_path):
    gone = scope(tmp_path / "01jgone")
    (tmp_path / "01jgone").rmdir()  # removed while the call ran
    with pytest.raises(HandlerError) as e:
        write_value(table(), gone)
    assert e.value.code == "VALUE_NOT_WRITTEN" and "temp scope" in e.value.hint
    assert "FileNotFoundError" in e.value.message and str(tmp_path) not in e.value.message
    assert not (tmp_path / "01jgone").exists()


class _FullWriter:
    """An IPC writer on a drive that is full: the write fails part way."""

    def __init__(self, sink, schema) -> None:
        sink.write(b"ARROW1")  # part of a file was written before the drive filled

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass

    def write_table(self, table) -> None:
        raise OSError(errno.ENOSPC, "No space left on device: C:\\secret\\folder")


def test_a_full_temp_scope_is_value_not_written_and_leaves_nothing(temp, tmp_path, monkeypatch):
    monkeypatch.setattr(pa.ipc, "new_file", _FullWriter)
    with pytest.raises(HandlerError) as e:
        write_value(table(), temp)
    assert e.value.code == "VALUE_NOT_WRITTEN" and "drive is not full" in e.value.hint
    assert "OSError" in e.value.message and "secret" not in e.value.message
    assert list((tmp_path / "01jtemp").iterdir()) == []  # the staged file is dropped


BAD_NAMES = ["../x.arrow", "/etc/x.arrow", "sub/x.arrow", "", ".", "..", "a\\b.arrow", "C:x.arrow"]


@pytest.mark.parametrize("bad", [*BAD_NAMES, "a\x00b.arrow", "\x00", "CON", "x.arrow."])
def test_value_file_refuses_anything_but_a_plain_file_name(temp, bad):
    with pytest.raises(HandlerError) as e:
        value_file(temp, bad)
    assert e.value.code == "VALUE_NOT_IN_TEMP" and e.value.hint


@pytest.mark.parametrize("bad", ["../x.arrow", "/etc/x.arrow"])
def test_read_value_refuses_a_value_outside_the_temp_scope(temp, bad):
    with pytest.raises(HandlerError) as e:
        read_value(temp, bad)
    assert e.value.code == "VALUE_NOT_IN_TEMP"


def test_a_link_that_leads_out_of_the_temp_scope_is_refused(tmp_path, link):
    outside = tmp_path / "outside"
    outside.mkdir()
    pa.ipc.new_file(str(outside / "x.arrow"), table().schema).close()
    temp = scope(tmp_path / "01jtemp")
    try:
        os.symlink(outside / "x.arrow", tmp_path / "01jtemp" / "x.arrow")
    except OSError:  # no right to make a file link here: a folder link (junction) instead
        link(tmp_path / "01jtemp" / "x.arrow", outside)
    with pytest.raises(HandlerError) as e:
        read_value(temp, "x.arrow")
    assert e.value.code == "VALUE_NOT_IN_TEMP"


def test_value_file_is_the_name_inside_the_temp_scope(temp):
    name = write_value(table(), temp)
    assert value_file(temp, name) == temp / name
    assert value_file(temp, "not-written-yet.arrow").name == "not-written-yet.arrow"


def test_ticket_temp_is_the_tickets_temp_scope(make_ticket):
    ticket = make_ticket("echo.say", {"text": "hi"})
    temp = ticket_temp(ticket)
    assert temp.writable and temp.scope == Path(ticket.temp).name and temp.relative == ""
    name = write_value(table(), temp)
    assert (Path(ticket.temp) / name).is_file()


def test_the_suffix_is_arrow():
    assert values.SUFFIX == ".arrow"
