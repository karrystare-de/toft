"""An Arrow column's type, rewritten part by part.

A step's file keeps fewer types than Arrow has. The pipeline says what the file makes of a type
that holds no others, a function for `retyped`, which does the lists, maps, structs and
dictionaries around it. Dataset says what a lake makes of a type in a walk of its own, for now
(`toft_dataset.types.delta.columns`): ticket 87 has that file open, and gives it these.

Light: pyarrow is imported when it is used."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pyarrow as pa


def retyped(type_: pa.DataType, leaf: Callable[[pa.DataType], pa.DataType]) -> pa.DataType:
    """`type_` with `leaf` applied to each type in it that is not a list, map, struct or
    dictionary; a dictionary becomes its values' type, and every kind of list a plain one."""
    import pyarrow as pa

    t = pa.types
    if t.is_dictionary(type_):
        return retyped(type_.value_type, leaf)
    if t.is_struct(type_):
        return pa.struct([field.with_type(retyped(field.type, leaf)) for field in type_])
    if t.is_map(type_):
        item = type_.item_field.with_type(retyped(type_.item_type, leaf))
        return pa.map_(retyped(type_.key_type, leaf), item, keys_sorted=type_.keys_sorted)
    if is_list(type_):
        return pa.list_(type_.value_field.with_type(retyped(type_.value_type, leaf)))
    return leaf(type_)


def is_list(type_: pa.DataType) -> bool:
    """Whether it is a list of any kind: large, of a fixed size and a view too."""
    import pyarrow as pa

    t = pa.types
    plain = t.is_list(type_) or t.is_large_list(type_) or t.is_fixed_size_list(type_)
    return plain or is_list_view(type_)


def is_list_view(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return pa.types.is_list_view(type_) or pa.types.is_large_list_view(type_)


def holds(type_: pa.DataType, kind: Callable[[pa.DataType], bool]) -> bool:
    """Whether `type_` is of `kind`, or holds one in a list, map, struct or dictionary."""
    return kind(type_) or any(holds(inner, kind) for inner in inner_types(type_))


def structs(type_: pa.DataType) -> Iterator[pa.StructType]:
    """The struct `type_` is, or the first ones in it: not those in a struct's own fields."""
    import pyarrow as pa

    if pa.types.is_struct(type_):
        yield type_
    else:
        for inner in inner_types(type_):
            yield from structs(inner)


def no_file_holds(schema: pa.Schema) -> pa.Field | None:
    """The first column of a type that Arrow writes to no Parquet file, such as an interval, a
    union or a decimal of negative scale; None when a file holds them all."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    for field in schema:
        try:
            pq.write_table(pa.schema([field]).empty_table(), pa.BufferOutputStream())
        except (OSError, pa.ArrowException):
            return field
    return None


def inner_types(type_: pa.DataType) -> list[pa.DataType]:
    """The types `type_` holds one level down: a struct's fields', a map's key and item, a
    list's or dictionary's values; none for a plain type."""
    import pyarrow as pa

    t = pa.types
    if t.is_struct(type_):
        return [field.type for field in type_]
    if t.is_map(type_):
        return [type_.key_type, type_.item_type]
    if t.is_dictionary(type_) or is_list(type_):
        return [type_.value_type]
    return []
