"""Lake tables by name: `alias.table`, or `alias.table@N` for version N (light: no driver).

A lake is a storage scope of kind `lake`; its alias names it. Each folder in the lake that
holds a `_delta_log` is a table. A handler finds a table with the same calls wherever it
looks: in main (its own child dispatch), while planning (`planner.ask`) and in a runtime
(child dispatch answered from the ticket), so `locate` takes any of them as an `Ask`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

from toft.core.classification import Classification, strictest
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import RESERVED_TEXT, TENANT_NAME_RULE, is_reserved
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.fetch import LAKE_TABLE, Ask

DELTA_LOG = "_delta_log"
# a table is a folder name: the rule a tenant's and a lake alias's name follow
TABLE_NAME = re.compile(TENANT_NAME_RULE)
MAX_VERSION = 2**63 - 1  # a Delta version is a signed 64-bit integer
LIST_LAKES = "toft storage list --kind lake"


class Locator(Ask, Protocol):
    """What a table is found with: an `Ask` for a read's report (`ask("storage.show",
    scope=...)`), and the `ScopedPath` storage gives for a path in a scope (`path`), to read
    or, for its owner, to write. Main, a plan and a runtime each answer the same calls."""

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath: ...


class Lake(NamedTuple):
    """A table's lake: its scope, its scope id and its level."""

    scope: str
    id: str
    level: Classification


@dataclass(frozen=True)
class TableRef:
    alias: str
    table: str
    version: int | None = None  # None: the latest

    @property
    def name(self) -> str:
        """`alias.table`, without a version: the artifact's name and the report's `table`."""
        return f"{self.alias}.{self.table}"


@dataclass(frozen=True)
class Located:
    """Where a table is: its lake's scope and effective level, the table's folder, and the
    lake's scope id."""

    ref: TableRef
    scope: str
    level: Classification
    path: ScopedPath
    lake_id: str

    @property
    def lake_root(self) -> ScopedPath:
        return self.path.parent


def parse_table(text: str) -> TableRef:
    """`alias.table` or `alias.table@N`; INVALID_NAME or TABLE_VERSION_INVALID otherwise."""
    name, at, version = text.partition("@")
    alias, dot, table = name.partition(".")
    if not (alias and dot and table):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            f"{text!r} is not a lake table",
            "Name a table as alias.table, e.g. sales.orders: the lake's alias, a dot, the "
            f"table. See the lakes and their aliases with: {LIST_LAKES}",
        )
    if not is_table_name(table):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            f"{table!r} is not a table name",
            "Table names are 1-100 characters of a-z, 0-9, '_' or '-', start with a letter "
            f"or digit, and are not a name Windows reserves ({RESERVED_TEXT}).",
        )
    if not at:
        return TableRef(alias, table)
    hint = (
        f"Name a version as {alias}.{table}@3, or leave out @ for the latest. See the "
        f"versions with: toft dataset history {alias}.{table}"
    )
    if not (version.isascii() and version.isdigit()):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TABLE_VERSION_INVALID",
            f"the version after @ in {name!r} is not a whole number",
            hint,
        )
    digits = version.lstrip("0") or "0"  # int() refuses a string of over 4300 digits
    if len(digits) > len(str(MAX_VERSION)) or int(digits) > MAX_VERSION:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TABLE_VERSION_INVALID",
            f"the version after @ in {name} is above {MAX_VERSION}, the largest a Delta "
            "table can have",
            hint,
        )
    return TableRef(alias, table, int(digits))


def is_table_name(name: str) -> bool:
    """Whether `name` may name a table: `TABLE_NAME`, and not a name Windows reserves."""
    return bool(TABLE_NAME.match(name)) and not is_reserved(name)


def no_version(ref: TableRef, why: str) -> None:
    """Refuse `@N` where it means nothing (a write makes the next version itself)."""
    if ref.version is not None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TABLE_VERSION_INVALID",
            f"{ref.name}@{ref.version}: {why}",
            f"Name the table as {ref.name}: leave out @{ref.version}.",
        )


def lakes(ask: Ask) -> list[Mapping[str, Any]]:
    """The tenant's lakes, as `storage.list(kind="lake")` lists them."""
    return list(ask("storage.list", kind="lake")["scopes"])


def find_lake(rows: Sequence[Mapping[str, Any]], alias: str) -> Mapping[str, Any]:
    """The lake whose alias is `alias`, from `storage.list(kind="lake")`'s rows."""
    for row in rows:
        if row.get("alias") == alias:
            return row
    aliases = sorted(str(row["alias"]) for row in rows if row.get("alias"))
    if aliases:
        where = f"See the lakes and their aliases with: {LIST_LAKES}"
    else:
        where = "This tenant has no lake yet; make one with: toft storage create NAME --kind lake"
    near = did_you_mean(alias, aliases)
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "LAKE_NOT_FOUND",
        f"no lake has the alias {alias!r}",
        f"{near} {where}".lstrip(),
    )


@dataclass(frozen=True)
class VisibleLake:
    """An active lake an SQL query can see: its alias (the views' schema), scope, effective
    level, folder and scope id."""

    alias: str
    scope: str
    level: Classification
    root: ScopedPath
    lake_id: str

    def table(self, name: str) -> Located:
        """Table `name` of this lake, at its latest version."""
        ref = TableRef(self.alias, name)
        return Located(ref, self.scope, self.level, self.root / name, self.lake_id)


def active_lakes(ask: Ask) -> list[Mapping[str, Any]]:
    """The lakes an SQL query can see: every one `storage.list(kind="lake")` lists but the
    archived ones."""
    return [row for row in lakes(ask) if row.get("status") != "archived"]


def visible_lakes(ask: Locator) -> list[VisibleLake]:
    """The active lakes with their folders: one `storage.list(kind="lake")` and one read
    `storage.path` per lake. The plan and the runtime make the same calls; no scratch
    database, nothing kept between calls."""
    return [
        VisibleLake(
            alias=str(row["alias"]),
            scope=str(row["name"]),
            level=level_of(row),
            root=ask.path(str(row["name"])),
            lake_id=str(row["id"]),
        )
        for row in active_lakes(ask)
    ]


def strictest_lake(levels: Mapping[str, Classification]) -> tuple[Classification, str | None]:
    """An SQL result's level, the strictest of the lakes it can see (`levels`, by alias;
    internal when there is none), and the lake that sets it: the first by alias of the
    strictest (None with no lake)."""
    level = strictest(*levels.values())
    return level, min((alias for alias, at in levels.items() if at == level), default=None)


def lake_levels(ask: Ask) -> dict[str, Classification]:
    """Each active lake's level, by alias: what an SQL result's level is made of, from the
    one call `visible_lakes` makes first."""
    return {str(row["alias"]): level_of(row) for row in active_lakes(ask)}


def entry_names(lake_root: ScopedPath) -> list[str]:
    """What the lake's folder holds, by name, each a table if `is_table`: listing reads no
    entry, so a link planted in the lake is refused only when it is tested."""
    if not lake_root.is_dir():
        return []
    return sorted(p.name for p in lake_root.iterdir())


def is_table(path: ScopedPath) -> bool:
    """Whether `path` is a lake table: a folder that holds a Delta log. PATH_OUTSIDE_SCOPE
    for a link out of the lake's scope."""
    return (path / DELTA_LOG).is_dir()


def table_names(lake_root: ScopedPath) -> list[str]:
    """The lake's tables: its folders that hold a Delta log."""
    return [name for name in entry_names(lake_root) if is_table(lake_root / name)]


def table_not_found(ref: TableRef, lake_root: ScopedPath) -> HandlerError:
    """TABLE_NOT_FOUND, with the closest table names in the lake."""
    names = table_names(lake_root)
    if names:
        shown = ", ".join(names[:10]) + (", ..." if len(names) > 10 else "")
        where = f"Lake {ref.alias!r} holds: {shown}."
    else:
        where = f"Lake {ref.alias!r} has no tables yet: dataset.write makes one."
    near = did_you_mean(ref.table, names).replace("`", f"`{ref.alias}.", 1)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TABLE_NOT_FOUND",
        f"lake {ref.alias!r} has no table {ref.table!r}",
        f"{near} {where}".lstrip(),
    )


def level_of(lake: Mapping[str, Any]) -> Classification:
    """A lake's level, from its `storage.list` row: internal when nobody classified it."""
    return strictest(lake.get("classification"))


def lake_of(ask: Ask, ref: TableRef) -> Lake:
    """The table's lake (`storage.list`), the call `locate` makes first."""
    lake = find_lake(lakes(ask), ref.alias)
    return Lake(str(lake["name"]), str(lake["id"]), level_of(lake))


def locate(ask: Locator, ref: TableRef, *, write: bool = False) -> Located:
    """Find the table's lake (`lake_of`) and its folder (`storage.path`; `write`: the
    owner's write path)."""
    scope, lake_id, level = lake_of(ask, ref)
    path = ask.path(scope, ref.table, write=write)
    return Located(ref, scope, level, path, lake_id)


def require_table(found: Located) -> None:
    """TABLE_NOT_FOUND unless the folder holds a Delta table (checked while planning, so
    a wrong name fails before a runtime starts)."""
    if not (found.path / DELTA_LOG).is_dir():
        raise table_not_found(found.ref, found.lake_root)


def find_table(ask: Locator, ref: TableRef) -> Located:
    """An existing table: TABLE_NOT_FOUND, with close names, otherwise."""
    found = locate(ask, ref)
    require_table(found)
    return found


LAKE_TAG = "lake-"  # with the lake's scope id: what lake_tag gives


def lake_tag(lake_id: str) -> str:
    """The tag a table's artifact gets when it is registered: its lake's scope id, which an
    alias change keeps (the name, alias.table, it does not). One word, well within the 50
    characters a tag may have."""
    return f"{LAKE_TAG}{lake_id}"


def artifact_id(ask: Ask, ref: TableRef) -> str | None:
    """The table's active `lake_table` artifact; None for a new table. `exact`: a plain
    `find` matches part of a name and keeps the newest 100, so newer names that contain
    this one could hide it."""
    found = ask("artifacts.find", type=LAKE_TABLE, name=ref.name, exact=True)["artifacts"]
    return next((str(a["id"]) for a in found if a["name"] == ref.name), None)  # a guard
