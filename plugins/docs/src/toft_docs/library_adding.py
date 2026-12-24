"""Adding a file to the library: everything that would refuse it first, then the file, then its
artifact, then its row.

The file comes before its artifact, so no library file is ever listed that has nothing behind it.
One that stops between the two leaves a stored file that no list has. A copy is deleted again. A
file that was *moved* in is the only one there is, so it stays, whatever happens after it:
`docs.doctor --repair` lists it (LIBRARY_FILE_UNLISTED).

The same bytes are stored once: a file that is in the library already is not added again, and the
answer is the one that is there. When that one's stored file is gone, this one takes its place."""

from __future__ import annotations

import io
import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import stamp
from toft.core.descriptions import checked_tags, description, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import home_hidden, seen
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.sizes import human_size
from toft.core.titles import checked_title, of_title
from toft.dispatch import HandlerContext, Outcome, Request
from toft.dispatch.files import onto_disk
from toft_docs import clock
from toft_docs.documents import Documents
from toft_docs.library import (
    CHUNK,
    FILES,
    WORDS,
    LibraryChange,
    LibraryFile,
    LibraryFiles,
    Seen,
    Shelf,
    checked_source,
    look_at,
    new_place,
    read_through,
    seen_of,
    title_of,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import (
    LIBRARY_FILE,
    DetailsParams,
    LibraryAddParams,
    LibraryPutBackParams,
    LibraryPutParams,
)
from toft_docs.titled import REPAIR
from toft_docs.titles import give, put_away
from toft_docs.unsaved import LIBRARY

ANOTHER = "Pick another title with --title, or leave it out: the file's name is numbered then."
# what storage says of a copy names its own command: here the file is added by docs'
_HINTS = {
    "COPY_NOT_CONFIRMED": "Nothing was added. Run it again with --confirm (confirm=True), or "
    "--dry-run to see the size first.",
    "RESOURCE_BUSY": "Close the program that has the file open, or leave out --mode move to add "
    "a copy.",
    "MOVE_NOT_PERMITTED": "Leave out --mode move to add a copy, or move it as a user who may "
    "change that folder.",
    "MOVE_SOURCE_HAS_LINKS": "Pass the file itself, or leave out --mode move to add a copy.",
    "HARD_LINKED_FILE": "Make a copy of the file, and add that.",
}


def said(error: Issue) -> HandlerError:
    """What refused a copy into the library, in this operation's own words."""
    return HandlerError(
        error.category, error.code, error.message, _HINTS.get(error.code, error.hint)
    )


# -- what is added ---------------------------------------------------------------------------


@dataclass
class Placed:
    """How a file got into the library: whether it was moved there, why its original is still
    where it was (a move that could not delete it), and what else is to be said."""

    moved: bool = False
    kept: Issue | None = None
    warnings: tuple[Issue, ...] = ()
    looked: Seen | None = None  # what the stored file holds, when that is known already


class Incoming(ABC):
    """A file on its way into the library."""

    name: str  # its name, as it was
    bytes: int
    came_from: str | None  # where it was, when the owner names no source

    @abstractmethod
    def look(self) -> Seen:
        """What it holds, read through."""

    @abstractmethod
    def refuse(self, shelf: Shelf) -> bool:
        """Raise what storing it would refuse, storing nothing; whether it would ask first."""

    @abstractmethod
    def store(self, stored: str) -> Placed:
        """Put it at `stored` in the library."""

    def only_there(self) -> bool:
        """Whether the library has the only one there is now: it was moved in."""
        return False


class Source(Protocol):
    """Where a file's bytes are read from as they come, `b""` at their end."""

    def read(self, size: int, /) -> bytes: ...


class Sent(Incoming):
    """A file that a program has, or a page sends: a pasted picture, one dropped on a page. It
    comes into a temp scope, a part at a time, and moves into the library once it is whole and
    nothing refuses it; so one that stops on its way leaves nothing."""

    came_from = None

    def __init__(self, context: HandlerContext, name: str, source: Source, size: int) -> None:
        self.context, self.name, self.source, self.bytes = context, name, source, size
        self._came: tuple[ScopedPath, Seen] | None = None

    @contextmanager
    def received(self) -> Iterator[None]:
        """Take the file in; what the block did not store is deleted as it ends."""
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="library", session=session)
        try:
            staged: ScopedPath = made.value / "file"
            with onto_disk(staged, "the file") as sink:
                looked = read_through(self._parts(), sink)
            if looked.bytes != self.bytes:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "FILE_NOT_WHOLE",
                    f"the file did not come whole: {looked.bytes:,} of {self.bytes:,} bytes",
                    "Nothing was added. Send it again.",
                )
            self._came = staged, looked
            yield
        finally:
            self.context.dispatch("storage.temp_discard", check=False, scope=made.report["scope"])

    def _parts(self) -> Iterator[bytes]:
        left = self.bytes + 1  # one more would be another file than was said
        while left > 0 and (part := self.source.read(min(left, CHUNK))):
            left -= len(part)
            yield part

    @property
    def _whole(self) -> tuple[ScopedPath, Seen]:
        assert self._came is not None, "the file is looked at once it was received"
        return self._came

    def look(self) -> Seen:
        return self._whole[1]

    def refuse(self, shelf: Shelf) -> bool:
        return False  # its size was asked about before it came

    def store(self, stored: str) -> Placed:
        staged, looked = self._whole
        self.context.dispatch(
            "storage.write_file",
            scope=LIBRARY,
            path=f"{FILES}/{stored}",
            staged=str(staged.os_path_to_read()),
        )
        return Placed(looked=looked)


class OnDisk(Incoming):
    """A file outside toft, copied, or moved when the owner says so."""

    def __init__(
        self,
        context: HandlerContext,
        file: OutsidePath,
        given: str,
        *,
        move: bool = False,
        confirm: bool = False,
    ) -> None:
        """`given`: the name of the param that has the path."""
        self.context, self.file, self.given = context, file, f"`{given}`"
        self.move, self.confirm = move, confirm
        try:
            if file.is_dir():
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "NOT_A_FILE",
                    f"{self.given} is a folder, and the library takes files",
                    "Add its files one by one, or keep the folder in a scope: "
                    "toft storage copy-in SCOPE FOLDER",
                )
            if not file.is_file():
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "FILE_NOT_FOUND",
                    f"{self.given} names no file",
                    "Check the path; a relative one is taken from the folder you run toft in.",
                )
            self.bytes = file.stat().st_size
        except OSError as exc:  # its text names the file, and so the title: its type only
            raise self.unread(exc) from None
        self.name = file.name
        self.came_from = home_hidden(file.absolute)
        for secret in (self.name, file.absolute, self.came_from):
            context.mark_secret(secret)  # storage's runs name the file it copies

    def look(self) -> Seen:
        try:
            return look_at(self.file)
        except OSError as exc:
            raise self.unread(exc) from None

    def refuse(self, shelf: Shelf) -> bool:
        if self.move and self.file.is_link():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "MOVE_SOURCE_HAS_LINKS",
                f"{self.given} is a link, so moving it would leave the file it leads to",
                _HINTS["MOVE_SOURCE_HAS_LINKS"],
            )
        if shelf.folder is not None:
            return bool(self._copy(LIBRARY, f"{FILES}/{new_place(self.name)}", dry_run=True))
        # the scope is made by the first file: until then a temp scope, on the same disk, stands
        # for it. A move there is a rename, which asks nothing and has no limit
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="library", session=session)
        try:
            if self.move and self._on_disk_of(made.value):
                return False
            return bool(self._copy(made.report["scope"], "file", dry_run=True, move=False))
        finally:
            self.context.dispatch("storage.temp_discard", check=False, scope=made.report["scope"])

    def _on_disk_of(self, folder: ScopedPath) -> bool:
        ours, theirs = self.file.os_path_to_read(), folder.os_path_to_read()
        return os.stat(ours).st_dev == os.stat(theirs).st_dev

    def store(self, stored: str) -> Placed:
        before = self._now()
        done = self._copied(LIBRARY, f"{FILES}/{stored}", confirm=self.confirm)
        if not self.move:
            if before.moved(self._now()):
                raise changed_meanwhile()
            return Placed(warnings=done.warnings)
        kept = next((e for e in done.errors if e.code == "ORIGINAL_KEPT"), None)
        if kept is not None:
            kept = replace(
                kept,
                message="the file is in the library, but it could not be deleted where it was: "
                "it is in use, or read-only",
                hint="Delete it yourself once it is free.",
            )
        return Placed(moved=kept is None, kept=kept, warnings=done.warnings)

    def only_there(self) -> bool:
        return self.move and not self.file.lexists()

    def _now(self) -> Any:
        try:
            return seen(self.file.stat, rests_s=0)
        except OSError as exc:
            raise self.unread(exc) from None

    def _copy(self, scope: str, path: str, *, dry_run: bool, move: bool | None = None) -> Any:
        done = self._copied(scope, path, confirm=self.confirm, dry_run=dry_run, move=move)
        return done.report.get("would_prompt")

    def _copied(
        self,
        scope: str,
        path: str,
        *,
        confirm: bool,
        dry_run: bool = False,
        move: bool | None = None,
    ) -> ExecutionResult:
        done = self.context.dispatch(
            "storage.copy_in",
            check=False,
            scope=scope,
            # the bound, absolute path: one named like SCOPE:PATH is never read in a scope
            source=self.file.absolute,
            path=path,
            mode="move" if (self.move if move is None else move) else "copy",
            confirm=confirm,
            dry_run=dry_run,
        )
        if done.status not in (Status.SUCCESS, Status.PARTIAL):
            raise said(done.errors[0]) from None
        return done

    def unread(self, exc: OSError) -> HandlerError:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read {self.given} ({type(exc).__name__})",
            "Check that you can read it: a file another program holds open can refuse it.",
        )


def changed_meanwhile() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SOURCE_CHANGED",
        "the file changed while it was copied, so the copy was not kept",
        "Something wrote to it meanwhile: run this again once it is finished. The file itself is "
        "untouched.",
    )


def other_file(id_: str, row: LibraryRow, looked: Seen) -> HandlerError:
    """Why a file is not the one that is missing: LIBRARY_FILE_OTHER, with both sizes."""
    wanted, given = (
        human_size(n) if n < 1024 else f"{human_size(n)} ({n:,} B)"
        for n in (row.bytes, looked.bytes)
    )
    how = (
        f"it holds {given}, and the missing one held {wanted}"
        if looked.bytes != row.bytes
        else f"both hold {given}, but not the same"
    )
    return WORDS.error(
        ErrorCategory.CONFLICT,
        "OTHER",
        f"that is another file than the missing one: {how}",
        "Give the file that was added. Without it, add the one you have: toft docs library-add "
        f"FILE, and delete the one that is missing: toft docs library-delete {id_}",
    )


# -- what the owner says of it ---------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Details:
    """What the owner said of the file, checked. `title` None: the file's name."""

    title: str | None = None
    source: str | None = None
    tags: list[str] | None = None
    description: str | None = None


# -- adding ----------------------------------------------------------------------------------


@dataclass
class Report:
    """What the call says at its end."""

    values: dict[str, Any]
    warnings: list[Issue] = field(default_factory=list)
    kept: Issue | None = None

    def outcome(self) -> Outcome:
        ids = (self.values["id"],) if self.values.get("id") else ()
        errors = (self.kept,) if self.kept is not None else ()
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, self.values, tuple(self.warnings), errors, artifacts=ids)


class Adding(LibraryChange):
    """Base of what adds a file to the library."""

    history_keys = ("id", "bytes", "added", "moved", "dry_run")

    def details(self, p: DetailsParams) -> Details:
        """Everything the owner said, refused now if it can't be kept."""
        title = None
        if p.title is not None:
            title = self.library.new_title(p.title, self.name)
            refuse_secret(title, "title")
        return Details(
            title=title,
            source=checked_source(p.source) if p.source is not None else None,
            tags=checked_tags(p.tags) if p.tags else None,
            description=description(p.description),
        )

    def add(self, incoming: Incoming, p: DetailsParams, *, dry_run: bool = False) -> Outcome:
        shelf = Shelf(self.context)
        details = self.details(p)
        self.library.unsaid(incoming.name)
        looked = None
        for twin in self.library.of_size(incoming.bytes):
            looked = looked or incoming.look()
            if twin.whole.sha256 == looked.sha256 and not shelf.changed(twin.whole):
                return self.there_already(shelf, incoming, twin, details, dry_run=dry_run)
        title = details.title
        if title is not None:
            self.refuse_taken(title)
        else:
            title = self.library.free_title(own_title(incoming.name))
        self.library.unsaid(title)
        shared = self.shared(title)
        shelf.refuse_owners()
        would_ask = incoming.refuse(shelf)
        if dry_run:
            looked = looked or incoming.look()
            values = self.report(None, title, incoming.name, looked, added=True)
            values |= {"would_prompt": would_ask, "dry_run": True}
            return Report(values, [*shared]).outcome()
        shelf.make()
        stored = new_place(incoming.name)
        self.library.unsaid(stored.partition("/")[2])
        with self.undone(shelf, stored, incoming):
            placed = incoming.store(stored)
            looked = placed.looked or look_at(shelf.to_write(stored))
            id_, title, numbered = register(self.library, self.documents, title, looked, details)
            source = details.source if details.source is not None else incoming.came_from
            keep(self.documents, id_, stored, incoming.name, looked, source)
        report = Report(self.report(id_, title, incoming.name, looked, added=True))
        report.warnings, report.kept = [*placed.warnings, *shared], placed.kept
        if numbered and details.title is not None:
            report.warnings.append(
                Issue(
                    "TITLE_NUMBERED",
                    "another library file got that title meanwhile, so this one has a number",
                    f"Give it another: toft docs library-rename {id_} NEW-TITLE",
                    ErrorCategory.CONFLICT,
                )
            )
        report.values |= {
            "moved": placed.moved,
            "path": Shelf(self.context).shown(stored),
            "embed": self.library.embed(id_, title),
            "dry_run": False,
        }
        return report.outcome()

    # -- the same file, there already ----------------------------------------------------------

    def there_already(
        self,
        shelf: Shelf,
        incoming: Incoming,
        twin: LibraryFile,
        details: Details,
        *,
        dry_run: bool,
    ) -> Outcome:
        """The same file is in the library, or in its trash: nothing is added, and the one it is
        stays as it is. One whose stored file is gone gets this one."""
        row, placed = twin.whole, Placed()
        gone = shelf.file(row.stored) is None
        would_ask = incoming.refuse(shelf) if gone else False
        if gone and not dry_run:
            placed = self.give_back(shelf, incoming, row)
            shelf = Shelf(self.context)
        looked = seen_of(row)
        report = Report(self.report(twin.id, twin.title, row.name, looked, added=False))
        report.kept = placed.kept
        report.warnings += placed.warnings
        report.values |= {
            "moved": placed.moved,
            "path": shelf.shown(row.stored),
            "embed": self.library.embed(twin.id, twin.title),
            "status": "trashed" if twin.trashed else twin.about["status"],
            "dry_run": dry_run,
        }
        if dry_run:
            report.values["would_prompt"] = would_ask
        would = "would be" if dry_run else "is"
        what = (
            f"the same file is in the library already, and its stored file was gone: it {would} "
            "back"
            if gone
            else "the same file is in the library's trash, so it was not added again"
            if twin.trashed
            else "the same file is in the library already, so it was not added again"
        )
        put_aside = twin.about["status"] == "archived" and not twin.trashed
        archived = " It is archived." if put_aside else ""
        ignored = [n for n in ("title", "source", "tags", "description") if getattr(details, n)]
        if ignored:
            what += f". What you gave with it ({', '.join(ignored)}) changed nothing"
        report.warnings.append(
            Issue(
                "LIBRARY_FILE_THERE",
                what + "." + archived,
                f"Bring it back: {WORDS.restore} {twin.id}"
                if twin.trashed
                else f"See it: {WORDS.show} {twin.id}",
                ErrorCategory.CONFLICT,
            )
        )
        return report.outcome()

    # -- one whose stored file is gone ---------------------------------------------------------

    def give_back(self, shelf: Shelf, incoming: Incoming, row: LibraryRow) -> Placed:
        """Store a file where the one of `row` is missing: what is there then holds the same."""
        shelf.make()
        self.library.unsaid(row.stored.partition("/")[2])
        with self.undone(shelf, row.stored, incoming, back=True):
            placed = incoming.store(row.stored)
            if look_at(shelf.to_write(row.stored)).sha256 != row.sha256:
                raise changed_meanwhile()
        return placed

    def put_back(self, incoming: Incoming, ref: str, *, dry_run: bool = False) -> Outcome:
        """Give a library file its missing file again. Only the same one: it is known by its
        checksum, and a document would show another as if it were this one."""
        found, shelf = self.missing(ref)
        row = found.whole
        self.library.unsaid(incoming.name)
        looked = incoming.look()
        if looked.sha256 != row.sha256:
            raise other_file(found.id, row, looked)
        would_ask = incoming.refuse(shelf)
        placed = Placed() if dry_run else self.give_back(shelf, incoming, row)
        report = Report(self.report(found.id, found.title, row.name, looked, added=False))
        del report.values["added"]
        report.warnings, report.kept = [*placed.warnings], placed.kept
        report.values |= {"path": Shelf(self.context).shown(row.stored), "dry_run": dry_run}
        report.values |= {"would_prompt": would_ask} if dry_run else {"moved": placed.moved}
        return report.outcome()

    def missing(self, ref: str) -> tuple[LibraryFile, Shelf]:
        """The library file `ref` names, whose file is gone; LIBRARY_FILE_NOT_MISSING when it is
        there."""
        found, shelf = self.library.to_change(ref, self.name), Shelf(self.context)
        if shelf.file(found.whole.stored) is not None:
            raise WORDS.error(
                ErrorCategory.CONFLICT,
                "NOT_MISSING",
                "that library file has its file",
                f"See where: {WORDS.show} {found.id}. A newer one is a file of its own: toft "
                "docs library-add FILE, then link the two with supersedes.",
            )
        return found, shelf

    # -- its artifact and its row --------------------------------------------------------------

    def refuse_taken(self, title: str) -> None:
        """LIBRARY_FILE_EXISTS when another active one has the title. One whose delete stopped
        halfway gives it up."""
        holder = self.library.active_with(title)
        if holder is None:
            return
        row = self.library.row(holder)
        if row is not None and row.trashed_at is not None:
            put_away(self.documents, holder, title, trashed=True)
            return
        raise WORDS.exists(holder, ANOTHER)

    @contextmanager
    def undone(
        self, shelf: Shelf, stored: str, incoming: Incoming, *, back: bool = False
    ) -> Iterator[None]:
        """What fails in the block leaves no copy in the library. A file that was moved there is
        the only one there is: it stays, and the error says so. `back`: it is the missing one of
        a library file, not one of its own."""
        try:
            yield
        except BaseException as exc:
            if not back and self.is_listed(stored):  # the doctor of another process was here
                pass
            elif not incoming.only_there():
                shelf.remove(stored)
            elif isinstance(exc, HandlerError):
                exc.hint = f"{exc.hint} The file is in the library, in no list yet: {REPAIR}"
            raise

    def is_listed(self, stored: str) -> bool:
        """Whether a library file has this stored one."""
        catalog = self.documents.catalog()
        if catalog is None:
            return False
        with catalog:
            return bool(catalog.library_files("stored = ? AND trashed_at IS NULL", stored))

    @staticmethod
    def report(
        id_: str | None, title: str, name: str, looked: Seen, *, added: bool
    ) -> dict[str, Any]:
        return {
            "id": id_,
            "title": title,
            "name": name,
            "type": looked.type.words(name),
            "kind": looked.type.kind,
            "bytes": looked.bytes,
            "size": human_size(looked.bytes),
            "added": added,
        }


def own_title(name: str) -> str:
    """The title a file gets of its name. One that looks like a secret can't be a title."""
    title = title_of(name)
    try:
        refuse_secret(title, "title")
        return checked_title(title, "title", WORDS.example)
    except HandlerError as exc:
        hint = "Give the file a title: --title 'Kafka slides'"
        message = exc.message.replace("`title`", "the file's name, which is its title,", 1)
        raise HandlerError(exc.category, exc.code, message, hint) from None


def register(
    library: LibraryFiles, documents: Documents, title: str, looked: Seen, details: Details
) -> tuple[str, str, bool]:
    """Make a stored file's artifact: its id, its title, and whether that is numbered, as another
    file got the one it was to have since that was looked at."""
    numbered = False
    while True:
        give(documents, title)
        made = library.context.dispatch(
            "artifacts.register",
            check=False,
            type=LIBRARY_FILE,
            name=title,
            kind=looked.type.kind,
            tags=details.tags,
            description=details.description,
        )
        if made.ok:
            return str(made.report["id"]), title, numbered
        if made.errors[0].code != "ARTIFACT_EXISTS":
            error = made.errors[0]
            raise of_title(HandlerError(error.category, error.code, error.message, error.hint))
        title, numbered = library.free_title(title), True
        library.unsaid(title)


def keep(
    documents: Documents, id_: str, stored: str, name: str, looked: Seen, source: str | None
) -> None:
    """Write its row; without one it is no library file, so its artifact goes again."""
    row = LibraryRow(
        id=id_,
        stored=stored,
        name=name,
        media=looked.type.media,
        bytes=looked.bytes,
        sha256=looked.sha256,
        source=source,
        added_at=stamp(clock.now()),
    )
    try:
        with documents.to_write() as catalog:
            catalog.add_library_file(row)
    except BaseException:
        documents.context.dispatch("artifacts.remove", check=False, id=id_)
        raise


class LibraryAdd(Adding):
    """Add a file to the library: a PDF, slides, a picture, any file you collect.

    It is copied, and stays where it is unless you say --mode move. The same file is kept once. A
    document shows it where it says ![[TITLE]]."""

    name = "docs.library_add"
    params_cls = LibraryAddParams

    def change(self, request: Request[LibraryAddParams]) -> Outcome:
        p = request.params
        file = OnDisk(self.context, p.file, "file", move=p.mode == "move", confirm=p.confirm)
        return self.add(file, p, dry_run=p.dry_run)


class LibraryPutBack(Adding):
    """Give a library file its missing file again, from a copy you have of it.

    It is the same one when it holds the same, whatever it is called; another is refused.
    docs doctor lists the library files whose file is missing."""

    name = "docs.library_put_back"
    params_cls = LibraryPutBackParams
    history_keys = ("id", "bytes", "moved", "dry_run")

    def change(self, request: Request[LibraryPutBackParams]) -> Outcome:
        p = request.params
        file = OnDisk(self.context, p.path, "path", move=p.mode == "move", confirm=p.confirm)
        return self.put_back(file, p.file, dry_run=p.dry_run)


class LibraryPut(Adding):
    """Add a file to the library that a program has or a page sends, under the name it gives.

    A pasted picture, say, or one dropped on a page. Or give a library file its missing file
    again."""

    name = "docs.library_put"
    params_cls = LibraryPutParams
    hidden = True
    value_required = (
        "Pass the file's bytes as the value: value=b'...'. Or what they are read from "
        "(read(size), b'' at the end), with `bytes`, how many there are."
    )

    def change(self, request: Request[LibraryPutParams]) -> Outcome:
        p, given = request.params, request.value
        if isinstance(given, bytes | bytearray | memoryview):
            given, size = io.BytesIO(given), len(given)
        elif p.bytes is None or p.bytes < 0 or not callable(getattr(given, "read", None)):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "the value is no bytes, nor anything they are read from",
                self.value_required,
            )
        else:
            size = p.bytes
        self.library.unsaid(p.name)
        self.refuse_size(size, confirm=p.confirm)
        incoming = Sent(self.context, p.name, given, size)
        if p.file is not None:
            self.missing(p.file)
            with incoming.received():
                return self.put_back(incoming, p.file)
        if (title := self.details(p).title) is not None:
            self.refuse_taken(title)
        with incoming.received():
            return self.add(incoming, p)

    def refuse_size(self, size: int, *, confirm: bool) -> None:
        """What storage refuses of a copy this large, before a byte of it comes."""
        limits = self.context.dispatch("storage.copy_limits", check=False, bytes=size)
        if not limits.ok:
            raise said(limits.errors[0])
        if size > (asked := limits.report["asks_above"]) and not confirm:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "COPY_NOT_CONFIRMED",
                f"the file holds {human_size(size)}, more than the {human_size(asked)} that are "
                "copied without a question",
                "Nothing was added. Ask the owner, then send it with `confirm`.",
            )


HANDLERS = (LibraryAdd, LibraryPutBack, LibraryPut)
