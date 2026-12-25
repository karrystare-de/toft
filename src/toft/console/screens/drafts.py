"""What is typed for a task, an initiative, a description or a table's note, and is not saved:
kept as it is typed by `artifacts.draft`, and there again after a reload, a crash or a restart.

A route's `{id}` says where it is typed: the operation that would save it, and what that is of
(`work.update:01J…`, `dataset.annotate:raw.orders`); without that it is of what the operation would
make (`work.create`). A document and a query keep theirs by routes of their own."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route

WRITING = ("base", "writer", "number")  # which text this is (`toft.dispatch.writing`)
TYPED = ("texts", "was", *WRITING)
BODY = 4_000_000  # bytes: `artifacts.draft` refuses what is too long, and says so


def _place(asked: Asked) -> Report:
    save, _, of = asked.path["id"].partition(":")
    return {"save": save, "of": of}


def typed(asked: Asked) -> Report:
    """The draft there is; and what its page says of a text that was left as another one closed."""
    asked.warnings += asked.leaving.told(asked.level, asked.path["id"], "this form")
    return {"typed": asked.read("artifacts.typed", from_cli=False, **_place(asked))}


def draft(asked: Action) -> Report:
    """Keep what was typed as the draft, or drop it when no `texts` are given. A page that closes
    sends its last text to `left`, which is the same, but done again by the console when it fails
    for now."""
    done = asked.do("artifacts.draft", from_cli=False, **_place(asked), **asked.given)
    asked.leaving.seen(asked.level, asked.path["id"])
    return done


ROUTES = (
    Route("GET", "drafts/{id}/typed", typed, exact=True),
    Route("POST", "drafts/{id}/draft", draft, takes=TYPED, body=BODY),
    # a browser lets a closing page send no more than the console takes of any request
    Route("POST", "drafts/{id}/left", draft, takes=TYPED, insists=("texts",)),
)
