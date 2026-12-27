"""Use here: a tenant's own copy of something of personal's, taken from the page that shows it
(`tenant.use_here`), what a copy says of the thing it was made of, and what there is
to copy.

The page looks first (a dry run) and then asks for the copy, by the original's id: the name that
is typed is the copy's. Both are recorded runs of the tenant."""

from __future__ import annotations

import dataclasses

from toft.console.screens.base import MOST, Action, Asked, Report, Route
from toft.core.errors import HandlerError
from toft.core.search import folded_words

USE = "tenant.use_here"
# what is listed to pick from, in this order: a document is copied where it can be read first
LISTED = ("query", "pipeline", "preset", "template")
SHOWN = 200  # of each type
# what the box says itself, and what its reader can do nothing with there
_SAID = (
    "USE_NAME_TAKEN", "USED_BEFORE", "COPY_NAMES_MISSING", "COPY_NOT_PINNED", "COPY_REFUSED",
)  # fmt: skip


def look(asked: Action) -> Report:
    """What a copy would be: its name, and a free one when that is taken; what it names, and
    whether the tenant has that; which revision of personal's it does not keep to; the copies there
    are; and why the tenant would refuse it."""
    report = asked.do(
        USE, from_cli=False, name=asked.given.get("of"), to=asked.given.get("to"), dry_run=True
    )
    asked.warnings = [one for one in asked.warnings if one.code not in _SAID]
    return report


def copy(asked: Action) -> Report:
    """Take the copy. When its name is taken there is none, and the hint has a free one; a template
    has the name of its kind, and no other."""
    try:
        report = asked.do(USE, from_cli=False, name=asked.given.get("of"), to=asked.given.get("to"))
    except HandlerError as exc:
        if exc.code != "USE_NAME_TAKEN":
            raise
        there = look(asked)
        if there["type"] == "template":  # which has no other name: what is refused says the way on
            raise
        free = there["free"]
        say = "Type another name" + (f": {free} is free." if free else ".")
        raise HandlerError(exc.category, exc.code, exc.message, say) from None
    asked.warnings = [
        dataclasses.replace(one, hint=None) if one.code == "COPY_NAMES_MISSING" else one
        for one in asked.warnings
        if one.code != "USED_BEFORE"
    ]
    return report


def made_from(asked: Asked) -> Report:
    """What of personal's an artifact is a copy of (`original`: None for what is no copy)."""
    return asked.read("tenant.made_from", id=asked.path["id"])


def theirs(asked: Asked) -> Report:
    """What of personal's a tenant can take from one list ("Pick from Personal" on its Today), each
    with the newest copy that the tenant has of it. With `words`, what has each of them in its type
    or name, as the page itself narrows a list that has all (`more`: this one has not)."""
    words = folded_words(str(asked.given.get("words") or ""))
    copies = asked.read("artifacts.copies", limit=MOST)["copies"]
    copy = {one["of"]: {key: one[key] for key in ("id", "name")} for one in reversed(copies)}
    rows: list[Report] = []
    more = False
    for type_ in LISTED:
        name = " ".join(word for word in words if word not in type_) or None
        found = asked.read(
            "artifacts.find", from_cli=False,
            type=type_, level="personal", name=name, sort="name", limit=SHOWN + 1,
        )["artifacts"]  # fmt: skip
        more = more or len(found) > SHOWN
        for one in found[:SHOWN]:
            its = {key: one[key] for key in ("id", "type", "name")}
            rows.append({**its, "copy": copy.get(one["id"])})
    asked.warnings = list(dict.fromkeys(asked.warnings))  # each type says why it has none
    return {"theirs": rows, "more": more}


ROUTES = (
    Route("GET", "use/theirs", theirs, takes=("words",)),
    Route("POST", "use/look", look, takes=("of", "to")),
    Route("POST", "use", copy, takes=("of", "to")),
    Route("GET", "made-from/{id}", made_from),
)
