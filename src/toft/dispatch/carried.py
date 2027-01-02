"""How a module carries its things in a parcel (`ModuleSpec.carried`), by artifact type: the version
of the document it writes each as, and the four hidden operations that the parcel plugin asks.
No module may import another, so each knows its own things and no one else does.

- **`needs`** says of each what comes along with it, and how large it is (`Need`). It reads no file.
  What a thing is only linked to is artifacts' to say.
- **`out`** gives each as a `Thing`: a document, which is plain JSON, and its files. A file is given
  as how to read it, and is read as it is written into the parcel, so nothing is copied twice and
  none is held in memory.
- **`take`** takes things in, each under the id it has, and says what became of each (`Comes`);
  with `dry_run` what would. Then no file is there yet. It proves what it is given as it would a
  person's own words: a parcel comes from anywhere (`Fields`).
- **`back`** is for a take that is taken back: into the trash, where the owner can still have it. Of
  a take that stopped before its end, what nobody ever had goes for good: what is there half, and
  what is still as it came (`as_came`). What somebody changed since goes to the trash then too.

**A document says all that tells its thing from a changed one**, and of a file that lies beside it
what tells it from another: its hash, or the time it was written at. So whether a thing is here
already is told by what a module reads of two documents, its own and the one that came, however
large the thing is; and by a digest of that (`digest_of`), when only one of them is at hand.

**A document has a version of its own** (`schema`). A reader takes one with fields it doesn't know,
so one with more to say keeps the version; one that an older toft would read wrong gets a new one,
and that toft refuses it (`PARCEL_TOO_NEW`)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath

LONGEST_TEXT = 100_000_000  # characters: no text that toft keeps is longer
MOST_COUNTED = 2**31 - 1  # what toft counts up by one at a time never comes near it


@dataclass(frozen=True)
class Carried:
    """How the things of one artifact type are carried: the version of its document, and the
    operations (`<module>.<operation>`)."""

    schema: int
    needs: str  # of `NeedsParams`; reports `things`, each a `Need`
    out: str  # of `OutParams`; its value is a list of `Thing`, each file a `Carry`
    take: str  # of `TakeParams`; the call's value gives each `Thing` in turn, each file `Came`
    back: str  # of `BackParams`


@dataclass(frozen=True, kw_only=True)
class NeedsParams(Params):
    """What `needs` takes."""

    ids: list[str] = field(
        metadata={"help": "Things of the module, each by its id; personal:ID for personal's."}
    )
    for_someone: bool = field(
        default=False,
        metadata={"help": "It is for someone else: what is the owner's alone stays out."},
    )


@dataclass(frozen=True, kw_only=True)
class OutParams(NeedsParams):
    """What `out` takes."""


@dataclass(frozen=True, kw_only=True)
class TakeParams(Params):
    """What `take` takes, beside the things, which are the call's value."""

    names: dict[str, str] = field(
        default_factory=dict,
        metadata={"help": "Those that get another name: ID=NAME.", "unrecorded": True},
    )
    for_someone: bool = field(
        default=False, metadata={"help": "The parcel was made for someone else."}
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say what would become of each, and take none in."}
    )


@dataclass(frozen=True, kw_only=True)
class BackParams(Params):
    """What `back` takes."""

    ids: list[str] = field(metadata={"help": "Things that a take brought, each by its id."})
    as_came: dict[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "Of a take that never ended: the `digest` that `take` said of each, by id. One "
            "that is there half, or is as it came, is deleted for good."
        },
    )


@dataclass(frozen=True)
class Ref:
    """A thing that another one names, as its level calls it."""

    type: str
    id: str  # personal:ID for one of personal's, in a tenant
    name: str


@dataclass(frozen=True, kw_only=True)
class Need:
    """What `needs` says of one thing; of one that is not there it says nothing. `why_not`: why it
    can't be carried, as a sentence goes on after its name ("is in the trash"); None: it can.
    `without`: what of it stays out, as the parcel is for someone else, where its owner would miss
    it ("its draft"); None: nothing."""

    type: str
    id: str
    name: str
    kind: str | None = None
    bytes: int = 0
    needs: Sequence[Ref] = ()  # comes along
    why_not: str | None = None
    without: str | None = None


@dataclass(frozen=True)
class Carry:
    """A file on its way out: how to read it, from its start each time it is asked, and how large it
    is, as far as its module knows before. `compressed`: it is so already (a picture, a Parquet
    file), so it is put in as it is."""

    parts: Callable[[], Iterator[bytes]]
    bytes: int
    compressed: bool = False


@dataclass(frozen=True)
class Came:
    """A file that came: a copy in the temp scope of the take, which storage can move into its place
    (`storage.write_file`, `staged`), and what was found as it was copied."""

    path: ScopedPath
    bytes: int
    sha256: str


@dataclass(frozen=True)
class Thing[F]:
    """A thing in a parcel: its document, and its files by their names (`/` between folders). What
    the document says as `name` and `kind` is what the parcel's head says of the thing."""

    type: str
    id: str
    name: str
    document: Mapping[str, Any]
    files: Mapping[str, F]


class Comes(StrEnum):
    """What becomes of a thing that is taken in."""

    NEW = "new"
    BACK = "back"  # it is in the trash here, the same one: it comes out of it
    HERE = "here"  # the same one is here: nothing is done
    OTHER = "other"  # it is here, and not the same: it stays as it is here
    TAKEN = "taken"  # another one has its name: nothing is taken in until it gets another


def digest_of(document: Mapping[str, Any]) -> str:
    """What tells a document from every other one, short enough to keep."""
    plain = json.dumps(document, sort_keys=True, ensure_ascii=False, default=dict)
    return hashlib.sha256(plain.encode()).hexdigest()


# -- reading what came -------------------------------------------------------------------------


def not_as_it_should(what: str) -> HandlerError:
    """PARCEL_THING_INVALID: `what` is the field's name, never its value, which is the sender's."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PARCEL_THING_INVALID",
        f"the parcel has a thing that toft can't read: {what}. Nothing was taken in",
        "toft never wrote it so: ask whoever made the parcel to make it again.",
    )


@contextmanager
def as_the_parcel_has_it(name: str) -> Iterator[None]:
    """Prove what a document says by the rule that a person's own words are held to: what the rule
    refuses in the block is PARCEL_THING_INVALID, as nobody typed it here."""
    try:
        yield
    except HandlerError as exc:
        raise not_as_it_should(f"its `{name}` is refused, as {exc.message}") from None


def gone_meanwhile() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_MEANWHILE",
        "something that goes into the parcel was renamed or deleted as it was written",
        "Make the parcel again: nothing of this one is left.",
    )


class Fields:
    """What a document says, read field by field. What is not of its kind is PARCEL_THING_INVALID;
    a field that nobody asks for is one that a newer toft wrote, and is left."""

    def __init__(self, given: Any) -> None:
        if not isinstance(given, Mapping):
            raise not_as_it_should("what should have fields has none")
        self._given = given

    def text(self, name: str, *, most: int = LONGEST_TEXT) -> str:
        found = self.maybe_text(name, most=most)
        if found is None:
            raise not_as_it_should(f"`{name}` is missing")
        return found

    def maybe_text(self, name: str, *, most: int = LONGEST_TEXT) -> str | None:
        found = self._given.get(name)
        if found is None:
            return None
        if not isinstance(found, str) or len(found) > most or "\0" in found or not whole(found):
            raise not_as_it_should(f"`{name}` is no text of {most:,} characters at most")
        return found

    def number(self, name: str, *, least: int = 0, most: int = 2**63 - 1) -> int:
        found = self._given.get(name)
        if type(found) is not int or not least <= found <= most:  # a bool is an int to Python
            raise not_as_it_should(f"`{name}` is no whole number from {least} to {most}")
        return found

    def count(self, name: str, *, least: int = 1) -> int:
        """A number that toft goes on counting from: with the highest that a catalog holds, the
        next save would fail."""
        return self.number(name, least=least, most=MOST_COUNTED)

    def maybe_count(self, name: str, *, least: int = 1) -> int | None:
        return None if self._given.get(name) is None else self.count(name, least=least)

    def yes(self, name: str) -> bool:
        found = self._given.get(name, False)
        if not isinstance(found, bool):
            raise not_as_it_should(f"`{name}` is neither true nor false")
        return found

    def moment(self, name: str) -> str:
        """A time in UTC, in the one form in which every catalog keeps it."""
        found = self.text(name, most=40)
        try:
            its = datetime.fromisoformat(found)
        except ValueError:
            its = None
        if its is None or its.utcoffset() != timedelta(0):
            raise not_as_it_should(f"`{name}` is no time in UTC")
        return stamp(its)

    def maybe_moment(self, name: str) -> str | None:
        return None if self._given.get(name) is None else self.moment(name)

    def within(self, name: str) -> Fields | None:
        found = self._given.get(name)
        return None if found is None else Fields(found)

    def each(self, name: str) -> list[Fields]:
        return [Fields(one) for one in self._list(name)]

    def texts(self, name: str, *, most: int = LONGEST_TEXT) -> list[str]:
        return [Fields({name: one}).text(name, most=most) for one in self._list(name)]

    def texts_by_name(self, name: str) -> dict[str, str]:
        found = self.within(name)
        return {} if found is None else {str(key): found.text(key) for key in found._given}

    def _list(self, name: str) -> list[Any]:
        found = self._given.get(name)
        if not isinstance(found, list):
            raise not_as_it_should(f"`{name}` is no list")
        return found


def whole(text: str) -> bool:
    """Whether it can be written: JSON may spell half a character, which no file holds."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True
