"""The envelope of a parcel with a password: any bytes (a parcel's are a zip's) in frames that only
the password opens. It is the format of the kit `filecrypt`, with limits for what a file may ask of
scrypt (`toft.dispatch.sealing`):

    the head, which anyone can read:
        magic `TFTPARCL` | format (2 bytes) | scrypt log2 N, r, p (1 byte each) | salt (16)
        | the start of each nonce (7) | test of the password (16) | which toft made it (32)
    the frames: 1 MiB each, the last one shorter, each with its 16-byte tag

Each part is there against something (the design, "The file", has the whole table with its tests):

- **A salt for each file** makes a key for each file, so nothing learned of one opens another, and
  the nonces of two never meet: a nonce is the head's start of it, the frame's number, and whether
  it is the last one.
- **A frame's number in its nonce** binds it to its place: one that was moved, doubled or left out
  doesn't open. **The mark of the last one** does so for the file's end: one that is cut off, also
  between two frames, has no last frame, and is refused as it is opened.
- **The head is the associated data of each frame**, so one that was changed, or comes from another
  parcel, opens none.
- **The test of the password** comes from the same scrypt as the key and says nothing of it. Whoever
  has the file can try passwords with or without it, each at the cost of a scrypt, so it gives
  nothing away that the first frame's tag would not. A wrong password is told from a damaged file by
  it, but for the head's own bytes: when its salt was changed every password is a wrong one.

What is read of a frame was proved first, so nobody ever sees a byte that somebody changed."""

from __future__ import annotations

import hmac
import io
import os
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import IO, Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import toft_version
from toft.core.sizes import human_size
from toft.dispatch import sealing
from toft.dispatch.carried import whole

MAGIC = b"TFTPARCL"
# what a toft must know to read a parcel, with a password or without: a higher one is PARCEL_TOO_NEW
FORMAT = 1
HEADER = struct.Struct(">8sHBBB16s7s16s32s")
FRAME = 2**20  # bytes of content in each frame but the last
TAG = sealing.TAG_BYTES
_TEST = 16  # bytes of the password's test
_NONCE = struct.Struct(
    ">7sIB"
)  # the head's start of it, the frame's number, whether it is the last
_MOST = 2**32  # frames: a number of them takes four bytes
_NO_CRYPTOGRAPHY = "no parcel with a password can be made or opened"


class Sink(Protocol):
    """Where a zip is written to, from its start to its end."""

    def write(self, data: Any, /) -> int: ...

    def flush(self) -> None: ...


@dataclass(frozen=True)
class Envelope:
    """What anyone can read of a parcel with a password: its format and which toft made it."""

    format: int
    made_by: str


# -- sealing -----------------------------------------------------------------------------------


@contextmanager
def sealing_into(out: IO[bytes], password: str) -> Iterator[Sink]:
    """Seal what is written in the block into `out`. Its last frame is written as the block ends
    well: what was stopped half way never opens."""
    cipher = sealing.aesgcm(_NO_CRYPTOGRAPHY)  # first: one that is missing costs no key
    salt, prefix = os.urandom(16), os.urandom(7)
    cost = (sealing.LOG2_N, sealing.R, sealing.P)
    key, test = _keys(password, salt, *cost)
    head = HEADER.pack(MAGIC, FORMAT, *cost, salt, prefix, test, _made_by())
    out.write(head)
    frames = _Frames(out, cipher(key), head, prefix)
    yield frames
    frames.end()


class _Frames:
    """Cuts what is written into frames. One is held until more comes: only then it is known not to
    be the last."""

    def __init__(self, out: IO[bytes], cipher: Any, head: bytes, prefix: bytes) -> None:
        self._out, self._cipher, self._head, self._prefix = out, cipher, head, prefix
        self._held, self._number = bytearray(), 0

    def write(self, data: Any, /) -> int:
        left = memoryview(data).cast("B")
        size = len(left)
        while left:
            if len(self._held) == FRAME:
                self._put(last=False)
            room = FRAME - len(self._held)
            self._held += left[:room]
            left = left[room:]
        return size

    def flush(self) -> None:
        """Nothing: a frame is written once it is full."""

    def end(self) -> None:
        self._put(last=True)

    def _put(self, *, last: bool) -> None:
        if self._number >= _MOST:
            raise AssertionError("a parcel has no more frames than a number of four bytes counts")
        nonce = _NONCE.pack(self._prefix, self._number, last)
        self._out.write(self._cipher.encrypt(nonce, bytes(self._held), self._head))
        self._held.clear()
        self._number += 1


# -- opening -----------------------------------------------------------------------------------


def envelope_of(raw: IO[bytes]) -> Envelope | None:
    """What can be read of the parcel `raw` without its password; None when it is none with one.
    PARCEL_TOO_NEW for one of a format that this toft doesn't know, and PARCEL_DAMAGED for one that
    ends in its head."""
    raw.seek(0)
    head = raw.read(HEADER.size)
    if not head.startswith(MAGIC):
        return None
    if len(head) < len(MAGIC) + 2:
        raise damaged("it ends in its first bytes")
    known = int.from_bytes(head[len(MAGIC) : len(MAGIC) + 2], "big")
    made_by = version_said(head[-32:]) if len(head) == HEADER.size else ""
    if known > FORMAT:
        raise too_new(made_by)
    if len(head) < HEADER.size:
        raise damaged("it ends in its first bytes")
    return Envelope(known, made_by)


def open_sealed(raw: IO[bytes], password: str) -> Opened:
    """What the parcel `raw` holds, to be read from any place. Refused before a key is derived: one
    that is too new, and one that asks scrypt for what no toft does. PARCEL_NOT_OPENED for a wrong
    password, and PARCEL_DAMAGED for one that is not as it was made, or has no end."""
    if envelope_of(raw) is None:
        raise not_a_parcel()
    raw.seek(0)
    head = raw.read(HEADER.size)
    _, known, log2_n, r, p, salt, prefix, test, _ = HEADER.unpack(head)
    if known < 1 or not sealing.accepted(log2_n, r, p):
        raise damaged("what it says of its password is nothing that toft writes")
    cipher = sealing.aesgcm(_NO_CRYPTOGRAPHY)
    if not whole(password):  # half a character: no parcel has such a one
        raise _wrong_password()
    key, wanted = _keys(password, salt, log2_n, r, p)
    if not hmac.compare_digest(test, wanted):
        raise _wrong_password()
    return Opened(raw, cipher(key), head, prefix)


def _wrong_password() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PARCEL_NOT_OPENED",
        "that password does not open the parcel",
        "Capital letters count. toft keeps no password, so it can't help: without it the "
        "parcel stays shut. If you are sure of it, the first bytes of the file were changed: "
        "get it again.",
    )


class Opened(io.BufferedIOBase):
    """What a sealed parcel holds, read frame by frame, each proved before a byte of it is given.
    The last one is opened at once: without it the parcel was cut off."""

    def __init__(self, raw: IO[bytes], cipher: Any, head: bytes, prefix: bytes) -> None:
        self._raw, self._cipher, self._head, self._prefix = raw, cipher, head, prefix
        size = raw.seek(0, os.SEEK_END) - len(head)
        self._count = -(-size // (FRAME + TAG))
        self.size = size - self._count * TAG  # of what it holds
        self._at = 0
        self._held: tuple[int, bytes] = (-1, b"")
        if size - (self._count - 1) * (FRAME + TAG) < TAG or not 0 < self._count <= _MOST:
            raise damaged("its end is missing")
        self._frame(self._count - 1)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = os.SEEK_SET, /) -> int:
        start = {os.SEEK_SET: 0, os.SEEK_CUR: self._at, os.SEEK_END: self.size}[whence]
        if start + offset < 0:
            raise OSError("a place before the start")  # as a file says it, for zipfile
        self._at = start + offset
        return self._at

    def read(self, size: int | None = -1, /) -> bytes:
        left = max(self.size - self._at, 0)
        if size is not None and size >= 0:
            left = min(size, left)
        parts = []
        while left:
            number, at = divmod(self._at, FRAME)
            part = self._frame(number)[at : at + left]
            parts.append(part)
            self._at += len(part)
            left -= len(part)
        return b"".join(parts)

    def _frame(self, number: int) -> bytes:
        if self._held[0] != number:
            self._held = (-1, b"")  # two are never held at once
            self._held = (number, self._opened(number))
        return self._held[1]

    def _opened(self, number: int) -> bytes:
        from cryptography.exceptions import InvalidTag  # present: `aesgcm` imported cryptography

        last = number == self._count - 1
        self._raw.seek(len(self._head) + number * (FRAME + TAG))
        sealed = self._raw.read(FRAME + TAG)
        try:
            nonce = _NONCE.pack(self._prefix, number, last)
            return self._cipher.decrypt(nonce, sealed, self._head)
        except (InvalidTag, ValueError):  # ValueError: shorter than its tag, as the file shrank
            where = f"at {human_size(number * FRAME)} of {human_size(self.size)}"
            raise damaged(
                f"its end is missing, or was changed ({where})"
                if last
                else f"what is {where} is not what was written there"
            ) from None


# -- what both share ---------------------------------------------------------------------------


def damaged(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PARCEL_DAMAGED",
        f"the parcel is damaged: {why}",
        "Get the file again: a copy or a download can stop part way, and a disk can fail. If it "
        "stays so, ask for a new one.",
    )


def not_a_parcel(why: str = "") -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_PARCEL",
        f"that file is no parcel{f': {why}' if why else ''}",
        "Pick a file that toft parcel export made: its name ends in .toft, or in .toft.zip when it "
        "has no password.",
    )


def too_new(made_by: str, why: str = "") -> HandlerError:
    """PARCEL_TOO_NEW, also for a part of one (`why`), by the toft that made it."""
    by = f"toft {made_by}" if made_by else "a newer toft"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PARCEL_TOO_NEW",
        f"the parcel was made by {by}, and this is toft {toft_version() or '?'}, which can't read "
        f"it{f' ({why})' if why else ''}. Nothing was copied",
        "Update toft here, then try it again.",
    )


def _keys(password: str, salt: bytes, log2_n: int, r: int, p: int) -> tuple[bytes, bytes]:
    """The key of the frames, and the test of the password."""
    both = sealing.derive(password, salt, log2_n, r, p, sealing.KEY_BYTES + _TEST)
    return both[: sealing.KEY_BYTES], both[sealing.KEY_BYTES :]


def _made_by() -> bytes:
    return (toft_version() or "").encode("ascii", "replace")[:32]


def version_said(field: bytes) -> str:
    """Which toft a head names. Nothing proved it yet, so it is shown as far as it is a version."""
    text = field.rstrip(b"\0").decode("ascii", "replace")
    return text if text and all(c.isalnum() or c in ".+-" for c in text) else ""
