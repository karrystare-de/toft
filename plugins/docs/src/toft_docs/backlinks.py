"""The links to a document, for its page: which documents they are of is what the artifacts module
keeps (its links), and here is where each stands in that one's text (`toft_docs.sentences`)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.linking import AT_ONCE
from toft_docs.sentences import links_of, places


@dataclass(frozen=True, kw_only=True)
class BacklinksParams(Params):
    of: str = field(metadata={"help": "The id of the document that is linked to."})
    sources: list[str] = field(
        metadata={"help": f"The documents to look in, by their ids: at most {AT_ONCE}."}
    )


class Backlinks(DocsRead):
    """Say where the texts of these documents link to one, with the sentence around each link."""

    name = "docs.backlinks"
    params_cls = BacklinksParams
    hidden = True

    def on_handle(self, request: Request[BacklinksParams]) -> Outcome:
        p = request.params
        if len(p.sources) > AT_ONCE:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`sources` holds {len(p.sources):,} ids",
                f"Pass at most {AT_ONCE} at once.",
            )
        links = links_of(self.documents, p.sources)
        said = {ref: its[p.of] for ref, its in links.items() if p.of in its}
        return Outcome(report={"sources": places(self.documents, said)})


HANDLERS = (Backlinks,)
