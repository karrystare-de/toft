"""Adding a file to the library: everything that would refuse it first, then the file, then its
artifact, then its row.

The file comes before its artifact, so no library file is ever listed that has nothing behind it.
One that stops between the two leaves a stored file that no list has. A copy is deleted again. A
file that was *moved* in is the only one there is, so it stays, whatever happens after it:
`docs.doctor --repair` lists it (LIBRARY_FILE_UNLISTED).

The same bytes are stored once: a file that is in the library already is not added again, and the
answer is the one that is there. When that one's stored file is gone, this one takes its place."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import stamp
from toft.core.descriptions import checked_tags, description, one_line, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import home_hidden, seen
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.sizes import human_size
from toft.core.titles import checked_title, of_title
from toft.dispatch import HandlerContext, Outcome, Request
from toft_docs import clock
from toft_docs.library import (
    FILES,
    WORDS,
    LibraryChange,
    LibraryFile,
    Seen,
    Shelf,
    look_at,
    look_in,
    new_place,
    title_of,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import (
    LIBRARY_FILE,
    SOURCE_MAX,
    DetailsParams,
    LibraryAddParams,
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


class Given(Incoming):
    """Bytes that a program has: a pasted picture, a file dropped on a page."""

    came_from = None

    def __init__(self, context: HandlerContext, name: str, data: bytes) -> None:
        self.context, self.name, self.data = context, name, data
        self.bytes = len(data)

    def look(self) -> Seen:
        return look_in(self.data)

    def refuse(self, shelf: Shelf) -> bool:
        return False

    def store(self, stored: str) -> Placed:
        self.context.dispatch(
            "storage.write_file", value=self.data, scope=LIBRARY, path=f"{FILES}/{stored}"
        )
        return Placed()


class OnDisk(Incoming):
    """A file outside toft, copied, or moved when the owner says so."""

    def __init__(self, context: HandlerContext, file: OutsidePath, p: LibraryAddParams) -> None:
        self.context, self.file = context, file
        self.move, self.confirm = p.mode == "move", p.confirm
        try:
            if file.is_dir():
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "NOT_A_FILE",
                    "`file` is a folder, and the library takes files",
                    "Add its files one by one, or keep the folder in a scope: "
                    "toft storage copy-in SCOPE FOLDER",
                )
            if not file.is_file():
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "FILE_NOT_FOUND",
                    "`file` names no file",
                    "Check the path; a relative one is taken from the folder you run toft in.",
                )
            self.bytes = file.stat().st_size
        except OSError as exc:  # its text names the file, and so the title: its type only
            raise unread(exc) from None
        self.name = file.name
        self.came_from = home_hidden(file.absolute)
        for secret in (self.name, file.absolute, self.came_from):
            context.mark_secret(secret)  # storage's runs name the file it copies

    def look(self) -> Seen:
        try:
            return look_at(self.file)
        except OSError as exc:
            raise unread(exc) from None

    def refuse(self, shelf: Shelf) -> bool:
        if self.move and self.file.is_link():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "MOVE_SOURCE_HAS_LINKS",
                "`file` is a link, so moving it would leave the file it leads to",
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
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "SOURCE_CHANGED",
                    "`file` changed while it was copied, so the copy was not kept",
                    "Something wrote to it meanwhile: run this again once it is finished. The "
                    "file itself is untouched.",
                )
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
            raise unread(exc) from None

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


def unread(exc: OSError) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "FILE_NOT_READ",
        f"could not read `file` ({type(exc).__name__})",
        "Check that you can read it: a file another program holds open can refuse it.",
    )


# -- what the owner says of it ---------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Details:
    """What the owner said of the file, checked. `title` None: the file's name."""

    title: str | None
    source: str | None
    tags: list[str] | None
    description: str | None


def checked_source(text: str) -> str | None:
    """Where a file came from, as one line; None for nothing."""
    return one_line(text, "source", SOURCE_MAX) if text.strip() else None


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
        for twin in self.twins(incoming.bytes):
            looked = looked or incoming.look()
            if twin.whole.sha256 == looked.sha256 and not shelf.changed(twin.whole):
                return self.there_already(shelf, incoming, twin, details, dry_run=dry_run)
        title = details.title
        if title is not None:
            self.refuse_taken(title)
        else:
            title = self.library.free_title(self.own_title(incoming.name))
        self.library.unsaid(title)
        shelf.refuse_owners()
        would_ask = incoming.refuse(shelf)
        if dry_run:
            looked = looked or incoming.look()
            return Report(
                self.report(None, title, incoming.name, looked, added=True)
                | {"would_prompt": would_ask, "dry_run": True}
            ).outcome()
        shelf.make()
        stored = new_place(incoming.name)
        self.library.unsaid(stored.partition("/")[2])
        with self.undone(shelf, stored, incoming):
            placed = incoming.store(stored)
            file = shelf.to_write(stored)
            looked = look_at(file)
            id_, title, numbered = self.register(title, looked, details)
            self.keep(id_, stored, incoming, looked, details)
        report = Report(self.report(id_, title, incoming.name, looked, added=True))
        report.warnings, report.kept = [*placed.warnings], placed.kept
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

    def twins(self, size: int) -> list[LibraryFile]:
        """The library files of this size that are not in the trash."""
        catalog = self.library.catalog()
        if catalog is None:
            return []
        with catalog:
            rows = catalog.library_files("bytes = ? AND trashed_at IS NULL", size)
        return [one for row in rows if (one := self.listed(row.id)) is not None]

    def listed(self, id_: str) -> LibraryFile | None:
        """The library file, or None for one that lost its artifact: the doctor finds that."""
        try:
            return self.library.by_id(id_)
        except HandlerError as exc:
            if exc.code != "LIBRARY_FILE_UNREGISTERED":
                raise
            return None

    def there_already(
        self,
        shelf: Shelf,
        incoming: Incoming,
        twin: LibraryFile,
        details: Details,
        *,
        dry_run: bool,
    ) -> Outcome:
        """The same file is in the library: nothing is added, and the one it is stays as it is.
        One whose stored file is gone gets this one."""
        row, placed = twin.whole, Placed()
        gone = shelf.file(row.stored) is None
        would_ask = incoming.refuse(shelf) if gone else False
        if gone and not dry_run:
            shelf.make()
            self.library.unsaid(row.stored.partition("/")[2])
            with self.undone(shelf, row.stored, incoming):
                placed = incoming.store(row.stored)
            shelf = Shelf(self.context)
        looked = Seen(row.type, row.bytes, row.sha256)
        report = Report(self.report(twin.id, twin.title, row.name, looked, added=False))
        report.kept = placed.kept
        report.warnings += placed.warnings
        report.values |= {
            "moved": placed.moved,
            "path": shelf.shown(row.stored),
            "embed": self.library.embed(twin.id, twin.title),
            "dry_run": dry_run,
        }
        if dry_run:
            report.values["would_prompt"] = would_ask
        would = "would be" if dry_run else "is"
        what = (
            f"the same file is in the library already, and its stored file was gone: it {would} "
            "back"
            if gone
            else "the same file is in the library already, so it was not added again"
        )
        archived = " It is archived." if twin.about["status"] == "archived" else ""
        ignored = [n for n in ("title", "source", "tags", "description") if getattr(details, n)]
        if ignored:
            what += f". What you gave with it ({', '.join(ignored)}) changed nothing"
        report.warnings.append(
            Issue("LIBRARY_FILE_THERE", what + "." + archived, f"See it: {WORDS.show} {twin.id}",
                  ErrorCategory.CONFLICT)
        )  # fmt: skip
        return report.outcome()

    # -- its artifact and its row --------------------------------------------------------------

    def own_title(self, name: str) -> str:
        """The title a file gets of its name. One that looks like a secret can't be a title."""
        title = title_of(name)
        try:
            refuse_secret(title, "title")
            return checked_title(title, "title", WORDS.example)
        except HandlerError as exc:
            hint = "Give the file a title: --title 'Kafka slides'"
            message = exc.message.replace("`title`", "the file's name, which is its title,", 1)
            raise HandlerError(exc.category, exc.code, message, hint) from None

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

    def register(self, title: str, looked: Seen, details: Details) -> tuple[str, str, bool]:
        """Make its artifact: its id, its title, and whether that is numbered, as another file got
        the one it was to have since that was looked at."""
        numbered = False
        while True:
            give(self.documents, title)
            made = self.context.dispatch(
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
            title, numbered = self.library.free_title(title), True
            self.library.unsaid(title)

    def keep(
        self, id_: str, stored: str, incoming: Incoming, looked: Seen, details: Details
    ) -> None:
        """Write its row; without one it is no library file, so its artifact goes again."""
        row = LibraryRow(
            id=id_,
            stored=stored,
            name=incoming.name,
            media=looked.type.media,
            bytes=looked.bytes,
            sha256=looked.sha256,
            source=details.source if details.source is not None else incoming.came_from,
            added_at=stamp(clock.now()),
        )
        try:
            with self.documents.to_write() as catalog:
                catalog.add_library_file(row)
        except BaseException:
            self.context.dispatch("artifacts.remove", check=False, id=id_)
            raise

    @contextmanager
    def undone(self, shelf: Shelf, stored: str, incoming: Incoming) -> Iterator[None]:
        """What fails in the block leaves no copy in the library. A file that was moved there is
        the only one there is: it stays, and the error says so."""
        try:
            yield
        except BaseException as exc:
            if not incoming.only_there():
                shelf.remove(stored)
            elif isinstance(exc, HandlerError):
                exc.hint = f"{exc.hint} The file is in the library, in no list yet: {REPAIR}"
            raise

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


class LibraryAdd(Adding):
    """Add a file to the library: a PDF, slides, a picture, any file you collect.

    It is copied, and stays where it is unless you say --mode move. The same file is kept once. A
    document shows it where it says ![[TITLE]]."""

    name = "docs.library_add"
    params_cls = LibraryAddParams

    def change(self, request: Request[LibraryAddParams]) -> Outcome:
        p = request.params
        return self.add(OnDisk(self.context, p.file, p), p, dry_run=p.dry_run)


class LibraryPut(Adding):
    """Add the bytes a program has to the library, under the name they are given: a pasted
    picture, a file dropped on a page."""

    name = "docs.library_put"
    params_cls = LibraryPutParams
    hidden = True
    value_required = "Pass the file's bytes as the value: value=b'...'."

    def change(self, request: Request[LibraryPutParams]) -> Outcome:
        p = request.params
        if not isinstance(request.value, bytes | bytearray | memoryview):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "the value is no bytes",
                self.value_required or "",
            )
        return self.add(Given(self.context, p.name, bytes(request.value)), p)


HANDLERS = (LibraryAdd, LibraryPut)
