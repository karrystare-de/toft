"""Screens 16, 17 and 18: the Design library, a new design, and what a design has beside its text:
its baseline, its review checklist and the project that is started from it.

A design is a document: it is made, read, written and undone as any (`screens/documents.py`), and
its page is the document's, with these asked for besides. The checklist is asked for apart from the
text, so a tick never waits for a text that is being kept, nor a text for a tick.

The docs plugin knows no initiative and the work plugin no design, so the library's column and
its filter are put together here."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route, limit_of
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL

EVERY = 1_000_000  # designs, to know those in no initiative; at every stage, archived ones too
STAGES = ("captured", "researching", "designed", "building", "validated", "reusable", "in_use",
          "archived")  # fmt: skip
NONE = "none"  # as a filter: in no initiative


def library(asked: Asked) -> Report:
    """The first `limit` designs, each with the initiatives it belongs to; `found` says how many
    there are. Its initiatives are null, with a warning, when they can't be read."""
    given = {**asked.given, "limit": limit_of(asked)}
    if "stages" in given:
        given["stages"] = str(given["stages"]).split(",")
    initiative = given.pop("initiative", None)
    if initiative is not None:
        given["among"] = _of_initiative(asked, str(initiative), given)
    said = asked.read("docs.design_list", **given)
    designs = said.get("designs", [])
    try:
        of = initiatives_of(asked, [one["id"] for one in designs])
    except HandlerError as exc:  # the designs are there all the same
        asked.warnings.append(Issue.from_error(exc))
        of = {}
    return {**said, "designs": [one | {"initiatives": of.get(one["id"])} for one in designs]}


def _of_initiative(asked: Asked, initiative: str, given: dict[str, Any]) -> list[str]:
    """The ids of the designs of an initiative (of its other documents too), or of those in none."""
    if initiative != NONE:
        read = asked.read("work.initiative_things", initiative=initiative, type="document")
        return [one["id"] for one in read["things"]]
    every = asked.read("docs.design_list", **{**given, "stages": list(STAGES), "limit": EVERY})
    of = initiatives_of(asked, [one["id"] for one in every["designs"]])
    return [id_ for id_, its in of.items() if not its]


def initiatives_of(asked: Asked, designs: Collection[str]) -> dict[str, list[dict[str, str]]]:
    """The id and the name of each initiative that each of `designs` belongs to."""
    if not designs:
        return {}
    said = asked.read("work.initiatives_of", things=list(designs))["things"]
    return {
        one["id"]: [{"id": its["id"], "name": its["name"]} for its in one["initiatives"]]
        for one in said
    }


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
    """A POST that changes the design its path names."""

    def answer(asked: Action) -> Report:
        return asked.do(f"docs.{operation}", doc=asked.path["id"], **asked.given)

    return Route("POST", f"designs/{{id}}/{path}", answer, takes=takes)


def start(asked: Action) -> Report:
    """Start a project from the design; its lines are numbers, and no text to read as one."""
    return asked.do("docs.start_project", from_cli=False, doc=asked.path["id"], **asked.given)


ROUTES = (
    Route(
        "GET",
        "designs",
        library,
        takes=(
            "stages",
            "project",
            "implemented",
            "initiative",
            "title",
            "level",
            "sort",
            "limit",
        ),
    ),
    Route("GET", "designs/counts", counts, opens=False),
    Route("GET", "designs/templates", templates),
    Route("GET", "designs/{id}", design),
    _changing("design_baseline", "baseline", ("to_version", "clear")),
    _changing("design_tick", "tick", ("line", "off")),
    _changing("design_add_line", "lines/add", ("text", "topic")),
    _changing("design_remove_line", "lines/remove", ("line",)),
    Route(
        "POST",
        "designs/{id}/start",
        start,
        takes=("name", "kind", "leave_out", "base", "keep_stage", "bring"),
    ),
)
