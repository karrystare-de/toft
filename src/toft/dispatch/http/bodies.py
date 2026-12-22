"""An answer's body, read to a limit (light: the transport reads it).

It is read in pieces, unpacked (gzip, deflate) as it comes, and given up at the limit,
whichever size reaches it first: as sent, or unpacked. One that ends before its Content-Length,
or before its packing does, is RESPONSE_INCOMPLETE, never a short answer.
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable, Iterator

from toft.core.errors import HandlerError
from toft.dispatch.http.connection import Again, Connection
from toft.dispatch.http.transport import Answer, TransportFailed

READ_BYTES = 64 * 1024
_LENGTH = re.compile(r"[0-9]{1,18}")


class Body:
    """An answer's body: its bytes unpacked, in pieces, to `limit` at most. `raised_by` is the
    config field that raises the limit, None when none does; `seconds` is the longest it may
    take, however steadily it drips."""

    def __init__(
        self,
        connection: Connection,
        answer: Answer,
        place: str,
        limit: int,
        *,
        raised_by: str | None = None,
        seconds: float | None = None,
    ) -> None:
        self._connection, self._answer, self._place = connection, answer, place
        self._limit, self._raised_by, self._seconds = limit, raised_by, seconds
        self.size = 0  # the bytes given so far

    def chunks(self) -> Iterator[bytes]:
        errors, clock = self._connection.errors, self._connection.transport.clock
        expected = self._expected()
        if expected is not None and expected > self._limit:
            raise self._too_large()
        unpack = self._unpacker()
        started, received = clock(), 0
        while data := self._read():
            received += len(data)
            if received > self._limit:
                raise self._too_large()
            for piece in unpack.pieces(data):
                self.size += len(piece)
                if self.size > self._limit:
                    raise self._too_large()
                yield piece
            if self._seconds is not None and clock() - started > self._seconds:
                raise errors.too_slow(self._place, self._seconds)
        if (expected is not None and received < expected) or not unpack.whole:
            raise Again(errors.incomplete(self._place, self._connection.address))

    def read(self) -> bytes:
        return b"".join(self.chunks())

    def _read(self) -> bytes:
        try:
            return self._answer.read(READ_BYTES)
        except TransportFailed as exc:
            raise self._connection.failed(exc, self._place) from None

    def _expected(self) -> int | None:
        """The length the server says the body has, when it says one that can be compared."""
        if self._answer.header("Transfer-Encoding"):
            return None
        said = (self._answer.header("Content-Length") or "").strip()
        return int(said) if _LENGTH.fullmatch(said) else None

    def _unpacker(self) -> _Plain | _Packed:
        coding = (self._answer.header("Content-Encoding") or "").strip().lower()
        if coding in ("", "identity"):
            return _Plain()
        errors, place = self._connection.errors, self._place
        if coding in ("gzip", "x-gzip", "deflate"):
            return _Packed(lambda: errors.unreadable(place))
        raise errors.encoding_not_supported(place)

    def _too_large(self) -> HandlerError:
        return self._connection.errors.too_large(self._place, self._limit, self._raised_by)


class _Plain:
    whole = True

    def pieces(self, data: bytes) -> Iterator[bytes]:
        yield data


class _Packed:
    """gzip (one member after another) or deflate, unpacked READ_BYTES at a time, so an answer
    that unpacks to a thousand times its size is given up at the limit, never held."""

    def __init__(self, broken: Callable[[], HandlerError]) -> None:
        self._broken = broken
        self._inflate = zlib.decompressobj(zlib.MAX_WBITS | 32)  # its header says which
        self._begun = False

    @property
    def whole(self) -> bool:
        return self._inflate.eof or not self._begun

    def pieces(self, data: bytes) -> Iterator[bytes]:
        while data:
            if self._inflate.eof:  # another member follows; zeros after the last are padding
                data = data.lstrip(b"\0")
                if not data:
                    return
                self._inflate = zlib.decompressobj(zlib.MAX_WBITS | 32)
            self._begun = True
            try:
                piece = self._inflate.decompress(data, READ_BYTES)
            except zlib.error:
                raise self._broken() from None
            if piece:
                yield piece
            data = self._inflate.unused_data if self._inflate.eof else self._inflate.unconsumed_tail
