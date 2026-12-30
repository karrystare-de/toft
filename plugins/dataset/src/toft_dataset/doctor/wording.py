"""What the doctor's findings about folders, tables and lists say, and its notes. The findings
about a contract or an artifact are said where they are found, as each says why it is one (light:
no driver)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import quoted
from toft.dispatch import DoctorNote
from toft.dispatch.fetch import LAKE_TABLE
from toft_dataset import refs
from toft_dataset.doctor.lakes import Finding, ReadLake, TrashedLake

if TYPE_CHECKING:
    from toft_dataset.types.delta.tables import FarDays

DEEP = "toft dataset doctor --deep"


def stray(where: str, scope: str, *, link: bool = False) -> Issue:
    what = (
        "is a link: a lake holds only tables, each in its own folder"
        if link
        else "is not a Delta table: a lake holds only tables"
    )
    return Issue("STRAY_ENTRY", f"{where} {what}", _move_out(scope))


def more_stray(scope: str, count: int) -> Issue:
    return Issue(
        "STRAY_ENTRY",
        f"{count} more entries of {scope!r} are not Delta tables: a lake holds only tables",
        _move_out(scope),
    )


def _move_out(scope: str) -> str:
    return (
        f"Move it out of the lake's folder by hand (toft storage show {scope} shows where the "
        "folder is): toft never removes what it did not write."
    )


def bad_name(where: str) -> Issue:
    return Issue(
        "BAD_TABLE_NAME", f"{where} holds a Delta table, but its name is no table name", _RENAME
    )


def more_misnamed(scope: str, count: int) -> Issue:
    return Issue(
        "BAD_TABLE_NAME",
        f"{count} more entries of {scope!r} hold a Delta table under a name that is no table name",
        _RENAME,
    )


_RENAME = (
    "Rename the folder by hand to 1-100 characters of a-z, 0-9, '_' or '-', starting with a "
    "letter or digit (and not a name Windows reserves): a table is named alias.table."
)


def folder_unreadable(lake: ReadLake, why: str, entry: str | None = None, more: int = 0) -> Issue:
    """The lake's folder, or `entry` in it and `more` like it."""
    what = f"the folder of lake {lake.alias} ({lake.scope})"
    if entry is not None:
        what = f"{entry} in lake {lake.alias}" + (f" and {more} more entries" if more else "")
    return Issue(
        "LAKE_UNREADABLE",
        f"{what} cannot be read ({why})",
        f"Check that toft can list the lake's folder and what is in it (toft storage show "
        f"{lake.scope} shows where): its permissions, a link in its place, or a disk that is "
        "not there. Until then the doctor repairs none of its notes, contracts or artifacts.",
    )


def locks_blocked(lake: ReadLake, odd: Sequence[str]) -> Issue:
    where = repr(f"{lake.scope}/{odd[0]}") + (f" and {len(odd) - 1} more" if odd[1:] else "")
    return Issue(
        "LOCKS_BLOCKED",
        f"{where} stands where lake {lake.alias} keeps its tables' locks, so writes are refused",
        f"While nothing writes the lake, delete it by hand (toft storage show {lake.scope} shows "
        "where the folder is): toft makes its own again.",
    )


def folder_missing(lake: ReadLake) -> Issue:
    gone = refs.folder_missing(lake.alias, lake.scope)
    waits = "Until then the doctor repairs none of its notes, contracts or artifacts."
    return replace(gone, hint=f"{gone.hint} {waits}")


def bad_table(name: str, failed: HandlerError) -> Issue:
    """What a read of table `name` fails with. Dropping it is a way out only of damage: a table
    that is held open or may not be read is whole."""
    whole = failed.category in (ErrorCategory.RESOURCE, ErrorCategory.PERMISSION)
    drop = "" if whole else f" With no backup, drop it to the trash: toft dataset drop {name}"
    return Issue("BAD_TABLE", failed.message, f"{failed.hint}{drop}")


def far_days(name: str, columns: Sequence[FarDays], short: Callable[[str], str]) -> Issue:
    """What `looked_into` found in table `name`, and the write that mends it. `short` writes a name
    in SQL without quotes where it can, which cmd.exe has no way to write in a word."""
    kinds = {"a day" if str(c.type).startswith("date") else "a moment" for c in columns}
    where = " and ".join(f"{c.column} {' and '.join(c.sides)}" for c in columns)
    kept = ", ".join(f"{c.kept(short(c.column))} as {short(c.column)}" for c in columns)
    sql = f"select * replace ({kept}) from {'.'.join(map(short, name.split('.')))}"
    return Issue(
        "DAY_OUT_OF_RANGE",
        f"{name} has {' and '.join(sorted(kinds))} outside the calendar: {where}",
        "toft reads the table, but looks into each of its files. A program that reads it by "
        "deltalake or Python may fail, or a filter there pass over good rows beside it. Put the "
        "first or the last there is in its place: toft dataset fetch-all --sql "
        f"{quoted(sql)} --to {name} --mode overwrite",
    )


def not_opened(count: int) -> DoctorNote:
    return {
        "code": "TABLES_NOT_OPENED",
        "message": f"{count} table{'s' * (count != 1)} not opened: this run tested folders, "
        "notes, contracts and artifacts only",
        "hint": f"{DEEP} opens each with deltalake, in a runtime.",
    }


# the findings that are of a table's note or contract; the others that wait are an artifact's
_NOTED = frozenset({"CONTRACT_ORPHAN", "ENTRY_TRASH_GONE"})


def in_trash(lake: TrashedLake, waiting: Sequence[Finding]) -> DoctorNote:
    """What waits for a lake in the trash: how many tables' notes and contracts, and artifacts."""
    tables = len({f.what for f in waiting if f.issue.code in _NOTED})
    artifacts = sum(f.issue.code not in _NOTED for f in waiting)  # two may have one name
    waits = [f"the notes or contracts of {tables} table{'s' * (tables != 1)}"] if tables else []
    waits += [f"{artifacts} artifact{'s' * (artifacts != 1)}"] if artifacts else []
    wait = "waits" if (tables, artifacts) == (0, 1) else "wait"
    return {
        "code": "LAKE_IN_TRASH",
        "message": f"lake {lake.scope} (scope id {lake.lake_id}) is in the trash, and "
        f"{' and '.join(waits)} {wait} for it",
        "hint": "Nothing is wrong. To have them back, restore the lake: toft storage restore "
        f"{lake.trash_id}. Once the trash is emptied, the doctor lists what is left of it, to be "
        "removed.",
    }


def skipped(lakes: Sequence[ReadLake], error: Issue) -> Issue:
    """The lakes whose tables were not opened, with the failed call's code and hint (the
    Dispatcher gives every failed call an error)."""
    shown = refs.listed([lake.alias for lake in lakes])
    hint = error.hint or "The runtime call failed."
    return Issue(
        "INSPECT_SKIPPED",
        f"the tables of lake(s) {shown} were not opened ({error.code})",
        f"{hint} The rest was tested; once it is fixed, run: {DEEP}",
    )


def inspect_failed(alias: str, scope: str, why: str, hint: str | None = None) -> Issue:
    """One lake's tables not opened, by the error's code or type only; the other lakes'
    were."""
    first = hint or (
        f"Check that toft can read the lake's folder (toft storage show {scope} shows where)."
    )
    return Issue(
        "INSPECT_FAILED",
        f"the tables of lake {alias} were not opened ({why})",
        f"{first} Then run: {DEEP} --lake {alias}",
    )


def cut(status: str, limit: int) -> Issue:
    return Issue(
        "DOCTOR_LIST_CUT",
        f"only the {limit} newest {status} lake_table artifacts were tested",
        "Older ones were not. Archive or remove the ones you no longer need (toft artifacts "
        f"find --type {LAKE_TABLE} --status {status}), then run the doctor again.",
    )
