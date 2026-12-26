"""What Ctrl+K and screen 4, Search and commands, find in a level: the artifacts whose name,
description or tags hold the words (`artifacts.search`), and the documents whose text does
(`docs.search`), in one list.

The two rank by themselves, so their ranks don't compare: an artifact found by what it is called
comes before one that only says the words somewhere, and a short list keeps half its room for
those. A document found both ways is one line, with the words of its text around the match.

One of the two that fails (a damaged index) leaves the other's: the answer says what is missing,
as a warning with what to do about it. Both that fail are the first one's error."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.console.screens.base import Asked, Report, Route, limit_of
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import personal_part

COUNTED = 100  # matches `matches` counts to
DOCUMENT = "document"
FILTERS = (
    *("type", "kind", "tags", "level", "stage", "since", "before", "date", "unsorted"),
    *("text", "part"),
)
# a filter that no document can have: there is a kind only another artifact has
NO_DOCUMENT = "KIND_UNKNOWN"
type Rows = list[Report]


def search(asked: Asked) -> Report:
    """The best matches, each with where they matched (`**` around it)."""
    limit = limit_of(asked)
    named, said = _both(asked, limit + 1, wide=True)
    rows = _merged(named, said, limit)
    return {"artifacts": rows, "more": len({one["id"] for one in [*named, *said]}) > len(rows)}


def matches(asked: Asked) -> Report:
    """How many match, counted to `COUNTED`: what Global shows of a level, never which."""
    named, said = _both(asked, COUNTED + 1)
    count = len({one["id"] for one in [*named, *said]})
    return {"artifacts": min(count, COUNTED), "more": count > COUNTED}


def _both(asked: Asked, limit: int, **more: Any) -> tuple[Rows, Rows]:
    """The artifacts by what they are called, and the documents by what they say."""
    named: Rows = []
    said: Rows = []
    failed: list[tuple[str, HandlerError]] = []
    try:
        found = asked.read("artifacts.search", **{**asked.given, **more, "limit": limit})
        named = found["artifacts"]
    except HandlerError as exc:
        failed.append(("what matches by its name, description or tags", exc))
    given = dict(asked.given)
    if given.pop("type", None) in (None, "", DOCUMENT):
        try:
            found = asked.read("docs.search", **{**given, "limit": limit})
            said = [_as_artifact(one) for one in found.get("documents", ())]
        except HandlerError as exc:
            if exc.code != NO_DOCUMENT:
                failed.append(("the documents that say it in their text", exc))
    elif failed:
        raise failed[0][1]
    if len(failed) == 2:
        raise failed[0][1]
    for what, error in failed:
        message = f"this list is without {what}: {error.message}"
        asked.warnings.append(Issue(error.code, message, error.hint, error.category))
    return named, said


def _as_artifact(one: Mapping[str, Any]) -> Report:
    """A document that was found, as `artifacts.search` gives an artifact."""
    return {
        "id": one["id"],
        "type": DOCUMENT,
        "name": one["title"],
        "level": one["level"],
        "status": one["status"],
        "snippet": one["snippet"],
        "kind": one["kind"],
        "stage": one["stage"],
        "tags": ", ".join(one["tags"]),
        "updated_at": one["updated"],
        "read_only": personal_part(one["id"]) is not None,
    }


def _merged(named: Rows, said: Rows, limit: int) -> Rows:
    texts = {one["id"]: one for one in said}
    first = [{**one, "snippet": texts.pop(one["id"], one)["snippet"]} for one in named]
    then = list(texts.values())
    room = max(limit - len(then), limit - limit // 2)
    kept = first[:room]
    return kept + then[: limit - len(kept)]


ROUTES = (
    Route("GET", "search", search, takes=(*FILTERS, "limit")),
    Route("GET", "search/matches", matches, takes=FILTERS, opens=False),
)
