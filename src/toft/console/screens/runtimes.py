"""Screen 27, Runtimes: a level's runtimes with what the doctor finds wrong with each and the
command that fixes it, what they and the package store take, and one runtime with its definition,
its packages and its last runs.

Looking records no run and makes no runtime ready. The sizes are counted beside the page
(`console/sizes.py`), as reading a runtime's folders takes long: the page shows the rest first.

What a button does is an operation's own call (`commands/OPERATION/start`), as on Projects."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.console.screens.base import Asked, Report, Route
from toft.console.screens.storage import finding_said
from toft.console.sizes import shown
from toft.contracts import Issue
from toft.session import operations


def runtimes(asked: Asked) -> Report:
    """Every runtime with what is wrong with it."""
    found = asked.read("runtimes.overview")
    return {**found, "runtimes": [_with_fixes(asked, row) for row in found["runtimes"]]}


def _with_fixes(asked: Asked, row: Mapping[str, Any]) -> Report:
    """A runtime's findings as Doctor's page shows them, with what runs their fix from here."""
    ops, level, environment = operations(asked.modules), asked.level, asked.environment
    issues = [Issue(f["code"], f["why"], f["fix"]) for f in row["findings"]]
    said = [finding_said("warning", issue, ops, level, environment) for issue in issues]
    return {**row, "findings": said}


def count(asked: Asked) -> Report:
    """How many runtimes the level has, with how many something is wrong, and the bytes they and
    the package store take, as far as they are counted: all that Global shows of them."""
    found = asked.read("runtimes.overview")["runtimes"]
    known = sizes(asked)
    asked.warnings.clear()  # they may name a runtime
    each = [*known["runtimes"].values(), known["store"] or {}]
    return {
        "runtimes": len(found),
        "found": sum(1 for row in found if row["findings"]),
        "bytes": sum(size.get("bytes") or 0 for size in each),
        "left": known["left"],
    }


def sizes(asked: Asked) -> Report:
    """What is known of the size of each runtime, by its scope, and of the package store: None when
    the level has none yet. One that nobody counted yet is started on, and comes later."""
    made = asked.read("storage.list", kind="runtime")["scopes"]
    stores = asked.read("storage.list", kind="store")["scopes"]
    names = {row["id"]: row["name"] for row in (*made, *stores)}
    if not names:
        return {"runtimes": {}, "store": None, "left": 0}
    known = asked.sizes.of(asked.level, names, whole=False)
    store = next(({"scope": s["name"], **shown(known.sizes.get(s["id"]))} for s in stores), None)
    return {
        "runtimes": {row["name"]: shown(known.sizes.get(row["id"])) for row in made},
        "store": store,
        "left": known.left,
    }


def runtime(asked: Asked) -> Report:
    """One runtime: what `runtimes.show` says of it, and what the doctor finds wrong with it."""
    name = asked.path["name"]
    said = asked.read("runtimes.show", name=name)
    rows = asked.read("runtimes.overview", name=name)["runtimes"]
    findings = [f for row in rows for f in _with_fixes(asked, row)["findings"]]
    told = {f["code"] for f in findings}
    asked.warnings[:] = [w for w in asked.warnings if w.code not in told]  # not a second time
    return {**said, "findings": findings}


ROUTES = (
    Route("GET", "runtimes", runtimes, apart=True),
    Route("GET", "runtimes/count", count, apart=True),
    Route("GET", "runtimes/sizes", sizes, apart=True),
    Route("GET", "runtimes/runtime/{name}", runtime, apart=True),
)
