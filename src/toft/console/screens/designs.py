"""Screens 16, 17 and 18: the Design library, a new design, and what a design has beside its text:
its baseline and its review checklist.

A design is a document: it is made, read, written and undone as any (`screens/documents.py`), and
its page is the document's, with these asked for besides. The checklist is asked for apart from the
text, so a tick never waits for a text that is being kept, nor a text for a tick."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route, limit_of
from toft.core.personal import PERSONAL


def library(asked: Asked) -> Report:
    """The first `limit` designs; `found` says how many there are."""
    given = {**asked.given, "limit": limit_of(asked)}
    if "stages" in given:
        given["stages"] = str(given["stages"]).split(",")
    return asked.read("docs.design_list", **given)


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many of its own designs are at each stage, never which."""
    own = PERSONAL if asked.level == PERSONAL else "tenant"
    said = asked.read("docs.design_list", level=own, limit=1)
    return {key: said.get(key) for key in ("found", "open", "counts")}


def templates(asked: Asked) -> Report:
    return asked.read("docs.templates")


def design(asked: Asked) -> Report:
    return asked.read("docs.design_show", doc=asked.path["id"])


def _changing(operation: str, path: str, takes: tuple[str, ...]) -> Route:
    """A POST that changes the design its path names. What is typed in a line is no word of the
    CLI: `none` is then the word."""

    def answer(asked: Action) -> Report:
        return asked.do(f"docs.{operation}", from_cli=False, doc=asked.path["id"], **asked.given)

    return Route("POST", f"designs/{{id}}/{path}", answer, takes=takes)


ROUTES = (
    Route(
        "GET",
        "designs",
        library,
        takes=("stages", "project", "implemented", "title", "level", "sort", "limit"),
    ),
    Route("GET", "designs/counts", counts, opens=False),
    Route("GET", "designs/templates", templates),
    Route("GET", "designs/{id}", design),
    _changing("design_baseline", "baseline", ("to_version", "clear")),
    _changing("design_tick", "tick", ("line", "off")),
    _changing("design_add_line", "lines/add", ("text", "topic")),
    _changing("design_remove_line", "lines/remove", ("line",)),
)
