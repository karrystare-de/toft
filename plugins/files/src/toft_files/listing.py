"""What files.pack is held to, so that unpack takes whatever it writes, and how files.show lists a
member's name. What an archive may hold is `toft.dispatch.archive_listing`'s to say."""

from __future__ import annotations

from collections.abc import Iterable

from toft.core.errors import HandlerError
from toft.dispatch.archive_listing import (
    MAX_MEMBERS,
    RAISE_THE_LIMIT,
    Entry,
    Listing,
    too_many,
)

LISTED_NAME = 1_000  # characters of a member's name in show's list, at most
PACK_HINT = "Rename it, or leave it out of `names`; toft could not unpack an archive holding it."


def packable(files: Iterable[tuple[str, int]], label: str, cap: int) -> None:
    """What files.pack is to write into `label` (each file's name in the zip and its size)
    held to unpack's listing: the names and their paths, two that are one file where case
    does not matter, MAX_MEMBERS and `cap` (max_unpack_bytes). Whatever pack writes, unpack
    accepts. The codes are the listing's; the hints say what to do on pack's side."""
    listing = Listing(label, cap, None, MAX_MEMBERS)
    try:
        for name, size in files:
            listing.add(Entry(name, "file", size))
    except HandlerError as exc:
        raise HandlerError(exc.category, exc.code, exc.message, _pack_hint(exc.code)) from None


def too_many_to_pack(label: str) -> HandlerError:
    """`packable`'s refusal, for a walk that has found more files than one zip may hold."""
    exc = too_many(label, MAX_MEMBERS)
    exc.hint = _pack_hint(exc.code)
    return exc


def _pack_hint(code: str) -> str:
    if code == "ARCHIVE_TOO_MANY_MEMBERS":
        return (
            f"Pack at most {MAX_MEMBERS:,} files in one zip: name fewer, in several zips; "
            "toft could not unpack more."
        )
    if code == "ARCHIVE_TOO_LARGE":
        return (
            "Pack fewer files, in several zips, or raise the limit: "
            f"{RAISE_THE_LIMIT}; toft could not unpack more."
        )
    return PACK_HINT


def listed_name(name: str) -> str:
    """A member's name for a report: what is no text (a byte of a name that is not UTF-8)
    escaped, as no output can hold it, and cut at `LISTED_NAME` characters."""
    cut = name if len(name) <= LISTED_NAME else name[:LISTED_NAME] + "..."
    return cut.encode("utf-8", "backslashreplace").decode("utf-8")
