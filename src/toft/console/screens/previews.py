"""What a `[[link]]` of a document leads to, in a few lines, for the preview that its page shows
while the pointer rests on one: the first lines of a document, or of the section that is named; how
a task stands; the SQL of a query; the columns of a lake's table; the description of anything else.

It only reads, and none of it is recorded. When the rest of it can't be read, what the link names is
said all the same, and why."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from toft.console.screens.base import Action, Report
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import personal_part
from toft.dispatch.fetch import LAKE_TABLE

LINES = 8  # of a query
LETTERS = 500
COLUMNS = 12
STATE = ("status", "due", "priority", "waiting_for")

type Named = Mapping[str, Any]


def preview(asked: Action) -> Report:
    """`names` is what the link names, None for nothing; `text` its first lines (`section`: whether
    it has the one that is named), and `facts` what else tells it, each with its name."""
    id_, target = asked.path["id"], str(asked.given.get("target", ""))
    texts = asked.read("artifacts.mentioned", from_cli=False, texts={id_: [target]})["texts"]
    named = texts[0]["means"][target] if texts else None
    report: Report = {"names": named, "text": "", "more": False, "section": None, "facts": {}}
    if named is None:
        return report
    try:
        return report | TELLS.get(str(named["type"]), _described)(asked, named)
    except HandlerError as exc:
        return report | {"problem": Issue.from_error(exc).to_dict()}


def _described(asked: Action, named: Named) -> Report:
    about = asked.read("artifacts.get", from_cli=False, id=named["id"])
    return {"text": about["description"] or ""}


def _document(asked: Action, named: Named) -> Report:
    heading = named["heading"]
    said = asked.read("docs.first_lines", from_cli=False, doc=named["id"], heading=heading)
    named = {**named, "status": "trashed"} if said["trashed"] else named
    return {
        "names": named, "text": said["text"], "more": said["more"], "section": said["found"],
    }  # fmt: skip


def _task(asked: Action, named: Named) -> Report:
    said = asked.read("work.show", from_cli=False, task=named["id"])
    facts = {name: said[name] for name in STATE if said[name]}
    return {**_described(asked, named), "facts": facts}


def _query(asked: Action, named: Named) -> Report:
    said = asked.read("query.show", from_cli=False, name=named["name"], limit=1)
    text, more = _cut(said["sql"] or "")
    return {"text": text, "more": more, "facts": {"engine": said["engine"]}}


def _table(asked: Action, named: Named) -> Report:
    theirs = personal_part(named["name"])  # no operation of a tenant takes a table of personal's
    if theirs is None:
        report = asked.read("dataset.columns", from_cli=False, tables=[named["name"]])
    else:
        report = asked.personal("dataset.columns", tables=[theirs])
    (said,) = report["tables"]
    names = [f"{name} {type_}" for name, type_ in said.get("columns", [])]
    text, more = "\n".join(names[:COLUMNS]), len(names) > COLUMNS
    problem = {} if said.get("problem") is None else {"problem": said["problem"]}
    return {"text": text, "more": more, **problem}


def _cut(text: str) -> tuple[str, bool]:
    first = "\n".join(text.strip().splitlines()[:LINES])[:LETTERS].rstrip()
    return first, len(first) < len(text.strip())


TELLS: Mapping[str, Callable[[Action, Named], Report]] = {
    "document": _document,
    "task": _task,
    "query": _query,
    LAKE_TABLE: _table,
}
