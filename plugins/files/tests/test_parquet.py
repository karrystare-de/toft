"""Parquet files that would cost far more memory than their size: a column that declares far
more bytes than it holds is refused from the file's metadata, and every file is read in
batches of bounded bytes, so fetch_one never decodes a whole row group."""

from __future__ import annotations

import json
import os

import pyarrow as pa
import pyarrow.parquet as pq

from toft.core.errors import ErrorCategory
from toft.dispatch import row_files
from toft_files.configs import FilesConfig
from toft_files.types.parquet import reader as parquet_reader

from .files_helpers import error, fetch, folder, ok, put_parquet


def test_a_column_that_unpacks_far_more_than_it_holds_is_refused(s, monkeypatch):
    """1,600 rows of a 1 MiB value, written without a dictionary, made a 77 KB file whose
    fetch_one peaked at 3.7 GB: its metadata declares 20 MiB from a few KiB here."""
    assert parquet_reader.LARGE <= 2**28  # what may be unpacked at once, whatever it holds
    monkeypatch.setattr(parquet_reader, "LARGE", 2**24)
    table = pa.table({"id": pa.array(range(20)), "v": pa.array(["x" * 2**20] * 20)})
    pq.write_table(table, folder(s) / "bomb.parquet", compression="zstd", use_dictionary=False)
    res = fetch(s, "bomb.parquet", verb="fetch_one")
    e = error(res)
    assert (e.code, e.category) == ("PARQUET_UNSAFE", ErrorCategory.INVALID_INPUT)
    assert "bomb.parquet" in e.message and "`v`" in e.message and "100 times" in e.message


def test_a_file_that_toft_wrote_is_read_however_well_it_packs(s, monkeypatch):
    """Answers of an API, each like the last: 3.8 MiB in 14.5 KiB. toft refused its own export."""
    usual = {f"field_{n}": "some usual value" for n in range(60)}
    answers = pa.table(
        {"id": range(6_000), "answer": [json.dumps(usual | {"id": n}) for n in range(6_000)]}
    )
    write = {"format": "parquet", "to_scope": "raw", "if_exists": "overwrite"}
    ok(s.dispatch("files.write", value=answers, to_name="answers.parquet", **write))
    assert ok(fetch(s, "answers.parquet")).value.equals(answers)
    (chunk,) = chunks(s, "answers.parquet")
    assert chunk.total_uncompressed_size > 100 * chunk.total_compressed_size
    # and one with more than may be unpacked at once is written in parts that may
    monkeypatch.setattr(parquet_reader, "LARGE", 2**22)
    monkeypatch.setattr(row_files, "GROUP_BYTES", 2**21)
    assert error(fetch(s, "answers.parquet")).code == "PARQUET_UNSAFE"
    ok(s.dispatch("files.write", value=answers, to_name="answers.parquet", **write))
    parts = chunks(s, "answers.parquet")
    assert len(parts) > 2 and max(part.total_uncompressed_size for part in parts) < 2**22
    assert ok(fetch(s, "answers.parquet")).value.equals(answers)


def test_a_large_file_that_packs_as_data_does_is_read(s, monkeypatch):
    assert 2 * row_files.GROUP_BYTES <= parquet_reader.LARGE  # what toft writes, toft reads
    monkeypatch.setattr(parquet_reader, "LARGE", 2**22)
    table = pa.table({"v": [os.urandom(2**10).hex() for _ in range(5_000)]})
    put_parquet(s, "large.parquet", table)
    (chunk,) = chunks(s, "large.parquet")
    assert chunk.total_uncompressed_size > 2**23
    assert ok(fetch(s, "large.parquet")).value.equals(table)


def chunks(s, name: str) -> list[pq.ColumnChunkMetaData]:
    """The parts of the last column of the file."""
    kept = pq.read_metadata(folder(s) / name)
    return [kept.row_group(n).column(kept.num_columns - 1) for n in range(kept.num_row_groups)]


def test_batches_hold_a_bounded_number_of_bytes(s, monkeypatch):
    """A batch is `fetch_size` rows at most, and fewer when the row group's rows are large:
    as many as BATCH_BYTES holds, by the bytes its metadata declares a row."""
    table = pa.table({"v": pa.array([f"{i:0100}" for i in range(1_000)])})  # ~100 B a row
    pq.write_table(table, folder(s) / "rows.parquet", row_group_size=500)
    asked: list[int] = []
    real = pq.ParquetFile.iter_batches

    def iter_batches(self, *args, **kwargs):
        asked.append(kwargs["batch_size"])
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pq.ParquetFile, "iter_batches", iter_batches)
    assert ok(fetch(s, "rows.parquet")).value.num_rows == 1_000
    assert asked and set(asked) == {FilesConfig().fetch_size}  # small rows: fetch_size
    asked.clear()
    monkeypatch.setattr(parquet_reader, "BATCH_BYTES", 2_000)
    assert (
        ok(fetch(s, "rows.parquet")).value.column("v").to_pylist() == table.column("v").to_pylist()
    )
    assert asked and max(asked) <= 20, asked
