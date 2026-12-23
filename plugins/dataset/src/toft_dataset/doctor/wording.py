"""What the doctor's findings about folders, tables and lists say. Those about a contract or an
artifact are said where they are found, as each says why it is one (light: no driver)."""

from __future__ import annotations

from collections.abc import Sequence

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import DoctorNote
from toft.dispatch.fetch import LAKE_TABLE
from toft_dataset import refs
from toft_dataset.doctor.lakes import ReadLake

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
    return Issue(
        "LAKE_FOLDER_MISSING",
        f"the folder of lake {lake.alias} ({lake.scope}) is missing",
        f"Put it back where it was (toft storage show {lake.scope} shows where), or, if the "
        f"lake is gone for good, trash it: toft storage trash {lake.scope}. Until then the "
        "doctor repairs none of its notes, contracts or artifacts.",
    )


def bad_table(name: str, failed: HandlerError) -> Issue:
    """What a read of table `name` fails with. Dropping it is a way out only of damage: a table
    that is held open or may not be read is whole."""
    whole = failed.category in (ErrorCategory.RESOURCE, ErrorCategory.PERMISSION)
    drop = "" if whole else f" With no backup, drop it to the trash: toft dataset drop {name}"
    return Issue("BAD_TABLE", failed.message, f"{failed.hint}{drop}")


def not_opened(count: int) -> DoctorNote:
    return {
        "code": "TABLES_NOT_OPENED",
        "message": f"{count} table{'s' * (count != 1)} not opened: this run tested folders, "
        "notes, contracts and artifacts only",
        "hint": f"{DEEP} opens each with deltalake, in a runtime.",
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
