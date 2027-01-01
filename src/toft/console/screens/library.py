"""Screen 12: the library, a level's files and one file's page.

A file that the owner drops, picks or pastes comes in a request of its own (`send`), after the
page asked what adding it would do (`plan`); one named by a path is read where it is. A picture is
given to the page as a file (`shown`), and so is a PDF, at an address that serves nothing else
(`framed`): the browser's own viewer shows that one inside the page. Any other file is only ever
a download, and a text is read here and sent as text, whatever it is."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from toft.console.screens.base import MOST, Action, Asked, Report, Route, warn_not_emptied
from toft.console.screens.commands import once_of
from toft.console.transfers import Going
from toft.core import ages
from toft.core.errors import ErrorCategory, HandlerError

DETAILS = ("title", "source", "tags", "description", "take_over")
PDF = "application/pdf"


def found(asked: Asked) -> Report:
    """Every library file the level sees, those in the trash too, and which documents show or name
    each."""
    rows: list[Report] = []
    for status in ("all", "trashed"):
        rows += asked.read("docs.library_list", status=status, limit=MOST + 1)["files"]
    more, rows = len(rows) > MOST, rows[:MOST]
    ids = [row["id"] for row in rows]
    uses = asked.read("docs.library_uses", files=ids)["uses"] if ids else {}
    if any(row["restore_by"] and is_over(row["restore_by"]) for row in rows):
        warn_not_emptied(asked, "library files")
    return {"files": rows, "uses": uses, "more": more}


def is_over(restore_by: str) -> bool:
    return datetime.fromisoformat(restore_by) < ages.now()


def file(asked: Asked) -> Report:
    id_ = asked.path["id"]
    uses = asked.read("docs.library_uses", files=[id_], sentences=True)["uses"]
    return {**asked.read("docs.library_show", file=id_), "uses": uses.get(id_, [])}


def text(asked: Asked) -> Report:
    return asked.read("docs.library_text", file=asked.path["id"])


def shown(asked: Asked) -> Report:
    """The file itself: a picture to draw, or with `save` any file to download."""
    going = _going(asked, saved="save" in asked.given)
    if not (going.saved or going.media.startswith("image/")):
        raise _no_preview(going)
    return {"file": going}


def framed(asked: Asked) -> Report:
    """A PDF for the browser's viewer, inside the page or in a tab of its own; no other file, by
    its first bytes, whatever its name says."""
    going = _going(asked, framed=True)
    if going.media != PDF:
        raise _no_preview(going)
    return {"file": going}


def _going(asked: Asked, **how: bool) -> Going:
    report, path = asked.opened("docs.library_open", file=asked.path["id"])
    return Going(
        path.open("rb", shared=True), report["bytes"], report["media"], report["name"], **how
    )


def _no_preview(going: Going) -> HandlerError:
    going.opened.close()
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NO_PREVIEW",
        "the browser does not show a file of this type here",
        "Download it, and open it with its own program.",
    )


def plan(asked: Action) -> Report:
    """What adding files would do. It only reads: a POST, as their names are the owner's."""
    return asked.read("docs.library_plan", from_cli=False, files=asked.given.get("files", []))


def look(asked: Action) -> Report:
    return asked.read("docs.library_look", from_cli=False, path=asked.given.get("path"))


def add(asked: Action) -> Report:
    """Start adding the file at a path of this computer: a large one takes minutes to copy, so the
    page follows it (`started/ID`), and it goes on when the page is left."""
    once = once_of(asked)
    given = {name: value for name, value in asked.given.items() if name != "once"}
    return {"started": asked.start("docs.library_add", given, once).id}


def put_back(asked: Action) -> Report:
    """Start giving a missing file back from a path, as `add` does."""
    once = once_of(asked)
    given = {name: value for name, value in asked.given.items() if name != "once"}
    params = {**given, "file": asked.path["id"]}
    return {"started": asked.start("docs.library_put_back", params, once).id}


def send(asked: Action) -> Report:
    """Store the file that the request brings, as a new one, or as the missing one of `file`."""
    assert asked.file is not None  # the route brings one
    given: dict[str, Any] = {**asked.given, "bytes": asked.file.size}
    return asked.do("docs.library_put", from_cli=False, **given)


def _changing(operation: str, takes: tuple[str, ...] = ()) -> Route:
    """A POST that changes the library file its path names, by the operation of that name."""

    def answer(asked: Action) -> Report:
        id_ = asked.path["id"]
        return asked.do(f"docs.library_{operation}", from_cli=False, file=id_, **asked.given)

    path = operation.removeprefix("set_").replace("_", "-")
    return Route("POST", f"library/{{id}}/{path}", answer, takes=takes)


ROUTES = (
    Route("GET", "library", found, apart=True),
    Route("GET", "library/{id}", file),
    Route("GET", "library/{id}/text", text, apart=True),
    Route("GET", "library/{id}/file", shown, takes=("save",), apart=True, gives=True),
    Route("GET", "{id}", framed, of="frame", apart=True, gives=True),
    Route("POST", "library/plan", plan, takes=("files",)),
    Route("POST", "library/look", look, takes=("path",), apart=True),
    Route("POST", "library/add", add, takes=("file", "mode", "confirm", "once", *DETAILS)),
    Route("POST", "library/send", send, takes=("name", "confirm", "file", *DETAILS), brings=True),
    _changing("rename", ("to", "take_over")),
    _changing("set_source", ("source",)),
    _changing("delete"),
    _changing("restore", ("as_", "take_over")),
    Route("POST", "library/{id}/put-back", put_back, takes=("path", "mode", "confirm", "once")),
)
