"""The rows of a cursor that a page opened (`Action.open`): how it goes and its next batch, the
request for the one after, its end, and the whole texts of cells that were cut. Any screen that
shows rows asks these; which call opens the cursor is the screen's own route.

They are answered beside the level's session, so a level that is busy keeps no cursor open."""

from __future__ import annotations

from typing import Any

from toft.console.cursors import How
from toft.console.levels import problem_shown
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid

WHYS: tuple[How, ...] = ("closed", "cancelled", "left")  # why a page ends one


def told(asked: Asked) -> Report:
    """How the cursor goes, and the batch after those the page has (`have`), once it is there."""
    now = asked.cursor(asked.path["cursor_id"]).told(_number(asked.given.get("have", "0")))
    asked.warnings += now.pop("warnings")
    if now["error"] is not None:
        now["error"] = problem_shown(now["error"])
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


def cells(asked: Action) -> Report:
    """The whole texts of cells that were cut. They are asked for in a body: a copy takes many."""
    given = asked.given.get("cells")
    if not isinstance(given, list):
        raise invalid("the cells are a list of places", "Reload the page.")
    places = [_place(one) for one in given]
    return {"texts": asked.cursor(asked.path["cursor_id"]).cells(places)}


def _place(given: Any) -> tuple[int, int, int]:
    if not isinstance(given, list) or len(given) != 3:
        raise invalid("the place of a cell is its batch, row and column", "Reload the page.")
    batch, row, column = (_number(part) for part in given)
    return batch, row, column


def _number(given: Any) -> int:
    text = str(given)
    if not (text.isascii() and text.isdecimal() and len(text) < 10):
        raise invalid("the place of a batch or a cell is a number", "Reload the page.")
    return int(text)


ROUTES = (
    Route("GET", "cursors/{cursor_id}", told, takes=("have",), beside=True),
    Route("POST", "cursors/{cursor_id}/next", next_batch, takes=("after",), beside=True),
    Route("POST", "cursors/{cursor_id}/end", end, takes=("why",), beside=True),
    Route("POST", "cursors/{cursor_id}/cells", cells, takes=("cells",), beside=True),
)
