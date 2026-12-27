"""Which documents show a library file (`![[it]]`) or name it (`[[it]]`), and where: for a whole
list in one read, and for one file with the sentence around each.

Which documents they are is what the artifacts module keeps of their last versions
(`artifacts.mentioning`); how each says it is asked of the same links, so a file is found by the
name it had too. One in the trash is left out: nobody reads it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.mentions import shows
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs.documents import Documents
from toft_docs.library import LibraryRead
from toft_docs.sentences import links_of, places


@dataclass(frozen=True, kw_only=True)
class LibraryUsesParams(Params):
    files: list[str] = field(metadata={"help": "Library files, by their ids."})
    sentences: bool = field(
        default=False, metadata={"help": "Also the sentence around each place.", "unrecorded": True}
    )


class LibraryUses(LibraryRead):
    """Say which documents show or name each of these library files, for a page."""

    name = "docs.library_uses"
    params_cls = LibraryUsesParams
    hidden = True

    def on_handle(self, request: Request[LibraryUsesParams]) -> Outcome:
        p = request.params
        refs = list(dict.fromkeys(p.files))
        found = self.context.dispatch("artifacts.mentioning", ids=refs).report["mentioning"]
        sources = {str(one["id"]): one for rows in found.values() for one in rows}
        documents = Documents(self.context)
        said = links_of(documents, sources)
        uses: dict[str, list[dict[str, Any]]] = {}
        for ref, rows in found.items():
            uses[ref] = []
            for one in rows:
                links = said.get(str(one["id"]), {}).get(ref)
                if links is None:  # in the trash, or its text was saved just now
                    continue
                use = {
                    "id": one["id"],
                    "title": one["name"],
                    "kind": one["kind"],
                    "status": one["status"],
                    "shows": any(map(shows, links)),
                }
                if p.sentences:
                    use |= places(documents, {str(one["id"]): links})[str(one["id"])]
                uses[ref].append(use)
        return Outcome(report={"uses": uses})


HANDLERS = (LibraryUses,)
