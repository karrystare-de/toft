"""The ratio rule a workbook's part and a Parquet column are held to (light: no reader).

A small file can declare parts that unpack to gigabytes, so anything over `SMALL` that
unpacks to more than `RATIO` times its packed size is refused before it is read: a
workbook's part as WORKBOOK_UNSAFE, a Parquet column chunk as PARQUET_UNSAFE.
"""

from __future__ import annotations

RATIO = 100  # how many times its packed size a part may unpack to
SMALL = 2**20  # parts up to this size are never a bomb, however well they compress


def expands_too_much(size: int, packed: int) -> bool:
    """Whether `size` bytes unpacked from `packed` is past the ratio rule."""
    return size > SMALL and size > RATIO * packed
