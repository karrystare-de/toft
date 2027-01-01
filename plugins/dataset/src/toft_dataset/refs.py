"""Lake tables by name: `alias.table`, or `alias.table@N` for version N (light: no driver).

A lake is a storage scope of kind `lake`; its alias names it. Each folder in the lake that
holds a `_delta_log` is a table. A handler finds a table with the same calls wherever it
looks: in main (its own child dispatch), while planning (`planner.ask`) and in a runtime
(child dispatch answered from the ticket), so `locate` takes any of them as an `Ask`.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

from toft.contracts import Issue
from toft.core.classification import Classification, strictest
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import is_id
from toft.core.names import RESERVED_TEXT, TENANT_NAME_RULE, is_reserved
from toft.core.personal import personal_part
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.dispatch.fetch import LAKE_TABLE, Ask

DELTA_LOG = "_delta_log"
MAKE_READABLE = (
    "Make the files in the table's folder readable to you, then run it again: toft storage show "
    "{scope} gives the lake's folder."
)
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
    """The lake whose alias is `alias`, from `storage.list(kind="lake")`'s rows. One named as
    personal's is PERSONAL_NOT_COPIED, by the name alone: no lake's alias has the prefix."""
    if (theirs := personal_part(alias)) is not None:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "PERSONAL_NOT_COPIED",
            f"a tenant's runs and jobs use only its own lakes, and `{alias}` is personal's",
            "Take a copy of the table into a lake here, in a notebook with s = toft.init(): "
            "s.dataset.write('LAKE.TABLE', value=s.personal.dataset.fetch_all("
            f"table='{theirs}.TABLE')). In personal itself, name the lake `{theirs}`.",
        )
    for row in rows:
        if row.get("alias") == alias:
            return row
    aliases = sorted(str(row["alias"]) for row in rows if row.get("alias"))
    if aliases:
        where = f"See the lakes and their aliases with: {LIST_LAKES}."
    else:
        where = "This tenant has no lake; make one with: toft storage create NAME --kind lake."
    near = did_you_mean(alias, aliases)
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "LAKE_NOT_FOUND",
        f"no lake has the alias {alias!r}",
        f"{near} {where} One in the trash comes back: toft storage trash-list".lstrip(),
    )


@dataclass(frozen=True)
class VisibleLake:
    """An active lake an SQL query can see: its alias (the views' schema), the lake itself
    (`Lake`: scope, id and level, as `lake_of` gives a table's) and its folder. A `Located`
    is one table, so it cannot stand for a lake."""

    alias: str
    lake: Lake
    root: ScopedPath

    def table(self, name: str, version: int | None = None) -> Located:
        """Table `name` of this lake, at its latest version or at `version`."""
        lake, ref = self.lake, TableRef(self.alias, name, version)
        return Located(ref, lake.scope, lake.level, self.root / name, lake.id)


def active_lakes(ask: Ask) -> list[Mapping[str, Any]]:
    """The lakes an SQL query can see: every one `storage.list(kind="lake")` lists but the
    archived ones."""
    return [row for row in lakes(ask) if row.get("status") != "archived"]


def visible_lakes(ask: Locator) -> list[VisibleLake]:
    """The active lakes with their folders: one `storage.list(kind="lake")` and one read
    `storage.path` per lake. The plan and the runtime make the same calls; no scratch
    database, nothing kept between calls."""
    return [with_folder(ask, row) for row in active_lakes(ask)]


def visible_lake(ask: Locator, alias: str) -> VisibleLake:
    """The lake `alias` with its folder; LAKE_NOT_FOUND when there is none."""
    return with_folder(ask, find_lake(lakes(ask), alias))


def with_folder(ask: Locator, row: Mapping[str, Any]) -> VisibleLake:
    """The lake of a `storage.list` row, with its folder."""
    return VisibleLake(str(row["alias"]), _lake(row), ask.path(str(row["name"])))


class Strictest(NamedTuple):
    """An SQL result's level and the lake that sets it (None with no lake)."""

    level: Classification
    alias: str | None


def strictest_lake(levels: Mapping[str, Classification]) -> Strictest:
    """An SQL result's level, the strictest of the lakes it can see (`levels`, by alias;
    internal when there is none), and the lake that sets it: the first by alias of the
    strictest."""
    level = strictest(*levels.values())
    return Strictest(level, min((a for a, at in levels.items() if at == level), default=None))


def lake_levels(ask: Ask) -> dict[str, Classification]:
    """Each active lake's level, by alias: what an SQL result's level is made of, from the
    one call `visible_lakes` makes first."""
    return {str(row["alias"]): level_of(row) for row in active_lakes(ask)}


class Entry(NamedTuple):
    """Something in a lake's folder: its name, whether it is a folder of its own (no link),
    whether it is a table, and what kept toft from telling (a link, a name it can't serve, a
    folder it can't look into)."""

    name: str
    folder: bool
    table: bool
    error: HandlerError | OSError | None = None


def entries(lake_root: ScopedPath) -> list[Entry]:
    """What the lake's folder holds, by name, each judged on its own: one bad entry hides no
    other. An OSError when the folder itself can't be listed. The listing and one look inside
    a folder settle nearly all; a scoped path's checks (`is_table`), which resolve the whole
    path each time (1 ms a table), are kept for a link, an odd name and a damaged one: a lake
    may hold thousands of tables."""
    root = lake_root.os_path_to_read()
    with os.scandir(root) as found:
        return [_entry(lake_root, root, e) for e in sorted(found, key=lambda e: e.name)]


def _entry(lake_root: ScopedPath, root: ReadOnlyPath, entry: os.DirEntry[str]) -> Entry:
    name = entry.name
    linked = entry.is_symlink() or entry.is_junction()
    folder = not linked and entry.is_dir(follow_symlinks=False)
    if not linked and not folder:
        return Entry(name, folder, False)
    try:
        path = lake_root / name
        plain = _plainly_a_table(root / name) if folder else None
        return Entry(name, folder, is_table(path) if plain is None else plain)
    except (HandlerError, OSError) as exc:
        return Entry(name, folder, False, exc)


def _plainly_a_table(folder: ReadOnlyPath) -> bool | None:
    """Whether a folder that is no link holds a Delta log; None when `is_table` must say, as
    the log is a link itself or the name is no table's. `folder` was just listed in the lake's
    real folder: it is looked at, and nothing in it is opened."""
    try:
        log = (folder / DELTA_LOG).lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    if not is_table_name(folder.name) or getattr(log, "st_reparse_tag", 0):
        return None
    return True if stat.S_ISDIR(log.st_mode) else None


def log_of(lake: VisibleLake, root: ReadOnlyPath, name: str) -> ReadOnlyPath | None:
    """The Delta log of the lake's table `name`, a folder to look into; None when there is none.
    `root` is the lake's own folder, as `lake.root` gives it to read: asking that of each path
    takes 1 ms, so of hundreds of tables only a link and an odd one go the long way (`is_table`,
    which refuses a link)."""
    folder = root / name
    log = folder / DELTA_LOG
    try:
        plain = _is_own_folder(folder.lstat()) and _is_own_folder(log.lstat())
    except (FileNotFoundError, NotADirectoryError):
        return None
    return log if plain or is_table(lake.root / name) else None


def _is_own_folder(found: os.stat_result) -> bool:
    return stat.S_ISDIR(found.st_mode) and not getattr(found, "st_reparse_tag", 0)


def is_table(path: ScopedPath) -> bool:
    """Whether `path` is a lake table: a folder that holds a Delta log. A link is none:
    PATH_OUTSIDE_SCOPE for one out of the lake's scope, TABLE_IS_LINK for one inside it. An
    OSError when toft can't look into it: a table it can't read is no table that is gone."""
    refuse_link(path, repr(path.name))
    try:
        return stat.S_ISDIR((path / DELTA_LOG).stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def refuse_link(path: ScopedPath, name: str) -> None:
    """TABLE_IS_LINK when the table folder `path`, or its Delta log, is a link to another
    place in the lake (PATH_OUTSIDE_SCOPE when it leads out of it). A table's contract, lock
    and artifact are kept by its own folder's name, so a write through a link would change
    the table it leads to with none of them."""
    for part in (path, path / DELTA_LOG):
        if os.path.normcase(part.os_path_to_read()) != os.path.normcase(part.os_path_itself()):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "TABLE_IS_LINK",
                f"{name} is a link (or its {DELTA_LOG} is), and a link is no lake table",
                "Name the table it leads to: its contract and artifact are kept by its own "
                "name, and a change through a link would go around them. Remove the link by "
                "hand, or see it with: toft dataset doctor",
            )


def folder_missing(alias: str, scope: str) -> Issue:
    """LAKE_FOLDER_MISSING: the lake is in the catalog, and its folder isn't there. It is no
    empty lake: its tables are lost, or they are where the folder was moved to."""
    return Issue(
        "LAKE_FOLDER_MISSING",
        f"the folder of lake {alias} ({scope}) is missing",
        f"Put it back where it was (toft storage show {scope} shows where), or, if the lake is "
        f"gone for good, trash it: toft storage trash {scope}.",
    )


def scan(lake_root: ScopedPath) -> tuple[list[str], dict[str, HandlerError | OSError]]:
    """The lake's tables, by name, and the entries toft can't tell of, each with why; none of
    either when the lake's folder is not there (`folder_missing`)."""
    if not lake_root.is_dir():
        return [], {}
    found = entries(lake_root)
    return [e.name for e in found if e.table], {e.name: e.error for e in found if e.error}


def table_names(lake_root: ScopedPath) -> list[str]:
    """The lake's tables: its folders that hold a Delta log."""
    return scan(lake_root)[0]


def listed(names: Sequence[str], most: int = 10) -> str:
    """`names` for a hint, the first `most` of them: `a, b, c, ...`."""
    return ", ".join(names[:most]) + (", ..." if len(names) > most else "")


def table_not_found(found: Located) -> HandlerError:
    """TABLE_NOT_FOUND, with the closest table names in the lake, or that its folder is gone."""
    names = table_names(found.lake_root)
    missing = no_such_table(found.ref, names)
    if names or found.lake_root.is_dir():
        return missing
    gone = folder_missing(found.ref.alias, found.scope)
    hint = f"T{gone.message.removeprefix('t')}. {gone.hint}"
    return HandlerError(missing.category, missing.code, missing.message, hint)


def no_such_table(ref: TableRef, names: Sequence[str]) -> HandlerError:
    """TABLE_NOT_FOUND for a lake that holds the tables `names`."""
    if names:
        where = f"Lake {ref.alias!r} holds: {listed(names)}."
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
    return _lake(find_lake(lakes(ask), ref.alias))


def _lake(row: Mapping[str, Any]) -> Lake:
    """A lake from its `storage.list` row."""
    return Lake(str(row["name"]), str(row["id"]), level_of(row))


def locate(ask: Locator, ref: TableRef, *, write: bool = False) -> Located:
    """Find the table's lake (`lake_of`) and its folder (`storage.path`; `write`: the
    owner's write path, which a lake whose folder is gone has none of: LAKE_FOLDER_MISSING),
    which must be its own: a link is refused (`refuse_link`)."""
    scope, lake_id, level = lake_of(ask, ref)
    try:
        path = ask.path(scope, ref.table, write=write)
    except HandlerError as exc:
        if exc.code != "SCOPE_FOLDER_MISSING":
            raise
        raise _lake_gone(ref.alias, scope) from None
    refuse_link(path, ref.name)
    return Located(ref, scope, level, path, lake_id)


def require_lake(found: Located) -> None:
    """LAKE_FOLDER_MISSING unless the lake's folder is there: what a write asks that has no write
    path of storage's now, a dry run and a job, whose plan had it."""
    if not found.lake_root.is_dir():
        raise _lake_gone(found.ref.alias, found.scope)


def _lake_gone(alias: str, scope: str) -> HandlerError:
    """`folder_missing` as a refusal: a write would make a new lake over the one that is lost."""
    gone = folder_missing(alias, scope)
    return HandlerError(ErrorCategory.NOT_FOUND, gone.code, gone.message, gone.hint)


def is_there(found: Located) -> bool:
    """Whether the folder holds a Delta log. TABLE_UNREADABLE when this user may not look: a
    table that can't be read is no table that is gone."""
    try:
        return stat.S_ISDIR((found.path / DELTA_LOG).stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except PermissionError:
        raise log_denied(found) from None


def log_denied(found: Located) -> HandlerError:
    """TABLE_UNREADABLE for a table whose Delta log this user may not read."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "TABLE_UNREADABLE",
        f"the Delta log of {found.ref.name} can't be opened: you may not read it",
        MAKE_READABLE.format(scope=found.scope),
    )


def require_table(found: Located) -> None:
    """TABLE_NOT_FOUND unless the folder holds a Delta table (checked while planning, so
    a wrong name fails before a runtime starts)."""
    if not is_there(found):
        raise table_not_found(found)


def find_table(ask: Locator, ref: TableRef) -> Located:
    """An existing table: TABLE_NOT_FOUND, with close names, otherwise."""
    found = locate(ask, ref)
    require_table(found)
    return found


def touched(artifact: str | None) -> tuple[str, ...]:
    """The artifacts a call touched (`@last`): the table's, when it has one."""
    return () if artifact is None else (artifact,)


LAKE_TAG = "lake-"  # with the lake's scope id: what lake_tag gives


def lake_tag(lake_id: str) -> str:
    """The tag a table's artifact gets when it is registered: its lake's scope id, which an
    alias change keeps (the name, alias.table, it does not). One word, well within the 50
    characters a tag may have."""
    return f"{LAKE_TAG}{lake_id}"


def tagged(row: Mapping[str, Any], prefix: str) -> list[str]:
    """The ids that follow `prefix` in an artifacts.find row's tags (given joined with ", ":
    a tag has no comma): the trash ids of `trash-<id>`, the lake ids of `lake-<id>`. A user's
    tag of that shape with no id after the dash (`trash-later`) is not toft's."""
    tags = str(row["tags"] or "").split(", ")
    ids = (tag.removeprefix(prefix) for tag in tags if tag.startswith(prefix))
    return [i for i in ids if is_id(i)]


def artifact_id(ask: Ask, ref: TableRef) -> str | None:
    """The table's active `lake_table` artifact; None for a new table. `exact`: a plain
    `find` matches part of a name and keeps the newest 100, so newer names that contain
    this one could hide it."""
    found = ask("artifacts.find", type=LAKE_TABLE, name=ref.name, exact=True)["artifacts"]
    return next((str(a["id"]) for a in found if a["name"] == ref.name), None)  # a guard
