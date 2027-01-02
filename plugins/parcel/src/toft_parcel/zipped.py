"""The zip that every parcel is, with a password or without: what stands where in it, its writer,
and its reader, which trusts nothing that it reads.

```
parcel.json              the head, first: which toft made it, for whom, and each thing with its size
things/TYPE/ID.json      a thing's document (`toft.dispatch.carried`)
things/TYPE/ID/NAME      a file of it
links.json               how the things are linked with each other
contents.json            last: every other file, with its size and its SHA-256
```

So anyone who unpacks one finds JSON and the files themselves, and a toft reads the head alone to
say what is in one of any size.

**The reader** takes a zip by the rules of `files.unpack` (`toft.dispatch.archive_listing`): no path
that leaves its folder, no name that Windows refuses or that is another one's there, no link, no
member that unpacks to far more than it is, and no more than `MEMBERS`. Beside those it holds that
all members together are no larger than the file (they overlap otherwise), that each is packed as
toft packs one (another way may ask for gigabytes of memory to be unpacked with), that they are the
ones of its list and of its head and no other, and that each JSON is as small as toft writes one,
by its bytes and by the values in it. All of it is PARCEL_UNSAFE or PARCEL_DAMAGED before one byte
of a thing is copied, and a file is hashed as it is copied.

**The writer** keeps to the same rules. A text that packs down to nearly nothing would look like a
bomb to them, so one that does is put in as it is (`_as_it_is`)."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import cached_property
from types import MappingProxyType
from typing import IO, Any, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import own_part, personal_part
from toft.core.sizes import human_size
from toft.dispatch.archive_listing import Listing
from toft.dispatch.carried import Carry, Fields, Thing
from toft.dispatch.zips import TooMany, TooMuch, ZipBytes, broken_errors, entries_of
from toft_parcel.base import a_thing
from toft_parcel.sealed import FORMAT, damaged, not_a_parcel, too_new, version_said

HEAD, LINKS, CONTENTS, THINGS = "parcel.json", "links.json", "contents.json", "things"
MEMBERS = 100_000  # files in one: a document has two
JSON_MOST = 16 * 2**20  # bytes of a JSON in one: a document with 100,000 versions has as many
LISTING_MOST = 32 * 2**20  # bytes of the zip's own list, and of `contents.json`
PARTS_MOST = 2_000_000  # values in a JSON: Python takes 64 bytes or more for each
CHUNK = 2**20
FEW = 4 * 2**10  # bytes: with what a zip adds to each, as many of them as there are are no bomb
PACKS = 50  # a text that packs better than this is put in as it is: half of what the reader takes
TRIED = 64 * 2**20  # bytes: a larger text is put in as it is, for it would be read twice
_LEVEL = 6
_WAYS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)  # how toft packs a file
_TYPE = re.compile(r"[a-z][a-z0-9_]{0,49}")
_ZIP = b"PK\x03\x04"  # how a zip begins that has a member


@dataclass(frozen=True, kw_only=True)
class Line:
    """A thing as the head names it. `personal`: it was personal's, and came along with a thing of a
    tenant that names it."""

    type: str
    id: str
    name: str
    kind: str | None
    bytes: int
    personal: bool = False

    @property
    def path(self) -> str:
        return f"{THINGS}/{self.type}/{self.id}"

    def is_of(self, document: Mapping[str, Any]) -> bool:
        """Whether its document says of it what the head does: a look reads the head alone."""
        said = document.get("name", self.name), document.get("kind", self.kind)
        return said == (self.name, self.kind)


@dataclass(frozen=True, kw_only=True)
class Head:
    """What a parcel is. `schemas`: the version of the document of each type in it. `level`: the
    name of the tenant it is from, for the owner alone."""

    parcel: str
    made_by: str
    made_at: str
    for_someone: bool
    level: str | None
    schemas: Mapping[str, int]
    things: Sequence[Line]

    def said(self) -> dict[str, Any]:
        said = asdict(self) | {"format": FORMAT, "schemas": dict(self.schemas)}
        return {"format": said.pop("format"), **said}


@dataclass(frozen=True)
class Content:
    bytes: int
    sha256: str


# -- writing -----------------------------------------------------------------------------------


class ParcelWriter:
    """Writes one parcel, its head first, into `out`, which can't be sought in when it is sealed.
    `wrote` is told of the bytes that were read for it, piece by piece: it may end it there."""

    def __init__(self, out: IO[bytes], head: Head, wrote: Callable[[int], None]) -> None:
        self._zip = zipfile.ZipFile(out, "w", allowZip64=True)
        self._wrote, self._listing = wrote, 0
        self._contents: list[dict[str, Any]] = []
        when = datetime.fromisoformat(head.made_at)
        self._at = (when.year, when.month, when.day, when.hour, when.minute, when.second)
        self._head = head

    def thing(self, line: Line, thing: Thing[Carry]) -> None:
        what = f"what {a_thing(line.type)} ({line.id}) says of itself"
        self._json(f"{line.path}.json", thing.document, _too_much(what, WITHOUT_IT))
        for name, file in thing.files.items():
            self._put(f"{line.path}/{name}", file)

    def end(self, links: Sequence[Mapping[str, Any]]) -> None:
        """Write what links them, and the list of it all. Without it nothing opens the parcel."""
        self._json(LINKS, links, _too_much("the list of the links between its things", TWO))
        self._json(CONTENTS, self._contents, _too_many(), most=LISTING_MOST)
        self._zip.close()

    def __enter__(self) -> Self:
        try:
            self._json(HEAD, self._head.said(), _too_much("the list of its things", TWO))
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        """One that never came to its `end` is left as it is: else Python closes it whenever it
        likes, and writes to a file that is gone."""
        self._zip.fp = None

    def _json(
        self, path: str, value: Any, too_large: HandlerError, most: int | None = None
    ) -> None:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=dict).encode()
        if len(text) > (most or JSON_MOST) or _parts_in(text) > PARTS_MOST:
            raise too_large
        self._put(path, Carry(lambda: iter((text,)), len(text)))

    def _put(self, path: str, file: Carry) -> None:
        self._listing += len(path.encode()) + 100  # what the zip's own list has of it, at most
        if len(self._contents) >= MEMBERS or self._listing > LISTING_MOST:
            raise _too_many()
        info = zipfile.ZipInfo(path, self._at)
        info.external_attr = 0o600 << 16
        info.compress_type = zipfile.ZIP_STORED if _as_it_is(file) else zipfile.ZIP_DEFLATED
        digest, size = hashlib.sha256(), 0
        with self._zip.open(info, "w", force_zip64=True) as member:
            for part in file.parts():
                member.write(part)
                digest.update(part)
                size += len(part)
                self._wrote(len(part))
        self._contents.append({"path": path, "bytes": size, "sha256": digest.hexdigest()})


def _as_it_is(file: Carry) -> bool:
    """Whether a file is put in without packing it: it is packed already, or packs so well that the
    parcel would look like one that fills a disk."""
    if file.compressed or file.bytes > TRIED:
        return True
    if file.bytes <= FEW:
        return False
    packer = zlib.compressobj(_LEVEL, zlib.DEFLATED, -zlib.MAX_WBITS)
    size = packed = 0
    for part in file.parts():
        size += len(part)
        packed += len(packer.compress(part))
    return size > PACKS * (packed + len(packer.flush()))


TWO = "Make two parcels, each with a part of the things."
WITHOUT_IT = "Make the parcel without it: one that holds it alone would be as full."


def _too_many() -> HandlerError:
    what = f"a parcel holds at most {MEMBERS:,} files, and these things have more"
    return HandlerError(ErrorCategory.UNSUPPORTED, "PARCEL_TOO_LARGE", what, TWO)


def _too_much(what: str, hint: str) -> HandlerError:
    """`what`: a part of it that is one JSON. It names no title, which is the owner's."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PARCEL_TOO_LARGE",
        f"{what} is larger than a parcel takes: {human_size(JSON_MOST)}, or {PARTS_MOST:,} values",
        hint,
    )


# -- reading -----------------------------------------------------------------------------------


class ParcelReader:
    """A parcel, open to be read: its head, and then, when they are asked for, its things."""

    def __init__(self, raw: IO[bytes]) -> None:
        """`raw`: the zip, out of its envelope. NOT_A_PARCEL, PARCEL_TOO_NEW, PARCEL_UNSAFE or
        PARCEL_DAMAGED for one that is not to be read."""
        raw.seek(0)
        if raw.read(len(_ZIP)) != _ZIP:
            raise not_a_parcel()
        size = raw.seek(0, 2)
        with reading():
            guarded = ZipBytes(raw, MEMBERS, LISTING_MOST)
            self._zip = _opened(guarded)
            guarded.members = None
            self._files = self._listed(size)
        if next(iter(self._files), None) != HEAD:
            raise not_a_parcel("it has no head")
        said = self._read_json(HEAD)
        with said_wrong("its head can't be read"):
            self.head = head_of(said)

    def _listed(self, size: int) -> dict[str, zipfile.ZipInfo]:
        listing = Listing("it", 2**63, size, MEMBERS)
        try:
            for entry in entries_of(self._zip):
                listing.add(entry)
        except HandlerError as error:
            raise unsafe(_UNSAFE.get(error.code, _OTHER)) from None
        infos = [member.entry for member in listing.files]
        if any(info.compress_type not in _WAYS for info in infos):
            raise unsafe("a file in it is packed in a way that toft never packs one")
        if sum(info.compress_size for info in infos) > size:
            raise unsafe("files in it lie over each other")
        if any(member.name != member.path for member in listing.files):
            raise unsafe(_OTHER)
        return {info.filename: info for info in infos}

    @cached_property
    def contents(self) -> Mapping[str, Content]:
        """Every file but the list itself, as the list has it: exactly those that are there, and
        that the head's things can have."""
        said = self._read_json(CONTENTS, most=LISTING_MOST)
        if not isinstance(said, list):
            raise damaged("its list can't be read")
        with said_wrong("its list can't be read"):
            found = {one.text("path"): _content(one) for one in map(Fields, said)}
        there = {path: info.file_size for path, info in self._files.items() if path != CONTENTS}
        if {path: one.bytes for path, one in found.items()} != there or len(said) != len(found):
            raise damaged("it does not hold what its list says")
        left = there.keys() - {HEAD, LINKS}
        for line in self.head.things:
            left -= {f"{line.path}.json"}
            if f"{line.path}.json" not in there:
                raise damaged("a thing of its head is not in it")
        its = {line.path for line in self.head.things}
        if any("/".join(path.split("/")[:3]) not in its for path in left):
            raise damaged("it holds what its head does not name")
        self._prove(HEAD, self._bytes(HEAD, JSON_MOST), found[HEAD])
        return MappingProxyType(found)

    def document(self, line: Line) -> Mapping[str, Any]:
        said = self._proved_json(f"{line.path}.json")
        if not isinstance(said, dict):
            raise damaged("a document in it can't be read")
        if not line.is_of(said):
            raise damaged("its head calls a thing otherwise than the thing itself does")
        return said

    def links(self) -> list[Mapping[str, Any]]:
        said = self._proved_json(LINKS)
        if not isinstance(said, list) or not all(isinstance(one, dict) for one in said):
            raise damaged("its links can't be read")
        return said

    def files(self, line: Line) -> dict[str, int]:
        """Each file of a thing, and its size."""
        under = f"{line.path}/"
        return {
            path.removeprefix(under): one.bytes
            for path, one in self._files_under.get(under, {}).items()
        }

    @cached_property
    def _files_under(self) -> dict[str, dict[str, Content]]:
        found: dict[str, dict[str, Content]] = {}
        for path, one in self.contents.items():
            parts = path.split("/", 3)
            if len(parts) == 4:
                found.setdefault("/".join(parts[:3]) + "/", {})[path] = one
        return found

    def copy(self, line: Line, name: str, out: IO[bytes], wrote: Callable[[int], None]) -> Content:
        """Copy a file of a thing; PARCEL_DAMAGED when it is not the one of the list."""
        path, digest, size = f"{line.path}/{name}", hashlib.sha256(), 0
        for part in self._parts(path):
            out.write(part)
            digest.update(part)
            size += len(part)
            wrote(len(part))
        found = Content(size, digest.hexdigest())
        if found != self.contents[path]:
            raise damaged("a file in it is not the one that was put in")
        return found

    def _parts(self, path: str) -> Iterator[bytes]:
        with reading(), self._zip.open(self._files[path]) as member:
            while part := member.read(CHUNK):
                yield part

    def _bytes(self, path: str, most: int) -> bytes:
        info = self._files.get(path)
        if info is None:
            raise damaged("a part of it is missing")
        if info.file_size > most:
            raise unsafe("a part of it is larger than any that toft writes")
        return b"".join(self._parts(path))

    def _proved_json(self, path: str) -> Any:
        proof = self.contents.get(path)
        data = self._bytes(path, JSON_MOST)
        if proof is None:
            raise damaged("a part of it is missing")
        self._prove(path, data, proof)
        return _parsed(data)

    @staticmethod
    def _prove(path: str, data: bytes, proof: Content) -> None:
        if hashlib.sha256(data).hexdigest() != proof.sha256:
            raise damaged("a part of it is not the one that was put in")

    def _read_json(self, path: str, most: int = JSON_MOST) -> Any:
        return _parsed(self._bytes(path, most))

    def close(self) -> None:
        self._zip.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _opened(guarded: IO[bytes]) -> zipfile.ZipFile:
    return zipfile.ZipFile(guarded)


def _content(said: Fields) -> Content:
    return Content(said.number("bytes"), said.text("sha256", most=64))


def _parts_in(data: bytes) -> int:
    """About how many values a JSON has, without reading it: a comma stands between two."""
    return data.count(b",")


def _parsed(data: bytes) -> Any:
    if _parts_in(data) > PARTS_MOST:
        raise unsafe("a part of it is larger than any that toft writes")
    try:
        return json.loads(data, parse_constant=_no_number)
    except (ValueError, RecursionError):  # a list in a list in a list, as deep as Python goes
        raise damaged("a part of it can't be read") from None


def _no_number(name: str) -> float:
    raise ValueError(name)


def head_of(said: Any) -> Head:
    """The head, its format first: of one that is newer nothing else is read."""
    found = Fields(said)
    made_by = version_said(found.text("made_by", most=32).encode())
    if found.number("format", least=1) > FORMAT:
        raise too_new(made_by)
    schemas = found.within("schemas")
    things = [_line(one) for one in found.each("things")]
    types = {line.type for line in things}
    head = Head(
        parcel=found.text("parcel", most=26),
        made_by=made_by,
        made_at=found.moment("made_at"),
        for_someone=found.yes("for_someone"),
        level=found.maybe_text("level", most=100),
        schemas={} if schemas is None else {t: schemas.number(t, least=1) for t in types},
        things=things,
    )
    if not is_id(head.parcel) or not things or len({line.id for line in things}) < len(things):
        raise damaged("its head can't be read")
    return head


def _line(said: Fields) -> Line:
    line = Line(
        type=said.text("type", most=50),
        id=said.text("id", most=26),
        name=said.text("name", most=1000),
        kind=said.maybe_text("kind", most=100),
        bytes=said.number("bytes"),
        personal=said.yes("personal"),
    )
    if _TYPE.fullmatch(line.type) is None or not is_id(line.id):
        raise damaged("its head can't be read")
    return line


def line_of(ref: str, type_: str, name: str, kind: str | None, bytes_: int) -> Line:
    """A thing of this toft as the head has it; its `ref` may be one of personal's."""
    personal = personal_part(ref) is not None
    return Line(
        type=type_, id=own_part(ref), name=personal_part(name) or name, kind=kind, bytes=bytes_,
        personal=personal,
    )  # fmt: skip


# -- what is wrong with one --------------------------------------------------------------------

_OTHER = "a file in it is none that toft puts into a parcel"
_UNSAFE = {
    "ARCHIVE_UNSAFE_PATH": "a file in it would be written outside its folder",
    "ARCHIVE_UNSAFE_NAME": "a file in it has a name that Windows refuses",
    "ARCHIVE_UNSAFE_MEMBER": "two files in it are one to Windows or macOS, or one is a link",
    "ARCHIVE_BOMB": "it unpacks to far more than it is",
    "ARCHIVE_TOO_MANY_MEMBERS": f"it holds more than {MEMBERS:,} files",
}


def unsafe(why: str) -> HandlerError:
    """PARCEL_UNSAFE: no toft writes one like that, so somebody made it on purpose."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PARCEL_UNSAFE",
        f"the parcel is not safe to take in: {why}. Nothing was copied",
        "toft writes no parcel like that. Ask whoever sent it for a new one, made by toft.",
    )


@contextmanager
def reading() -> Iterator[None]:
    """What Python's zip reader raises for a file that is broken, as PARCEL_DAMAGED."""
    try:
        yield
    except HandlerError:
        raise
    except TooMany:
        raise unsafe(_UNSAFE["ARCHIVE_TOO_MANY_MEMBERS"]) from None
    except TooMuch:
        raise unsafe("its list is larger than any that toft writes") from None
    except broken_errors():
        raise damaged("a part of it can't be read") from None


@contextmanager
def said_wrong(why: str) -> Iterator[None]:
    """A part of it that says what no toft writes (PARCEL_THING_INVALID), as PARCEL_DAMAGED."""
    try:
        yield
    except HandlerError as error:
        if error.code != "PARCEL_THING_INVALID":
            raise
        raise damaged(why) from None


def size_of(things: Iterable[Line]) -> int:
    return sum(line.bytes for line in things)
