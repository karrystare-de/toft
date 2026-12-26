"""Adding a file to the library: everything that would refuse it first, then its bytes, its artifact
and its row, and last the file itself, by one rename (`toft_docs.library_incoming` has the order,
and why).

The same bytes are stored once: a file that is in the library already is not added again, and the
answer is the one that is there. When that one's stored file is gone, this one takes its place."""

from __future__ import annotations

import contextlib
import io
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue, Status
from toft.core.ages import stamp
from toft.core.descriptions import checked_tags, description, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.documents import Documents
from toft_docs.library import (
    WORDS,
    LibraryChange,
    LibraryFile,
    Seen,
    Shelf,
    checked_source,
    look_at,
    new_place,
    seen_of,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_incoming import (
    Incoming,
    OnDisk,
    Sent,
    changed_meanwhile,
    confirmed,
    refuse_name,
    said,
)
from toft_docs.library_params import (
    DetailsParams,
    LibraryAddParams,
    LibraryPutBackParams,
    LibraryPutParams,
)
from toft_docs.library_titles import LibraryTitles, own_title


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


@dataclass
class Put:
    """What came of putting a file in its place: what it holds there, whether it is gone from where
    it was, why not when it was to be moved, and what else is to be said."""

    holds: Seen
    moved: bool = False
    kept: Issue | None = None
    warnings: tuple[Issue, ...] = ()


@contextmanager
def is_there(id_: str) -> Iterator[None]:
    """What fails in the block fails once the library has the file, and says that."""
    where = f"The file is in the library: {WORDS.show} {id_}"
    try:
        yield
    except HandlerError as exc:
        exc.hint = f"{exc.hint} {where}" if exc.hint else where
        raise
    except OSError as exc:  # its text names the file
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read the file again after it was moved ({type(exc).__name__})",
            where,
        ) from None


class Adding(LibraryChange):
    """Base of what adds a file to the library."""

    history_keys = ("id", "bytes", "added", "moved", "dry_run")

    @property
    def titles(self) -> LibraryTitles:
        return LibraryTitles(self.library, self.documents)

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
        if self.library.of_size(incoming.bytes):  # it is read through only then
            looked = incoming.look()
            for twin in self.library.with_contents(incoming.bytes, looked.sha256):
                if not shelf.changed(twin.whole):
                    return self.there_already(shelf, incoming, twin, details, dry_run=dry_run)
        titles, title = self.titles, details.title
        if title is not None:
            titles.refuse_taken(title)
            titles.refuse_shown(title, take_over=p.take_over)
        else:
            title = titles.free(own_title(incoming.name), take_over=p.take_over)
        self.library.unsaid(title)
        shared = self.shared(title)
        shelf.refuse_owners()
        question = incoming.refuse(shelf)
        if dry_run:
            looked = looked or incoming.look()
            values = self.report(None, title, incoming.name, looked, added=True)
            values |= {"would_prompt": question is not None, "dry_run": True}
            return Report(values, [*shared]).outcome()
        confirmed(question)
        shelf.make()
        stored = new_place(incoming.name)
        self.library.unsaid(stored.partition("/")[2])
        with incoming.ready() as looked:
            id_, title, numbered = titles.register(
                title, looked.type.kind, tags=details.tags, description=details.description,
                take_over=p.take_over, unsorted=p.unsorted,
            )  # fmt: skip
            source = details.source if details.source is not None else incoming.came_from
            keep(self.documents, id_, stored, incoming.name, looked, source)
            put = self.put(incoming, id_, stored, looked, new=True)
        report = Report(self.report(id_, title, incoming.name, put.holds, added=True))
        report.warnings, report.kept = [*put.warnings, *shared], put.kept
        if numbered and details.title is not None:
            report.warnings.append(
                Issue(
                    "TITLE_NUMBERED",
                    "another library file got that title meanwhile, so this one has a number",
                    f"Give it another: toft docs library-rename {id_} NEW-TITLE",
                    ErrorCategory.CONFLICT,
                )
            )
        report.values |= {"moved": put.moved, "dry_run": False}
        with is_there(id_):
            report.values["path"] = Shelf(self.context).shown(stored)
            report.values["embed"] = self.library.embed(id_, title)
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
        row, put = twin.whole, Put(seen_of(twin.whole))
        gone = shelf.file(row.stored) is None
        question = incoming.refuse(shelf) if gone else None
        if gone and not dry_run:
            put = self.give_back(shelf, incoming, row, question)
            shelf = Shelf(self.context)
        looked = seen_of(row)
        report = Report(self.report(twin.id, twin.title, row.name, looked, added=False))
        report.kept = put.kept
        report.warnings += put.warnings
        report.values |= {
            "moved": put.moved,
            "path": shelf.shown(row.stored),
            "embed": self.library.embed(twin.id, twin.title),
            "status": "trashed" if twin.trashed else twin.about["status"],
            "dry_run": dry_run,
        }
        if dry_run:
            report.values["would_prompt"] = question is not None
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

    def give_back(
        self, shelf: Shelf, incoming: Incoming, row: LibraryRow, question: str | None
    ) -> Put:
        """Put a file that holds the same where the one of `row` is missing."""
        confirmed(question)
        shelf.make()
        self.library.unsaid(row.stored.partition("/")[2])
        with incoming.ready() as looked:
            if looked.sha256 != row.sha256:
                raise changed_meanwhile()
            return self.put(incoming, row.id, row.stored, looked, new=False)

    def put_back(self, incoming: Incoming, ref: str, *, dry_run: bool = False) -> Outcome:
        """Give a library file its missing file again. Only the same one: it is known by its
        checksum, and a document would show another as if it were this one."""
        found, shelf = self.missing(ref)
        row = found.whole
        self.library.unsaid(incoming.name)
        looked = incoming.look()
        if looked.sha256 != row.sha256:
            raise other_file(found.id, row, looked)
        question = incoming.refuse(shelf)
        put = Put(looked)
        if not dry_run:
            put = self.give_back(shelf, incoming, row, question)
        report = Report(self.report(found.id, found.title, row.name, looked, added=False))
        del report.values["added"]
        report.warnings, report.kept = [*put.warnings], put.kept
        report.values |= {"path": Shelf(self.context).shown(row.stored), "dry_run": dry_run}
        report.values |= {"would_prompt": question is not None} if dry_run else {"moved": put.moved}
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

    # -- into its place ------------------------------------------------------------------------

    def put(self, incoming: Incoming, id_: str, stored: str, looked: Seen, *, new: bool) -> Put:
        """Put the file of the library file `id_` in its place, which is the last step. When that
        fails the file is where it was, and one that was listed for it (`new`) is listed no more.
        After it the library has the file, and nothing that fails takes it away again."""
        try:
            put = Put(looked, warnings=incoming.place(stored))
        except BaseException as exc:
            file = Shelf(self.context).file(stored)
            if file is None:
                if new:
                    unlist(self.documents, id_)
                raise
            if not isinstance(exc, Exception):  # stopped (Ctrl-C) as it was there
                raise
            put = Put(looked)  # what failed came after the rename, or another call gave it back
        with is_there(id_):
            file = Shelf(self.context).to_write(stored)
            if not incoming.is_sure(file) and (holds := look_at(file)) != looked:
                # written to as it was moved: it is that now, and there is no other
                if not new:
                    raise WORDS.error(
                        ErrorCategory.CONFLICT,
                        "CHANGED",
                        "something wrote to the file as it was moved, so it is not the one that "
                        "was missing any more",
                        "If you did, toft docs doctor --repair notes what it holds now.",
                    )
                keep_contents(self.documents, id_, holds, was=looked)
                put.holds = holds
            put.moved, put.kept = incoming.leave(id_, put.holds)
        return put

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
        unlist(documents, id_)
        raise


def unlist(documents: Documents, id_: str) -> None:
    """Have it be no library file, as its file did not come. What can't go now the doctor finds:
    the call says why the file did not come, which matters more."""
    with contextlib.suppress(HandlerError), documents.to_write() as catalog:
        catalog.forget_library_file(id_)
    documents.context.dispatch("artifacts.remove", check=False, id=id_)


def keep_contents(documents: Documents, id_: str, holds: Seen, *, was: Seen) -> None:
    """Note what the file of a library file holds, when that is not what it held."""
    with documents.to_write() as catalog:
        catalog.set_library_contents(id_, holds.type.media, holds.bytes, holds.sha256)
    if holds.type.kind != was.type.kind:
        documents.context.dispatch("artifacts.update", id=id_, kind=holds.type.kind)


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
        refuse_name(p.name)
        self.refuse_size(size, confirm=p.confirm)
        incoming = Sent(self.context, p.name, given, size)
        if p.file is not None:
            self.missing(p.file)
            with incoming.received():
                return self.put_back(incoming, p.file)
        if (title := self.details(p).title) is not None:  # before a byte of it comes
            self.titles.refuse_taken(title)
            self.titles.refuse_shown(title, take_over=p.take_over)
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
