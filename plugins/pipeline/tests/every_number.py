"""Numbers of every type a column has, and what each is as Python's own numbers, which are exact:
for the tests of what a step makes of two types."""

from __future__ import annotations

import math
import struct
from decimal import Decimal
from typing import Any

import pyarrow as pa

D = Decimal
WHOLE = {
    "i8": pa.int8(), "i16": pa.int16(), "i32": pa.int32(), "i64": pa.int64(),
    "u8": pa.uint8(), "u16": pa.uint16(), "u32": pa.uint32(), "u64": pa.uint64(),
}  # fmt: skip
DECIMALS = {f"d{p}_{s}": pa.decimal128(p, s) for p, s in [(4, 2), (12, 4), (38, 0), (38, 2)]}
DECIMALS |= {"d38_10": pa.decimal128(38, 10), "d20_19": pa.decimal128(20, 19)}
FLOATS = {"f32": pa.float32(), "f64": pa.float64()}
TYPES = {**WHOLE, **DECIMALS, **FLOATS}
# each is close to another one, or at an end of a type
EXACT = [
    0, 1, 2, -1, 7, 20, 99, 100, 127, 255, 32767, 2**24, 2**24 + 1, 2**31, 2**53 - 1, 2**53,
    2**53 + 1, 10**15, 10**16 + 2, 2**63 - 1, -(2**63), 2**63, 2**64 - 1, 2**70, 10**22, 10**23,
    int(1e23), 10**36, int(1e36), 10**38 - 1, D("0.5"), D("1.24"), D("1.235"), D("1.2351"),
    D("19.99"), D("0.1"), D("0.10000000001"), D("123456789.123"), D("1000000000000000.5"),
    D("1.0000000000000000001"), D("0.0000000001"),
]  # fmt: skip
CLOSE = [math.nextafter(1.24, 2), math.nextafter(0.1, 1), 0.1 + 0.2, 1e300, -0.0]


def f32(value: float) -> float:
    return struct.unpack("f", struct.pack("f", value))[0]


def held(name: str) -> list[Any]:
    """The values above that a column of the type holds as they are; for a float, the ones closest
    to them."""
    if name == "f64":
        return [*dict.fromkeys(float(v) for v in EXACT), *CLOSE]
    if name == "f32":
        return list(dict.fromkeys(f32(float(v)) for v in EXACT))
    if name in WHOLE:
        type_ = WHOLE[name]
        top = 2 ** (type_.bit_width - (name[0] == "i"))
        return [
            v for v in EXACT if isinstance(v, int) and (-top if name[0] == "i" else 0) <= v < top
        ]
    type_ = DECIMALS[name]
    most = 10 ** (type_.precision - type_.scale)
    kept = (D(v) for v in EXACT if abs(v) < most)
    return [v for v in kept if -v.as_tuple().exponent <= type_.scale]


def as_written(value: float, name: str) -> Decimal | int:
    """The exact number a float is taken for: a whole one is itself, another what it is written as,
    `19.99`."""
    if value == math.trunc(value):
        return int(value)
    if name == "f64":
        return D(repr(value))
    return next(D(text) for n in range(1, 10) if f32(float(text := f"{value:.{n}g}")) == value)


def same(x: Any, of: str, v: Any, of_v: str) -> bool:
    if of in FLOATS and of_v in FLOATS:
        return x == v
    x = as_written(x, of) if of in FLOATS else x
    return x == (as_written(v, of_v) if of_v in FLOATS else v)
