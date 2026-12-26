"""Screen 31, Promote: what the owner wrote in a tenant, the dry run that says what of it gives the
tenant away, and the copies, made in personal by `tenant.promote` alone.

A dry run and a copy are runs of the tenant, each in a session of its own (`Action.start`): a scan
of a large project takes a while, and holds up no other request of the level. The page asks how it
went. It sends its own changes with each, for the server keeps none; and the scan's answer has
every credential covered, so no text of one reaches the page."""

from __future__ import annotations

import dataclasses
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route, limit_of
from toft.console.screens.commands import ONCE_MAX
from toft.console.screens.fields import invalid
from toft.contracts import Issue

PROMOTE = "tenant.promote"
SHOWN = ("id", "type", "kind", "name", "description", "updated_at")
BEFORE = 20  # copies made before that the page lists
RUNS_READ = 1000  # runs at personal's level that are looked through for them
PART_MAX = 1_000_000  # characters of one text that the page shows
ALL_MAX = 5_000_000  # and of all of them
BODY = 6 * ALL_MAX + 1024 * 1024  # the changed ones, sent back
_WORDS = "Give it its companies, systems, hosts and codes, in its word list (Tenants and settings)."
# how to go on here, where the operation's own hint says it for the command line
HINTS = {
    "NOTHING_TO_PROMOTE": "Take one along again.",
    "PROMOTE_FINDINGS_OPEN": "Scan again. Then change what is found, or leave that thing out.",
    "PROMOTE_CHANGED": "Scan again: what you confirm is what you have seen.",
    "NO_PROMOTE_WORDS": _WORDS,
    "SHORT_TENANT_NAME": "Read each copy once for a longer word that holds it. " + _WORDS,
}


# -- what there is ---------------------------------------------------------------------------------


def things(asked: Asked) -> Report:
    """The first `limit` things the owner wrote here, the last changed first; how many there are of
    each type; and how many words the scan has to look for."""
    limit, text = limit_of(asked), asked.given.get("text")
    counts = _counts(asked, text)
    only = asked.given.get("type")
    rows: list[Report] = []
    for one in counts:
        if one["things"] and only in (None, "", one["type"]):
            which: Report = {"type": one["type"], "level": "tenant", "text": text}
            rows += asked.read("artifacts.find", **which, wide=True, limit=limit)["artifacts"]
    rows.sort(key=lambda row: (row["updated_at"], row["id"]), reverse=True)
    return {
        "things": [{key: row[key] for key in SHOWN} for row in rows[:limit]],
        "counts": counts,
        "words": len(asked.read("tenant.settings", name=asked.level)["promote_words"]),
    }


def count(asked: Asked) -> Report:
    """How many things there are to promote: what another level's page shows of a tenant."""
    return {"things": sum(one["things"] for one in _counts(asked))}


def _kinds(asked: Asked) -> list[Report]:
    """What promote takes, in the order the page has them: each kind's `type`, what `many` of it are
    called, and the operation that `makes` a copy."""
    return list(asked.read("tenant.promote_kinds")["kinds"])


def _counts(asked: Asked, text: str | None = None) -> list[Report]:
    counts = asked.read("artifacts.counts", level="tenant", text=text)["counts"]
    found = {c["value"]: c["artifacts"] for c in counts if c["filter"] == "type"}
    return [
        {"type": kind["type"], "many": kind["many"], "things": found.get(kind["type"], 0)}
        for kind in _kinds(asked)
    ]


def before(asked: Asked) -> Report:
    """The copies that were made before, the last first: what each is called in personal now, and
    the promote that made it."""
    listed = asked.read("runs.list", level="personal", all=True, wide=True, limit=RUNS_READ)["runs"]
    # the runs at personal's level in the tenant's history that a promote started
    makes = {kind["makes"] for kind in _kinds(asked)}
    made = [
        run for run in listed if run["parent_operation"] == PROMOTE and run["operation"] in makes
    ]
    found = [(run, id_) for run in made[: BEFORE + 1] if (id_ := _made_by(asked, run)) is not None]
    named = asked.read("artifacts.named", ids=[f"personal:{id_}" for _, id_ in found])["artifacts"]
    copies = [
        {
            # the type and the name are None for one that is gone since
            **{key: copy[key] for key in ("id", "type", "name", "status", "kind")},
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
    params, dry = {"items": items, "copies": copies, **how}, not how.get("confirm")
    return {"started": asked.start(PROMOTE, params, once, dry=dry).id}


def call(asked: Asked) -> Report:
    """How a dry run or a promote goes: whether it `ended`, and then its run, what it found in each
    copy, the ids of the copies it made, and why it made none. The console gives the answer once,
    and keeps no text of it."""
    started = asked.taken(asked.path["started_id"])
    said: Report = {"ended": started.ended, "run_id": None, "copied": 0, "made": [], "copies": []}
    if (result := started.result) is not None:
        asked.warnings += [_here(warning) for warning in result.warnings]
        report = result.report
        made = [
            {"id": thing["id"], "copy": f"personal:{thing['copy']}", "name": thing["to"]}
            for thing in report.get("things", ())
            if thing["copy"] is not None
        ]
        copies = list(_copies(report.get("copies", {})))
        said |= {"run_id": result.run_id, "copied": len(made), "made": made, "copies": copies}
    if started.runs_made:  # the page goes back through its changes by them
        said["runs_made"] = list(started.runs_made)
    errors = result.errors if result is not None else filter(None, [started.failure])
    return said | {"errors": [_said(error) for error in errors]}


def left(asked: Asked) -> Report:
    """The page goes before the answer came: the call goes on, and its texts are kept nowhere."""
    asked.left(asked.path["started_id"])
    return {}


def _here(issue: Issue) -> Issue:
    return dataclasses.replace(issue, hint=HINTS.get(issue.code, issue.hint))


def _said(error: Issue) -> Report:
    here = _here(error)
    return {"code": here.code, "message": here.message, "hint": here.hint}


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
    Route("GET", "promote/calls/{started_id}", call, exact=True, beside=True),
    Route("POST", "promote/calls/{started_id}/left", left, beside=True),
)
