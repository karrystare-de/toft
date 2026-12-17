"""The s3 paths block: S3 targets typed as s3://bucket/prefix, the objects under a prefix,
and sizes typed as 500, 20MB or 1.5GB. The S3 utilities that list objects carry it with the
s3 block (objectfind, s3du, s3synccheck).

A carrier imports nothing more for it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from kit_util import EXIT_INPUT, bad_input, re

# --- s3 paths block: begin (from template/blocks/s3_paths.py; do not edit) ---
SIZE_UNITS = {"": 1, "B": 1, "K": 1024, "KB": 1024, "M": 1024**2, "MB": 1024**2,
              "G": 1024**3, "GB": 1024**3, "T": 1024**4, "TB": 1024**4}  # fmt: skip
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *S3_PATHS_ERRORS).
S3_PATHS_ERRORS = (
    ("BAD_INPUT", EXIT_INPUT, "A target names no bucket, or a size cannot be read.",
     "Write targets as s3://bucket/prefix and sizes as 500, 20MB or 1.5GB."),
)  # fmt: skip


def split_target(text: str) -> tuple[str, str]:
    """``s3://bucket/some/prefix`` or ``bucket/some/prefix`` -> ("bucket", "some/prefix")."""
    rest = re.sub(r"^s3a?://", "", text.strip(), flags=re.IGNORECASE)
    bucket, _, prefix = rest.partition("/")
    if not bucket:
        raise bad_input("BAD_INPUT", f"{text!r} names no bucket.", "Use s3://bucket/prefix.")
    return bucket, prefix


def objects(client: Any, bucket: str, prefix: str) -> Iterator[dict[str, Any]]:
    """Every object under the prefix, one page of 1000 at a time."""
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        yield from page.get("Contents") or []


def parse_size(text: str) -> int:
    """Bytes in a size like 500, 20MB or 1.5GB (powers of 1024)."""
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?B?)\s*", text.upper())
    if not match:
        raise bad_input("BAD_INPUT", f"{text!r} is not a size like 500, 20MB or 1.5GB.")
    return int(float(match.group(1)) * SIZE_UNITS[match.group(2)])


# --- s3 paths block: end ---
