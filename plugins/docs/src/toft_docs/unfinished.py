"""What is still open of a design: its open questions, and the lines of its review checklist that
are not ticked. A move of it to a later stage (`artifacts.set_stage`) warns of them, and is made
all the same."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.design_templates import DESIGN
from toft_docs.designs import design_of
from toft_docs.handlers import reading
from toft_docs.questions import open_of

NAMED = 3  # of what is open, how many a warning names
NAME_MAX = 80  # and how much of each


@dataclass(frozen=True, kw_only=True)
class UnfinishedParams(Params):
    id: str = field(metadata={"help": "A document, by its whole id (personal:ID from a tenant)."})


class Unfinished(DocsRead):
    """What is still open of a design; of any other document there is nothing."""

    name = "docs.unfinished"
    params_cls = UnfinishedParams
    hidden = True
    tables = {"unfinished": {"code": str, "message": str, "hint": str, "names": list}}

    def on_handle(self, request: Request[UnfinishedParams]) -> Outcome:
        found = self.documents.named(request.params.id)
        questions, left = [], []
        if found.kind.name == DESIGN and found.row is not None:
            with reading(self.documents, found) as catalog:
                questions = [one.text for one in open_of(catalog, found.id)]
                lines = design_of(catalog, found.id).by_topic
                left = [one.text for one in lines if one.ticked_at is None]
        unfinished = [
            *said(
                "QUESTIONS_OPEN",
                questions,
                ("open question", "open questions"),
                f"Answer them in its text, and tick them there: toft docs edit {found.ref}",
            ),
            *said(
                "CHECKLIST_OPEN",
                left,
                ("line of its review checklist is open", "lines of its review checklist are open"),
                f"See them, and tick those that are done: toft docs design-show {found.ref}",
            ),
        ]
        return Outcome(report={"id": found.ref, "unfinished": unfinished})


def said(
    code: str, open_: Sequence[str], words: tuple[str, str], hint: str
) -> list[dict[str, Any]]:
    """What a warning says of some that are open, naming the first of them; nothing of none."""
    if not open_:
        return []
    names = [shortened(text) for text in open_[:NAMED]]
    more = f", and {len(open_) - NAMED} more" if len(open_) > NAMED else ""
    named = ", ".join(f"“{name}”" for name in names)
    message = f"{len(open_)} {words[len(open_) > 1]}: {named}{more}"
    return [{"code": code, "message": message, "hint": hint, "names": names}]


def shortened(text: str) -> str:
    return text if len(text) <= NAME_MAX else text[: NAME_MAX - 1].rstrip() + "…"
