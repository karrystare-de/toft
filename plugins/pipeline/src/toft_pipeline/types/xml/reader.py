"""XML documents out of a column of text, one after the other: the only place the pipeline plugin
imports defusedxml, which it does as an XML step begins.

A document is read as it is parsed, with no tree of it in memory. The paths a step looks for are
followed at once (`_Paths`), so what an element costs does not grow with how many there are.

One document can't harm the others, or the process. It may be broken, or made to do harm: then its
row holds nulls, and is counted. Refused is

- **an entity**, or an attribute with a default, that the document declares: a few hundred
  characters of them stand for gigabytes. defusedxml stops at the first entity, and reads nothing
  from outside. An entity that is used, and may be declared in a DTD outside, is refused too:
  expat would leave it out of the text without a word;
- **depth**: more than `MAX_DEPTH` elements in one another;
- **a tag** of over `_LONGEST`, or a comment: the parser holds it as a whole, with each attribute;
- **what it gives**, counted as the memory it takes: `_MOST` at most, and `_TIMES` the document's
  own size, as an element in others that all match gives its text to each.

What is counted says nothing of what the documents hold."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from sys import getsizeof
from typing import Any

import pyarrow as pa

from toft.core.arrow import PIECE_BYTES
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.readers import MAX_DEPTH
from toft_pipeline.types.duckdb.engine import IN_MAIN_OR_A_RUNTIME
from toft_pipeline.xml_paths import XmlPath

ROWS = 10_000  # the most in a batch that comes out
_PART = 2**20  # what the parser is given at a time, in bytes, as all of these
_LONGEST = 16 * 2**20
_MOST = 512 * 2**20
_TIMES, _ALWAYS = 64, 2**20  # a small document gives more than its size: a letter is 50 in Python
LIMITS = (
    f"over {MAX_DEPTH} elements in one another, a tag over {_LONGEST // 2**20} MiB, or values over "
    f"{_MOST // 2**20} MiB or {_TIMES} times its size"
)
_ENTRY = 8  # of a list
_FOUND = 48  # a row, or a value beside its text: its place among those found, and its number


# What a document gives for each value looked for: the rows it makes that have one, by their
# number, as most of many fields may be missing in most of the rows. An empty text stands for what
# is there and empty
type Values = list[dict[int, str]]


class _TooMuch(Exception):
    """A document nested too deep, or that gives too much."""


class _NotFilledIn(Exception):
    """A document that declares attributes with a default, which each of its elements would have, or
    that uses an entity which is declared outside it."""


class _Paths:
    """Several paths, followed at once from the elements they start in. How far they are is one
    number for an element: bit `n` is set when the elements of a path up to its `n`th are found, the
    last of them being this one, or one it is in when any may be between that and the next."""

    def __init__(self, paths: Sequence[XmlPath]) -> None:
        self.start = self.ends = 0
        self.stays = 0  # what an element hands on to those in it as it is
        self.next: dict[str, int] = {}  # by an element's name, what it goes on from
        self.at_end: dict[int, tuple[int, XmlPath]] = {}  # a path and its place, by its last bit
        self.firsts = {place for place, path in enumerate(paths) if path.first}
        bit = 1
        for place, path in enumerate(paths):
            self.start |= bit
            for below, name in path.steps:
                self.next[name] = self.next.get(name, 0) | bit
                self.stays |= bit if below else 0
                bit <<= 1
            self.stays |= bit if path.below else 0
            self.ends |= bit
            self.at_end[bit] = place, path
            bit <<= 1


@dataclass(slots=True)
class _Text:
    """The text of an element as it comes: where the element is, how deep, and which value of which
    row it is. One that listens for the element's `own` text has found something once that comes;
    `parts` is None when another element had it first."""

    depth: int
    row: int
    place: int
    own: bool
    parts: list[str] | None = field(default_factory=list)


class _Document:
    """What one document holds of the paths: a row for each element that `each` leads to, with the
    values of `fields` in it; with no `each` one row, for the document itself."""

    def __init__(self, parser: object, each: _Paths | None, fields: _Paths, size: int) -> None:
        self.rows = 0
        self.values: Values = [{} for _ in fields.at_end]
        self.several = False  # a value was not the only one there
        self._parser, self._each, self._fields = parser, each, fields
        self._listening: list[_Text] = []
        self._left = min(_TIMES * size + _ALWAYS, _MOST)
        self._parts = 0  # the bytes of the texts that wait for the end of an element
        # for each element that is open: how far `each` is, and for the rows it is in how far
        # `fields` are
        self._open: list[tuple[int, list[tuple[int, int]]]] = [(0, [])]
        if each is None:
            self._open[0] = 0, [(self._new_row(), fields.start)]
        else:
            self._open[0] = each.start, []

    def _new_row(self) -> int:
        self.rows += 1
        self._left -= _FOUND
        return self.rows - 1

    def start(self, tag: str, attributes: list[str]) -> None:
        """An element begins."""
        if len(self._open) > MAX_DEPTH:
            raise _TooMuch
        each, fields, name = self._each, self._fields, tag[tag.rfind("}") + 1 :]
        far, rows = self._open[-1]
        inside = []
        for row, at in rows:
            at = ((at & fields.next.get(name, 0)) << 1) | (at & fields.stays)
            if at:
                inside.append((row, at))
                if at & fields.ends:
                    self._take(row, at & fields.ends, attributes)
        if far and each is not None:
            far = ((far & each.next.get(name, 0)) << 1) | (far & each.stays)
            if far & each.ends:
                row = self._new_row()
                inside.append((row, fields.start))
                self._take(row, fields.start & fields.ends, attributes)
        self._open.append((far, inside))
        self._left -= _ENTRY * len(inside)
        if self._left < 0:
            raise _TooMuch

    def _take(self, row: int, ends: int, attributes: list[str]) -> None:
        """Take what the paths that end here, the bits of `ends`, find in this element."""
        while ends:
            bit = ends & -ends
            ends ^= bit
            place, path = self._fields.at_end[bit]
            if path.attribute is None:
                if path.own_text or self._is_first(row, place):
                    self._listen(_Text(len(self._open), row, place, path.own_text))
                continue
            found = _attributes(attributes, path.attribute)
            if found and self._is_first(row, place):
                self.values[place][row] = found[0]
                self._left -= getsizeof(found[0])
                self._is_one(place, len(found) == 1)

    def _is_first(self, row: int, place: int) -> bool:
        """Whether nothing was found before for this value of the row, which now is empty."""
        if row in self.values[place]:
            self._is_one(place, False)
            return False
        self.values[place][row] = ""
        self._left -= _FOUND
        return True

    def _is_one(self, place: int, one: bool) -> None:
        """Say so when a value is not the only `one` there, unless its path does: `//total[1]`."""
        self.several |= not one and place not in self._fields.firsts

    def _listen(self, text: _Text) -> None:
        if not self._listening:
            self._parser.CharacterDataHandler = self._text  # type: ignore[attr-defined]
        self._listening.append(text)

    def _text(self, part: str) -> None:
        here, waits = len(self._open) - 1, False
        for text in self._listening:
            if text.parts is None or (text.own and text.depth != here):
                continue
            if text.own and not text.parts and not self._is_first(text.row, text.place):
                text.parts = None
                continue
            text.parts.append(part)
            waits = True
        size = getsizeof(part) if waits else 0
        self._parts += size
        self._left -= size + _ENTRY * len(self._listening)
        if self._left < 0:
            raise _TooMuch

    def end(self, _tag: str) -> None:
        """The element that began last ends."""
        listening, here = self._listening, len(self._open) - 1
        if listening and listening[-1].depth == here:
            while listening and listening[-1].depth == here:
                text = listening.pop()
                if text.parts:
                    whole = self.values[text.place][text.row] = "".join(text.parts)
                    self._left -= getsizeof(whole)
                    if self._left < 0:  # here too, as hundreds may end one after the other
                        raise _TooMuch
            if not listening:
                self._parser.CharacterDataHandler = None  # type: ignore[attr-defined]
                self._left += self._parts  # none waits any more
                self._parts = 0
        self._open.pop()


def _attributes(attributes: list[str], name: str) -> list[str]:
    """The values of the attributes `name`, of `attributes`, each name before its value: the one
    without a namespace, and then those in one, as they come."""
    found = []
    for n in range(0, len(attributes), 2):
        full = attributes[n]
        if full == name:
            found.insert(0, attributes[n + 1])
        elif full.endswith(name) and full[: -len(name)].endswith("}"):
            found.append(attributes[n + 1])
    return found


def _refuse_default(
    _element: str, _name: str, _type: str, default: str | None, _required: bool
) -> None:
    if default is not None:
        raise _NotFilledIn


# The use of an entity, but for the five that XML has itself, in the group; or what holds none.
# Only for the part of a document behind its DOCTYPE, and once the parser took it: there each of
# these signs is a real one, and what it opens is closed, so no part is looked through twice
_ENTITY = re.compile(
    rb"<!\[CDATA\[.*?\]\]>|<!--.*?-->|<\?.*?\?>"
    rb"|(&(?!(?:amp|lt|gt|quot|apos);)[^\s#&;<][^\s&;<]*;)",
    re.DOTALL,
)


@dataclass
class Found:
    """How the documents of a step went: how many `rows` hold one that is `broken`, is `unsafe`,
    gives `too_much`, or was `read`; and of those read how many `matched`, with an element to
    make a row of or the value looked for, and how many had `several` for one value. `never`
    are the places of the values that were in none."""

    broken: int = 0
    unsafe: int = 0
    too_much: int = 0
    read: int = 0
    matched: int = 0
    several: int = 0
    never: set[int] = field(default_factory=set)


class Documents:
    """Reads the documents of a step, and counts how that goes (`found`). `fields` are the values to
    find, in each element that `each` leads to, or in the whole document."""

    def __init__(self, each: XmlPath | None, fields: Sequence[XmlPath]) -> None:
        self._parse = _parser()
        self._each = None if each is None else _Paths([each])
        self._fields = _Paths(fields)
        self.none: tuple[int, Values] = 1, [{} for _ in fields]  # of a row with no document
        self.found = Found(never=set(range(len(fields))))

    def read(self, text: pa.Buffer) -> tuple[int, Values]:
        """How many rows the document makes, and the values they have. It is one row with none when
        nothing matched, or when it could not be read."""
        found = self.found
        document = self._parse(text, self._each, self._fields, found)
        if document is None:
            return self.none
        found.read += 1
        found.several += document.several
        found.never -= {place for place in found.never if document.values[place]}
        if self._each is None:
            found.matched += bool(document.values[0])
        elif not document.rows:
            return self.none
        else:
            found.matched += 1
        return document.rows, document.values


def _feed(parser: Any, text: pa.Buffer) -> None:
    """Give `parser` the document `text`, a part at a time. The parser says how far it is, or -1
    while it waits for the end of a tag."""
    far = 0
    whole = memoryview(text)
    for end in range(_PART, text.size + _PART, _PART):
        parser.feed(whole[end - _PART : end])
        far = max(far, parser.parser.CurrentByteIndex)
        if min(end, text.size) - far > _LONGEST:
            raise _TooMuch


def _parser() -> Callable[[pa.Buffer, _Paths | None, _Paths, Found], _Document | None]:
    """What parses a document, or counts why it can't be."""
    try:
        from defusedxml import DefusedXmlException
        from defusedxml.ElementTree import DefusedXMLParser, ParseError
    except ModuleNotFoundError:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "DRIVER_MISSING",
            "defusedxml is not installed here, so no XML step can run",
            IN_MAIN_OR_A_RUNTIME,
        ) from None

    def parse(
        text: pa.Buffer, each: _Paths | None, fields: _Paths, found: Found
    ) -> _Document | None:
        # the text is UTF-8 here, whatever its declaration says it was in a file. With a target
        # that takes nothing no tree is built
        parser = DefusedXMLParser(target=object(), encoding="utf-8")
        expat = parser.parser
        document = _Document(expat, each, fields, text.size)
        content: list[int] = []  # where the DOCTYPE ends, if there is one
        expat.StartElementHandler, expat.EndElementHandler = document.start, document.end
        expat.DefaultHandlerExpand = None  # it is told of each text that nobody listens for
        expat.AttlistDeclHandler = _refuse_default
        expat.EndDoctypeDeclHandler = lambda: content.append(expat.CurrentByteIndex)
        try:
            _feed(parser, text)
            parser.close()
            if content and any(match[1] for match in _ENTITY.finditer(text, content[0])):
                raise _NotFilledIn
        except ParseError as exc:
            exc.with_traceback(None)  # ElementTree keeps it where it raised it, with what is there
            found.broken += 1
        except (DefusedXmlException, _NotFilledIn):
            found.unsafe += 1
        except _TooMuch:
            found.too_much += 1
        else:
            return document
        finally:  # each has the other: without this a document would stay until Python looks for it
            expat.StartElementHandler = expat.EndElementHandler = None
            expat.CharacterDataHandler = expat.EndDoctypeDeclHandler = None
        return None

    return parse


# -- the rows that come out ---------------------------------------------------------------------


def rows(
    held: pa.RecordBatchReader, column: str, documents: Documents, columns: Mapping[str, int | None]
) -> tuple[pa.Schema, Iterator[pa.RecordBatch]]:
    """The rows that the documents in `column` of `held` make, in the documents' order: `columns`
    says of each column which of the documents' values it has, or None for one of `held`'s own,
    which is repeated. They come a batch of up to `ROWS` rows and some `PIECE_BYTES` at a time, also
    those of a single document."""
    own = held.schema
    schema = pa.schema(
        [(name, own.field(name).type if n is None else pa.string()) for name, n in columns.items()]
    )
    return schema, _batches(held, column, documents, columns, schema)


def _batches(
    held: pa.RecordBatchReader,
    column: str,
    documents: Documents,
    columns: Mapping[str, int | None],
    schema: pa.Schema,
) -> Iterator[pa.RecordBatch]:
    for batch in held:
        made = _Made(batch.select([name for name, n in columns.items() if n is None]), documents)
        for place, text in enumerate(_texts(batch.column(column))):
            count, values = documents.none if text is None else documents.read(text)
            for own, found in made.pieces(place, count, values):
                arrays = [
                    own.column(name) if n is None else pa.array(found[n], pa.string())
                    for name, n in columns.items()
                ]
                yield pa.RecordBatch.from_arrays(arrays, schema=schema)


def _texts(column: pa.Array) -> Iterator[pa.Buffer | None]:
    """Each text as the bytes it is in the column, None for a null."""
    if isinstance(column, pa.ExtensionArray):
        column = column.storage
    for text in column:
        yield text.as_buffer() if text.is_valid else None


class _Made:
    """The rows made of a batch, until there are enough of them to be one that comes out: which row
    of `own`, the columns that are repeated, each is of, and the values it has."""

    def __init__(self, own: pa.RecordBatch, documents: Documents) -> None:
        self._own = own
        self._fields = len(documents.none[1])
        self._clear()

    def _clear(self) -> None:
        self._taken: list[int] = []
        self._values: list[list[str | None]] = [[] for _ in range(self._fields)]
        self._weight = 0

    def pieces(
        self, place: int, count: int, values: Values
    ) -> Iterator[tuple[pa.RecordBatch, list[list[str | None]]]]:
        """Add the `count` rows that the document in row `place` makes, and give those that are
        enough."""
        last = place == self._own.num_rows - 1
        # one row's own columns are as wide as they came in; of more they are there as often
        width = self._own.slice(place, 1).nbytes if count > 1 else 0
        done = 0
        while done < count:
            most = min(ROWS - len(self._taken), count - done)
            parts = [[found.get(n) or None for n in range(done, done + most)] for found in values]
            while (weight := _weight(parts) + width * most) > PIECE_BYTES - self._weight:
                if most == 1:
                    break
                most = (most + 1) // 2
                parts = [part[:most] for part in parts]
            for held, part in zip(self._values, parts, strict=True):
                held += part
            self._taken += [place] * most
            self._weight += weight
            done += most
            full = len(self._taken) >= ROWS or self._weight >= PIECE_BYTES
            if full or (last and done == count):
                yield self._rows(), self._values
                self._clear()

    def _rows(self) -> pa.RecordBatch:
        first, count = self._taken[0], len(self._taken)
        if self._taken[-1] - first + 1 == count:  # each row once, as every row makes one at least
            return self._own.slice(first, count)
        return self._own.take(pa.array(self._taken, pa.int64()))


def _weight(columns: Sequence[Sequence[str | None]]) -> int:
    """The bytes that the texts in `columns` take."""
    return sum(sum(map(getsizeof, filter(None, column))) for column in columns)
