"""What the doctor reads, once, before it judges anything: the lakes, each with what its folder
lists, and the trash; and a `Finding`, what it says of them (light: no driver)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath
from toft_dataset import refs
from toft_dataset.catalog import Key


class Seen(Enum):
    """What the doctor sees at a table's place in a lake."""

    TABLE = auto()
    NONE = auto()  # nothing, or something that holds no Delta log
    UNCLEAR = auto()  # a link, or what toft can't look into: a table may be behind it


@dataclass(frozen=True)
class ReadLake:
    """A lake as the doctor reads it: `root` is None when storage serves no path in its folder
    (a link stands for it), and `unserved` is storage's refusal. `listed`: what its folder
    held, by name, as the doctor listed it (`_folder`)."""

    alias: str
    scope: str
    lake_id: str
    root: ScopedPath | None
    unserved: HandlerError | None = None
    listed: dict[str, Seen] = field(default_factory=dict)

    def look(self, folder: str) -> Seen:
        """What is at `folder` as listed, or looked for now when the listing has no such name
        (it may have one that differs in case only)."""
        return self.listed.get(folder) or self.look_now(folder)

    def table_names(self) -> list[str]:
        return [name for name, seen in self.listed.items() if seen is Seen.TABLE]

    def look_now(self, folder: str) -> Seen:
        if self.root is None:
            return Seen.UNCLEAR
        try:
            return Seen.TABLE if refs.is_table(self.root / folder) else Seen.NONE
        except (OSError, HandlerError):
            return Seen.UNCLEAR


def read_lake(ask: refs.Locator, row: Mapping[str, Any]) -> ReadLake:
    alias, scope, lake_id = str(row["alias"]), str(row["name"]), str(row["id"])
    try:
        return ReadLake(alias, scope, lake_id, ask.path(scope))
    except HandlerError as exc:  # this lake's only: a link stands for its folder
        return ReadLake(alias, scope, lake_id, None, exc)


@dataclass(frozen=True)
class TrashedLake:
    """A lake in the trash: its scope id, its scope's name and the trash item that holds it."""

    lake_id: str
    scope: str
    trash_id: str

    def why(self) -> str:
        """What its findings' hints say: how the lake comes back, or when it is gone."""
        return (
            f"Its lake {self.scope} (scope id {self.lake_id}) is in the trash: restore it "
            f"(toft storage restore {self.trash_id}), or wait until the trash is emptied (toft "
            "storage gc); then run the doctor again."
        )


class Trash:
    """The trash as the doctor reads it once (`storage.trash_list`): its items' ids, the lakes
    in it, by scope id (a name can be used again), and the dropped tables, by lake and
    folder."""

    def __init__(self, items: Iterable[Mapping[str, Any]]) -> None:
        self._ids: set[str] = set()
        self._lakes: dict[str, TrashedLake] = {}
        self._tables: dict[Key, str] = {}
        for item in items:  # oldest first: a table's newest drop is the one kept
            tid, scope_id = str(item["trash_id"]), str(item["scope_id"])
            self._ids.add(tid)
            if item["path"] is None:
                self._lakes[scope_id] = TrashedLake(scope_id, str(item["scope"]), tid)
            elif item["lake_table"]:
                self._tables[Key(scope_id, str(item["path"]))] = tid

    def __contains__(self, trash_id: object) -> bool:
        return trash_id in self._ids

    def lake(self, lake_id: str) -> TrashedLake | None:
        """The lake `lake_id` when it is in the trash; None when it is gone for good."""
        return self._lakes.get(lake_id)

    def table(self, key: Key) -> str | None:
        """The trash id of the dropped table that was at `key`, when it is in the trash."""
        return self._tables.get(key)


class LakeReader:
    """A `refs.Locator` over the lakes the doctor has read, for the one thing it asks with it:
    a contract's relationship targets, as a write finds them. Each table is looked up once,
    however many rules name it, and a missing one is told from the listing."""

    def __init__(
        self,
        rows: Sequence[Mapping[str, Any]],
        lakes: Sequence[ReadLake],
        trash: Sequence[Mapping[str, Any]],
    ) -> None:
        self._reports = {"storage.list": {"scopes": rows}, "storage.trash_list": {"trash": trash}}
        self._lakes = {lake.scope: lake for lake in lakes}
        self._aliases = {lake.alias: lake for lake in lakes}
        self._found: dict[refs.TableRef, refs.Located | HandlerError] = {}

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._reports[operation]

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        lake = self._lakes[scope]
        if lake.root is None:
            assert lake.unserved is not None  # why it has no root
            raise lake.unserved
        return lake.root / relative

    def table(self, ask: refs.Locator, ref: refs.TableRef) -> refs.Located:
        """`refs.find_table`, once for each table."""
        if ref not in self._found:
            lake = self._aliases.get(ref.alias)
            try:
                if lake is not None and lake.look(ref.table) is Seen.NONE:
                    raise refs.no_such_table(ref, lake.table_names())
                self._found[ref] = refs.find_table(ask, ref)
            except HandlerError as exc:
                self._found[ref] = exc
        got = self._found[ref]
        if isinstance(got, HandlerError):
            raise got
        return got


@dataclass(frozen=True)
class Finding:
    """A warning, the lakes it is of (their scope ids; None: the run's, whatever lake was
    named), and what `repair=True` does about it: `fix` changes it and says what it did."""

    issue: Issue
    lakes: frozenset[str] | None
    what: str = ""
    fix: Callable[[], str] | None = None
