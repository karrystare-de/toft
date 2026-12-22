"""reading.rows, between a reader and the fetch: the reader is closed on every path, so the
file it holds is closed when a call stops early or a name is refused."""

from __future__ import annotations

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft_files import reading
from toft_files.sources import Input


def _reader(closed: list[bool]):
    try:
        for i in range(3):
            yield 0, pa.RecordBatch.from_pylist([{"id": i}])
    finally:
        closed.append(True)


INPUTS = [Input(None, "a.csv", 1)]  # type: ignore[arg-type]  # rows reads only the label


def test_the_reader_is_closed_when_the_rows_stop_early():
    closed: list[bool] = []
    rows = reading.rows(_reader(closed), INPUTS, None, None)
    assert next(rows).num_rows == 1
    rows.close()
    assert closed == [True]


def test_the_reader_is_closed_when_a_column_is_refused():
    closed: list[bool] = []
    with pytest.raises(HandlerError) as refused:
        next(reading.rows(_reader(closed), INPUTS, ["nope"], None))
    assert refused.value.code == "COLUMN_NOT_FOUND"
    assert closed == [True]
