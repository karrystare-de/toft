"""The names of a profile's tables and columns, for the SQL boxes of Queries to offer while somebody
types (ticket 126): what is kept of them (`db.names`), a load of them, the columns of one table, and
to forget them.

**Nothing is loaded that nobody asked for.** To look reads what the tenant keeps, and no server. A
load is a job that a person starts, and any page finds the one that runs (`loading`). The columns of
a table are asked for by a page at the table's first dot, by the table's number: its name is in no
address and no run. Those that are there already are not asked of the server again.

**Production asks first**, for a load and for columns. On the Scratch page the yes is its own, for
its runs too (`runs`): the 30 minutes are shared. A page that asks before each run has a yes for the
names alone, which opens no run (`toft.console.yeses`)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.commands import begun, once_of
from toft.console.screens.fields import invalid
from toft.console.screens.production import PRODUCTION, ask_about, in_force
from toft.console.screens.scratch import profile_named
from toft.console.starts import Started
from toft.core.errors import ErrorCategory, HandlerError

LOAD, COLUMNS, FORGET = "db.load_names", "db.load_columns", "db.forget_names"


def names(asked: Asked) -> Report:
    """The names that are kept of the profile's tables, each table with its columns once they were
    read; only what is new since the answer that had the `mark` (not `whole`)."""
    row = profile_named(asked, asked.path["profile"])
    mark = asked.given.get("mark") or None
    kept = asked.read("db.names", from_cli=False, profile=row["name"], since=mark)
    said = ("state", "count", "loaded_at", "more", "left_out", "mark", "whole")
    calls = asked.starts.followed()
    running = next((call.id for call in calls if _is_load(asked, call, row)), None)
    return {
        **{key: kept[key] for key in said},
        "tables": [_shown(table) for table in kept["tables"]],
        "loading": running,
    }


def _shown(table: Mapping[str, Any]) -> Report:
    """A table as the page has it; `left_out` only of one that lacks some: there may be 20,000."""
    columns = table["columns"]
    shown = {key: value for key, value in table.items() if key != "left_out" or value}
    return {**shown, "columns": columns and [[one["name"], one["type"]] for one in columns]}


def _alike(row: Mapping[str, Any]) -> str:
    """What two loads have in common: the profile as it is now. After an edit a new one may begin
    beside the old one, which then keeps nothing (`db.keep_names`)."""
    return json.dumps([LOAD, row["name"], row["updated_at"]])


def _is_load(asked: Asked, call: Started, row: Mapping[str, Any]) -> bool:
    return call.level == asked.level and call.alike == _alike(row) and not call.ended


def load(asked: Action) -> Report:
    """Start to read the names of its tables, or find the load that runs. Or say what to ask first
    (`asks`), with the id that the yes to it is to name."""
    row = profile_named(asked, asked.path["profile"])
    question, yes = _asked_first(asked, row)
    if question is not None:
        return question
    call = asked.start(
        LOAD, {"profile": row["name"]}, once_of(asked), row["environment"], alike=_alike(row)
    )
    return {**begun(started=call.id), "yes": yes}


def columns(asked: Action) -> Report:
    """Start to read the columns of one `table`, by its number; nothing is `started` when they are
    there already, and a yes that holds goes on. Production asks as it does before a load."""
    row = profile_named(asked, asked.path["profile"])
    number = asked.given.get("table")
    if type(number) is not int or number < 1:
        raise invalid("`table` is no number of a table", "Reload the page.")
    kept = asked.read("db.names", from_cli=False, profile=row["name"], table=number)
    if kept["state"] != "kept":
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "NAMES_CHANGED",
            f"the names of {row['name']} that this page has are not kept any more",
            "They were forgotten, or the profile points somewhere else since: load them again.",
        )
    if kept["tables"][0]["columns"] is not None:
        return {**begun(), "yes": in_force(asked, row, names=True)}
    question, yes = _asked_first(asked, row)
    if question is not None:
        return question
    params = {"profile": row["name"], "table": number}
    alike = json.dumps([COLUMNS, row["name"], number])
    call = asked.start(COLUMNS, params, once_of(asked), row["environment"], alike=alike)
    return {**begun(started=call.id), "yes": yes}


def _asked_first(asked: Asked, row: Mapping[str, Any]) -> tuple[Report | None, Report | None]:
    """The question that stands before a read of names with the profile, or the yes to it that
    holds; neither of a profile that is no production's."""
    if row["environment"] != PRODUCTION:
        return None, None
    if (yes := in_force(asked, row, names=True)) is not None:
        return None, yes
    question, id_ = ask_about(asked, row, names_only=asked.given.get("runs") is not True)
    return {**begun(asks=[question]), "yes": id_}, None


def forget(asked: Action) -> Report:
    """Forget them: they can be loaded again."""
    row = profile_named(asked, asked.path["profile"])
    done = asked.do(FORGET, from_cli=False, profile=row["name"])
    return {"forgotten": done["forgotten"]}


OF = "names/{profile}"
YES = ("once", "yes", "said", "runs")
ROUTES: Sequence[Route] = (
    Route("GET", OF, names, takes=("mark",), apart=True),
    Route("POST", f"{OF}/load", load, takes=YES),
    Route("POST", f"{OF}/columns", columns, takes=("table", *YES)),
    Route("POST", f"{OF}/forget", forget),
)
