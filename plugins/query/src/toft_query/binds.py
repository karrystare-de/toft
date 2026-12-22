"""A run's binds against the ones its SQL declares (`toft.core.sql_text.bind_names`): each
declared one has a value, and no other is given. A refusal names binds, never a value; a given
name that is no bind's name, which may be a value typed in its place, is told by its place."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import ORACLE, POSTGRES, bind_key, bind_label

NAMED = 10  # binds a message names at most, of those missing and of those it does not know


def matched(
    declared: Iterable[str], given: Mapping[str, Any], *, engine: str, query: str
) -> dict[str, Any]:
    """The given values under the names the SQL declares them by (Oracle takes a name in any
    case). BIND_MISMATCH when they are not exactly the declared ones."""
    names = {bind_key(name, engine): name for name in declared}
    values: dict[str, Any] = {}
    wrong: list[str] = []
    for place, (given_name, value) in enumerate(given.items(), start=1):
        name = names.get(bind_key(given_name, engine)) if isinstance(given_name, str) else None
        if name is None:
            wrong.append(f"{bind_label(given_name, place)} is not in its SQL")
        elif name in values:
            wrong.append(f"{bind_label(given_name, place)} is given twice")
        else:
            values[name] = value
    missing = [f"`{name}`" for name in names.values() if name not in values]
    if not missing and not wrong:
        return values
    what = [*_first(wrong)]
    if missing:
        what.append(f"no value is given for {', '.join(_first(missing))}")
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BIND_MISMATCH",
        f"the binds of the query `{query}` do not match its SQL: {'; '.join(what)}",
        _hint(list(names.values()), engine, unknown=bool(wrong)),
    )


def _first(texts: list[str]) -> list[str]:
    more = len(texts) - NAMED
    return texts if more <= 0 else [*texts[:NAMED], f"and {more} more"]


def _hint(names: list[str], engine: str, *, unknown: bool) -> str:
    if names:
        listed = ", ".join(_first([f"`{name}`" for name in names]))
        case = ", in any case" if engine == ORACLE else ""
        hint = f"Give a value for each bind and no other: its SQL declares {listed}{case}."
    else:
        hint = "Leave binds out: its SQL declares none."
    if unknown and engine == POSTGRES:
        hint += " On PostgreSQL a bind is written %(name)s: `:name` is none."
    return hint
