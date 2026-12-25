"""`runs.log_find`: the next line of a run's log that has each word that was typed, or the one
before, over the whole of it: what `runs.log` reads a part of, a running job's as it grows.

**What is looked through is what a reader is shown**: each part is scrubbed, with what stands before
and after it, before a word is looked for in it, so that a secret is not found by its letters. The
words themselves are in no run, no error and no answer.

A long log is looked through a part at a time, and an answer takes about a second at most: it gives
a line, or how far it got (`reached`), where the next one goes on, so that who asks can stop. A line
that is longer than `LONG` is looked through in stretches, each as if it were a line, so that a hit
is always near where a page begins to show it."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import accumulate, pairwise

from toft.core.redact import CONNECTION_STRING, MAX_SPAN, REDACTED, Scrubber
from toft.core.search import has_words, missing_words, wanted_words
from toft.runs.catalog import RunCatalog
from toft.runs.logs import Held, held_log
from toft.runs.reading import Read, Report, RunParams, find, invalid

TEXT_MAX = 500  # characters that are looked for, as the page's field takes them
LONG = 32 * 1024  # bytes of one line, from which on it is looked through in stretches
REST = 4 * 1024  # bytes that a stretch is read beyond its end: no word there is cut in two
FIRST, MOST = 128 * 1024, 1024 * 1024  # bytes looked through at once: more each time, up to that
TAKES_S = 0.5  # after so long an answer says how far it got
# what a reader is shown in place of a secret, and so may look for
_SHOWN = f"{REDACTED} {CONNECTION_STRING}"
_LINE_END = re.compile(r"[\r\n]")


@dataclass(frozen=True, kw_only=True)
class LogFindParams(RunParams):
    text: str = field(metadata={"help": "The words that a line of the log must have, any order."})
    after: int | None = field(
        default=None, metadata={"help": "Only lines from this byte on: the `end` of the last hit."}
    )
    before: int | None = field(
        default=None,
        metadata={"help": "The last line before this byte: the `at` of the hit to go back from."},
    )


@dataclass(frozen=True)
class Stretch:
    """A line of a log with its end, or a stretch of one that is very long, by bytes."""

    start: int
    end: int


class LogFind(Read):
    """Find the next line of a run's log that has some words, or the one before (modules only)."""

    name = "runs.log_find"
    params_cls = LogFindParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: LogFindParams) -> Report:
        words = _words(p)
        row = find(cat, p.run_id, elsewhere=self.elsewhere)
        assert cat is not None  # find raised RUN_NOT_FOUND without one
        with held_log(self.context, cat, row) as held:
            if held is None:
                return {"live": False, "size": 0, "found": None, "reached": 0, "done": True}
            search = _Search(held, words)
            back = p.before is not None
            hit, reached = search.back_from(p.before) if back else search.on_from(p.after or 0)
            found = None
            if hit is not None:
                line, lines = search.place_of(hit)
                found = {"at": hit.start, "end": hit.end, "line": line, "lines": lines}
            return {
                "live": held.growing,
                "size": held.size,
                **({"first": held.first} if held.first else {}),
                "found": found,
                "reached": reached,
                "done": hit is None and reached == (held.first if back else search.end),
            }


def _words(p: LogFindParams) -> tuple[str, ...]:
    """The words that are looked for; INVALID_PARAMS for none, and for bounds that name no place."""
    if any(value is not None and value < 0 for value in (p.after, p.before)):
        raise invalid(
            "a position in a log is below 0", "Pass a hit's own `at` or `end`, or neither."
        )
    if p.after is not None and p.before is not None:
        raise invalid(
            "`after` and `before` are both given",
            "Pass one of them: `after` goes on from a hit, `before` goes back from one.",
        )
    if len(p.text) > TEXT_MAX:
        raise invalid(
            f"`text` is longer than {TEXT_MAX} characters", "Look for a few words of the line."
        )
    if not (words := wanted_words(p.text)):
        raise invalid("there is no word in `text`", "Pass the words that the line must have.")
    return words


class _Search:
    """Looks for `words` in a log. A line ends where a page ends it: at a line feed, with or
    without a carriage return before it, or, as a progress bar's do, at a carriage return."""

    def __init__(self, held: Held, words: tuple[str, ...]) -> None:
        self._held, self._words = held, words
        # up to where it is looked through: a line that is still being written waits for its end
        self.end = self._whole_lines() if held.growing else held.size
        # a word that scrubbing may have put there is in no part of the log itself
        self._of_scrubbing = any(
            "<" in word or ">" in word or has_words(_SHOWN, (word,)) for word in words
        )

    def on_from(self, at: int) -> tuple[Stretch | None, int]:
        """The first hit from `at` on, and how far it looked."""
        at, size, until = self._begins_at(at), FIRST, time.monotonic() + TAKES_S
        while at < self.end:
            stop = self._begins_at(at + size)
            hit = next(self._hits(at, stop), None)
            if hit is not None:
                return hit, hit.end
            at, size = stop, min(size * 2, MOST)
            if time.monotonic() > until:
                break
        return None, at

    def back_from(self, at: int) -> tuple[Stretch | None, int]:
        """The last hit before `at`, and how far back it looked."""
        first = self._held.first
        at, size, until = max(first, min(at, self.end)), FIRST, time.monotonic() + TAKES_S
        while at > first:
            start = self._begins_at(at - size)
            hit = next(reversed(list(self._hits(start, at))), None)
            if hit is not None:
                return hit, hit.start
            at, size = start, min(size * 2, MOST)
            if time.monotonic() > until:
                break
        return None, at

    def place_of(self, hit: Stretch) -> tuple[int, int]:
        """The number of the hit's line, and how many lines there are."""
        before = self._line_ends(self._held.first, hit.start)
        last = 0 if self._lines(self.end - 1, self.end) == b"\n" else 1
        return before + 1, before + self._line_ends(hit.start, self.end) + last

    def _hits(self, start: int, stop: int) -> Iterator[Stretch]:
        """The stretches from `start` to `stop`, where one begins, that have the words as a reader
        is shown them: scrubbed, with what is before and after them."""
        read, first, size = self._held.read, self._held.first, self._held.size
        raw, after = read(start, stop), read(stop, min(stop + MAX_SPAN, size))
        if not self._of_scrubbing and missing_words(_text(raw + after[:REST]), self._words):
            return  # most of a log has not got them, which is told many times as fast
        cuts = [*self._begin(start, stop), stop]
        texts = [_text(raw[a - start : b - start]) for a, b in pairwise(cuts)]
        texts += [_text(after[:REST]), _text(after[REST:])]
        before = _text(read(max(first, start - MAX_SPAN), start))
        places = list(accumulate(map(len, (before, *texts[:-1]))))
        shown = Scrubber().scrub_parts("".join((before, *texts)), places)
        for i, (begins, ends) in enumerate(pairwise(cuts)):
            goes_on = ends < self.end and raw[ends - start - 1] not in b"\r\n"
            rest = _LINE_END.split(shown[i + 1][:REST], maxsplit=1)[0] if goes_on else ""
            if self._has(shown[i], rest):
                yield Stretch(begins, ends)

    def _has(self, text: str, rest: str) -> bool:
        """Whether a stretch has the words, one of which may end in the `rest` of its line. When
        that alone has them all, they are the next one's."""
        if not has_words(text + rest, self._words):
            return False
        return not rest or not has_words(rest, self._words) or has_words(text, self._words)

    def _begins_at(self, at: int) -> int:
        """Where the first stretch begins from `at` on; the end when none does."""
        at = max(at, self._held.first)
        while at < self.end:
            stop = min(at + 3 * LONG, self.end)
            if found := self._begin(at, stop):
                return found[0]
            at = stop
        return self.end

    def _begin(self, start: int, stop: int) -> list[int]:
        """Where each stretch begins from `start` to `stop`: each line does, and a line goes on as
        another one at each multiple of `LONG` that it had as much before. That takes no more
        than so much before a place to tell, so it is the same from wherever one looks."""
        first = self._held.first
        begin = max(first, start - LONG - 4)
        data = self._lines(begin, min(stop + 4, self._held.size))
        found = [first] if start <= first < stop else []
        at = data.find(b"\n", max(start - 1 - begin, 0))
        while 0 <= at < stop - 1 - begin:
            found.append(begin + at + 1)
            at = data.find(b"\n", at + 1)
        for cut in range(max(0, start - 3 + LONG - 1) // LONG * LONG, stop, LONG):
            if cut - LONG < first or data.rfind(b"\n", cut - LONG - begin, cut - begin) >= 0:
                continue
            # not inside a character
            place = next((p for p in range(cut, cut + 4) if not _is_inside(data, p - begin)), cut)
            if start <= place < stop:
                found.append(place)
        return sorted(found)

    def _whole_lines(self) -> int:
        """Where the last line that has its end ends."""
        first, stop = self._held.first, self._held.size
        if stop > first and self._held.read(stop - 1, stop) == b"\r":
            stop -= 1  # the line feed that belongs to it may still come
        while stop > first:
            start = max(first, stop - MOST)
            if at := self._lines(start, stop).rfind(b"\n") + 1:
                return start + at
            stop = start
        return first

    def _lines(self, start: int, stop: int) -> bytes:
        """The log's bytes from `start` to `stop`, with one line feed where each line ends."""
        raw = self._held.read(start, min(stop + 1, self._held.size))
        if b"\r" in raw:
            raw = raw.replace(b"\r\n", b" \n").replace(b"\r", b"\n")
        return raw[: stop - start]

    def _line_ends(self, start: int, stop: int) -> int:
        return sum(
            self._lines(at, min(at + 4 * MOST, stop)).count(b"\n")
            for at in range(start, stop, 4 * MOST)
        )


def _is_inside(data: bytes, at: int) -> bool:
    """Whether the byte there goes on with a character."""
    return at < len(data) and data[at] & 0xC0 == 0x80


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")
