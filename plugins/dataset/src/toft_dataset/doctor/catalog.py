"""What the doctor finds in the dataset catalog: a table's note and contract that no table has,
and a contract that can't be kept (light: no driver)."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from functools import partial
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft_dataset import locking, refs
from toft_dataset.catalog import DatasetCatalog, Stored, contract_unreadable
from toft_dataset.doctor.lakes import Finding, LakeReader, ReadLake, Seen, Trash
from toft_dataset.doctor.repair import GONE_FOR_GOOD, LEFT, REPAIR, leaves
from toft_dataset.handlers import Locating
from toft_dataset.rulesets import constant_in_contract, contract_targets


def in_catalog(
    context: HandlerContext, read: LakeReader, lakes: Sequence[ReadLake], trash: Trash
) -> list[Finding]:
    """The catalog's rows against the lakes and the trash: a dropped table's row is fine
    while its trash item is there, a live one while its table is. What stands at a table's
    place and can't be read (a link) has a finding of its own: its row is left alone."""
    catalog = DatasetCatalog.existing(context.tenant)
    if catalog is None:
        return []
    with catalog:
        rows = catalog.entries()
    by_id = {lake.lake_id: lake for lake in lakes}
    found: list[Finding] = []
    for row in rows:
        lake = by_id.get(row.key.lake_id)
        if row.trash_id is not None:
            if row.trash_id not in trash:
                found.append(_trash_gone(context, row, lake))
            continue
        here = Seen.NONE if lake is None else lake.look(row.key.folder)
        if here is Seen.NONE:
            found.append(_orphan(context, row, lake, trash))
        elif lake is not None and row.entry.unreadable is not None:
            found.append(_unreadable(lake, row, row.entry.unreadable))
        elif lake is not None and here is Seen.TABLE and row.entry.rules:
            found += _targets(read, row, row.entry.rules, lake)
            constant = constant_in_contract(_label(row, lake), row.entry.rules)
            if constant is not None:
                found.append(Finding(constant, frozenset({lake.lake_id})))
    return found


def _orphan(context: HandlerContext, row: Stored, lake: ReadLake | None, trash: Trash) -> Finding:
    """CONTRACT_ORPHAN: a live row whose table is gone (its folder, or its lake). A lake
    in the trash may come back with the table: never repaired."""
    what = _label(row, lake)
    mine = frozenset({row.key.lake_id})
    away = None if lake is not None else trash.lake(row.key.lake_id)
    if away is not None:
        message = (
            f"table {row.key.folder} of lake {away.scope} (scope id {away.lake_id}), which "
            "is in the trash, has a note or contract"
        )
        return Finding(Issue("CONTRACT_ORPHAN", message, leaves(away.why())), mine)
    dropped = trash.table(row.key)
    if lake is None:
        message = (
            f"table {row.key.folder} of a lake that is gone (scope id {row.key.lake_id}) "
            "has a note or contract"
        )
        hint = f"{GONE_FOR_GOOD} {REPAIR} removes them."
    elif dropped is not None:  # its drop could not hide them (ENTRY_NOT_MARKED)
        message = f"{what} has a note or contract, but no table"
        hint = (
            f"The table is in the trash: toft dataset restore {dropped} brings it back to "
            f"them. Otherwise {REPAIR} removes them."
        )
    else:
        message = f"{what} has a note or contract, but no table"
        hint = f"{REPAIR} removes them."
    issue = Issue("CONTRACT_ORPHAN", message, hint)
    return Finding(issue, mine, what, partial(_remove, context, row, lake))


def _trash_gone(context: HandlerContext, row: Stored, lake: ReadLake | None) -> Finding:
    """ENTRY_TRASH_GONE: a dropped table's row whose trash item is gone, so the table
    can't come back. The row goes, even when a table of the name is there: after the
    trash is emptied that is a new table, which must not get the old note and contract."""
    tid, what = str(row.trash_id), _label(row, lake)
    hint = f"{REPAIR} removes them."
    if lake is not None:
        hint += (
            f" If the table was restored, set them again: toft dataset annotate {what} "
            f"NOTE, and toft dataset contract {what} --rules-scope SCOPE --rules-file FILE."
        )
    message = f"{what} keeps the note or contract of a dropped table whose trash item {tid} is gone"
    return Finding(
        Issue("ENTRY_TRASH_GONE", message, hint),
        frozenset({row.key.lake_id}),
        what,
        partial(_remove, context, row, None),
    )


def _targets(
    read: LakeReader, row: Stored, rules: Sequence[Mapping[str, Any]], lake: ReadLake
) -> list[Finding]:
    """CONTRACT_TARGET_GONE: a relationship rule of the contract names a table that is not
    there, is another one now, or can't be read, so every write to the table is refused. The
    same lookup a write makes (`contract_targets`), with its message and hint; never
    repaired."""
    ref = refs.TableRef(lake.alias, row.key.folder)
    table = ref.name
    try:
        contract_targets(
            read, ref, lake.lake_id, rules, row.entry.lakes, find=read.table, warn_too=True
        )
    except HandlerError as exc:
        message = exc.message
        if exc.category is not ErrorCategory.NOT_FOUND:  # named as it is, by its code
            message = f"a table {table}'s contract names can't be read ({exc.code})"
        issue = Issue("CONTRACT_TARGET_GONE", message, exc.hint)
        return [Finding(issue, frozenset({lake.lake_id}))]
    return []


def _unreadable(lake: ReadLake, row: Stored, why: str) -> Finding:
    """CONTRACT_UNREADABLE: the table's contract can't be read (damaged), named by the
    error's code or type only (the rules can hold anything). Never repaired: every write to
    the table is refused until it is set again."""
    refused = contract_unreadable(f"{lake.alias}.{row.key.folder}")
    issue = Issue(refused.code, f"{refused.message} ({why})", refused.hint)
    return Finding(issue, frozenset({lake.lake_id}))


def _label(row: Stored, lake: ReadLake | None) -> str:
    """A catalog row's table as a finding names it: alias.table, or, when its lake is gone,
    the folder and the lake's scope id."""
    if lake is None:
        return f"{row.key.folder} (scope id {row.key.lake_id})"
    return f"{lake.alias}.{row.key.folder}"


def _remove(context: HandlerContext, row: Stored, lake: ReadLake | None) -> str:
    """Remove a row as it was listed: one that changed since stays, and an orphan (`lake`)
    whose table came back meanwhile."""
    held: AbstractContextManager[None] = contextlib.nullcontext()
    if lake is not None:
        if lake.look_now(row.key.folder) is not Seen.NONE:
            return LEFT
        # its first write would keep the contract: a repair waits for one under way
        ref = refs.TableRef(lake.alias, row.key.folder)
        held = locking.changing(refs.locate(Locating(context), ref, write=True))
    with held:
        if lake is not None and lake.look_now(row.key.folder) is not Seen.NONE:
            return LEFT
        with DatasetCatalog.for_tenant(context.tenant) as cat:
            return "removed" if cat.remove(row) else LEFT
