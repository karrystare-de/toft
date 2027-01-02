"""Ids: 26-character ULIDs that sort in the order they were made."""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime, timedelta

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_lock = threading.RLock()  # one that a thread may take again: see `new_id`
_last = 0  # last 128-bit value issued


def new_id() -> str:
    """26-char Crockford ULID: 48-bit ms time + 80 random bits, monotonic within a ms."""
    global _last
    ms = time.time_ns() // 1_000_000  # noqa: TID251  # the real time, whatever a test sets
    fresh = (ms << 80) | int.from_bytes(os.urandom(10), "big")
    # Nothing is called in here. As a call ends Python may run other code of its own accord, such as
    # a clean-up that the garbage collector begins and that makes an id too: in here it would wait
    # for a lock that its own thread has, or get an id above the one that this gives after it.
    with _lock:
        # same ms (or clock stepped back): stay monotonic
        _last = value = fresh if ms > _last >> 80 else _last + 1
    return "".join(_ALPHABET[(value >> s) & 31] for s in range(125, -1, -5))


def made_at(id_: str) -> datetime:
    """When an id was made, in UTC: its first ten characters say it, to the millisecond."""
    ms = 0
    for c in id_[:10]:
        ms = ms * 32 + _ALPHABET.index(c)
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)


def first_id(at: datetime) -> str:
    """The lowest id of that moment: every id made then or later is no less, and any made before is.
    It is no thing's own id."""
    value = int(at.timestamp() * 1000) << 80
    return "".join(_ALPHABET[(value >> s) & 31] for s in range(125, -1, -5))


def is_id(text: str) -> bool:
    """Whether `text` has the shape of an id `new_id` makes: 26 characters of its alphabet,
    upper case. A tag such as `trash-<id>` is toft's only when this holds after the dash."""
    return len(text) == 26 and all(c in _ALPHABET for c in text)
