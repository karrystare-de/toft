"""Which things a call of promote names: the artifact of each, or why it is none that can go."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.names import same_name_key
from toft.core.personal import PREFIX
from toft.dispatch import HandlerContext
from toft.tenants.written import KINDS

_EVERY = 1_000_000  # artifacts.find's limit: more than a level has
WHAT_QUALIFIES = (
    "Promote takes what you wrote: document:TITLE, query:NAME, pipeline:NAME, preset:NAME and "
    "project:SCOPE (its committed files). See them: toft artifacts find --type document (or "
    "query, pipeline, preset, project)"
)
# types that hold data, a run's, or the plan of the work there: what no promote takes
SCOPES = frozenset({"scope", "lake", "project"})
_DATA = {
    "scope": "folder of files",
    "folder": "folder of files",
    "file": "file in a scope",
    "lake": "lake",
    "lake_table": "lake table",
    "table": "lake table",
    "run": "run",
    "profile": "profile, which holds a login",
    "runtime": "runtime",
    "notebook": "notebook of a session",
    "task": "task",
}


def word_for(type_: str) -> str:
    return _DATA.get(type_, type_.replace("_", " "))


def bare_word_for(type_: str) -> str:
    """The word alone, where a name stands after it: `the profile erp`."""
    return word_for(type_).partition(",")[0]


type Line = Mapping[str, Any]  # of `artifacts.find`


class Picked:
    """Looks up the things of the call's tenant."""

    def __init__(self, context: HandlerContext, tenant: str, warnings: list[Issue]) -> None:
        self.context, self.tenant, self.warnings = context, tenant, warnings

    def found(self, items: Sequence[str]) -> list[Line]:
        """The artifact each of `items` names, in their order."""
        if not items:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "nothing is named to promote",
                WHAT_QUALIFIES,
            )
        written = [
            line
            for type_ in KINDS
            for line in self.artifacts(type=type_, status="active", level="tenant")
        ]
        return [self._one(item, n, written) for n, item in enumerate(items, start=1)]

    def _one(self, item: str, n: int, written: list[Line]) -> Line:
        if item.startswith(PREFIX):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_PROMOTED",
                f"item {n} is personal's already",
                f"Promote copies what is in {self.tenant} to personal. {WHAT_QUALIFIES}",
            )
        type_, colon, name = item.partition(":")
        named = [
            line for line in written if line["id"] == item.upper() or _same(line["name"], item)
        ]
        if colon and type_ in KINDS:
            named = [
                line for line in written if line["type"] == type_ and _same(line["name"], name)
            ] or named
        if len(named) == 1:
            return named[0]
        if named:
            types = ", ".join(sorted(f"{line['type']}:" for line in named))
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PROMOTE_AMBIGUOUS",
                f"item {n} names {len(named)} things",
                f"Say which it is, with its type before the name: {types}",
            )
        raise self._no_such(item, n)

    def _no_such(self, item: str, n: int) -> HandlerError:
        """Why `item` names nothing that can be promoted: it is no text of the owner's, or there
        is none."""
        type_, colon, name = item.partition(":")
        for line in self.artifacts(status="all", level="tenant"):
            same = line["id"] == item.upper() or _same(line["name"], item)
            if colon and line["type"] == type_:
                same = same or _same(line["name"], name)
            if same and line["type"] in KINDS:
                return HandlerError(
                    ErrorCategory.CONFLICT,
                    "NOT_PROMOTED",
                    f"item {n} is {line['status']}, and only what is active is promoted",
                    f"Make it active again first: toft artifacts set_status {line['id']} active",
                )
            in_scope = colon and type_ not in KINDS and line["type"] in SCOPES
            if same or (in_scope and line["name"] == type_):
                what = f"a {word_for(line['type'])}" if same else "a file in a scope"
                return _data(n, what)
        if colon and type_ not in KINDS and type_.replace("-", "_") in _DATA:
            return _data(n, f"a {word_for(type_.replace('-', '_'))}")
        if is_id(item.upper()) and self.context.read("runs.show", check=False, run_id=item).ok:
            return _data(n, "a run")
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "PROMOTE_NOT_FOUND",
            f"item {n} names nothing you wrote in {self.tenant}",
            WHAT_QUALIFIES,
        )

    def artifacts(self, **which: Any) -> list[Line]:
        found = self.context.read("artifacts.find", limit=_EVERY, **which)
        self.warnings += found.warnings
        return list(found.report["artifacts"])


def _data(n: int, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_PROMOTED",
        f"item {n} is {what}: that never leaves its tenant",
        WHAT_QUALIFIES,
    )


def _same(name: str, given: str) -> bool:
    return same_name_key(name) == same_name_key(given.strip())
