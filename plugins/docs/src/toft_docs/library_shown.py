"""What each `![[...]]` of a document's text shows, for the page that shows it: a library file, or
what a page says in its place: in the trash until a day, missing, or no library file at all.

What a link means is the artifacts module's to say, as for every other link of a text."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import shows
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part
from toft.core.sizes import human_size
from toft.dispatch import Outcome, Request
from toft_docs.documents import restore_by
from toft_docs.library import LibraryRead, Shelf
from toft_docs.library_catalog import LibraryRow
from toft_docs.library_params import LIBRARY_FILE

LINKS_MAX = 200  # of one call


@dataclass(frozen=True, kw_only=True)
class LibraryShownParams(Params):
    doc: str = field(metadata={"help": "The document whose text it is, by its id."})
    links: list[str] = field(
        metadata={"help": "Links of its text that show something, each whole: ![[a.png]].",
                  "unrecorded": True}
    )  # fmt: skip


class LibraryShown(LibraryRead):
    """Say what these ![[links]] of a document's text show, for its page."""

    name = "docs.library_shown"
    params_cls = LibraryShownParams
    hidden = True

    def on_handle(self, request: Request[LibraryShownParams]) -> Outcome:
        p = request.params
        links = list(dict.fromkeys(p.links))
        if len(p.links) > LINKS_MAX or not all(map(shows, links)):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`links` holds at most {LINKS_MAX} links that show something",
                "Pass each whole, as the text has it: ![[a.png]].",
            )
        texts = self.context.dispatch("artifacts.mentioned", texts={p.doc: links}).report["texts"]
        means = texts[0]["means"] if texts else {}
        named = {str(one["id"]) for one in means.values() if one and one["type"] == LIBRARY_FILE}
        files: dict[str, LibraryRow] = {}
        there: set[str] = set()
        for personal in (False, True):
            mark = PREFIX if personal else ""
            ids = [own_part(id_) for id_ in named if id_.startswith(PREFIX) is personal]
            catalog = self.library.catalog(personal=personal) if ids else None
            if catalog is None:
                continue
            with catalog:
                asked = "id IN (SELECT value FROM json_each(?))"
                rows = catalog.library_files(asked, json.dumps(ids))
            files |= {mark + row.id: row for row in rows}
            has = Shelf(self.context, personal=personal).there([row.stored for row in rows])
            there |= {mark + row.id for row in rows if row.stored in has}
        return Outcome(
            report={"shown": {link: shown(means.get(link), files, there) for link in links}}
        )


def shown(
    named: Mapping[str, Any] | None, files: Mapping[str, LibraryRow], there: Collection[str]
) -> dict[str, Any] | None:
    """What a page needs of what a link names. `kind`: how a file is shown, or a document's own.
    `files` has the library's by their id, and `there` those that have their stored file."""
    if named is None:
        return None
    said = {
        "id": named["id"], "title": named["name"], "is": named["type"], "name": None,
        "kind": named["kind"], "type": None, "size": None, "status": named["status"],
        "restore_by": None, "missing": False,
    }  # fmt: skip
    if named["type"] != LIBRARY_FILE:
        return said
    row = files.get(named["id"])
    if row is None:  # adding it stopped halfway
        return said | {"missing": True}
    if row.trashed_at is not None:
        said |= {"status": "trashed", "restore_by": stamp(restore_by(row.trashed_at))}
    return said | {
        "name": row.name,
        "kind": row.type.kind,
        "type": row.type.words(row.name),
        "size": human_size(row.bytes),
        "missing": named["id"] not in there,
    }


HANDLERS = (LibraryShown,)
