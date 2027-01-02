"""A parcel's file, opened to be read: with its password, or without one when it has none.

**Who it is from is told by how it came, never by what it says.** Anyone can write "for me" into a
file. Only one that is for me and that opened with a password that I typed is from me; any other is
someone else's (the design, "Taking in")."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import IO, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import is_tenant_name, same_name_key
from toft.core.personal import PERSONAL
from toft.core.scoped_paths import OutsidePath
from toft.core.sizes import human_size
from toft.dispatch import HandlerContext
from toft.dispatch.carried import Carried
from toft_parcel.base import a_thing, sized
from toft_parcel.sealed import envelope_of, open_sealed, too_new
from toft_parcel.zipped import Head, Line, ParcelReader

NOT_NEEDED = Issue(
    "PASSWORD_NOT_NEEDED",
    "the parcel has no password, so the one that you gave opened nothing: anyone can read it, and "
    "anyone can have made it",
    "toft takes it as someone else's, whatever it says of itself. Ask for one with a password if "
    "it should have had one.",
)


@dataclass(frozen=True)
class Parcel:
    """One that is open. `sealed`: it opened with a password."""

    reader: ParcelReader
    sealed: bool
    file_bytes: int
    warnings: tuple[Issue, ...]

    @property
    def head(self) -> Head:
        return self.reader.head

    @property
    def from_me(self) -> bool:
        return self.sealed and not self.head.for_someone

    @property
    def made_in(self) -> str | None:
        """The level that it was made in, when that is to be shown: of one that is surely from me
        (anyone can write a name into a file without a password), and when it is a level's name at
        all, as a password proves who knew it and not that toft wrote what it opened."""
        level = self.head.level
        return level if self.from_me and level is not None and is_tenant_name(level) else None

    def said(self) -> dict[str, Any]:
        """What it is, without what is in it."""
        head = self.head
        return {
            "parcel": head.parcel,
            "sealed": self.sealed,
            "from": "me" if self.from_me else "someone",
            "for_whom": "someone" if head.for_someone else "me",
            "level": self.made_in,
            "made_by": head.made_by,
            "made_at": head.made_at,
            "file_bytes": self.file_bytes,
            "file_size": human_size(self.file_bytes),
        }


@contextmanager
def opened(file: OutsidePath, password: str | None) -> Iterator[Parcel]:
    """The parcel in `file`. Of one with a password nothing is read before that is known but its
    size and its toft: one that is too new is refused first, then PARCEL_PASSWORD_NEEDED."""
    with _raw(file) as raw:
        bytes_ = raw.seek(0, 2)
        envelope = envelope_of(raw)
        if envelope is None:
            stream: IO[bytes] = raw
        elif password is None:
            raise _password_needed(envelope.made_by, bytes_)
        else:
            stream = open_sealed(raw, password)  # type: ignore[assignment]
        unused = envelope is None and password is not None
        with ParcelReader(stream) as reader:
            yield Parcel(reader, envelope is not None, bytes_, (NOT_NEEDED,) if unused else ())


@contextmanager
def _raw(file: OutsidePath) -> Iterator[IO[bytes]]:
    if not file.is_file():
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FILE_NOT_FOUND",
            "`file` names no file",
            "Check the path; a relative one is taken from the folder you run toft in. A parcel's "
            "name ends in .toft or in .toft.zip.",
        )
    try:
        raw = file.open("rb", shared=True)
    except OSError as exc:  # its text names the file
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read `file` ({type(exc).__name__})",
            "Check that you can read it: a file another program holds open can refuse it.",
        ) from None
    with raw:
        yield raw


def _password_needed(made_by: str, bytes_: int) -> HandlerError:
    by = f", made by toft {made_by}" if made_by else ""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PARCEL_PASSWORD_NEEDED",
        f"the parcel has a password ({human_size(bytes_)}{by}), and nothing else of it can be read "
        "before that",
        "Give it: --password - (typed hidden; in Python, the parameter `password`). Whoever made "
        "the parcel has it, toft keeps none.",
    )


# -- where it was made -------------------------------------------------------------------------


def from_another_tenant(
    context: HandlerContext, parcel: Parcel, *, undo: str | None = None
) -> tuple[Issue, ...]:
    """PARCEL_FROM_ANOTHER_TENANT for one that the owner made in a tenant that isn't this level.

    Told by what the parcel says and by what this level is called, as no other level is looked into.
    The name is shown where the report shows it (`Parcel.made_in`). `undo`: the run that took it in,
    when it did."""
    made_in, here = parcel.head.level, context.tenant.name
    if parcel.head.for_someone or made_in is None:
        return ()
    if same_name_key(made_in) in (same_name_key(here), PERSONAL):
        return ()
    it = "the parcel says that it was made in another tenant"
    if parcel.made_in is not None:
        context.mark_secret(made_in)  # no history has the name of another tenant
        it = f"the parcel was made in the tenant {made_in}"
    hints = [] if undo is None else [f"Take it back if that wasn't meant: toft parcel undo {undo}."]
    if here == PERSONAL:
        it += f", and this is {PERSONAL}, which every tenant reads"
        hints.append(  # no command: the terminal would name this level in it
            "To have a thing of a tenant in personal, promote it there: that looks for the "
            "tenant's own words first."
        )
    else:
        it += f", and this is {here}"
        if undo is None:
            hints.append("If that isn't meant, take it in where it was made.")
    return (Issue("PARCEL_FROM_ANOTHER_TENANT", it, " ".join(hints)),)


# -- what this toft can't read -----------------------------------------------------------------


def unreadable(head: Head, line: Line, carried: Mapping[str, Carried]) -> str | None:
    """Why this toft can't take a thing in: nobody here carries its type, or its document is of a
    later version than this toft knows."""
    how = carried.get(line.type)
    if how is None:
        return f"it holds {a_thing(line.type)}, which this toft doesn't know"
    if head.schemas[line.type] > how.schema:
        return f"it holds {a_thing(line.type)} of a later version"
    return None


def newer_parts(head: Head, carried: Mapping[str, Carried]) -> HandlerError | None:
    """PARCEL_TOO_NEW for a parcel with a part that this toft can't read; None: it reads it all."""
    why = next((why for one in head.things if (why := unreadable(head, one, carried))), None)
    return None if why is None else too_new(head.made_by, why)


def shown(line: Line) -> dict[str, Any]:
    return {
        "type": line.type, "id": line.id, "name": line.name, "kind": line.kind,
        **sized(line.bytes), "personal": line.personal,
    }  # fmt: skip
