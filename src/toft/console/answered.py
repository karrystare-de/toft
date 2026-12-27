"""What the console answered to the requests that change something, so that one that arrives twice
is done once.

The console did what a page asked, and the connection broke before the answer came: the computer
slept, say. The browser then sends the same request again by itself, as it does with any that went
out on a connection it had used before, and the page asks once more when the browser gave up. So the
page gives each request that may change something a key of its own (`Toft-Once`), and whatever
arrives with a key that is known here is not done: it waits for the answer to the first, and gets
the same one. A press of the owner's own has another key, and is done.

**Nothing is done twice for lack of memory.** A key says which start of the console it was made for,
and when (`now`, which the page is told with every answer). A key that is not known here, and that
is of another start, or older than what is still remembered, may be of something that was done: it
is refused (ANSWER_UNKNOWN), and its page looks again at what there is.

**What is kept is in memory alone**, in no history, log or file: the answer as it was sent, for
`KEPT_S`, and of the request only its key and a digest, by which another request with the same key
is told apart. What only read is not kept at all (`Said.again`). A request is let in by the guard
before it comes here, and the token that lets it in is of the same start as what is kept."""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError

ONCE, NOW = "Toft-Once", "Toft-Now"  # the headers of a page's key, and of what it is made of
KEY = re.compile(r"([0-9a-f]{16})\.([0-9]{1,15})\.[0-9a-f]{32}", re.ASCII)
KEPT_S = 5 * 60.0  # after it was given: whoever asks again does so at once
MOST = 1000  # answers
MOST_SIZE = 32 * 1024 * 1024  # bytes of them all


@dataclass(frozen=True)
class Said:
    """An answer. `again`: it is not kept, as nothing came of the request but this: it only read, or
    was not begun. Whoever asks the same again has it done."""

    status: int
    body: bytes = field(repr=False)
    again: bool = False


@dataclass(eq=False)
class _Asked:
    """A request with a key: what it asks for, as a digest, when its key was made, and its answer
    once there is one."""

    asks: bytes = field(repr=False)
    made: int
    said: asyncio.Future[Said] = field(repr=False)
    ended: float | None = None
    size: int = 0


class Answered:
    """The answers of one start of the console. All of it is the loop's alone."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        *,
        kept_s: float = KEPT_S,
        most: int = MOST,
        most_size: int = MOST_SIZE,
    ) -> None:
        self._clock, self._kept_s = clock, kept_s
        self._most, self._most_size = most, most_size
        self._start, self._began = secrets.token_hex(8), clock()
        self._all: dict[str, _Asked] = {}  # by key; those that ended in the order they did
        self._since = -1  # of keys made until then, some that were done are not known any more

    def now(self) -> str:
        """What a page makes a key of: this start of the console, and how long ago that was."""
        return f"{self._start}.{self._ms()}"

    def _ms(self) -> int:
        return int((self._clock() - self._began) * 1000)

    @property
    def held(self) -> int:
        """How many requests are known: those being done, and those whose answer is kept."""
        return len(self._all)

    async def once(self, key: str, asks: bytes, work: Callable[[], Awaitable[Said]]) -> Said:
        """What `work` says, or what it said before for the same `key`. `asks`: the request, as a
        digest: KEY_USED when the key is another one's."""
        self.forget()
        while (one := self._all.get(key)) is not None:
            if one.asks != asks:
                raise _error(
                    ErrorCategory.CONFLICT,
                    "KEY_USED",
                    "another request had this one's key, so this one was not done",
                    "Reload the page, and do it again.",
                )
            said = await asyncio.shield(one.said)  # another one may wait for it too
            if not said.again:
                return said
        one = self._all[key] = _Asked(asks, self._made(key), _future())
        try:
            said = await work()
        except BaseException:  # the console ends before it does
            one.said.cancel()
            raise
        finally:
            del self._all[key]
        if not said.again:
            one.ended, one.size = self._clock(), len(said.body)
            self._all[key] = one  # behind those that ended before it
            asyncio.get_running_loop().call_later(self._kept_s + 1, self.forget)
            self.forget()
        one.said.set_result(said)
        return said

    def _made(self, key: str) -> int:
        """When a key was made that is not known here; refused when it may be of something that was
        done already."""
        found = KEY.fullmatch(key)
        if found is None:
            raise _error(
                ErrorCategory.INVALID_INPUT,
                "INVALID_REQUEST",
                f"the request's {ONCE} is no key",
                "Reload the page: it may be older than the console.",
            )
        start, made = found[1], int(found[2])
        oldest = max(self._since, self._ms() - int(self._kept_s * 1000))
        if start != self._start or made <= oldest:
            raise _error(
                ErrorCategory.CONFLICT,
                "ANSWER_UNKNOWN",
                "the console can't tell whether this was done before: it was started again since, "
                "or it was asked too long ago. So this may be done or not",
                "Look at what shows here now before you do it again.",
            )
        return made

    def forget(self) -> None:
        """Let go of the answers whose time is over, and of the oldest while there are too many."""
        ended = [(key, one) for key, one in self._all.items() if one.ended is not None]
        many, size = len(ended), sum(one.size for _, one in ended)
        for key, one in ended:
            is_over = one.ended is not None and one.ended <= self._clock() - self._kept_s
            if not is_over and many <= self._most and size <= self._most_size:
                return
            del self._all[key]
            many, size = many - 1, size - one.size
            self._since = max(self._since, one.made)


def _future() -> asyncio.Future[Said]:
    return asyncio.get_running_loop().create_future()


def _error(category: ErrorCategory, code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(category, code, message, hint)
