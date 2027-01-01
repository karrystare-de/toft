"""The library's trash: a deleted file keeps its bytes for 30 days, and comes back as it was. It is
the documents' trash in all but where a file is stored: `docs.gc` empties both."""

from __future__ import annotations

from typing import Any

from toft.contracts import Issue
from toft.core.ages import own_stamp, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch import HandlerContext, Outcome, Request
from toft_docs import clock
from toft_docs.documents import TRASH_DAYS, Documents, restore_by
from toft_docs.library import WORDS, LibraryChange, LibraryFile, Shelf
from toft_docs.library_params import LibraryParams, LibraryRestoreParams
from toft_docs.library_titles import LibraryTitles
from toft_docs.linking import linked_to
from toft_docs.titles import put_away, rename

RESTORE_AS = "Bring it back under another title: toft docs library-restore {id} --as NEW-TITLE"


class LibraryDelete(LibraryChange):
    """Move a library file to the trash; docs library-restore brings it back within 30 days.

    A document that shows it says that it is in the trash. A file added with --mode move is in no
    other place."""

    name = "docs.library_delete"
    params_cls = LibraryParams
    history_keys = ("id", "restore_by")
    asks_first = (
        f"It goes to the trash. toft docs library-restore puts it back within {TRASH_DAYS} days."
    )

    def change(self, request: Request[LibraryParams]) -> Outcome:
        found = self.library.to_change(request.params.file, self.name)
        report: dict[str, Any] = {"id": found.id, "title": found.title}
        if found.row is None:  # nothing to bring back: it never had a file
            self.context.dispatch("artifacts.remove", id=found.id)
            self.documents.left.titles.add(found.title)
            report["note"] = "it had no file (adding it stopped halfway), so it is gone"
            return Outcome(report=report)
        at = own_stamp(clock.now())
        with self.library.to_write() as catalog:
            catalog.set_library_trashed(found.id, at)
        if found.about["status"] == "active":
            put_away(self.documents, found.id, found.title, trashed=True)
        report["restore_by"] = stamp(restore_by(at))
        return Outcome(report=report, artifacts=(found.id,))


class LibraryRestore(LibraryChange):
    """Bring a library file back from the trash, within 30 days."""

    name = "docs.library_restore"
    params_cls = LibraryRestoreParams
    history_keys = ("id", "status")

    def change(self, request: Request[LibraryRestoreParams]) -> Outcome:
        p, library = request.params, self.library
        title = library.new_title(p.as_, self.name, "as_") if p.as_ is not None else None
        found = library.to_change(p.file, self.name, trashed=True)
        in_trash(found)
        self.bring_back(found, title, take_over=p.take_over)
        with library.to_write() as catalog:
            catalog.set_library_trashed(found.id, None)
        back = library.by_id(found.id)
        assert back is not None  # it was just brought back
        report = {"id": back.id, "title": back.title, "status": back.about["status"]}
        shared = self.shared(back.title) if back.about["status"] == "active" else ()
        return Outcome(report=report, warnings=shared, artifacts=(back.id,))

    def bring_back(self, found: LibraryFile, title: str | None, *, take_over: bool) -> None:
        """Give its artifact its title again, or `title` when one is given, and make it active; one
        archived on purpose before it was deleted stays archived."""
        otherwise, title = RESTORE_AS.format(id=found.id), title or found.title
        refuse_title(LibraryTitles(self.library, self.documents), found, title, take_over)
        rename(
            self.documents, found.id, title, found.title, names=self.library, otherwise=otherwise,
            active=found.about["archived_because"] == "gone",
        )  # fmt: skip


def in_trash(found: LibraryFile) -> None:
    """LIBRARY_FILE_NOT_TRASHED or RESTORE_TOO_LATE for one that can't be brought back."""
    row = found.whole
    if row.trashed_at is None:
        raise WORDS.not_trashed()
    if clock.now() > restore_by(row.trashed_at):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RESTORE_TOO_LATE",
            f"that library file was deleted more than {TRASH_DAYS} days ago",
            "Its file is there until toft docs gc deletes it for good: toft docs library-show "
            f"{found.id} says where. Add it again: toft docs library-add FILE",
        )


def refuse_title(
    titles: LibraryTitles, found: LibraryFile, title: str, take_over: bool = False
) -> None:
    """Refuse to bring one back under a title that another has, or is shown by in documents."""
    titles.refuse_taken(title, RESTORE_AS.format(id=found.id), but=found.id)
    titles.refuse_shown(
        title, take_over=take_over, of=found.id,
        otherwise="bring this one back under another title (--as NEW-TITLE)",
    )  # fmt: skip


def empty(documents: Documents, before: str, warnings: list[Issue]) -> tuple[int, int]:
    """Delete for good the files that were in the trash by `before`: how many, and their bytes. One
    whose stored file can't go is left for the next time."""
    context: HandlerContext = documents.context
    catalog = documents.catalog()
    if catalog is None:
        return 0, 0
    with catalog:
        rows = catalog.library_trashed_before(before)
    shelf, gone, size = Shelf(context), 0, 0
    for row in rows:
        with documents.to_write() as catalog:
            now = catalog.library_file(row.id)
        if now is None or now.trashed_at != row.trashed_at:  # it is back meanwhile
            continue
        why = shelf.remove(row.stored) if shelf.folder is not None else None
        if why is not None:
            warnings.append(
                Issue(
                    "LIBRARY_FILE_KEPT",
                    f"the file of the library file {row.id} could not be deleted "
                    f"({human_size(row.bytes)}): {why}",
                    "Close the program that has it open, then: toft docs gc. It is "
                    f"{shelf.shown(row.stored)}",
                    ErrorCategory.RESOURCE,
                )
            )
            continue
        linked = linked_to(documents, row.id)
        removed = context.dispatch("artifacts.remove", check=False, id=row.id)
        if not removed.ok and removed.errors[0].code != "ARTIFACT_NOT_FOUND":
            warnings += removed.errors
            continue
        documents.left.linked.update(linked)  # its title names nothing now
        with documents.to_write() as catalog, catalog.transaction():
            catalog.forget_library_file(row.id)
            catalog.forget_renamings("renamed = ?", row.id)
        gone, size = gone + 1, size + row.bytes
    return gone, size


HANDLERS = (LibraryDelete, LibraryRestore)
