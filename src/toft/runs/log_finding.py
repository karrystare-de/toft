"""`runs.log_find`: the next line of a run's log that has each word that was typed, or the one
before, over the whole of it: what `runs.log` reads a part of, a running job's as it grows.

**What is found is what a reader is shown.** A log was scrubbed as it was written, or before it was
kept. What still looks like a secret in it is not found by its letters: a line is a hit only when it
has the words once it is scrubbed, with what stands before and after it. The bytes are looked
through first, since most lines have not got the words at all, which is told many times as fast. So
an answer takes some milliseconds longer where a word stands in such a secret, to scrub the text
round it, and as often as it stands there. Nothing else differs: neither what is found nor how far
an answer got (`AT_ONCE`) tells one secret from another. The words themselves are in no run, no
error and no answer.

A long log is looked through a part at a time, and an answer gives a line, or how far it got
(`reached`), where the next one goes on, so that who asks can stop. A line longer than `LONG` is
looked through in stretches, each as if it were a line, so that a hit is always near where a page
begins to show it."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import accumulate, pairwise

from toft.core.redact import CONNECTION_STRING, MAX_SPAN, REDACTED, Scrubber
from toft.core.search import has_words, missing_words, wanted_words
from toft.runs.catalog import RunCatalog
from toft.runs.logs import Held, held_log
from toft.runs.reading import Read, Report, RunParams, find, invalid

TEXT_MAX = 500  # characters that are looked for, as the page's field takes them
LONG = 32 * 1024  # bytes of one line, from which on it is looked through in stretches
REST = 4 * 1024  # bytes of its line that a stretch is read beyond its end: a word may go on there
FIRST, MOST = 128 * 1024, 1024 * 1024  # bytes looked through at once: more each time, up to that
# Bytes after which an answer says how far it got: some 20 ms, up to a second where many lines have
# to be scrubbed. It goes by no clock, which would tell of a word that stands in a secret.
AT_ONCE = 8 * 1024 * 1024
# what a reader is shown in place of a secret, and so may look for
_SHOWN = f"{REDACTED} {CONNECTION_STRING}"
_LINE_END = re.compile(rb"[\r\n]")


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
    """A line of a log with its end, or a stretch of one that is very long, by bytes. `rest`: how
    far its line is read beyond it, as a word may go on there; its own end when the line ends."""

    start: int
    end: int
    rest: int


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
        at, size = self._begins_at(at), FIRST
        until = min(at + AT_ONCE, self.end)
        while at < until:
            stop = self._begins_at(at + size)
            hit = next(self._hits(self._having(at, stop)), None)
            if hit is not None:
                return hit, hit.end
            at, size = stop, min(size * 2, MOST)
        return None, at

    def back_from(self, at: int) -> tuple[Stretch | None, int]:
        """The last hit before `at`, and how far back it looked."""
        first = self._held.first
        at, size = max(first, min(at, self.end)), FIRST
        until = max(at - AT_ONCE, first)
        while at > until:
            start = self._begins_at(at - size)
            hit = next(self._hits(self._having(start, at)[::-1]), None)
            if hit is not None:
                return hit, hit.start
            at, size = start, min(size * 2, MOST)
        return None, at

    def place_of(self, hit: Stretch) -> tuple[int, int]:
        """The number of the hit's line, and how many lines there are."""
        before = self._line_ends(self._held.first, hit.start)
        last = 0 if self._lines(self.end - 1, self.end) == b"\n" else 1
        return before + 1, before + self._line_ends(hit.start, self.end) + last

    def _having(self, start: int, stop: int) -> list[Stretch]:
        """The stretches from `start` to `stop`, where one begins, that have the words in their
        bytes, so that they may be hits; each one, when scrubbing may have put a word there."""
        raw = self._held.read(start, min(stop + REST + 1, self.end))  # 1: is it inside a letter
        if not self._of_scrubbing and missing_words(_text(raw), self._words):
            return []
        found = []
        for begins, ends in pairwise([*self._begin(start, stop), stop]):
            rest = ends
            if ends < self.end and raw[ends - start - 1] not in b"\r\n":  # its line goes on
                rest = self._rest(raw, start, ends)
            if self._of_scrubbing or has_words(
                _text(raw[begins - start : rest - start]), self._words
            ):
                found.append(Stretch(begins, ends, rest))
        return found

    @staticmethod
    def _rest(raw: bytes, start: int, at: int) -> int:
        """Where what is read of a line beyond `at` ends, in a log of which `raw` begins at `start`:
        with the line, or after `REST` bytes, not inside a character."""
        stop = min(at - start + REST, len(raw))
        if (line_end := _LINE_END.search(raw, at - start, stop)) is not None:
            return start + line_end.start()
        while _is_inside(raw, stop):
            stop -= 1
        return start + stop

    def _hits(self, some: Sequence[Stretch]) -> Iterator[Stretch]:
        """Those of `some`, which stand in order, up or down, that have the words as a reader is
        shown them. One is mostly enough, so few are scrubbed at first, and more each time."""
        at, most = 0, MAX_SPAN
        while at < len(some):
            to = at + 1
            while to < len(some) and _apart(some[to - 1], some[to]) < 2 * MAX_SPAN:
                if abs(some[to].start - some[at].start) > most:
                    break
                to += 1
            together = some[at:to]
            yield from (one for one, has in zip(together, self._have(together), strict=True) if has)
            at, most = to, min(most * 2, MOST)

    def _have(self, some: Sequence[Stretch]) -> list[bool]:
        """Whether each of `some`, which stand close together, has the words once it is scrubbed,
        with as much before and after them as a secret may take."""
        read, first, size = self._held.read, self._held.first, self._held.size
        cuts = sorted({place for one in some for place in (one.start, one.end, one.rest)})
        raw = read(cuts[0], cuts[-1])
        texts = [_text(raw[a - cuts[0] : b - cuts[0]]) for a, b in pairwise(cuts)]
        before = _text(read(max(first, cuts[0] - MAX_SPAN), cuts[0]))
        after = _text(read(cuts[-1], min(cuts[-1] + MAX_SPAN, size)))
        places = accumulate(map(len, texts), initial=len(before))
        shown = Scrubber().scrub_parts("".join((before, *texts, after)), list(places))
        nth = {place: n for n, place in enumerate(cuts)}
        return [
            self._has(
                "".join(shown[nth[one.start] : nth[one.end]]),
                "".join(shown[nth[one.end] : nth[one.rest]]),
            )
            for one in some
        ]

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


def _apart(one: Stretch, other: Stretch) -> int:
    """The bytes between two stretches, whichever comes first."""
    return max(other.start - one.rest, one.start - other.rest)


def _is_inside(data: bytes, at: int) -> bool:
    """Whether the byte there goes on with a character."""
    return at < len(data) and data[at] & 0xC0 == 0x80


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")
