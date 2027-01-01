"""Which pipelines use a lake table or a saved query: for the page of that one, and in the question
before it is dropped, renamed or archived, or a whole lake goes. It says which can't be read too, as
one of those may use it: a question that left them out would be answered with less than toft knows.
It names the saved queries over the lakes that read a table, and the tables whose contract looks at
it as well: a write to one is refused once that table is gone, whoever writes it."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.console.screens.base import Asked, Report
from toft.core.errors import HandlerError
from toft.core.params import Params

NAMED = 5  # pipelines, queries or tables that a sentence names


@dataclass(frozen=True, kw_only=True)
class _About:
    """What a question is about, as `pipeline.uses` asks for it, and what comes of the call: for
    `who` uses it, a pipeline or a saved query, and for a write to a table whose contract looks at
    it. `along`: the lake's tables go with it, and their contracts too."""

    of: Mapping[str, str]
    fails: str
    refused: str = ""
    along: bool = False


def uses(asked: Asked) -> Report:
    """The pipelines that use the `table` or the `query`, those that `may`, as they can't be read,
    the saved `queries` that read it, the tables whose `contracts` look at it, and the same in
    sentences (`said`)."""
    found = asked.read("pipeline.uses", **asked.given)
    return {**found, "said": in_sentences(found, "query" if "query" in asked.given else "table")}


def before(asked: Asked, operation: str, params: Params) -> list[str]:
    """What a call says of the pipelines, the saved queries and the contracts that use what it
    changes, for its question; nothing for a call that changes nothing of the kind, or when none
    uses it."""
    if operation not in _BEFORE or getattr(params, "dry_run", False):
        return []
    try:
        about = _BEFORE[operation](asked, params)
        if about is None:
            return []
        found = asked.read("pipeline.uses", **about.of)
    except HandlerError as exc:
        return [f"Whether a pipeline uses it is not known: toft could not look ({exc.code})."]
    ((kind, name),) = about.of.items()
    if kind == "lake":
        found = _of_lake(found, name, about.along)
    said = in_sentences(found, kind)
    who = " or ".join(
        [
            *(["a pipeline"] if found["pipelines"] or found["may"] else []),
            *(["a saved query"] if found["queries"] else []),
        ]
    )
    fails = [about.fails.format(who=f"A{who[1:]}")] if who else []
    return [*said, *fails, *([about.refused] if found["contracts"] else [])]


# -- the calls that ask ----------------------------------------------------------------------------


def _drop(asked: Asked, params: Any) -> _About:
    return _About(
        of={"table": params.table},
        fails="{who} that reads it fails until it is there again.",
        refused="A write to a table whose contract looks at it is refused until it is there "
        "again, unless the rule only warns.",
    )


def _rename(asked: Asked, params: Any) -> _About:
    return _About(
        of={"query": params.name}, fails="{who} that runs it fails until it has the new name."
    )


def _trash(asked: Asked, params: Any) -> _About | None:
    alias = None if params.path is not None else _alias(asked, params.scope)
    if alias is None:
        return None
    return _About(
        of={"lake": alias},
        fails="{who} that uses one fails until the lake is back.",
        refused="A write to a table whose contract looks at one is refused until the lake is "
        "back, unless the rule only warns.",
        along=True,
    )


def _mark(asked: Asked, params: Any) -> _About | None:
    alias = None if params.alias is None else _alias(asked, params.scope)
    if alias in (None, params.alias):
        return None
    return _About(
        of={"lake": alias},
        fails="{who} that uses one fails until it has the new alias.",
        refused="A write to a table whose contract looks at one is refused until the contract has "
        "the new alias, unless the rule only warns.",
    )


_BEFORE: Mapping[str, Callable[[Asked, Any], _About | None]] = {
    "dataset.drop": _drop,
    "query.rename": _rename,
    "storage.trash": _trash,
    "storage.mark": _mark,
}


def _alias(asked: Asked, scope: str) -> str | None:
    """The alias of the lake that a scope is; None of another kind of scope."""
    row = asked.read("storage.show", scope=scope)
    return row["alias"] if row["kind"] == "lake" else None


def _of_lake(found: Report, alias: str, along: bool) -> Report:
    """`found` of a lake, whose own tables are not told twice: a step that writes one writes a table
    of it, whatever its contract looks at. Their contracts are told unless they go `along`."""

    def other(table: str) -> bool:
        return table.partition(".")[0] != alias

    pipelines = [
        {**one, "through": [way for way in one["through"] if other(way["table"])]}
        for one in found["pipelines"]
    ]
    contracts = found["contracts"]
    if along and contracts is not None:
        contracts = [one for one in contracts if other(one["table"])]
    return {**found, "pipelines": pipelines, "contracts": contracts}


# -- in sentences ----------------------------------------------------------------------------------


def in_sentences(found: Mapping[str, Any], kind: str) -> list[str]:
    """What `pipeline.uses` says of a `kind`: a table, a query or a lake."""
    used = [f"`{one['name']}` {_how(one, kind)}" for one in found["pipelines"]]
    may = [f"`{one['name']}`" for one in found["may"]]
    said = []
    if used:
        what = "One pipeline uses it" if len(used) == 1 else f"{len(used)} pipelines use it"
        said.append(f"{what}: {_few(used)}.")
    if may:
        what = "a pipeline uses" if len(may) == 1 else f"{len(may)} pipelines use"
        said.append(f"toft can't tell whether {what} it: {_few(may)}.")
    it = _IT[kind]
    return [*said, *_queries(found["queries"], it), *_contracts(found["contracts"], it)]


def _queries(found: Sequence[Mapping[str, Any]] | None, it: str) -> list[str]:
    if found is None:
        return [f"Whether a saved query reads {it} is not known."]
    said = []
    if sure := [f"`{one['name']}`" for one in found if one["unsure"] is None]:
        whose, reads = ("query", "reads") if len(sure) == 1 else ("queries", "read")
        said.append(f"The saved {whose} {_few(sure)} {reads} {it}.")
    for why, (of_one, of_more) in _UNSURE.items():
        if may := [f"`{one['name']}`" for one in found if one["unsure"] == why]:
            whose, because = ("query", of_one) if len(may) == 1 else ("queries", of_more)
            said.append(f"The saved {whose} {_few(may)} may read {it}: {because}.")
    return said


_FUNCTION = "a function a text or a bind that may name any table"
_UNSURE = {  # why `query.reads` can't tell, of one query and of more
    "by_value": (f"it gives {_FUNCTION}", f"each gives {_FUNCTION}"),
    "no_text": (
        "its file is missing or was changed by hand, so toft can't read it",
        "the file of each is missing or was changed by hand, so toft can't read them",
    ),
}


def _contracts(found: Sequence[Mapping[str, Any]] | None, it: str) -> list[str]:
    if found is None:
        return [f"Whether the contract of another table looks at {it} is not known."]
    said = []
    if looking := [f"`{one['table']}`" for one in found if one["readable"]]:
        one = len(looking) == 1
        whose, look = ("The contract of", "looks") if one else ("The contracts of", "look")
        said.append(f"{whose} {_few(looking)} {look} at {it}.")
    if unread := [f"`{one['table']}`" for one in found if not one["readable"]]:
        what = "the contract of a table, which may" if len(unread) == 1 else (
            f"the contracts of {len(unread)} tables, and each may")  # fmt: skip
        said.append(f"toft can't read {what} look at {it}: {_few(unread)}.")
    return said


_IT = {"table": "it", "query": "it", "lake": "a table of it"}


def _how(one: Mapping[str, Any], kind: str) -> str:
    """`reads it in step orders, and writes it in step store`."""
    it = _IT[kind]
    ways = [
        (f"{'runs' if kind == 'query' else 'reads'} {it}", one["reads"]),
        (f"writes {it}", one["writes"]),
        *(
            (f"writes `{way['table']}`, whose contract looks at {it},", way["steps"])
            for way in one["through"]
        ),
    ]
    return ", and ".join(
        f"{does} in {'step' if len(steps) == 1 else 'steps'} {', '.join(steps)}"
        for does, steps in ways
        if steps
    )


def _few(named: Sequence[str]) -> str:
    more = len(named) - NAMED
    return "; ".join([*named[:NAMED], *([f"and {more} more"] if more > 0 else [])])
