"""An Arrow type rewritten part by part, for what keeps fewer types than Arrow has."""

from __future__ import annotations

import pyarrow as pa
import pytest

from toft.core.arrow import (
    holds,
    inner_types,
    is_list,
    is_list_view,
    no_file_holds,
    retyped,
    structs,
)


def wide(type_: pa.DataType) -> pa.DataType:
    return pa.int64() if pa.types.is_int32(type_) else type_


@pytest.mark.parametrize(
    ("given", "made"),
    [
        (pa.int32(), pa.int64()),
        (pa.string(), pa.string()),
        (pa.dictionary(pa.int8(), pa.int32()), pa.int64()),
        (pa.list_(pa.int32()), pa.list_(pa.int64())),
        (pa.large_list(pa.int32()), pa.list_(pa.int64())),
        (pa.list_(pa.int32(), 2), pa.list_(pa.int64())),
        (pa.list_view(pa.int32()), pa.list_(pa.int64())),
        (pa.map_(pa.int32(), pa.int32()), pa.map_(pa.int64(), pa.int64())),
        (
            pa.map_(pa.int32(), pa.int32(), keys_sorted=True),
            pa.map_(pa.int64(), pa.int64(), keys_sorted=True),
        ),
        (
            pa.struct([pa.field("a", pa.int32(), nullable=False), ("b", pa.list_(pa.int32()))]),
            pa.struct([pa.field("a", pa.int64(), nullable=False), ("b", pa.list_(pa.int64()))]),
        ),
    ],
)
def test_each_plain_type_in_a_type_is_rewritten(given, made):
    assert retyped(given, wide) == made


def test_what_a_type_holds():
    deep = pa.struct([("a", pa.map_(pa.string(), pa.list_(pa.float16())))])
    assert holds(deep, pa.types.is_float16) and not holds(deep, pa.types.is_int32)
    assert inner_types(pa.map_(pa.string(), pa.int8())) == [pa.string(), pa.int8()]
    assert inner_types(pa.int8()) == []
    assert is_list(pa.large_list_view(pa.int8())) and is_list_view(pa.large_list_view(pa.int8()))
    assert is_list(pa.list_(pa.int8(), 3)) and not is_list_view(pa.list_(pa.int8()))


def test_the_first_structs_in_a_type():
    inner = pa.struct([("a", pa.struct([("b", pa.int8())]))])
    assert list(structs(inner)) == [inner]
    assert list(structs(pa.map_(inner, pa.list_(inner)))) == [inner, inner]
    assert list(structs(pa.list_(pa.int8()))) == []


@pytest.mark.parametrize(
    "type_",
    [
        pa.decimal128(10, -2),
        pa.month_day_nano_interval(),
        pa.dense_union([pa.field("a", pa.int8())]),
        pa.sparse_union([pa.field("a", pa.int8())]),
        pa.run_end_encoded(pa.int32(), pa.string()),
        pa.run_end_encoded(pa.int32(), pa.dictionary(pa.int8(), pa.string())),
        pa.list_(pa.run_end_encoded(pa.int32(), pa.string())),
        pa.struct([]),
    ],
)
def test_a_type_no_parquet_file_holds(type_):
    odd = pa.field("odd", type_)
    assert no_file_holds(pa.schema([("n", pa.int8()), odd])) == odd
    assert no_file_holds(pa.schema([("n", pa.int8()), ("u", pa.uuid()), ("z", pa.null())])) is None
