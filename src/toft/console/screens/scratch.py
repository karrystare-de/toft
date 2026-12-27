"""The Scratch page, the first tab of screen 21 (ticket 123): SQL that has no name, one statement at
a time, on a profile of the level or over its lakes, and the texts that ran last.

**It only reads.** A statement for a profile is read by `db.screen` before anything else is asked
or done: one that shows that it does more is READ_ONLY_SQL then. What is let through runs as
`db.fetch_many`, so the same screen as for every fetch stands before the database again, in main and
in the runtime, and then the connection, which refuses a write (`toft_db.queries`). The lakes' SQL
is DuckDB's: `dataset.fetch_many` lets one SELECT through, in its sandbox.

**Production asks once for a while.** A profile of production runs only while a yes to it holds, and
that is the console's to say (`toft.console.yeses`): a run names the question it was asked, and
says `said` once, with the yes itself. Any other call of the console still asks each time, "Save
all rows" of this page too. The yes is asked for as the run begins: one that began goes on after it
ended, and so do its next batches, as they are of the same statement and of a cursor that is open
already.

Each run is recorded as any fetch is: its text with passwords left out, and never a value or a
row. The text in the box is the draft `scratch` of the query plugin, by the routes of a query's."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft import modules
from toft.console.columns import Table
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.commands import begun
from toft.console.screens.fields import invalid
from toft.console.screens.production import PRODUCTION, said_of, unchanged
from toft.console.screens.queries import BODY, offered, once_and_size, text_of, values_of
from toft.console.screens.search import look_at_lakes
from toft.console.yeses import HOLDS_S
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import CONNECTION_STRING, REDACTED

ON_A_PROFILE, ON_THE_LAKES = "db.fetch_many", "dataset.fetch_many"
TEXTS = 6  # of those that ran last
ID_MAX = 100  # letters of the id of a yes


def _databases() -> frozenset[str]:
    """The platforms that SQL runs on: those of the db plugin."""
    return frozenset(
        platform
        for spec in modules.MODULES
        if spec.name == "db"
        for platform in spec.connector_configs
    )


# -- what it runs on -------------------------------------------------------------------------------


def scratch(asked: Asked) -> Report:
    """The profiles a statement can run on, and for how many seconds more the page's own `yes` holds
    for the `profile` it is on; none when it holds no more, or it names none."""
    rows = _rows(asked)
    left = 0.0
    if yes := _yes(asked):
        named = str(asked.given.get("profile", "")).casefold()
        row = next((row for row in rows if row["name"].casefold() == named), None)
        left = asked.yeses.left_s(yes, asked.level, row or {})
    return {"profiles": [_offered(row) for row in rows], "left_s": left or None}


def _offered(row: Mapping[str, Any]) -> Report:
    return {**offered(row), "engine": row["platform"]}


def _rows(asked: Asked) -> list[Report]:
    databases = _databases()
    return [row for row in asked.read("vault.list")["profiles"] if row["platform"] in databases]


def _row(asked: Asked, name: str) -> Report:
    """The profile as the vault has it now, in any case of its name: by no shortcut word, which may
    stand for another one a moment later."""
    for row in _rows(asked):
        if row["name"].casefold() == name.casefold():
            return row
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "PROFILE_NOT_FOUND",
        "the level has no profile of a database by that name now",
        "It was archived or renamed, or is of another platform. Pick another one.",
    )


def binds(asked: Asked) -> Report:
    """The binds of a statement that is to run on a profile; and first of all whether it only reads:
    nobody types a value for one that will be refused."""
    row, sql = _row(asked, text_of(asked, "profile")), text_of(asked, "sql")
    _refuse_changes(asked, sql, row)
    found = asked.read("query.binds", from_cli=False, sql=sql, engine=row["platform"])
    return {"binds": found["binds"]}


def names(asked: Asked) -> Report:
    """The tables that a statement over the lakes can name, each with its columns, for the box to
    offer while somebody types: all in one answer, so that no letter asks for anything. Only that
    they are the `same` when they have the `mark` that the page knows.

    While some are still to be read (`left`) the tables come by their names alone, once, and all
    columns when the last one is read: sent again after each look, 2,000 tables were 107 MB for 2.6.
    Nothing is said of them while nobody knows which there are (`left` is None). A table that can't
    be read (`lost`), or has too many columns to keep (`over`), has none here."""
    known = look_at_lakes(asked, asked.level, asked.read)
    listed = asked.read("storage.list", kind="lake", status="archived")["scopes"]
    archived = {str(row["alias"]) for row in listed}
    tables = [
        table
        for table in asked.columns.tables(asked.level)
        if table.name.partition(".")[0] not in archived
    ]
    said = {
        "left": known.left,
        "lost": sum(one.lost for one in tables),
        "over": sum(one.over > 0 for one in tables),
    }
    if known.left is None:
        return {**said, "mark": ""}
    marks = [f"{hash(tuple((one.name, one.columns, one.lost, one.over) for one in tables)):x}"]
    if known.left:  # a look at what may be new has parts too, and most often it finds nothing
        marks.append(f"{hash(tuple(one.name for one in tables)):x}")
    if (mark := asked.given.get("mark")) in marks:
        return {**said, "mark": mark, "same": True}
    return {**said, "mark": marks[-1], "tables": [_named(one, known.left == 0) for one in tables]}


def _named(table: Table, has_columns: bool) -> Report:
    lake, _, name = table.name.partition(".")
    return {"lake": lake, "name": name, "columns": table.columns if has_columns else ()}


# -- a run -----------------------------------------------------------------------------------------


def rows(asked: Action) -> Report:
    """Open a cursor on a statement: on a profile, with a value for each bind, or over the lakes
    (no `profile`). Or say what is wrong with a value (`problems`), or what to ask first (`asks`),
    with the id that the yes to it is to name. Each answer has the `profile` as the vault has it
    now, which may be another than what the page shows: what it says of the run is said by that."""
    once, size = once_and_size(asked)
    sql = text_of(asked, "sql")
    if asked.given.get("profile") is None:
        if asked.given.get("binds"):
            raise invalid("a query of the lakes has no binds", "Reload the page.")
        cursor = asked.open(ON_THE_LAKES, {"sql": sql, "size": size}, once, None)
        return {**begun(started=cursor), "yes": None, "profile": None}
    row = _row(asked, text_of(asked, "profile"))
    _refuse_changes(asked, sql, row)
    values, problems = values_of(asked.given.get("binds"))
    profile = _offered(row)
    if problems:
        return {**begun(problems=problems), "yes": None, "profile": profile}
    yes = None
    if row["environment"] == PRODUCTION:
        yes = _in_force(asked, row)
        if yes is None:
            asks = {"id": asked.yeses.ask(asked.level, row), "left_s": None, "holds_s": HOLDS_S}
            question = begun(asks=[said_of(row["name"], "reads")])
            return {**question, "yes": asks, "profile": profile}
    params = {"profile": row["name"], "sql": sql, "binds": values, "size": size}
    cursor = asked.open(ON_A_PROFILE, params, once, row["environment"], still=unchanged([row]))
    return {**begun(started=cursor), "yes": yes, "profile": profile}


def _refuse_changes(asked: Asked, sql: str, row: Mapping[str, Any]) -> None:
    asked.read("db.screen", from_cli=False, sql=sql, platform=row["platform"])


def _in_force(asked: Asked, row: Mapping[str, Any]) -> Report | None:
    """The yes that the page names, when it holds for the profile now; the page may say it with this
    very run (`said`)."""
    if (yes := _yes(asked)) is None:
        return None
    if asked.given.get("said") is True:
        asked.yeses.say(yes, asked.level, row)
    left = asked.yeses.left_s(yes, asked.level, row)
    return {"id": yes, "left_s": left, "holds_s": HOLDS_S} if left > 0 else None


def _yes(asked: Asked) -> str | None:
    found = asked.given.get("yes")
    if found is not None and not (isinstance(found, str) and len(found) <= ID_MAX):
        raise invalid("`yes` is no id of a question", "Reload the page.")
    return found or None


def ask_again(asked: Action) -> Report:
    """End the page's yes, or its question: it was left, or its reader wants to be asked again."""
    if (yes := _yes(asked)) is not None:
        asked.yeses.end(yes, asked.level)
    return {}


# -- the texts that ran last -----------------------------------------------------------------------


def ran(asked: Asked) -> Report:
    """The texts that ran in the level last, each once, where and how its newest run went. One that
    ran last as a saved query's has a name, and is not among them; nor is one that another operation
    ran. History leaves passwords out of a text: that one is not `whole`, and can't be run again as
    it was."""
    found = asked.read(
        "runs.latest", operations=[ON_A_PROFILE, ON_THE_LAKES], key="sql", param="sql"
    )
    own = [run for run in found["by_param"] if not (run["parent_operation"] or run["handed_by"])]
    newest = sorted(own, key=lambda run: run["run_id"], reverse=True)[:TEXTS]
    return {"texts": [_text(asked, run) for run in newest]}


def _text(asked: Asked, run: Mapping[str, Any]) -> Report:
    shown = asked.read("runs.show", run_id=run["run_id"])
    sql = run["value"]
    return {
        "sql": sql,
        "whole": not any(mark in sql for mark in (REDACTED, CONNECTION_STRING)),
        "profile": shown["params"].get("profile"),  # none of one over the lakes
        "environment": shown["environment"],
        **{key: shown[key] for key in ("run_id", "status", "started_at")},
    }


ROUTES: Sequence[Route] = (
    Route("GET", "scratch", scratch),
    Route("POST", "scratch", scratch, takes=("yes", "profile")),  # an id is for no address
    Route("GET", "scratch/ran", ran, exact=True),
    Route("GET", "scratch/names", names, takes=("mark",), apart=True),
    Route("POST", "scratch/binds", binds, takes=("profile", "sql"), body=BODY),
    Route("POST", "scratch/rows", rows,
          takes=("profile", "sql", "binds", "size", "once", "yes", "said"), body=BODY),
    Route("POST", "scratch/ask_again", ask_again, takes=("yes",), beside=True),
)  # fmt: skip
