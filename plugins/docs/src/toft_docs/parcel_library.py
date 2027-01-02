"""A library file in a parcel: what the library keeps of it, and its file under the name it has.
Where it came from can hold a user's name, so it is in a parcel for the owner alone.

Its type is told by its bytes here too, whatever the parcel says: a page shows it by that."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import own_part, personal_part
from toft.core.titles import checked_title
from toft.dispatch.carried import Came, Carry, Fields, Need, Thing, not_as_it_should
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import Documents
from toft_docs.library import (
    CHUNK,
    FILES,
    WORDS,
    LibraryFiles,
    Shelf,
    read_through,
    stored_name,
)
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import LIBRARY_FILE, SOURCE_MAX
from toft_docs.library_titles import LibraryTitles
from toft_docs.library_types import HEAD, SVG, type_of
from toft_docs.parcel_things import About, Carrier, Coming, about_of, gone_meanwhile, read_about
from toft_docs.titles import give
from toft_docs.unsaved import LIBRARY

NAME_MAX = 1000  # characters of the name a file had: more than any disk takes


@dataclass(frozen=True, kw_only=True)
class ComingFile(Coming):
    name: str
    bytes: int
    sha256: str
    added_at: str
    source: str | None

    def says(self) -> dict[str, Any]:
        """Not of what type it is: that is told by its bytes, and they by their hash."""
        said = super().says()
        del said["about"]["kind"]
        return said


class LibraryCarrier(Carrier[ComingFile]):
    def __init__(self, documents: Documents) -> None:
        super().__init__(documents)
        self.library = LibraryFiles(documents.context)

    # -- out -----------------------------------------------------------------------------------

    def need(self, ref: str, about: About, *, for_someone: bool) -> Need:
        personal = personal_part(ref) is not None
        row = self.library.row(own_part(ref), personal=personal)
        why = None
        if row is None:
            why = "has no file: adding it stopped halfway"
        elif row.trashed_at is not None:
            why = "is in the trash"
        elif Shelf(self.context, personal=personal).file(row.stored) is None:
            why = "has lost its file (toft docs doctor)"
        bytes_ = 0 if row is None or why is not None else row.bytes
        return Need(
            type=LIBRARY_FILE, id=ref, name=about["name"], kind=about["kind"], bytes=bytes_,
            why_not=why,
        )  # fmt: skip

    def out(self, ref: str, about: About, *, for_someone: bool) -> Thing[Carry]:
        personal = personal_part(ref) is not None
        row, shelf = (
            self.library.row(own_part(ref), personal=personal),
            Shelf(self.context, personal=personal),
        )
        file = None if row is None else shelf.file(row.stored)
        if row is None or file is None:
            raise gone_meanwhile()

        def parts() -> Iterator[bytes]:
            with file.open("rb", shared=True) as opened:
                while part := opened.read(CHUNK):
                    yield part

        bytes_, sha256 = row.bytes, row.sha256
        if shelf.changed(row):  # somebody wrote to it in its folder: it is what it is now
            holds = read_through(parts())
            bytes_, sha256 = holds.bytes, holds.sha256
        document = {
            **about_of(about, for_someone=for_someone),
            "file": row.name,
            "bytes": bytes_,
            "sha256": sha256,
            "added_at": row.added_at,
            "source": None if for_someone else row.source,
        }
        compressed = row.type.kind in ("image", "pdf") and row.media not in (SVG, "image/bmp")
        files = {stored_name(row.name): Carry(parts, bytes_, compressed)}
        return Thing(LIBRARY_FILE, ref, about["name"], document, files)

    # -- in ------------------------------------------------------------------------------------

    def read(self, came: Thing[Came], name: str | None) -> ComingFile:
        said = Fields(came.document)
        title = checked_title(name or said.text("name"), "title", WORDS.example)
        file = said.text("file", most=NAME_MAX)
        self.documents.unsaid(title, file)
        if not file.isprintable():
            raise not_as_it_should("`file` is no file's name")
        return ComingFile(
            type=came.type, id=came.id, title=title, files=came.files,
            about=read_about(said, title, said.text("kind", most=50)),
            name=file,
            bytes=said.number("bytes"),
            sha256=said.text("sha256", most=64),
            added_at=said.moment("added_at"),
            source=said.maybe_text("source", most=SOURCE_MAX),
        )  # fmt: skip

    def has_row(self, id_: str) -> bool:
        return self.library.row(id_) is not None

    def trashed_at(self, id_: str) -> str | None:
        row = self.library.row(id_)
        return None if row is None else row.trashed_at

    def taken(self, title: str, id_: str) -> bool:
        """A title is one file's alone, archived or not; and no document here turns to this file
        from another one that had the title."""
        if self.library.holder(title, but=id_) is not None:
            return True
        return LibraryTitles(self.library, self.documents).shown_by(title, id_) is not None

    def take(self, coming: ComingFile) -> None:
        if len(coming.files) != 1:
            raise not_as_it_should("a library file has one file")
        (came,) = coming.files.values()
        if (came.bytes, came.sha256) != (coming.bytes, coming.sha256):
            raise not_as_it_should("its file is not the one that it says")
        with came.path.open("rb") as opened:
            its = type_of(opened.read(HEAD))
        give(self.documents, coming.title)
        about = {**coming.about, "kind": its.kind}
        self.context.dispatch(
            "artifacts.take_in", type=LIBRARY_FILE, id=coming.id,
            instead_of=self.library.instead_of(coming.title), **about,
        )  # fmt: skip
        stored = f"{coming.id}/{stored_name(coming.name)}"  # so that `delete` finds it
        Shelf(self.context).make()
        self.context.dispatch(
            "storage.write_file", scope=LIBRARY, path=f"{FILES}/{stored}",
            staged=str(came.path.os_path_to_read()),
        )  # fmt: skip
        row = LibraryRow(
            id=coming.id, stored=stored, name=coming.name, media=its.media, bytes=came.bytes,
            sha256=came.sha256, source=coming.source, added_at=coming.added_at,
        )  # fmt: skip
        with self.library.to_write() as cat:
            cat.add_library_file(row)

    def bring_back(self, id_: str, name: str | None) -> None:
        self.context.dispatch("docs.library_restore", file=id_, as_=name)

    def to_trash(self, id_: str) -> None:
        self.context.dispatch("docs.library_delete", file=id_)

    def delete(self, id_: str) -> None:
        """Its row first: a process that dies then leaves a file that nothing names, which the next
        call finds by its folder. The other way round it would be one that has lost its file."""
        cat: DocsCatalog
        with self.library.to_write() as cat:
            cat.forget_library_file(id_)
        shelf = Shelf(self.context)
        for stored in [one for one in shelf.files() if one.partition("/")[0] == id_]:
            if (why := shelf.remove(stored)) is not None:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "LIBRARY_FILE_KEPT",
                    f"a file that the parcel brought can't be deleted: {why}",
                    "Close the program that has it open, then: toft parcel doctor --repair",
                )
