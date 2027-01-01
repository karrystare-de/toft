"""Screen 22, Pipelines: a level's pipelines with how the last run of each went, a new one, which is
made as a notebook (`pipeline.new`), and one: the steps of a revision for the page to draw, its runs
with what every step made, took and found, its revisions, and what changed between two.

The page looks at all of it `apart` from the level's session, and looking records no run. A run
starts as every command does (`commands/pipeline.run/start`), which asks about production first.
How a dry run went is in the answer of that call, which holds rows: this process has it in memory
with the last others, and run history keeps the pipeline and the failed step alone.

From a tenant, personal's pipelines show beside its own, to read (`personal:NAME`). Personal's run
history is personal's, so of those the page has the runs that their own run index holds."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from heapq import merge
from typing import Any

from toft.cli import spell
from toft.console.screens.again import started_by
from toft.console.screens.base import (
    MOST,
    Action,
    Asked,
    Report,
    Route,
    limit_of,
    reached,
)
from toft.console.screens.commands import begun, once_of
from toft.console.screens.commands import started as how_it_goes
from toft.console.screens.drafts import DRAFT, saves
from toft.console.screens.uses import uses
from toft.console.screens.verdicts import COLUMNS, rows_shown, verdicts_shown
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PREFIX
from toft.core.sql_text import LAKES

RUN = "pipeline.run"
REVISIONS = 201  # revisions that are read at once: the page lists 200, and knows what is before
ARG_MAX = 2000  # characters of one arg of a step, or of a change
SQL_MAX = 100_000  # characters of a step's SQL
_NAMED = ("reads", "writes", "query")  # what a step names outside its pipeline
_OF_HISTORY = ("status", "started_at", "finished_at", "duration", "opened_by", "notebook")


# -- the list --------------------------------------------------------------------------------------


def pipelines(asked: Asked) -> Report:
    """Every pipeline of the level with its last run and what is newer than it, and personal's
    beside a tenant's."""
    found = asked.read("pipeline.overview")["pipelines"]
    return {"pipelines": found[:MOST], "more": max(0, len(found) - MOST)}


def count(asked: Asked) -> Report:
    """How many pipelines the level has of its own, and of how many the last run failed: all that
    Global shows of them."""
    listed = asked.read("pipeline.list", inputs=False)["pipelines"]
    asked.warnings.clear()  # they may name a pipeline
    own = [line["last_status"] for line in listed if not line["name"].startswith(PREFIX)]
    return {"pipelines": len(own), "failed": own.count("failed")}


# -- a new one -------------------------------------------------------------------------------------

NEW = "pipeline.new"
ANSWERS = ("name", "query", "profile", "scope", "file", "table")


def look(asked: Asked) -> Report:
    """What is wrong with the answers of a form for a new pipeline that there are so far, each at
    its field, and what is known of them; with `whole`, what is missing too. And the command that
    does the same: a placeholder stands for what is not given yet. `reads`: which of the two
    sources the form asks for, `file` or a query, also while neither has an answer."""
    given = {name: text for name in ANSWERS if (text := asked.given.get(name))}
    whole = "whole" in asked.given
    known = asked.read("pipeline.new_look", from_cli=False, whole=whole, **given)
    source = ("scope", "file") if asked.given.get("reads") == "file" else ("query", "profile")
    problems = [
        {**one, "param": source[0]} if one["param"] == "query" else one for one in known["problems"]
    ]
    table = {"table": known["follows"]} if known["follows"] else {}
    needs = source[:1] if known["platform"] == LAKES else source  # it runs with no profile
    command = _command(asked, table | given, needs)
    return {**known, "problems": problems, "command": command}


def _command(asked: Asked, given: Mapping[str, str], source: Sequence[str]) -> str | None:
    """None when no words of a terminal are what is typed."""
    info = next(info for info in asked.operations() if info.name == NEW)
    missing = [name for name in ("name", *source, "table") if name not in given]
    start, hard = started_by()
    try:
        return f"{start} {spell.command(info, given, missing, tenant=asked.level, hard=hard)}"
    except HandlerError:
        return None


def new(asked: Action) -> Report:
    """Start making its notebook, which drops the draft of the form that asked for it. The page
    follows that, and one whose answer was lost asks again with the same `once`: it is told of the
    notebook that was made, and not that its name is taken."""
    given = {name: text for name in ANSWERS if (text := asked.given.get(name))}
    return begun(started=asked.start(NEW, given, once_of(asked), saves=saves(asked, NEW)).id)


# -- one pipeline ----------------------------------------------------------------------------------


def pipeline(asked: Asked) -> Report:
    """A pipeline at its latest revision, or at `rev`: its steps, its variables, and why it can't
    be run. It reads that revision alone, however many there are: the page asks often."""
    shown = _shown(asked, asked.given.get("rev"))
    prefix = _prefix(asked)
    lines = {line["rev"]: line for line in shown["revisions"]}
    return {
        **{key: value for key, value in shown.items() if key not in ("graph", "revisions")},
        "steps": [_step(step, prefix) for step in shown["steps"]],
        "variables": [_variable(one) for one in shown["variables"]],
        "problem": shown["problem"] or lines.get(shown["rev"], {}).get("problem"),
    }


def revisions(asked: Asked) -> Report:
    """The newest revisions, up to `limit`, and the latest, which may be an older one: when each was
    saved, of how many steps it is, and why it can't be run. `count`: how many there are. Each is
    read whole for it, so a page asks for them only where they show."""
    limit = min(limit_of(asked), REVISIONS)
    shown = asked.read("pipeline.show", name=asked.path["name"], limit=limit)
    return {
        "count": shown["count"],
        "revisions": [
            {**one, "steps": None if one["steps"] is None else len(one["steps"])}
            for one in shown["revisions"]
        ],
    }


def _shown(asked: Asked, rev: str | None) -> Report:
    """The pipeline at `rev`, or at its latest. One that is there without such a revision is
    REVISION_NOT_FOUND: the operation says PIPELINE_NOT_FOUND of both, and the page shows the
    latest of the one, and nothing of the other."""
    name = asked.path["name"]
    try:
        return asked.read("pipeline.show", name=name, limit=1, **({"rev": rev} if rev else {}))
    except HandlerError as exc:
        if not rev or exc.code != "PIPELINE_NOT_FOUND":
            raise
        asked.read("pipeline.show", name=name, limit=1)  # raises too when the pipeline is gone
        raise HandlerError(exc.category, "REVISION_NOT_FOUND", exc.message, exc.hint) from None


def _prefix(asked: Asked) -> str:
    """What stands before a table or a query of the pipeline's own level, as this level names it."""
    return PREFIX if reached(asked, asked.path["name"])[1] != asked.level else ""


def _step(step: Mapping[str, Any], prefix: str) -> Report:
    names = {key: None if step[key] is None else prefix + step[key] for key in _NAMED}
    return {**step, "args": _args(step["args"]), **names}


def _args(args: Mapping[str, Any] | None) -> list[Report] | None:
    """A step's args as text, as a number may have more digits than a browser's: those that it was
    given. None of a step whose op this toft lacks, which can't say which of them is its SQL."""
    if args is None:
        return None
    return [{"name": name, "text": _short(_text(value))} for name, value in args.items()]


def _variable(line: Mapping[str, Any]) -> Report:
    """A variable with the value the document holds, as a person would type it. One that is text
    stays text, whatever is typed in its place (`is_text`). One that is a day, or a list of them,
    takes a day or a date word (`is_date`)."""
    value = line["value"]
    return {
        "name": line["name"],
        "kind": line["kind"],
        "required": line["required"],
        "value": None if value is None else _text(value),
        "is_text": isinstance(value, str),
        "is_date": line["is_date"],
    }


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _short(text: str, most: int = ARG_MAX) -> str:
    return text if len(text) <= most else text[: most - 1] + "…"


def sql(asked: Asked) -> Report:
    """The SQL text of the step `step` in revision `rev`: which arg holds it the step's own sha256
    says, so nothing here knows the ops."""
    name, rev = asked.path["name"], asked.given.get("rev")
    document = asked.read("pipeline.load", name=name, rev=rev)["document"]
    wanted, sha256 = asked.given.get("step"), asked.given.get("sha256")
    for step in document["steps"]:
        if step["id"] == wanted:
            for value in step["args"].values():
                if isinstance(value, str) and _sha256(value) == sha256:
                    return {"sql": value[:SQL_MAX], "more": max(0, len(value) - SQL_MAX)}
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "STEP_SQL_NOT_FOUND",
        "the revision has no such step with that SQL",
        "Reload the page: the pipeline was changed meanwhile.",
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def diff(asked: Asked) -> Report:
    """What changed from revision `a` to `b`, step by step."""
    found = asked.read("pipeline.diff", name=asked.path["name"], **asked.given)
    changes = [
        {**one, "before": _side(one["before"]), "after": _side(one["after"])}
        for one in found["changes"]
    ]
    return {**found, "changes": changes}


def _side(said: str | None) -> str | None:
    """One side of a change: its JSON, or the text itself of a value that is one."""
    if said is None:
        return None
    value = json.loads(said) if said.startswith('"') else None
    return _short(value if isinstance(value, str) else said, SQL_MAX)


# -- its runs --------------------------------------------------------------------------------------


def runs(asked: Asked) -> Report:
    """The pipeline's runs, the newest first, up to `limit`: the real ones with what each step
    did, from the pipeline's own run index, and the dry ones, which wrote nothing, from the level's
    run history. A real run that the index lacks (an older toft made it) has no `steps`. `dry_run`
    is None of such a one when it is older than the dry runs that were read, which are the last of
    every pipeline: its own page in run history says which it was."""
    limit = limit_of(asked)
    name = asked.path["name"]
    said = asked.read("pipeline.runs", name=name, limit=limit + 1)
    kept = {run["run_id"]: run for run in said["runs"]}
    if not (prefix := _prefix(asked)):
        made = _history(asked, f"id={said['id']}", limit + 1)
        others = [run_id for run_id in made if run_id not in kept]
        since = min((made[run_id]["started_at"] for run_id in others), default=None)
        dry = _history(asked, "dry_run=true", MOST, since=since) if since else {}
    else:
        made, dry = {}, {}
    since = min(dry) if len(dry) >= MOST else ""  # an id has its time in front
    found = []
    in_order = _in_order(kept, made)
    for run_id in in_order[:limit]:
        run, of = kept.get(run_id), made.get(run_id, {})
        line = {key: of.get(key) for key in _OF_HISTORY}
        if run is None:
            run = {"run_id": run_id, "rev": None, "steps": None, "writes": None, "error": None}
        writes = run["writes"] and [{**w, "table": prefix + w["table"]} for w in run["writes"]]
        was_dry = None if run_id not in kept and run_id < since else run_id in dry
        found.append({**line, **run, "writes": writes, "dry_run": was_dry})
    return {"runs": found, "more": len(in_order) > limit}


def _in_order(kept: Iterable[str], made: Iterable[str]) -> list[str]:
    """The runs of the index and of history, each of which has its own in the order that they came
    in, the newest first. Where between two that both have the others belong, only their ids say:
    these have the time in front, and the computer's clock may have been put back."""
    found: list[str] = []
    apart, rest = [], [*made]
    for run_id in kept:
        if run_id in rest:
            at = rest.index(run_id)
            found += [*merge(apart, rest[:at], reverse=True), run_id]
            apart, rest = [], rest[at + 1 :]
        else:
            apart.append(run_id)
    return list(dict.fromkeys([*found, *merge(apart, rest, reverse=True)]))


def _history(asked: Asked, where: str, limit: int, **more: Any) -> dict[str, Report]:
    """The level's runs of a pipeline that kept `where`, by their ids."""
    found = asked.read(
        "runs.list", operation=RUN, exact=True, all=True, wide=True, where=where, limit=limit,
        **more,
    )  # fmt: skip
    return {run["run_id"]: run for run in found["runs"]}


def answer(asked: Asked) -> Report:
    """How a run that the page started goes, and once it ended what each step did, with the first
    rows a dry run read. `steps` and `writes` are None of one that tells of none: a job that was
    stopped or killed answers with its error alone, and the run index has what it did. The console
    holds the last answers alone: STARTED_NOT_FOUND for another.
    The rows are the owner's, for the page that asks; an error had its secrets hidden before."""
    said = how_it_goes(asked)
    said = {key: value for key, value in said.items() if key not in ("report", "cut", "broken")}
    # none of one that ended since: what it says is of one moment
    result = asked.started(asked.path["started_id"]).result if said["ended"] else None
    report = {} if result is None else result.own_report()
    steps = [
        {**line, "columns": _columns(line.get("columns"))}
        for line in report.get("steps") or ()
    ]  # fmt: skip
    columns = {line["id"]: [column["name"] for column in line["columns"]] for line in steps}
    return {
        **said,
        **{key: report.get(key) for key in ("id", "name", "rev", "dry_run", "failed")},
        "steps": steps if "steps" in report else None,
        "writes": report.get("writes"),
        "samples": {
            step: rows_shown(rows, columns.get(step, ()), sampled=True)
            for step, rows in (report.get("samples") or {}).items()
        },
        "verdicts": verdicts_shown(report.get("verdicts") or ()),
    }


def _columns(columns: Mapping[str, str] | None) -> list[Report]:
    return [
        {"name": name, "type": type_} for name, type_ in list((columns or {}).items())[:COLUMNS]
    ]


PIPELINE = "pipelines/pipeline/{name}"
ROUTES: Sequence[Route] = (
    Route("GET", "pipelines", pipelines, apart=True),
    Route("GET", "pipelines/count", count, apart=True),
    Route("GET", "pipelines/new", look, takes=(*ANSWERS, "reads", "whole"), apart=True),
    Route("POST", "pipelines/new", new, takes=(*ANSWERS, DRAFT, "once")),
    Route("GET", "pipelines/uses", uses, takes=("table", "query"), apart=True),
    # apart: a call that the level makes, such as a run's own cancel, holds nothing back
    Route("GET", "pipelines/answer/{started_id}", answer, apart=True),
    Route("GET", PIPELINE, pipeline, takes=("rev",), apart=True, exact=True),
    Route("GET", f"{PIPELINE}/runs", runs, takes=("limit",), apart=True),
    Route("GET", f"{PIPELINE}/revisions", revisions, takes=("limit",), apart=True),
    Route("GET", f"{PIPELINE}/diff", diff, takes=("a", "b"), apart=True),
    Route("GET", f"{PIPELINE}/sql", sql, takes=("rev", "step", "sha256"), apart=True),
)
