"""What each `![[...]]` of a document's text shows, for the page that shows it: a library file, or
what a page says in its place: in the trash until a day, missing, or no library file at all.

What a link means is the artifacts module's to say, as for every other link of a text."""

from __future__ import annotations

from collections.abc import Mapping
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
        return Outcome(report={"shown": {link: self.shown(means.get(link)) for link in links}})

    def shown(self, named: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """What a page needs of what a link names: `kind` is None where that is no file to show."""
        if named is None:
            return None
        said = {
            "id": named["id"], "title": named["name"], "is": named["type"], "name": None,
            "kind": None, "type": None, "size": None, "status": named["status"], "restore_by": None,
            "missing": False,
        }  # fmt: skip
        if named["type"] != LIBRARY_FILE:
            return said
        personal = str(named["id"]).startswith(PREFIX)
        row = self.library.row(own_part(str(named["id"])), personal=personal)
        if row is None:  # adding it stopped halfway
            return said | {"missing": True}
        if row.trashed_at is not None:
            said |= {"status": "trashed", "restore_by": stamp(restore_by(row.trashed_at))}
        return said | {
            "name": row.name,
            "kind": row.type.kind,
            "type": row.type.words(row.name),
            "size": human_size(row.bytes),
            "missing": Shelf(self.context, personal=personal).file(row.stored) is None,
        }


HANDLERS = (LibraryShown,)
