"""Screen 19, Lakes: the lakes of a level with their tables, and one table: its columns, its
note, its contract, its history, a summary of its values, and its rows, read from a cursor.

A lake may hold a thousand tables, and a table ten thousand versions, so every read here is
answered `apart` from the level's session, and what a list says of each table (`facts`) comes a
part at a time. What the page changes is a recorded run, and what reads a whole table a job.

A summary's smallest and largest values are the table's own. They are in the answer of the job
that the page started, which this process holds in memory with the last others; run history
keeps the table and the version alone. A file's smallest and largest values are nowhere here.

From a tenant, personal's lakes show beside its own, to read (`personal:lake.table`)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.levels import problem_shown
from toft.console.screens.base import (
    Action,
    Asked,
    Report,
    Route,
    limit_of,
    limited,
    of_personal,
    reached,
)
from toft.console.screens.commands import begun, once_of
from toft.console.screens.commands import started as how_it_goes
from toft.console.screens.drafts import DRAFT, saved
from toft.console.screens.fields import invalid
from toft.console.screens.verdicts import COLUMNS, cell_shown, verdicts_shown
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL, PREFIX

TABLES = 5000  # tables of a level in one answer
ASKED = 500  # tables a page asks the facts of at once
FOLDER_GONE = "LAKE_FOLDER_MISSING"  # dataset.tables' warning
SKIPPED = 10  # entries of the lakes that are no table, each with a warning
HOLDS_MAX = 500  # characters of what a rule asks for, in words
ROWS = 50  # at a time
BODY = 7 * 1024 * 1024  # a contract may hold 1 MiB, which JSON may write six times as long
JOBS = {"summary": "dataset.stats", "check": "dataset.check"}


# -- the lakes -------------------------------------------------------------------------------------


def lakes(asked: Asked) -> Report:
    """Every lake of the level with its tables' names, and personal's beside a tenant's."""
    said = [*_lakes(asked, asked.read, "")]
    if asked.level != PERSONAL:
        said += of_personal(asked, lambda read: _lakes(asked, read, PREFIX))
    left, more = TABLES, 0
    for lake in said:
        tables = lake["tables"]
        lake["tables"], more = tables[:left], more + len(tables[left:])
        left -= len(lake["tables"])
    skipped = [issue for issue in asked.warnings if issue.code == "TABLE_SKIPPED"]
    if len(skipped) > SKIPPED:
        asked.warnings = [w for w in asked.warnings if w not in skipped[SKIPPED:]]
        others = f"{len(skipped) - SKIPPED} more entries of the lakes are not listed"
        hint = "See each, and what is wrong with it, with: toft dataset doctor"
        asked.warnings.append(Issue("TABLES_SKIPPED", others, hint))
    return {"lakes": said, "more": more}


def _lakes(asked: Asked, read: Any, prefix: str) -> list[Report]:
    listed = read("storage.list", kind="lake")["scopes"]
    tables: dict[str, list[Report]] = {str(row["alias"]): [] for row in listed}
    levels = {}
    for row in read("dataset.tables")["tables"] if listed else ():
        levels[row["lake"]] = row["level"]
        table = {"table": prefix + row["table"], "artifact_id": row["artifact_id"]}
        tables.setdefault(row["lake"], []).append(table)
    gone = _gone(asked, read, [alias for alias, some in tables.items() if not some])
    return [
        {
            "alias": prefix + str(row["alias"]),
            "scope": row["name"],
            "personal": bool(prefix),
            "archived": row["status"] == "archived",
            # as its tables' level: a lake nobody classified is internal
            "classification": levels.get(row["alias"]) or row["classification"] or "internal",
            "purpose": row["purpose"],
            "tables": tables[str(row["alias"])],
            "problem": gone.get(str(row["alias"])),
        }
        for row in sorted(listed, key=lambda row: str(row["alias"]))
    ]


def _gone(asked: Asked, read: Any, empty: Sequence[str]) -> dict[str, Report]:
    """Of the lakes that list no table, what is wrong with each whose folder isn't there, so that
    it shows in its place and not as a new lake. A warning names its lake in its words alone, so
    each is asked for by itself."""

    def told() -> list[Issue]:
        found = [issue for issue in asked.warnings if issue.code == FOLDER_GONE]
        asked.warnings[:] = [issue for issue in asked.warnings if issue.code != FOLDER_GONE]
        return found

    if not told():
        return {}
    others, gone = [*asked.warnings], {}
    for alias in empty:
        read("dataset.tables", lake=alias)
        if found := told():
            gone[alias] = problem_shown(found[0])
    asked.warnings[:] = others  # what each lake has besides is in the first answer
    return gone


def count(asked: Asked) -> Report:
    """How many lakes and tables the level has of its own: all that Global shows of them."""
    listed = asked.read("storage.list", kind="lake")["scopes"]
    tables = asked.read("dataset.tables")["tables"] if listed else []
    asked.warnings.clear()  # they name what is in the lakes
    return {"lakes": len(listed), "tables": len(tables)}


def facts(asked: Action) -> Report:
    """What there is to say of the `tables` the page names, each with the `mark` it has (or an
    empty one): as many as a moment is enough for, and the names that are `left` to ask for."""
    names, marks = (_texts_of(asked, key) for key in ("tables", "marks"))
    if len(names) != len(marks):
        raise invalid("each table has a mark, or an empty one", "Reload the page.")
    told: list[Report] = []
    left: list[str] = []
    marked = dict(zip(names, marks, strict=True))
    for theirs in (False, True):
        some = [n for n in marked if _is_personals(asked, n) is theirs]
        if not some or left:  # one part takes as long as an answer may
            left += some
            continue
        read, prefix = (asked.personal, PREFIX) if theirs else (asked.read, "")
        said = read(
            "dataset.facts",
            tables=[name.removeprefix(prefix) for name in some],
            marks=[marked[name] for name in some],
        )
        told += [{**row, "table": prefix + row["table"]} for row in said["tables"]]
        left += [prefix + name for name in said["left"]]
    return {"tables": told, "left": left}


def last(asked: Asked) -> Report:
    """How the last write that was meant went, by the table's id, and the last check of each
    contract at a version of its table (`checked_as`). The `mode` of a write says whose rows its
    test counted: its own alone where it was to replace the table. A write that kept no id is
    `named` by the table it was asked for: it runs still, it failed before its rows were tested,
    or an older toft made it. All are of the level's own history: personal's writes are in
    personal's, which a tenant does not read."""
    wrote = asked.read(
        "runs.latest", operations=["dataset.write"], key="table_id", param="table",
        dry_runs=False, tell=["contract_id", "broken", "mode"],
    )  # fmt: skip
    checked = asked.read(
        "runs.latest", operations=["dataset.check"], key="checked_as", tell=["broken"]
    )
    return {
        "writes": {row["value"]: _write(row) for row in wrote["latest"]},
        "named": {row["value"]: _write(row) for row in wrote["by_param"]},
        "checks": {row["value"]: _run(row) for row in checked["latest"]},
    }


def _write(row: Report) -> Report:
    return {**_run(row), "refused": "CONTRACT_FAILED" in row["codes"]}


def _run(row: Report) -> Report:
    kept = {key: value for key, value in row.items() if key not in ("value", "codes", "report")}
    return {**kept, **row["report"]}


def _is_personals(asked: Asked, name: str) -> bool:
    return asked.level != PERSONAL and name.startswith(PREFIX)


def _texts_of(asked: Asked, name: str) -> list[str]:
    found = asked.given.get(name)
    if not isinstance(found, list) or len(found) > ASKED:
        raise invalid(f"`{name}` is no list of up to {ASKED} texts", "Reload the page.")
    if not all(isinstance(one, str) for one in found):
        raise invalid(f"`{name}` holds what is no text", "Reload the page.")
    return found


# -- one table -------------------------------------------------------------------------------------


def table(asked: Asked) -> Report:
    """A table as it is now: what `dataset.show` says; only that it is the `same` when it has the
    `mark` that the page knows, as a long log takes long to read again. `archived_lakes`: those that
    no SQL statement reads, by alias; each rule says which table it looks into (`to`)."""
    read, level, name = reached(asked, asked.path["table"])
    listed = read("storage.list", kind="lake", status="archived")["scopes"]
    archived = {"archived_lakes": sorted(str(row["alias"]) for row in listed)}
    if mark := str(asked.given.get("mark", "")):
        (told,) = read("dataset.facts", tables=[name], marks=[mark], compare=True)["tables"]
        if told.get("same"):
            return {"same": True, **archived}
    shown = read("dataset.show", table=name)
    columns, contract = shown["columns"], dict(shown["contract"])
    rules = contract.pop("rules", None)
    if rules is not None:
        contract["rules"] = [_rule(place, rule) for place, rule in enumerate(rules, 1)]
        # as text: a number may have more digits than a browser's
        contract["text"] = json.dumps(rules, ensure_ascii=False, indent=2) if rules else ""
    prefix = "" if level == asked.level else PREFIX
    return {
        **shown,
        "table": prefix + shown["table"],
        "level": level,
        "classification": shown["level"],
        "columns": columns[:COLUMNS],
        "more_columns": max(0, len(columns) - COLUMNS),
        "contract": contract,
        **archived,
    }


def _rule(place: int, rule: Mapping[str, Any]) -> Report:
    holds = _holds(rule)
    return {
        "place": place,
        "type": rule["type"],
        "name": rule.get("name"),
        "level": rule["level"],
        "to": rule.get("to"),
        "holds": holds if len(holds) <= HOLDS_MAX else holds[: HOLDS_MAX - 1] + "…",
    }


def _holds(rule: Mapping[str, Any]) -> str:
    """What must hold, in a line: a contract's rule was tested as it was set, so it has the
    fields of its type."""
    column = rule.get("column")
    match rule["type"]:
        case "not_null":
            return f"{column} is never null"
        case "unique":
            together = " together" if len(rule["columns"]) > 1 else ""
            return f"{', '.join(rule['columns'])}: no value{together} twice"
        case "accepted_values":
            some = ", ".join(map(str, rule["values"][:20]))
            others = f" and {len(rule['values']) - 20} more" if len(rule["values"]) > 20 else ""
            return f"{column} is one of {some}{others}"
        case "range":
            return f"{column} is {_between(rule)}"
        case "relationship":
            return f"each {column} is in {rule['to']}, as its {rule['to_column']}"
        case "freshness":
            return f"the newest {column} is at most {rule['max_age']} old"
        case "row_count":
            return f"{_between(rule)} rows"
        case "columns":
            wanted = rule["expect"]
            if isinstance(wanted, Mapping):
                return "the columns are " + ", ".join(f"{k} ({v})" for k, v in wanted.items())
            return f"the columns are {', '.join(wanted)}"
        case _:  # sql: no row is selected; expect: each row meets it
            return str(rule.get("sql") or rule.get("expr"))


def _between(rule: Mapping[str, Any]) -> str:
    low, high = rule.get("min"), rule.get("max")
    if low is None:
        return f"at most {high}"
    return f"at least {low}" if high is None else f"{low} to {high}"


def history(asked: Asked) -> Report:
    """The table's newest versions, the newest first, up to `limit`, each with the `maker` of its
    run; None when the level's own history has no such run. A tenant does not read personal's."""
    read, level, name = reached(asked, asked.path["table"])
    limit = limit_of(asked)
    found = limited("versions", read("dataset.history", table=name, limit=limit + 1), limit)
    versions = found["versions"]
    ids = [one["run_id"] for one in versions if one["run_id"]] if level == asked.level else []
    made = asked.read("runs.makers", runs=ids)["runs"] if ids else []
    makers = {row["run_id"]: row for row in made}
    return {**found, "versions": [{**v, "maker": makers.get(v["run_id"])} for v in versions]}


def rule_query(asked: Asked) -> Report:
    """The statement that finds the rows that break the rule at `place` of the contract that the
    page shows at that `version` (`checked_as`), and the `others` it reads as they are now. Its text
    has the rule's values, as the page has them: they are in no run and in no address."""
    read, _, name = reached(asked, asked.path["table"])
    place, version = (_number_of(asked, key) for key in ("place", "version"))
    which = _text_of(asked, "checked_as")
    said = read("dataset.rule_query", table=f"{name}@{version}", place=place, checked_as=which)
    return {key: said[key] for key in ("sql", "version", "others")}


def links(asked: Asked) -> Report:
    """The artifacts that the table is linked to: which way, and what each is. The runs that
    wrote it are its history's to say."""
    read, level, _ = reached(asked, asked.path["table"])
    own = str(asked.given.get("artifact", ""))
    drawn = read("artifacts.graph", id=own)
    # a table that was written thousands of times has more runs than a graph keeps
    asked.warnings[:] = [one for one in asked.warnings if one.code != "GRAPH_RUNS_CUT"]
    named = {node["id"]: node for node in drawn["nodes"]}
    found = []
    for link in drawn["links"]:
        out = link["source"] == own
        other = named.get(link["target"] if out else link["source"])
        if own in (link["source"], link["target"]) and other is not None and other["id"] != own:
            kept = {key: other[key] for key in ("id", "type", "kind", "name", "status")}
            found.append({**kept, "link": link["type"], "out": out})
    return {"links": found, "level": level}


# -- what it changes -------------------------------------------------------------------------------


def annotate(asked: Action) -> Report:
    """Keep a note with the table, in the place of the note the page shows (`was`): NOTE_CHANGED
    when it has another by now."""
    _, level, name = reached(asked, asked.path["table"])
    note, was = (_text_of(asked, key) for key in ("note", "was"))
    return saved(
        asked, "dataset.annotate", personal=level != asked.level, from_cli=False,
        table=name, note=note, was=was,
    )  # fmt: skip


def contract(asked: Action) -> Report:
    """Start a change of the table's contract: `rules` as JSON text, or a file of a scope, or
    `clear`; in the place of the one the page shows (`replaces`). It may wait for a write to end,
    so the page asks how it went (`started/ID`). Rules given here are put back as they were: new
    ones are typed in the operation's form."""
    _, level, name = reached(asked, asked.path["table"])
    params: Report = {"table": name, "replaces": _text_of(asked, "replaces")}
    if asked.given.get("clear") is True:
        params["clear"] = True
    given = {key: _text_of(asked, key) for key in _RULES if asked.given.get(key)}
    if given:
        params["put_back"] = True
    call = asked.start(
        "dataset.contract", {**params, **given}, once_of(asked), personal=level != asked.level
    )
    return begun(started=call.id)


_RULES = ("rules", "rules_scope", "rules_file")


# -- its jobs, and its rows ------------------------------------------------------------------------


def job(asked: Action) -> Report:
    """Start the job that reads the whole table: its `summary`, or the `check` of its contract.
    A second page that shows the same (`of`: the version, and the contract) gets the job that
    runs. From a tenant, none of personal's table: a tenant's job uses its own things alone, so
    each would be PERSONAL_NOT_COPIED, whose hint is no help on a page that can open Personal."""
    _, level, name = reached(asked, asked.path["table"])
    operation = _job(asked.path["job"])
    if level != asked.level:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "RUNS_IN_PERSONAL",
            f"a job that reads personal's {name} runs in Personal, and not in a tenant",
            f"Open the table in Personal, or run: toft --tenant personal "
            f"{operation.replace('.', ' ')} {name}",
        )
    alike = json.dumps([operation, name, _text_of(asked, "of")])
    return begun(started=asked.start(operation, {"table": name}, once_of(asked), alike=alike).id)


def ready(asked: Asked) -> Report:
    """Why the job can't start: an archived tenant makes no runtime, so one that has what the
    job needs must be there. The page asks it in such a tenant alone, of its own tables."""
    params = {"table": asked.path["table"]}
    asked.read("runtimes.explain", operation=_job(asked.path["job"]), params=params)
    refused = [issue for issue in asked.warnings if issue.code == "TENANT_ARCHIVED"]
    asked.warnings = [issue for issue in asked.warnings if issue not in refused]
    return {"refused": problem_shown(refused[0]) if refused else None}


def _job(name: str) -> str:
    if name not in JOBS:
        raise invalid("a table has a summary and a check", "Reload the page.")
    return JOBS[name]


def answer(asked: Asked) -> Report:
    """How a job of a table goes, and what it found once it ended: a summary's columns, or how
    each rule went. The console holds the last answers alone: STARTED_NOT_FOUND for another. What
    a job sends back has its secrets hidden already."""
    said = how_it_goes(asked)
    said = {key: value for key, value in said.items() if key not in ("report", "cut", "broken")}
    # none of one that ended since: what it says is of one moment
    result = asked.started(asked.path["started_id"]).result if said["ended"] else None
    report = {} if result is None else result.own_report()
    # which version it read, and by which contract: a number alone may be another version's too
    of = {key: report.get(key) for key in ("version", "version_id", "checked_as")}
    found: Report = {**of, "columns": None, "verdicts": None}
    if "columns" in report:
        found["columns"] = [_summary(row) for row in report["columns"][:COLUMNS]]
    if "verdicts" in report:
        found["verdicts"] = verdicts_shown(report["verdicts"])
    return {**said, **found}


def _summary(row: Mapping[str, Any]) -> Report:
    return {
        "name": row["column_name"],
        "type": row["column_type"],
        "rows": row["count"],
        "nulls": row["null_count"],
        "distinct": row["approx_distinct"],
        "min": cell_shown(row["min"]),
        "max": cell_shown(row["max"]),
    }


def rows(asked: Action) -> Report:
    """Open a cursor on the table's rows, `ROWS` at a time."""
    _, level, name = reached(asked, asked.path["table"])
    params = {"table": name, "size": ROWS}
    theirs = level != asked.level
    cursor = asked.open("dataset.fetch_many", params, once_of(asked), None, personal=theirs)
    return begun(started=cursor)


def _text_of(asked: Asked, name: str) -> str:
    found = asked.given.get(name)
    if not isinstance(found, str):
        raise invalid(f"`{name}` is no text", "Reload the page.")
    return found


def _number_of(asked: Asked, name: str) -> int:
    found = _text_of(asked, name)
    if not (found.isascii() and found.isdecimal() and len(found) < 20):
        raise invalid(f"`{name}` is no number", "Reload the page.")
    return int(found)


TABLE = "lakes/table/{table}"
ROUTES: Sequence[Route] = (
    Route("GET", "lakes", lakes, apart=True),
    Route("GET", "lakes/count", count, apart=True),
    Route("GET", "lakes/last", last, apart=True),
    Route("POST", "lakes/facts", facts, takes=("tables", "marks"), apart=True),
    # apart: a call that the level makes, such as the job's own cancel, holds nothing back
    Route("GET", "lakes/answer/{started_id}", answer, apart=True),
    Route("GET", TABLE, table, takes=("mark",), apart=True, exact=True),
    Route("GET", f"{TABLE}/history", history, takes=("limit",), apart=True),
    Route("GET", f"{TABLE}/rule", rule_query, takes=("place", "version", "checked_as"), apart=True),
    Route("GET", f"{TABLE}/links", links, takes=("artifact",), apart=True),
    Route("POST", f"{TABLE}/note", annotate, takes=("note", "was", DRAFT)),
    Route("POST", f"{TABLE}/contract", contract,
          takes=(*_RULES, "clear", "replaces", "once"), body=BODY),
    Route("POST", f"{TABLE}/rows", rows, takes=("once",)),
    Route("GET", f"{TABLE}/job/{{job}}", ready, apart=True),
    Route("POST", f"{TABLE}/job/{{job}}", job, takes=("once", "of")),
)  # fmt: skip
