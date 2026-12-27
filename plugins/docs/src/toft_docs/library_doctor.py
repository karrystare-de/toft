"""What `docs.doctor` finds in the library: a file and its row, its stored file and its artifact are
three things, in two catalogs and a folder, and a call that is killed between them leaves one
without the others (`toft_docs.library_adding` has the order).

Every finding but one is mended from what is left. A missing file only its owner has:
`docs.library_put_back` takes it. What is in the folder and has not the shape of a stored file
(`toft_docs.library.new_place`) is somebody else's, and is told of by nobody here."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from functools import partial

from toft.core.ages import stamp
from toft.core.personal import from_tenant
from toft.core.sizes import human_size
from toft.core.titled import EVERY, move_links
from toft.dispatch.doctor import Finding
from toft_docs.documents import Documents, left_halfway, past_restoring
from toft_docs.library import LibraryFiles, Shelf, look_at, seen_of, title_of
from toft_docs.library_adding import keep, keep_contents
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import LIBRARY_FILE
from toft_docs.library_titles import LibraryTitles
from toft_docs.linking import settle
from toft_docs.titles import put_away

COMING_S = 0.5  # a file that is being added comes right after its row: one is given so long
SLOWEST = 10 * 1024 * 1024  # bytes a second that a new file is read at, at least, to be listed


def findings(documents: Documents) -> Iterator[Finding]:
    context, repair = documents.context, documents.repair
    library, shelf = LibraryFiles(context), Shelf(context)
    found = context.dispatch(
        "artifacts.find", type=LIBRARY_FILE, status="all", wide=True, limit=EVERY,
        level="tenant" if from_tenant(documents.tenant) else "personal",
    )  # fmt: skip
    artifacts = {one["id"]: one for one in found.report["artifacts"]}
    catalog = documents.catalog()
    rows: list[LibraryRow] = []
    past: set[str] = set()
    if catalog is not None:
        with catalog:
            rows = catalog.library_files()
            past = {row.id for row in catalog.library_trashed_before(past_restoring())}

    def mends(change: Callable[[], None]) -> Callable[[], None]:
        def mend() -> None:
            change()
            settle(documents)  # a title that names something else now

        return mend

    for id_ in sorted(artifacts.keys() - {row.id for row in rows}):
        if left_halfway(artifacts[id_]["created_at"]):
            yield Finding(
                "LIBRARY_FILE_UNFINISHED",
                f"the library file {id_} has no file: adding it stopped before the file came. The "
                "file is where it was, as it was",
                f"{repair} takes this one off the list. Its title, to add the file again: toft "
                f"artifacts get {id_}",
                mends(partial(take_off, documents, id_, artifacts[id_]["name"])),
            )
    files = shelf.files()
    for place, size in left_over(shelf, files, rows):
        yield Finding(
            "LIBRARY_FILE_UNLISTED",
            f"a file in the library's folder is in no list ({human_size(size)}): adding it "
            f"stopped halfway. It is {shelf.shown(place)}",
            f"{repair} lists it, or deletes it when the library has the same file already",
            mends(partial(take_in, documents, library, place)),
        )
    waited = False
    for row in rows:
        its = artifacts.get(row.id)
        if its is None:
            if row.id not in past:  # gc was half done with those
                yield Finding(
                    "LIBRARY_FILE_UNREGISTERED",
                    f"the library file {row.id} has its file, but no artifact, so nothing lists it",
                    repair,
                    mends(partial(list_again, documents, library, row)),
                )
            continue
        if row.trashed_at is not None:
            if its["status"] == "active":
                yield Finding(
                    "LIBRARY_FILE_TRASH_STALE",
                    f"the library file {row.id} is in the trash, but still listed as an artifact",
                    repair,
                    mends(partial(put_away, documents, row.id, its["name"], trashed=True)),
                )
            continue
        there = row.stored in files or shelf.file(row.stored) is not None
        if not there and not waited and not left_halfway(row.added_at):
            time.sleep(COMING_S)
            waited = True
            there = shelf.file(row.stored) is not None
        if not there:
            yield Finding(
                "LIBRARY_FILE_MISSING",
                f"the file of the library file {row.id} is missing ({human_size(row.bytes)}). It "
                f"was {shelf.shown(row.stored) or 'in the library scope'}",
                f"Give it back from a copy you have: toft docs library-put-back {row.id} FILE. "
                "Without one, restore a backup of the level, or delete it: toft docs "
                f"library-delete {row.id}",
            )
        elif files.get(row.stored) != row.bytes and shelf.changed(row):
            yield Finding(
                "LIBRARY_FILE_CHANGED",
                f"the file of the library file {row.id} is not the one that was added: something "
                f"changed it. It is {shelf.shown(row.stored)}",
                f"If you did, {repair} notes what it holds now. If not, a backup of the level has "
                "it as it was",
                partial(read_again, documents, shelf, row),
            )


def left_over(
    shelf: Shelf, files: dict[str, int], rows: list[LibraryRow]
) -> Iterator[tuple[str, int]]:
    """Those of the stored `files` that no row has, and their sizes: but for one that a call may
    still be at, which reads it through before it writes its row."""
    stored = {row.stored for row in rows}
    in_folder = {key_of(row.stored): row.stored for row in rows}
    for place, size in files.items():
        file = None if place in stored else shelf.file(place)
        if file is None:
            continue
        its = shelf.file(in_folder[key_of(place)]) if key_of(place) in in_folder else None
        try:
            if its is not None and os.path.samestat(its.stat(), file.stat()):
                continue  # a row's own, whose name has another case on a disk that ignores that
            put = file.parent.stat().st_mtime  # as old as the adding is; the file may be older
        except FileNotFoundError:  # it goes just now
            continue
        if left_halfway(stamp(datetime.fromtimestamp(put + size / SLOWEST, UTC))):
            yield place, size


def key_of(stored: str) -> str:
    return stored.partition("/")[0]


# -- mending ---------------------------------------------------------------------------------


def take_off(documents: Documents, id_: str, title: str) -> None:
    documents.context.dispatch("artifacts.remove", id=id_)
    documents.left.titles.add(title)


def take_in(documents: Documents, library: LibraryFiles, place: str) -> None:
    """List a stored file under its own name; or delete it, when it is a second one of a library
    file that has its own."""
    shelf = Shelf(documents.context)
    file = shelf.file(place)
    if file is None:  # somebody was here meanwhile
        return
    name = place.partition("/")[2]
    looked = look_at(file)
    catalog = documents.catalog()
    if catalog is not None:
        with catalog:
            same = catalog.library_files("sha256 = ? AND trashed_at IS NULL", looked.sha256)
        for row in same:
            its = shelf.file(row.stored)
            if its is not None and look_at(its).sha256 == looked.sha256:
                shelf.remove(place)
                return
    titles = LibraryTitles(library, documents)
    id_, *_ = titles.register(titles.free(title_of(name)), looked.type.kind)
    keep(documents, id_, place, name, looked, None)


def list_again(documents: Documents, library: LibraryFiles, row: LibraryRow) -> None:
    """List a file whose artifact is gone again, under a new id: only storage's artifacts keep an
    id they are given."""
    titles = LibraryTitles(library, documents)
    id_, title, _ = titles.register(titles.free(title_of(row.name)), row.type.kind)
    with documents.to_write() as catalog, catalog.transaction():
        catalog.rekey_library_file(row.id, id_)
    move_links(documents.context, row.id, id_)
    if row.trashed_at is not None:
        put_away(documents, id_, title, trashed=True)


def read_again(documents: Documents, shelf: Shelf, row: LibraryRow) -> None:
    """Keep what the stored file holds now."""
    file = shelf.file(row.stored)
    if file is None:
        return
    looked = look_at(file)
    keep_contents(documents, row.id, looked, was=seen_of(row))
