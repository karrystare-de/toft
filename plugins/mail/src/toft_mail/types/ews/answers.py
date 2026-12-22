"""An answer of Exchange, held to be whole before anything is made of it.

exchangelib is made for servers that misbehave: it reads what it can of a page that breaks off,
and leaves out what is no base64 of a file. A list cut short would so pass for a short list, and
half a file for a file. Here each answer is read to its end first (`well_formed`), and a file as
it comes, strictly (`file_in`): what is not whole is a `ValueError`.
"""

from __future__ import annotations

import binascii
import re
from collections.abc import Callable, Iterable, Iterator, Sized
from xml.parsers import expat

MAX_DEPTH = 100  # elements in one another: Exchange's own answers have twenty or so
# of one element, its namespaces among them: Exchange's own have a few, and exchangelib's parser
# compares each with all the others
MAX_ATTRIBUTES = 100
_CONTENT = "http://schemas.microsoft.com/exchange/services/2006/types Content"
# what XML can't hold, which Exchange sends all the same in a subject that has it: a control
# character, as itself or by its number
_REFERENCE = rb"&#(?:x([0-9A-Fa-f]{1,8})|([0-9]{1,8}));"
_NO_TEXT = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]|" + _REFERENCE)
_LONGEST = 12  # bytes of a reference
_MARKUP = {38: b"&amp;", 60: b"&lt;", 62: b"&gt;", 34: b"&quot;", 39: b"&apos;"}
_SPACE = {ord(c): None for c in " \t\r\n"}  # what base64 may be broken into lines with


def well_formed(page: bytes) -> bytes:
    """`page` as XML any parser reads the same, each character no XML can hold a `?`; ValueError
    for one that is no whole document, or defines entities of its own."""
    clean = b"".join(_text_only([page]))
    parser = _parser()
    parser.Parse(clean, True)
    return clean


def file_in(pieces: Iterable[bytes]) -> Iterator[bytes]:
    """The bytes of the one file in an answer's `pieces`, as they come. ValueError for an answer
    that is no whole document, or whose file is not base64 to its end; `NoFile` for one that
    holds none."""
    file, before = _File(), bytearray()
    for piece in _text_only(pieces):
        if not file.begun:
            before += piece
        file.parser.Parse(piece, False)
        if data := file.take():
            yield data
    file.parser.Parse(b"", True)
    if not file.begun:
        raise NoFile(bytes(before))


class NoFile(ValueError):
    """An answer with no file in it: Exchange's error, as a rule. `answer` is all of it."""

    def __init__(self, answer: bytes) -> None:
        super().__init__("an answer without the file")
        self.answer = answer


class _File:
    """The element with the file, base64 decoded so far."""

    def __init__(self) -> None:
        self.begun = self._ended = self._padded = False
        self._text: list[str] = []
        self._left = ""  # up to three characters, of which more follow
        self.parser = _parser(self._start, self._end)
        self.parser.buffer_text = True
        self.parser.CharacterDataHandler = self._characters

    def _start(self, name: str) -> None:
        if self.begun and not self._ended:
            raise ValueError("a file with an element in it")
        if name == _CONTENT:
            if self.begun:
                raise ValueError("more than one file")
            self.begun = True

    def _end(self, name: str) -> None:
        self._ended = self._ended or name == _CONTENT

    def _characters(self, text: str) -> None:
        if self.begun and not self._ended:
            self._text.append(text)

    def take(self) -> bytes:
        text = self._left + "".join(self._text).translate(_SPACE)
        self._text.clear()
        whole = len(text) if self._ended else len(text) - len(text) % 4
        part, self._left = text[:whole], text[whole:]
        if part and self._padded:
            raise ValueError("a file that goes on after its end")
        self._padded = self._padded or part.endswith("=")
        return binascii.a2b_base64(part, strict_mode=True)


def _parser(
    start: Callable[[str], None] = lambda name: None,
    end: Callable[[str], None] = lambda name: None,
) -> expat.XMLParserType:
    """A strict parser: no document type, so no entity, and no nesting or attributes without
    end."""
    parser, depth, spaces = expat.ParserCreate(namespace_separator=" "), 0, 0

    def named(*_: object) -> None:  # a namespace of the element that opens next
        nonlocal spaces
        spaces += 1

    def opened(name: str, attributes: Sized) -> None:
        nonlocal depth, spaces
        depth += 1
        if depth > MAX_DEPTH:
            raise ValueError("elements nested too deep")
        if len(attributes) + spaces > MAX_ATTRIBUTES:
            raise ValueError("an element with too many attributes")
        spaces = 0
        start(name)

    def closed(name: str) -> None:
        nonlocal depth
        depth -= 1
        end(name)

    def refused(*_: object) -> None:
        raise ValueError("a document type")

    parser.StartElementHandler, parser.EndElementHandler = opened, closed
    parser.StartNamespaceDeclHandler, parser.StartDoctypeDeclHandler = named, refused
    return parser


def _text_only(pieces: Iterable[bytes]) -> Iterator[bytes]:
    """`pieces` without what no XML can hold, a reference that two of them share included."""
    left = b""
    for piece in pieces:
        data = left + piece
        at = data.rfind(b"&", -_LONGEST)
        cut = at if at >= 0 and b";" not in data[at:] else len(data)
        data, left = data[:cut], data[cut:]
        yield _NO_TEXT.sub(_character, data)
    yield left


def _character(found: re.Match[bytes]) -> bytes:
    """A character by its number as itself, where XML may hold it: exchangelib takes every
    number for one it may not."""
    if found[1] is None and found[2] is None:
        return b"?"
    number = int(found[1], 16) if found[1] else int(found[2])
    if number in _MARKUP:
        return _MARKUP[number]
    held = number in (9, 10, 13) or 0x20 <= number < 0xD800 or 0xE000 <= number < 0xFFFE
    return chr(number).encode() if held or 0x10000 <= number <= 0x10FFFF else b"?"
