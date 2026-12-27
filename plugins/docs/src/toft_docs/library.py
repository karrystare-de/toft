"""The library: a file the owner collects (a PDF, slides, a picture) as an artifact of its own,
stored once in the module's own scope and embedded in a document by its title (`![[name]]`).

Which one a call names is looked up as a document is (`toft_docs.titled`). Where each is stored is
here and nowhere else: `files/KEY/NAME` in the scope `library`, a folder of its own for each file,
so that two of one name, or of names a disk can't tell apart, never meet. Beside `files/` the
scope has what `docs.edit` could not keep (`toft_docs.unsaved`), which is no library file."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import IO, Any

from toft.contracts import Issue
from toft.core.descriptions import one_line
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id, new_id
from toft.core.mentions import escaped
from toft.core.names import MAX_NAME_BYTES
from toft.core.personal import PREFIX, from_tenant, own_part
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.sizes import Progress
from toft.core.titled import EVERY
from toft.core.titles import TITLE_MAX
from toft.dispatch import HandlerContext
from toft.dispatch.files import safe_name
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import restore_by
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import LIBRARY_FILE, SOURCE_MAX
from toft_docs.library_types import HEAD, FileType, ending_of, type_of
from toft_docs.titled import Named, Titled, Words
from toft_docs.unsaved import LIBRARY

FILES = "files"  # the library's folder of the scope
WORDS = Words(
    code="LIBRARY_FILE",
    a="a library file",
    many="library files",
    show="toft docs library-show",
    every="toft docs library-list",
    find="toft docs library-list",
    restore="toft docs library-restore",
    unarchive="toft artifacts set-status ID active",
    example="toft docs library-add slides.pdf --title 'Kafka slides'",
)
CHUNK = 1024 * 1024
STORED_NAME = 120  # bytes of a stored file's name: its path must stay one that Windows opens
_LARGE = 128 * 1024 * 1024  # what takes long enough to read that a terminal is told how far it is


@dataclass(frozen=True)
class LibraryFile(Named):
    """A library file: its artifact, whether it is one of personal's, and its row in the docs
    catalog (None: adding it stopped halfway)."""

    row: LibraryRow | None

    @property
    def trashed(self) -> bool:
        return self.row is not None and self.row.trashed_at is not None

    @property
    def whole(self) -> LibraryRow:
        """Its row; LIBRARY_FILE_UNFINISHED when adding it stopped before it had one."""
        if self.row is None:
            raise WORDS.error(
                ErrorCategory.CONFLICT,
                "UNFINISHED",
                "that library file has no file: adding it stopped halfway",
                "The file is where it was: add it again with toft docs library-add FILE. This one "
                f"leaves the list with: toft docs library-delete {self.id}",
            )
        return self.row


class LibraryFiles(Titled[LibraryFile]):
    """The library files a call of `context` reaches: its level's own and, from a tenant,
    personal's."""

    TYPE = LIBRARY_FILE
    words = WORDS
    keeps_title = True  # while it is archived too: what documents show is one file

    def of(self, about: Mapping[str, Any], *, personal: bool) -> LibraryFile:
        id_ = Named(about, personal).id
        return LibraryFile(about, personal, self.row(id_, personal=personal))

    def has_row(self, id_: str, *, personal: bool) -> bool:
        return self.row(id_, personal=personal) is not None

    def in_trash(self, catalog: DocsCatalog, ids: Collection[str]) -> set[str]:
        return catalog.library_trash(ids)

    def row(self, id_: str, *, personal: bool = False) -> LibraryRow | None:
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return None
        with catalog:
            return catalog.library_file(id_)

    def of_size(self, size: int) -> bool:
        """Whether a library file has this size: only then may another one hold the same."""
        catalog = self.catalog()
        if catalog is None:
            return False
        with catalog:
            return catalog.has_library_size(size)

    def with_contents(self, size: int, sha256: str) -> list[LibraryFile]:
        """The library files that held this when they were added, those in use first. One in the
        trash only while it can come back, and has its file."""
        catalog = self.catalog()
        if catalog is None:
            return []
        with catalog:
            rows = catalog.library_files("bytes = ? AND sha256 = ?", size, sha256)
        shelf, found = Shelf(self.context), []
        for row in sorted(rows, key=lambda row: row.trashed_at or ""):
            if (gone := row.trashed_at) is not None and (
                clock.now() > restore_by(gone) or shelf.file(row.stored) is None
            ):
                continue
            try:
                one = self.by_id(row.id)
            except HandlerError as exc:  # it lost its artifact: the doctor finds that
                if exc.code != "LIBRARY_FILE_UNREGISTERED":
                    raise
                one = None
            if one is not None:
                found.append(one)
        return found

    def holder(self, title: str, *, but: str | None = None) -> dict[str, Any] | None:
        """The one that has the title and is not in the trash, active or not."""
        rows = self.with_title(title)
        gone = self.gone(r["id"] for r in rows)
        return next((r for r in rows if r["id"] not in gone and r["id"] != but), None)

    def instead_of(self, title: str) -> list[str]:
        """Those in the trash that have the title."""
        return sorted(self.gone(r["id"] for r in self.with_title(title)))

    def gone(self, ids: Iterable[str]) -> set[str]:
        """Those of the level's own that are in the trash."""
        wanted = list(ids)
        catalog = self.catalog() if wanted else None
        if catalog is None:
            return set()
        with catalog:
            return self.in_trash(catalog, wanted)

    def held(self, part: str) -> set[str]:
        """The titles, casefolded, that hold `part` and that no other file can get."""
        self.unsaid(part)
        found = self.context.dispatch(
            "artifacts.find", type=LIBRARY_FILE, name=part, status="all", limit=EVERY,
            level="tenant" if from_tenant(self.tenant) else "personal",
        ).report["artifacts"]  # fmt: skip
        gone = self.gone(r["id"] for r in found)
        titles = {str(r["name"]).casefold() for r in found if r["id"] not in gone}
        self.unsaid(*titles)
        return titles

    def embed(self, id_: str, title: str, *, personal: bool = False) -> str | None:
        """What a document says to show the file: `![[its title]]`. None when no text can: the
        title of one in the trash may be another's by now."""
        ref = PREFIX + id_ if personal else id_
        link = f"![[{escaped(own_part(title))}]]"  # as a text of its own level says it
        said = self.context.dispatch("artifacts.mentioned", texts={ref: [link]}).report["texts"]
        means = said[0]["means"].get(link) if said else None
        if means is None or means["id"] != ref:
            return None
        return link.replace("![[", f"![[{PREFIX}", 1) if personal else link


# -- where they are stored -------------------------------------------------------------------


class Shelf:
    """The library's folder of one level: the tenant's own or, to read from a tenant, personal's."""

    def __init__(self, context: HandlerContext, *, personal: bool = False) -> None:
        self.context, self.personal = context, personal

    def refuse_owners(self) -> None:
        """SCOPE_EXISTS for a scope of the owner's that has the library's name, made before the
        docs module kept it: as `make` does, but making nothing."""
        there = self.context.dispatch("storage.show", check=False, scope=LIBRARY)
        if there.ok and there.report["owner"] != "docs":
            self.make()

    def make(self) -> None:
        """Make the scope, if this is its first use."""
        self.context.dispatch("storage.path", scope=LIBRARY, relative=FILES, write=True)

    def to_write(self, stored: str) -> ScopedPath:
        relative = f"{FILES}/{stored}"
        return self.context.dispatch(
            "storage.path", scope=LIBRARY, relative=relative, write=True
        ).value

    @cached_property
    def _folder(self) -> tuple[ScopedPath, str] | None:
        """The folder, and where it is on disk for people; None while the level has no library."""
        scope = PREFIX + LIBRARY if self.personal else LIBRARY
        found = self.context.dispatch("storage.read_path", check=False, scope=scope, relative=FILES)
        if not found.ok:
            if found.errors[0].code == "SCOPE_NOT_FOUND":
                return None
            found.raise_for_error()
        return found.value, found.report["path"]

    @property
    def folder(self) -> ScopedPath | None:
        return self._folder[0] if self._folder is not None else None

    def file(self, stored: str) -> ScopedPath | None:
        """The stored file, or None when it is not there (any more): gone, or a folder or a link
        in its place."""
        if self.folder is None:
            return None
        path = self.folder / stored
        try:
            return path if path.is_file() and not path.is_link() else None
        except (OSError, HandlerError):
            return None

    def there(self, stored: Iterable[str]) -> set[str]:
        """Those of the stored files that are there, as `file` says it of one."""
        try:
            return set() if self.folder is None else set(self.folder.files_at(stored))
        except (OSError, HandlerError):
            return set()

    def files(self) -> dict[str, int]:
        """Every stored file, as `new_place` names them, with its size: what else is in the folder
        is not the library's."""
        try:
            there = [] if self.folder is None else list(self.folder.files_in_folders())
        except (OSError, HandlerError):
            return {}
        return {place: its.st_size for place, its in there if is_id(place.partition("/")[0])}

    def changed(self, row: LibraryRow) -> bool:
        """Whether the stored file is there and no longer the one that was added: somebody edited
        it in its folder. Its size tells, as nothing here reads a file through to list it."""
        file = self.file(row.stored)
        return file is not None and file.stat().st_size != row.bytes

    def shown(self, stored: str) -> str | None:
        """Where the file is on disk, for people: its name stays out of the call's run history."""
        if self._folder is None:
            return None
        self.context.mark_secret(stored.partition("/")[2])
        return os.sep.join((self._folder[1], *stored.split("/")))

    def remove(self, stored: str) -> str | None:
        """Delete a stored file and its folder, also a read-only one: it is a copy of toft's own.
        Why it could not go, else None: also when it is gone already."""
        path: ScopedPath = self.to_write(stored)
        try:
            path.unlink(missing_ok=True, read_only_too=True)
        except (FileNotFoundError, NotADirectoryError):  # its folder is gone too
            return None
        except HandlerError as exc:
            return exc.message
        except OSError:
            return "it is in use, or you may not change it"
        folder: ScopedPath = path.parent
        with contextlib.suppress(OSError, HandlerError):  # something else is in it: that stays
            folder.rmdir()
        return None


def new_place(name: str) -> str:
    """Where a new file of this name is stored: in a folder of its own, under a name every disk
    takes."""
    return f"{new_id()}/{stored_name(name)}"


def stored_name(name: str) -> str:
    """`name` as a file can have it on every system, not so long that its path is too long."""
    for given in (name, f"_{name}", f"file{ending_of(name)}"):
        ending = ending_of(given)
        most = STORED_NAME - len(ending.encode())
        stem = given.removesuffix(ending).encode("utf-8", "surrogateescape")[:most]
        try:
            made = safe_name(stem.decode("utf-8", "ignore") + ending)
        except HandlerError:  # empty, or a device's name
            continue
        if len(made.encode()) <= MAX_NAME_BYTES:
            return unicodedata.normalize("NFC", made)
    return "file"


# -- reading a file --------------------------------------------------------------------------


@dataclass(frozen=True)
class Seen:
    """What a file holds: its type, its size and its SHA-256."""

    type: FileType
    bytes: int
    sha256: str


def seen_of(row: LibraryRow) -> Seen:
    """What it held as it was added."""
    return Seen(row.type, row.bytes, row.sha256)


def read_through(parts: Iterable[bytes], sink: IO[bytes] | None = None) -> Seen:
    """What the file that comes in these parts holds, each written to `sink` as it comes."""
    digest, size, head = hashlib.sha256(), 0, b""
    for part in parts:
        if len(head) < HEAD:
            head += part[: HEAD - len(head)]
        digest.update(part)
        size += len(part)
        if sink is not None:
            sink.write(part)
    return Seen(type_of(head), size, digest.hexdigest())


def look_at(file: ScopedPath | OutsidePath) -> Seen:
    """Read the file through."""
    with file.open("rb", shared=True) as opened:
        total = os.fstat(opened.fileno()).st_size
        progress = Progress(total, verbs=("reading", "read")) if total > _LARGE else None

        def parts() -> Iterator[bytes]:
            while part := opened.read(CHUNK):
                if progress is not None:
                    progress.add(len(part))
                yield part

        seen = read_through(parts())
        if progress is not None:
            progress.finish()
    return seen


def title_of(name: str) -> str:
    """The title of a file that was given none: its name with its ending, as a title may be."""
    title = unicodedata.normalize("NFC", re.split(r"[\\/]", name)[-1])
    title = "".join(c if c.isprintable() else " " for c in title)
    while True:
        said = title.strip().removeprefix("@").removeprefix(PREFIX)
        if said == title:
            break
        title = said
    ending = ending_of(title)
    stem = title.removesuffix(ending)
    return (stem[: TITLE_MAX - len(ending)] + ending).strip() or "File"


def checked_source(text: str) -> str | None:
    """Where a file came from, as one line; None for nothing."""
    return one_line(text, "source", SOURCE_MAX) if text.strip() else None


# -- the operations' base --------------------------------------------------------------------


class LibraryRead(DocsRead):
    """Base of what only reads the library."""

    @cached_property
    def library(self) -> LibraryFiles:
        return LibraryFiles(self.context)


class LibraryChange(DocsChange):
    """Base of what changes the library: a file that gets a title, or gives one up, changes what
    the documents that say it link to, which is seen to as the operation ends."""

    @cached_property
    def library(self) -> LibraryFiles:
        return LibraryFiles(self.context)

    def shared(self, title: str) -> tuple[Issue, ...]:
        """TITLE_SHARED when a document has the title a library file gets. It may: a text tells
        the two apart."""
        if self.documents.active_with(title) is None:
            return ()
        return (
            Issue(
                "TITLE_SHARED",
                "a document has the same title: [[TITLE]] in a text names the document, and "
                "![[TITLE]] shows this file",
                "It works as it is. To name the file too, give one of the two another title.",
            ),
        )
