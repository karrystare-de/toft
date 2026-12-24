"""The owner's changes to the copies, as `tenant.promote` takes them: another name (`rename`), or
all that the console holds of a copy (`copies`)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.tenants.copies import Changes, Copy

_CHANGES = {"name": str, "parts": Mapping, "seen": str, "leave_out": bool}


def changes(
    items: Sequence[str],
    found: Sequence[Mapping[str, Any]],
    rename: Mapping[str, str],
    copies: Mapping[str, Any],
) -> dict[str, Changes]:
    """What is changed in each copy, by its original's id. Each is named as `items` names it, or
    by its id."""
    ids = {item: str(line["id"]) for item, line in zip(items, found, strict=True)}
    ids |= {str(line["id"]): str(line["id"]) for line in found}
    of: dict[str, dict[str, Any]] = {}
    for n, (key, name) in enumerate(rename.items(), start=1):
        if key not in ids:
            raise _bad_changes("rename", n, "names nothing that `items` does")
        of.setdefault(ids[key], {})["name"] = name
    for n, (key, given) in enumerate(copies.items(), start=1):
        if key not in ids:
            raise _bad_changes("copies", n, "names nothing that `items` does")
        if not isinstance(given, Mapping) or not set(given) <= set(_CHANGES):
            raise _bad_changes("copies", n, f"takes only {', '.join(_CHANGES)}")
        for name, value in given.items():
            if not isinstance(value, _CHANGES[name]):
                raise _bad_changes("copies", n, f"has a `{name}` of another type")
        parts = given.get("parts", {})
        if not all(isinstance(text, str) for pair in parts.items() for text in pair):
            raise _bad_changes("copies", n, "has a part that is no text")
        of.setdefault(ids[key], {}).update(given)
    return {
        id_: Changes(
            name=one.get("name"),
            parts=one.get("parts", {}),
            seen=one.get("seen"),
            out=one.get("leave_out", False),
        )
        for id_, one in of.items()
    }


def _bad_changes(param: str, n: int, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        f"`{param}`: entry {n} {why}",
        "Name each thing as `items` does, or by its id: rename={'query:orders': 'orders_daily'}, "
        "or copies={'query:orders': {'name': 'orders_daily', 'parts': {'SQL': 'SELECT 1'}}}. "
        "texts=True gives the parts a thing has, with their texts.",
    )


def refuse_unknown_parts(going: list[Copy]) -> None:
    for n, one in enumerate(going, start=1):
        if one.thing is not None and not set(one.changes.parts) <= set(one.thing.parts):
            raise _bad_changes("copies", n, "gives a text for a part that the thing does not have")
