"""What a list says of many tables at once (light: no driver).

`dataset.facts` is what a page that lists tables says of each: the newest version, its rows, who
wrote it, its columns' names, its note, and whether its contract was tested.

A lake may hold a thousand tables, and each one's log is read to tell this. So a call opens
only a table that is another than the caller's `mark` for it, stops after `LOOKS_S` with what
is `left` to ask for, and gives a table it can't tell of its own error: one bad table is no
reason to know nothing of the others. `dataset.newest` tells of the versions alone, which one
look into a log says, so it answers for every table at once. `dataset.contracts` tells which tables
look at others, from the catalog alone. `dataset.columns` tells of the columns alone, with their
types, a part at a time as `dataset.facts` does: what finds a table by a column asks it."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.rules import RuleLevel
from toft.core.scoped_paths import ReadOnlyPath
from toft.dispatch import Handler, Outcome, Request
from toft_dataset import refs
from toft_dataset.catalog import (
    NO_ENTRY,
    DatasetCatalog,
    Entry,
    Stored,
    key_of,
    mark_of,
    table_id,
)
from toft_dataset.handlers import DatasetHandler, Reading, delta_engine
from toft_dataset.manage import active_artifacts
from toft_dataset.params import ColumnsParams, ContractsParams, FactsParams, NewestParams
from toft_dataset.rulesets import named_tables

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
        marks = _marks(p.tables, p.marks)
        lakes = _Lakes(Reading(self.context))
        artifacts = active_artifacts(Reading(self.context))
        catalog = DatasetCatalog.existing(self.context.tenant)
        told: list[dict[str, Any]] = []
        until = time.monotonic() + LOOKS_S
        try:
            if catalog is not None:
                catalog.open()
            for table, mark in zip(p.tables, marks, strict=True):
                told.append(_told(_Beside(lakes, artifacts, catalog), table, mark, p.compare))
                if time.monotonic() >= until:
                    break
        finally:
            if catalog is not None:
                catalog.close()
        return Outcome(report={"tables": told, "left": p.tables[len(told) :]})


def _marks(tables: Sequence[str], marks: Sequence[str]) -> Sequence[str]:
    """The mark that the caller has of each table; an empty one when it gave none."""
    if marks and len(marks) != len(tables):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{len(marks)} marks were given for {len(tables)} tables",
            "Give one for each table, in the same order: an empty one for a table you know "
            "nothing of, or no marks at all.",
        )
    return marks or [""] * len(tables)


class _Lakes:
    """The level's lakes, each one's folder asked for once in a call."""

    def __init__(self, ask: refs.Locator) -> None:
        self._ask = ask
        self._rows: Sequence[Mapping[str, Any]] = refs.lakes(ask)
        self._aliases = {str(row["id"]): str(row["alias"]) for row in self._rows}
        self._seen: dict[str, refs.VisibleLake] = {}
        self._roots: dict[str, ReadOnlyPath] = {}

    def alias(self, lake_id: str | None) -> str | None:
        """The alias that a lake has now; None when the level has no such lake."""
        return None if lake_id is None else self._aliases.get(lake_id)

    def lake(self, alias: str) -> refs.VisibleLake:
        if alias not in self._seen:
            self._seen[alias] = refs.with_folder(self._ask, refs.find_lake(self._rows, alias))
        return self._seen[alias]

    def table(self, ref: refs.TableRef) -> refs.Located:
        return self.lake(ref.alias).table(ref.table)

    def log(self, ref: refs.TableRef) -> ReadOnlyPath | None:
        """The table's log, a folder to look into; None when there is no such table."""
        lake = self.lake(ref.alias)
        if ref.alias not in self._roots:
            self._roots[ref.alias] = lake.root.os_path_to_read()
        return refs.log_of(lake, self._roots[ref.alias], ref.table)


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


class Columns(DatasetHandler):
    """Tell of lake tables their columns with their types, a part at a time.

    Its `mark` is of the table's log alone, which one look into the log's folder says."""

    name = "dataset.columns"
    params_cls = ColumnsParams
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        p: ColumnsParams = request.params
        marks, lakes = _marks(p.tables, p.marks), _Lakes(Reading(self.context))
        told: list[dict[str, Any]] = []
        until = time.monotonic() + LOOKS_S
        for table, mark in zip(p.tables, marks, strict=True):
            told.append(_columns(lakes, table, mark))
            if time.monotonic() >= until:
                break
        return Outcome(report={"tables": told, "left": p.tables[len(told) :]})


def _columns(lakes: _Lakes, table: str, mark: str) -> dict[str, Any]:
    found = None
    try:
        ref = refs.parse_table(table)
        refs.no_version(ref, "a list tells of a table as it is now")
        found = lakes.table(ref)
        log = lakes.log(ref) if mark else None  # by plain paths: a scoped one takes 1 ms
        if log is not None and delta_engine().has_stamp(log, mark):
            return {"table": table, "mark": mark, "same": True}
        now = delta_engine().stamp(found)
        if mark and mark == now:
            return {"table": table, "mark": now, "same": True}
        refs.refuse_link(found.path, ref.name)
        columns = delta_engine().typed_columns(found)
        said = [[name[:NAME_CHARS], type_[:NAME_CHARS]] for name, type_ in columns[:COLUMNS]]
        return {"table": table, "mark": now, "columns": said, "problem": None}
    except HandlerError as exc:
        error = exc
    except Exception as exc:  # a boundary: it is this table's alone, and is told by its type
        if found is None:
            raise
        error = delta_engine().damage.why_unopened(found, exc)
    return {
        "table": table,
        "mark": "",
        "columns": [],
        "problem": Issue.from_error(error).to_dict(),
    }


class Newest(DatasetHandler):
    """Tell which version each of many lake tables is at, and since when.

    It is what a pipeline's list asks, to say whether what a run read is still the newest. It looks
    into each table's log and opens no table, so it answers for hundreds of them at once."""

    name = "dataset.newest"
    params_cls = NewestParams
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        p: NewestParams = request.params
        lakes = _Lakes(Reading(self.context))
        return Outcome(report={"tables": [_newest(lakes, table) for table in p.tables]})


_NOT_TOLD = {"version": None, "version_id": None, "at": None}


def _newest(lakes: _Lakes, table: str) -> dict[str, Any]:
    """The version `table` is at, or why that can't be told: of this table alone."""
    ref = None
    try:
        ref = refs.parse_table(table)
        log = lakes.log(ref)
        if log is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "TABLE_NOT_FOUND",
                f"lake {ref.alias!r} has no table {ref.table!r}",
                f"See the lake's tables with: toft dataset tables --lake {ref.alias}",
            )
        return {"table": table, **delta_engine().told(ref, log), "problem": None}
    except HandlerError as exc:
        error = exc
    except (OSError, ValueError) as exc:  # its log can't be looked into, or its entry says nothing
        if ref is None:
            raise
        found = dataclasses.replace(lakes.table(ref), ref=ref)
        error = delta_engine().damage.why_unopened(found, exc)
    return {"table": table, **_NOT_TOLD, "problem": Issue.from_error(error).to_dict()}


class Contracts(DatasetHandler):
    """Tell which lake tables have a contract that looks at tables, and at which.

    A write to such a table is refused once the other is gone, so who is about to drop that one
    asks this. Each table it looks at is told by the name it has now, with whether it is `there`
    for the contract, which finds it by the alias its lake had, and whether a write `must` have it:
    a rule of level warn lets the write pass. It may look at its own. One that can't be read is not
    `readable`, and may look at any table."""

    name = "dataset.contracts"
    params_cls = ContractsParams
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        catalog = DatasetCatalog.existing(self.context.tenant)
        if catalog is None:
            return Outcome(report={"contracts": []})
        with catalog:
            stored = [one for one in catalog.entries() if one.trash_id is None]
        lakes = _Lakes(Reading(self.context))
        told = (_contract(lakes, one) for one in stored)
        return Outcome(report={"contracts": [one for one in told if one is not None]})


def _contract(lakes: _Lakes, stored: Stored) -> dict[str, Any] | None:
    """What there is to say of a table's contract; None when it looks at no table, or its own went
    to the trash with its lake."""
    entry, alias = stored.entry, lakes.alias(stored.key.lake_id)
    if alias is None:
        return None
    table = f"{alias}.{stored.key.folder}"
    if entry.unreadable is not None:
        return {"table": table, "others": [], "readable": False}
    others = []
    for to, (_, level) in named_tables(entry.rules or []).items():
        ref, lake_id = refs.parse_table(to), entry.lakes.get(to)
        now = lakes.alias(lake_id)
        itself = to == table and lake_id == stored.key.lake_id  # read as the write leaves it
        others.append(
            {
                "table": f"{now or ref.alias}.{ref.table}",
                "there": itself or (now == ref.alias and _is_there(lakes, ref)),
                "must": level != RuleLevel.WARN,
            }
        )
    return {"table": table, "others": others, "readable": True} if others else None


def _is_there(lakes: _Lakes, ref: refs.TableRef) -> bool:
    try:
        return lakes.log(ref) is not None
    except (HandlerError, OSError):  # a link, or a folder toft may not look into: no write reads it
        return False


HANDLERS: tuple[type[Handler], ...] = (Facts, Columns, Newest, Contracts)
