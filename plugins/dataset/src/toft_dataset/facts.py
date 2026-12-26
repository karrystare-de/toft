"""`dataset.facts`: what a page that lists tables says of each: the newest version, its rows,
who wrote it, its columns' names, its note, and whether its contract was tested (light: no
driver).

A lake may hold a thousand tables, and each one's log is read to tell this. So a call opens
only a table that is another than the caller's `mark` for it, stops after `LOOKS_S` with what
is `left` to ask for, and gives a table it can't tell of its own error: one bad table is no
reason to know nothing of the others."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Handler, Outcome, Request
from toft_dataset import refs
from toft_dataset.catalog import (
    NO_ENTRY,
    DatasetCatalog,
    Entry,
    key_of,
    mark_of,
    table_id,
)
from toft_dataset.handlers import DatasetHandler, Reading, delta_engine
from toft_dataset.manage import active_artifacts
from toft_dataset.params import FactsParams

LOOKS_S = 0.3  # how long a call goes on opening tables, one at least
NOTE_CHARS = 300  # of a note, which may have 4,000
COLUMNS, NAME_CHARS = 500, 200  # the names given of one table's columns, and of one name


class Facts(DatasetHandler):
    """Tell of lake tables what a list of them shows, a part at a time."""

    name = "dataset.facts"
    params_cls = FactsParams
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        p: FactsParams = request.params
        if p.marks and len(p.marks) != len(p.tables):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"{len(p.marks)} marks were given for {len(p.tables)} tables",
                "Give one for each table, in the same order: an empty one for a table you know "
                "nothing of, or no marks at all.",
            )
        lakes = _Lakes(Reading(self.context))
        artifacts = active_artifacts(Reading(self.context))
        catalog = DatasetCatalog.existing(self.context.tenant)
        told: list[dict[str, Any]] = []
        until = time.monotonic() + LOOKS_S
        try:
            if catalog is not None:
                catalog.open()
            for table, mark in zip(p.tables, p.marks or [""] * len(p.tables), strict=True):
                told.append(_told(_Beside(lakes, artifacts, catalog), table, mark, p.compare))
                if time.monotonic() >= until:
                    break
        finally:
            if catalog is not None:
                catalog.close()
        return Outcome(report={"tables": told, "left": p.tables[len(told) :]})


class _Lakes:
    """The level's lakes, each one's folder asked for once in a call."""

    def __init__(self, ask: refs.Locator) -> None:
        self._ask = ask
        self._rows: Sequence[Mapping[str, Any]] = refs.lakes(ask)
        self._seen: dict[str, refs.VisibleLake] = {}

    def table(self, ref: refs.TableRef) -> refs.Located:
        if ref.alias not in self._seen:
            row = refs.find_lake(self._rows, ref.alias)
            self._seen[ref.alias] = refs.with_folder(self._ask, row)
        return self._seen[ref.alias].table(ref.table)


class _Beside(NamedTuple):
    """What a table is told by, besides its own log."""

    lakes: _Lakes
    artifacts: Callable[[refs.TableRef], str | None]
    catalog: DatasetCatalog | None


def _told(beside: _Beside, table: str, mark: str, compare: bool) -> dict[str, Any]:
    """What there is to say of `table`; only that it is the `same` when `mark` is still its, and
    that alone, or that it is not, when its caller just wants to `compare`."""
    found = None
    try:
        ref = refs.parse_table(table)
        refs.no_version(ref, "a list tells of a table as it is now")
        found = beside.lakes.table(ref)
        entry = None if beside.catalog is None else beside.catalog.entry(key_of(found))
        now = mark_of(delta_engine().stamp(found), found, beside.artifacts(ref), entry)
        if compare or (mark and mark == now):
            return {"table": table, "mark": now, "same": mark == now}
        refs.refuse_link(found.path, ref.name)
        facts = delta_engine().describe(found)
        said = {"table_id": table_id(found), **_facts(facts, entry or NO_ENTRY)}
        return {"table": table, "mark": now, **said, "problem": None}
    except HandlerError as exc:
        error = exc
    except Exception as exc:  # a boundary: it is this table's alone, and is told by its type
        if found is None:
            raise
        error = delta_engine().damage.why_unopened(found, exc)
    return {"table": table, "mark": "", "problem": Issue.from_error(error).to_dict()}


_WHOLE = ("columns", "tested_by", "delta_id")  # what only `dataset.show` says, or no page needs


def _facts(facts: Mapping[str, Any], entry: Entry) -> dict[str, Any]:
    names = [str(column["name"])[:NAME_CHARS] for column in facts["columns"]]
    note = entry.note
    if note is not None and len(note) > NOTE_CHARS:
        note = note[: NOTE_CHARS - 1] + "…"
    return {
        **{key: value for key, value in facts.items() if key not in _WHOLE},
        "columns": names[:COLUMNS],
        "more_columns": max(0, len(names) - COLUMNS),
        "note": note,
        "contract": entry.told(facts),
    }


HANDLERS: tuple[type[Handler], ...] = (Facts,)
