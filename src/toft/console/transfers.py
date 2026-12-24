"""Files that go through the console: one that a page sends (`Coming`), and one that a page is
given (`Going`). Neither is ever whole in memory.

The body of a request that sends a file is a line of JSON, what the page says of the file, and
then the file's own bytes, as they are: a browser reads those from the disk as it sends them. The
call that stores the file reads it as it comes, on a thread of its own, and the page waits while
the call is behind (`AHEAD`). When the page goes, the connection drops or the console stops, the
call's next read fails, and what it took so far goes with it."""

from __future__ import annotations

import asyncio
import re
import threading
import urllib.parse
from collections import deque
from dataclasses import dataclass
from typing import IO

from toft.core.errors import ErrorCategory, HandlerError

SENT = "application/vnd.toft.file"  # what a page says the body of such a request is
SAID_MAX = 64 * 1024  # of its line of JSON
AHEAD = 4 * 1024 * 1024  # bytes that came and were not read yet
PART = 1024 * 1024  # of a file that a page is given, at once
_RANGE = re.compile(r"bytes=(\d{0,18})-(\d{0,18})", re.ASCII)


def page_left() -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "FILE_NOT_SENT",
        "the page stopped sending the file, or its connection dropped",
        "Nothing of it was kept. Send it again, and keep the page open until it is there.",
    )


class Coming:
    """The bytes of a file that a page sends: the loop gives them (`give`, `end`), and a call on
    another thread reads them (`read`). `size`: how many there are, which the request says."""

    def __init__(self, size: int) -> None:
        self.size = size
        self._loop = asyncio.get_running_loop()
        self._changed = threading.Condition()
        self._parts: deque[bytes] = deque()
        self._held = 0
        self._ended = self._dropped = False
        self._stopped: HandlerError | None = None
        self._room: asyncio.Future[None] | None = None

    async def give(self, part: bytes) -> None:
        """Take `part`, and come back once the next may come. It goes nowhere when the call has
        ended: it needs no more of the file."""
        with self._changed:
            if self._dropped or self._stopped is not None:
                return
            self._parts.append(part)
            self._held += len(part)
            self._changed.notify()
            if self._held < AHEAD:
                return
            room = self._room = self._loop.create_future()
        await room

    def end(self) -> None:
        """The file came whole."""
        with self._changed:
            self._ended = True
            self._changed.notify()

    def stop(self, why: HandlerError) -> None:
        """No more of it comes: the call that reads it fails with `why`. From any thread."""
        with self._changed:
            if self._stopped is None:
                self._stopped = why
            self._parts.clear()
            self._changed.notify()
            self._give_room()

    def drop(self) -> None:
        """The call has ended: what still comes is read by nobody."""
        with self._changed:
            self._dropped = True
            self._parts.clear()
            self._give_room()

    def read(self, size: int, /) -> bytes:
        """At most `size` of the next bytes, `b""` at the end; it waits for them."""
        with self._changed:
            self._changed.wait_for(lambda: self._parts or self._ended or self._stopped)
            if self._stopped is not None:
                raise self._stopped
            if not self._parts:
                return b""
            part = self._parts.popleft()
            if len(part) > size:
                self._parts.appendleft(part[size:])
                part = part[:size]
            self._held -= len(part)
            if self._held < AHEAD:
                self._give_room()
            return part

    def _give_room(self) -> None:
        room, self._room = self._room, None
        if room is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(_done, room)


def _done(room: asyncio.Future[None]) -> None:
    if not room.done():
        room.set_result(None)


@dataclass(frozen=True)
class Going:
    """A file that a page is given: `opened`, its `size`, and what the browser is told of it. One
    `saved` is only ever a download; one `framed` is a PDF that the page shows inside itself."""

    opened: IO[bytes]
    size: int
    media: str
    name: str
    saved: bool = False
    framed: bool = False

    @property
    def headers(self) -> dict[str, str]:
        """What keeps the file from doing anything as a page of the console: it loads and sends
        nothing, and it is no page of the console's (`sandbox`: nothing in it runs, and it has no
        address). A PDF has no `sandbox`, which switches the browser's viewer off: the viewer
        runs it, away from every page, and `toft.console.server` says who may show it."""
        kind = "attachment" if self.saved else "inline"
        named = urllib.parse.quote(self.name.encode("utf-8", "replace"), safe="")
        policy = "default-src 'none'; style-src 'unsafe-inline'; "
        policy += "frame-ancestors 'self'" if self.framed else "frame-ancestors 'none'; sandbox"
        return {
            "Content-Type": "application/octet-stream" if self.saved else self.media,
            "Content-Disposition": f"{kind}; filename*=UTF-8''{named}",
            "Content-Security-Policy": policy,
            "Accept-Ranges": "bytes",
        }


def part_of(asked: str, size: int) -> tuple[int, int] | None:
    """The first byte and the one after the last that a `Range` header asks for, of a file of
    `size`; None for all of it, as for a header that says something else. ValueError for a part
    the file does not have."""
    found = _RANGE.fullmatch(asked.strip())
    if found is None or not any(found.groups()):
        return None
    first, last = found.groups()
    if not first:  # the last so many
        start, end = max(size - int(last), 0), size
    else:
        start, end = int(first), min(int(last) + 1, size) if last else size
        if last and int(last) < start:
            return None
    if start >= end:
        raise ValueError(asked)
    return start, end
