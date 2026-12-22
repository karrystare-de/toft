"""Parquet files that would cost far more memory than their size: a column that declares far
more bytes than it holds is refused from the file's metadata, and every file is read in
batches of bounded bytes, so fetch_one never decodes a whole row group."""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq

from toft.core.errors import ErrorCategory
from toft_files.configs import FilesConfig
from toft_files.types.parquet import reader as parquet_reader

from .files_helpers import error, fetch, folder, ok


def test_a_column_that_unpacks_far_more_than_it_holds_is_refused(s):
    """1,600 rows of a 1 MiB value, written without a dictionary, made a 77 KB file whose
    fetch_one peaked at 3.7 GB: its metadata declares 20 MiB from a few KiB here."""
    table = pa.table({"id": pa.array(range(20)), "v": pa.array(["x" * 2**20] * 20)})
    pq.write_table(table, folder(s) / "bomb.parquet", compression="zstd", use_dictionary=False)
    res = fetch(s, "bomb.parquet", verb="fetch_one")
    e = error(res)
    assert (e.code, e.category) == ("PARQUET_UNSAFE", ErrorCategory.INVALID_INPUT)
    assert "bomb.parquet" in e.message and "`v`" in e.message and "100 times" in e.message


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
