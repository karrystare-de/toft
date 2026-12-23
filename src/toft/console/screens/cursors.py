"""The rows of a cursor that a page opened (`Action.open`): how it goes and its next batch, the
request for the one after, its end, and the whole text of a cell that was cut. Any screen that
shows rows asks these; which call opens the cursor is the screen's own route.

They are answered beside the level's session, so a level that is busy keeps no cursor open."""

from __future__ import annotations

from typing import Any

from toft.console.cursors import How
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.contracts import Issue

WHYS: tuple[How, ...] = ("closed", "cancelled", "left")  # why a page ends one


def told(asked: Asked) -> Report:
    """How the cursor goes, and the batch after those the page has (`have`), once it is there."""
    now = asked.cursor(asked.path["cursor_id"]).told(_number(asked.given.get("have", "0")))
    asked.warnings += now.pop("warnings")
    error: Issue | None = now["error"]
    if error is not None:
        now["error"] = {"code": error.code, "message": error.message, "hint": error.hint}
    return now


def next_batch(asked: Action) -> Report:
    asked.cursor(asked.path["cursor_id"]).next(_number(asked.given.get("after")))
    return {}


def end(asked: Action) -> Report:
    why = asked.given.get("why")
    if why not in WHYS:
        raise invalid(f"a cursor ends because it is one of {', '.join(WHYS)}", "Reload the page.")
    asked.cursor(asked.path["cursor_id"]).end(why)
    return {}


def cell(asked: Asked) -> Report:
    batch, row, column = (_number(asked.given.get(name)) for name in ("batch", "row", "column"))
    return {"text": asked.cursor(asked.path["cursor_id"]).cell(batch, row, column)}


def _number(given: Any) -> int:
    text = str(given)
    if not (text.isascii() and text.isdecimal() and len(text) < 10):
        raise invalid("the place of a batch or a cell is a number", "Reload the page.")
    return int(text)


ROUTES = (
    Route("GET", "cursors/{cursor_id}", told, takes=("have",), beside=True),
    Route("POST", "cursors/{cursor_id}/next", next_batch, takes=("after",), beside=True),
    Route("POST", "cursors/{cursor_id}/end", end, takes=("why",), beside=True),
    Route("GET", "cursors/{cursor_id}/cell", cell, takes=("batch", "row", "column"), beside=True),
)
