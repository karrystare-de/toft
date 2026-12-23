"""Screen 31, Promote: what the owner wrote in a tenant, the dry run that says what of it gives the
tenant away, and the copies, made in personal by `tenant.promote` alone.

A dry run and a copy are runs of the tenant, each in a session of its own (`Action.start`): a scan
of a large project takes a while, and holds up no other request of the level. The page asks how it
went. It sends its own changes with each, for the server keeps none; and the scan's answer has
every credential covered, so no text of one reaches the page."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route, limit_of
from toft.console.screens.commands import ONCE_MAX
from toft.console.screens.fields import invalid
from toft.contracts import Issue

PROMOTE = "tenant.promote"
# what the owner writes, in the order the page has them (`toft.tenants.written`)
TYPES = ("document", "query", "pipeline", "preset", "project")
SHOWN = ("id", "type", "kind", "name", "description", "updated_at")
# the operation that makes the copy of each: the runs of one in the tenant's history, at personal's
# level, are those that a promote started
MAKES = frozenset({"docs.new", "query.save", "pipeline.save", "runs.preset_save", "storage.create"})
BEFORE = 20  # copies made before that the page lists
RUNS_READ = 1000  # runs at personal's level that are looked through for them
PART_MAX = 1_000_000  # characters of one text that the page shows
ALL_MAX = 5_000_000  # and of all of them
BODY = 6 * ALL_MAX + 1024 * 1024  # the changed ones, sent back


# -- what there is ---------------------------------------------------------------------------------


def things(asked: Asked) -> Report:
    """The first `limit` things the owner wrote here, the last changed first; how many there are of
    each type; and how many words the scan has to look for."""
    limit, text = limit_of(asked), asked.given.get("text")
    counts = _counts(asked, text)
    only = asked.given.get("type")
    rows: list[Report] = []
    for type_, there in counts.items():
        if there and only in (None, "", type_):
            which: Report = {"type": type_, "level": "tenant", "text": text}
            rows += asked.read("artifacts.find", **which, wide=True, limit=limit)["artifacts"]
    rows.sort(key=lambda row: (row["updated_at"], row["id"]), reverse=True)
    return {
        "things": [{key: row[key] for key in SHOWN} for row in rows[:limit]],
        "counts": [{"type": type_, "things": there} for type_, there in counts.items()],
        "words": len(asked.read("tenant.settings", name=asked.level)["promote_words"]),
    }


def count(asked: Asked) -> Report:
    """How many things there are to promote: what another level's page shows of a tenant."""
    return {"things": sum(_counts(asked).values())}


def _counts(asked: Asked, text: str | None = None) -> dict[str, int]:
    counts = asked.read("artifacts.counts", level="tenant", text=text)["counts"]
    found = {c["value"]: c["artifacts"] for c in counts if c["filter"] == "type"}
    return {type_: found.get(type_, 0) for type_ in TYPES}


def before(asked: Asked) -> Report:
    """The copies that were made before, the last first: what each is called in personal now, and
    the promote that made it."""
    listed = asked.read("runs.list", level="personal", all=True, wide=True, limit=RUNS_READ)["runs"]
    made = [
        run for run in listed if run["parent_operation"] == PROMOTE and run["operation"] in MAKES
    ]
    found = [(run, id_) for run in made[: BEFORE + 1] if (id_ := _made_by(asked, run)) is not None]
    named = asked.read("artifacts.named", ids=[f"personal:{id_}" for _, id_ in found])["artifacts"]
    copies = [
        {
            "id": copy["id"],
            "type": copy["type"],
            "name": copy["name"],  # None for one that is gone since
            "made_at": run["started_at"],
            "run_id": run["parent"],
        }
        for (run, _), copy in zip(found, named, strict=True)
    ]
    return {"copies": copies[:BEFORE], "more": len(made) > BEFORE}


def _made_by(asked: Asked, run: Mapping[str, Any]) -> str | None:
    """The artifact that `run` made in personal; None when it failed before."""
    made = asked.read("runs.show", run_id=run["run_id"])["artifacts"]
    return str(made[0]) if made else None


# -- a dry run, and the copies ---------------------------------------------------------------------


def scan(asked: Action) -> Report:
    """Start a dry run, whose answer has the texts of the copies."""
    return _start(asked, texts=True)


def copy(asked: Action) -> Report:
    """Start the promote that makes the copies, once no finding is open: it scans them again."""
    return _start(asked, confirm=True)


def _start(asked: Action, **how: bool) -> Report:
    items, copies, once = (asked.given.get(name) for name in ("items", "copies", "once"))
    if not isinstance(items, list) or not isinstance(copies, dict):
        raise invalid("a promote needs `items` and `copies`", "Reload the page.")
    if not isinstance(once, str) or not 0 < len(once) <= ONCE_MAX:
        raise invalid("a start needs `once`", "Reload the page.")
    return {"started": asked.start(PROMOTE, {"items": items, "copies": copies, **how}, once).id}


def call(asked: Asked) -> Report:
    """How a dry run or a promote goes: whether it `ended`, and then its run, what it found in each
    copy, the ids of the copies it made, and why it made none."""
    started = asked.started(asked.path["started_id"])
    said: Report = {"ended": started.ended, "run_id": None, "copied": 0, "made": [], "copies": []}
    if (result := started.result) is not None:
        asked.warnings += result.warnings
        report = result.report
        made = [
            {"id": thing["id"], "copy": f"personal:{thing['copy']}", "name": thing["to"]}
            for thing in report.get("things", ())
            if thing["copy"] is not None
        ]
        copies = list(_copies(report.get("copies", {})))
        said |= {"run_id": result.run_id, "copied": len(made), "made": made, "copies": copies}
    errors = result.errors if result is not None else filter(None, [started.failure])
    return said | {"errors": [_said(error) for error in errors]}


def _said(error: Issue) -> Report:
    return {"code": error.code, "message": error.message, "hint": error.hint}


def _copies(copies: Mapping[str, Any]) -> Iterator[Report]:
    """Each copy as the page shows it. A text that is too long to show is left out, and is copied
    all the same: what was found in it is told."""
    left = ALL_MAX
    for id_, one in copies.items():
        found = Counter(finding["part"] for finding in one["findings"])
        parts, texts = [], {}
        for name, text in one["parts"].items():
            shown = len(text) <= min(PART_MAX, left)
            left -= len(text) if shown else 0
            texts[name] = text if shown else ""
            parts.append(
                {
                    "name": name,
                    "text": text if shown else None,
                    "length": len(text),
                    "findings": found[name],
                }
            )
        wide = {name: [at for at, c in enumerate(t) if c > "\uffff"] for name, t in texts.items()}
        findings = [
            {**finding, **{k: _utf16(wide[finding["part"]], finding[k]) for k in _PLACES}}
            for finding in one["findings"]
        ]
        yield {**one, "id": id_, "parts": parts, "findings": findings}


_PLACES = ("start", "end", "first", "last")


def _utf16(wide: list[int], at: int) -> int:
    """The place `at` as JavaScript counts: a character past U+FFFF is two there."""
    return at + bisect_left(wide, at)


CALL = ("items", "copies", "once")
ROUTES = (
    Route("GET", "promote", things, takes=("text", "type", "limit")),
    Route("GET", "promote/count", count, opens=False),
    Route("GET", "promote/before", before),
    Route("POST", "promote/scan", scan, takes=CALL, body=BODY),
    Route("POST", "promote/copy", copy, takes=CALL, body=BODY),
    Route("GET", "promote/calls/{started_id}", call, exact=True),
)
