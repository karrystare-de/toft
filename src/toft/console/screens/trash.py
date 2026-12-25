"""Screen 33, its Trash: what is in a level's trash and for how many days still, a part at a time;
what emptying it would take, by name; and what has the place of an entry.

It is storage's trash, as `toft storage trash` lists it, and looking is no run. An entry is
restored, and the trash emptied, by calls of the operations themselves (`screens/commands.py`):
`storage.gc`, and `storage.restore` or, of a lake table, `dataset.restore`, which brings its note
and its contract back too."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from toft.console.screens.base import Asked, Report, Route, limit_of, limited
from toft.core.search import without_accents

PAST, KEPT, ALL = "past", "kept", "all"  # which entries: past their days, still kept, or both
NAMED = 6  # entries that the question before the trash is emptied says by their names


def trash(asked: Asked) -> Report:
    """The entries whose name or kind has every word of `text`, the oldest first, up to `limit`,
    and `which` of them: how many there are of each, and what there is in the whole trash."""
    every = _entries(asked)
    left = _found(every, str(asked.given.get("text", "")))
    of = {ALL: left, **_by_days(left)}
    which = asked.given.get("which")
    return {
        **limited("trash", {"trash": of.get(str(which), left)}, limit_of(asked)),
        "counts": {name: len(rows) for name, rows in of.items()},
        "entries": len(every),
        "past": len(_by_days(every)[PAST]),
        "bytes": _bytes(every),
        "trash_days": _days(asked),
    }


def emptying(asked: Asked) -> Report:
    """What would go for good of what there is now: what is `past` its days, and `all` of it. The
    page asks with these names, and empties these entries (`ids`) and no other: one that comes to
    the trash while the question stands is none of them."""
    every = _entries(asked)
    return {
        PAST: _taken(_by_days(every)[PAST]),
        ALL: _taken(every),
        "trash_days": _days(asked),
    }


def place(asked: Asked) -> Report:
    """A free name for an entry whose own is taken, and the entry of its scope, when that is in the
    trash too and is to be restored first."""
    found = asked.read("storage.trash_place", trash_id=asked.path["trash_id"])
    return {key: found[key] for key in ("free", "scope_trash_id")}


def _entries(asked: Asked) -> list[Report]:
    return [_entry(row) for row in asked.read("storage.trash_list")["trash"]]


def _entry(row: Report) -> Report:
    """`name` is where it was, and of a lake table what it was called. `back`: the operation that
    restores it; None for one that its own module alone brings back."""
    module = row["restored_by"]
    return {
        **{key: row[key] for key in ("trash_id", "bytes", "deleted_at", "days_left")},
        "name": _name(row),
        "kind": "lake table" if row["lake_table"] else row["kind"],
        "back": f"{module}.restore" if module else None,
    }


def _name(row: Report) -> str:
    if row["lake_table"] and row["lake"]:
        return f"{row['lake']}.{row['path']}"
    return "/".join(part for part in (row["scope"], row["path"]) if part)


def _found(rows: Sequence[Report], text: str) -> list[Report]:
    words = without_accents(text).split()
    if not words:
        return list(rows)
    said = ((row, without_accents(f"{row['name']} {row['kind']}")) for row in rows)
    return [row for row, its in said if all(word in its for word in words)]


def _by_days(rows: Sequence[Report]) -> dict[str, list[Report]]:
    past = [row for row in rows if not row["days_left"]]
    return {PAST: past, KEPT: [row for row in rows if row["days_left"]]}


def _taken(rows: Sequence[Report]) -> Report:
    first = [{key: row[key] for key in ("name", "kind", "bytes")} for row in rows[:NAMED]]
    return {"ids": [row["trash_id"] for row in rows], "bytes": _bytes(rows), "first": first}


def _bytes(rows: Sequence[Report]) -> int:
    return sum(row["bytes"] for row in rows)


def _days(asked: Asked) -> Any:
    return asked.read("storage.trash_rule")["trash_days"]


ROUTES = (
    Route("GET", "storage/trash", trash, takes=("text", "which", "limit")),
    Route("GET", "storage/trash/emptying", emptying),
    Route("GET", "storage/trash/{trash_id}/place", place),
)
