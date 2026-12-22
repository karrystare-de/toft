"""The lakes' health: `dataset.doctor`, in main, and `dataset.inspect_tables`, which opens a
lake's tables in a runtime when the doctor is asked to (`deep=True`) (light: no driver).

The doctor makes every test that needs no driver in main, so `toft doctor`, which runs it
with no params, stays offline and starts nothing:
- a lake's folder: an entry that is no Delta table, a link among them (STRAY_ENTRY), a Delta
  table whose name is no table name (BAD_TABLE_NAME), a lake whose folder is missing
  (LAKE_FOLDER_MISSING) or can't be read, whole or in part (LAKE_UNREADABLE); until either is
  put right, nothing of that lake is repaired. `lake.toml` (storage's, which tests it), what
  file browsers leave, and `toft.locks` (`locking.py`) are known; what stands in there where
  toft can make no lock is LOCKS_BLOCKED. Folders are never repaired.
- the dataset catalog: a note or contract whose table is gone (CONTRACT_ORPHAN), a dropped
  table's whose trash item is gone (ENTRY_TRASH_GONE), a contract whose relationship rule
  names a table that is not there (CONTRACT_TARGET_GONE), a contract that can't be read
  (CONTRACT_UNREADABLE). Contracts are never repaired: the user sets them.
- lake_table artifacts: an archived one whose trash item is gone (ARTIFACT_TRASH_GONE), an
  active one named after an alias no lake has (ALIAS_ORPHAN, or ALIAS_ORPHAN_AMBIGUOUS when
  two lakes could be its own: never repaired).
One bad entry, table or lake is its own finding, and the doctor goes on with the rest. A lake
that is no longer listed is in the trash while `storage.trash_list` holds its scope id:
nothing of it is repaired then, as its restore brings its tables back.
`deep=True` opens each table with deltalake in a runtime (BAD_TABLE); a runtime that can't
start is INSPECT_SKIPPED for the lakes left, any other failure that lake's INSPECT_FAILED.
Every finding is a warning; the plain run lists what `repair=True` would do, and the repair
says what it did.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import Enum, auto
from functools import partial
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.paths import LAKE_TOML, OS_LITTER
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import DoctorNote, Handler, Outcome, Request, refuse_changes
from toft.dispatch.fetch import LAKE_TABLE, Ask
from toft_dataset import locking, manage, refs
from toft_dataset.catalog import DatasetCatalog, Key, Stored, contract_unreadable
from toft_dataset.handlers import DatasetHandler, Locating, Planning, delta_engine
from toft_dataset.params import DoctorParams, InspectParams
from toft_dataset.rulesets import contract_targets

if TYPE_CHECKING:
    from toft.dispatch import Planner

REPAIR = "toft dataset doctor --repair"
DEEP = "toft dataset doctor --deep"
SHOWN = 20  # how many entries of one lake's folder a code lists; the rest are a count
_LEFT = "left as it is"  # what a repair says of what came back, or changed, meanwhile
_GONE_FOR_GOOD = "Its lake is gone for good (not in the trash):"
_KNOWN = frozenset({LAKE_TOML, locking.LOCKS, *OS_LITTER})
_LINKED = frozenset({"PATH_OUTSIDE_SCOPE", "TABLE_IS_LINK"})  # what a link in a lake raises
# a lake's folder findings that hold back its repairs, and what their hints say to do first
_FOLDER_HELD = {
    "LAKE_FOLDER_MISSING": "is missing (LAKE_FOLDER_MISSING): put it back first.",
    "LAKE_UNREADABLE": "can't be read whole (LAKE_UNREADABLE): let toft read it first.",
}
# a runtime call that failed with one of these never ran its worker: no worker could start in
# the runtime (storage.env_spawn's and the runtimes executor's codes)
_NO_WORKER = frozenset({"SPAWN_FAILED", "RUNTIME_NOT_BUILT", "PATH_TOO_LONG"})


class _Seen(Enum):
    """What the doctor sees at a table's place in a lake."""

    TABLE = auto()
    NONE = auto()  # nothing, or something that holds no Delta log
    UNCLEAR = auto()  # a link, or what toft can't look into: a table may be behind it


@dataclass(frozen=True)
class _Lake:
    """A lake as the doctor reads it: `root` is None when storage serves no path in its folder
    (a link stands for it), and `unserved` is storage's refusal. `listed`: what its folder
    held, by name, as the doctor listed it (`_folder`)."""

    alias: str
    scope: str
    lake_id: str
    root: ScopedPath | None
    unserved: HandlerError | None = None
    listed: dict[str, _Seen] = field(default_factory=dict)

    def look(self, folder: str) -> _Seen:
        """What is at `folder` as listed, or looked for now when the listing has no such name
        (it may have one that differs in case only)."""
        return self.listed.get(folder) or self.look_now(folder)

    def table_names(self) -> list[str]:
        return [name for name, seen in self.listed.items() if seen is _Seen.TABLE]

    def look_now(self, folder: str) -> _Seen:
        if self.root is None:
            return _Seen.UNCLEAR
        try:
            return _Seen.TABLE if refs.is_table(self.root / folder) else _Seen.NONE
        except (OSError, HandlerError):
            return _Seen.UNCLEAR


@dataclass(frozen=True)
class _Trashed:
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


class _Trash:
    """The trash as the doctor reads it once (`storage.trash_list`): its items' ids, the lakes
    in it, by scope id (a name can be used again), and the dropped tables, by lake and
    folder."""

    def __init__(self, items: Iterable[Mapping[str, Any]]) -> None:
        self._ids: set[str] = set()
        self._lakes: dict[str, _Trashed] = {}
        self._tables: dict[Key, str] = {}
        for item in items:  # oldest first: a table's newest drop is the one kept
            tid, scope_id = str(item["trash_id"]), str(item["scope_id"])
            self._ids.add(tid)
            if item["path"] is None:
                self._lakes[scope_id] = _Trashed(scope_id, str(item["scope"]), tid)
            elif item["lake_table"]:
                self._tables[Key(scope_id, str(item["path"]))] = tid

    def __contains__(self, trash_id: object) -> bool:
        return trash_id in self._ids

    def lake(self, lake_id: str) -> _Trashed | None:
        """The lake `lake_id` when it is in the trash; None when it is gone for good."""
        return self._lakes.get(lake_id)

    def table(self, key: Key) -> str | None:
        """The trash id of the dropped table that was at `key`, when it is in the trash."""
        return self._tables.get(key)


class _Read:
    """A `refs.Locator` over the lakes the doctor has read, for the one thing it asks with it:
    a contract's relationship targets, as a write finds them. Each table is looked up once,
    however many rules name it, and a missing one is told from the listing."""

    def __init__(
        self,
        rows: Sequence[Mapping[str, Any]],
        lakes: Sequence[_Lake],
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
                if lake is not None and lake.look(ref.table) is _Seen.NONE:
                    raise refs.no_such_table(ref, lake.table_names())
                self._found[ref] = refs.find_table(ask, ref)
            except HandlerError as exc:
                self._found[ref] = exc
        got = self._found[ref]
        if isinstance(got, HandlerError):
            raise got
        return got


@dataclass(frozen=True)
class _Finding:
    """A warning, the lakes it is of (their scope ids; None: the run's, whatever lake was
    named), and what `repair=True` does about it: `fix` changes it and says what it did."""

    issue: Issue
    lakes: frozenset[str] | None
    what: str = ""
    fix: Callable[[], str] | None = None


class Doctor(DatasetHandler):
    """Test the lakes: their folders, notes and contracts, and lake_table artifacts.

    It finds what in a lake's folder is not a table, notes and contracts whose table is gone,
    and lake_table artifacts a drop or an alias change left behind. It runs in main and opens
    no table; `deep=True` also opens each table with deltalake, in a runtime. The plain run
    lists what `repair=True` would do: remove orphaned notes and contracts and artifacts whose
    trash is gone, rename or archive artifacts an alias change left behind. It never changes
    a folder or a live table's contract: their findings say what to do."""

    name = "dataset.doctor"
    params_cls = DoctorParams
    # no history_keys: the report names lakes and tables; history keeps the params, the
    # findings (warnings) and the counts (metrics)
    tables = {
        "lakes": {"lake": str, "scope": str, "tables": int, "opened": int, "issues": int},
        "repaired": {"code": str, "what": str, "done": str},
    }

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        if p.repair:
            refuse_changes(self.context.tenant, f"{self.name} --repair")
        ask = Locating(self.context)
        rows = refs.lakes(ask)
        named = None if p.lake is None else str(refs.find_lake(rows, p.lake)["id"])
        lakes = [_lake(ask, row) for row in sorted(rows, key=lambda row: str(row["alias"]))]
        tested = [lake for lake in lakes if named in (None, lake.lake_id)]
        tables: dict[str, int] = {}
        found: list[_Finding] = []
        for lake in lakes:  # every lake's folder: a finding of two lakes waits for both
            tables[lake.lake_id], in_folder = _folder(lake)
            found += in_folder
        opened: dict[str, int] = {}
        if p.deep:
            opened, deep = self._inspect([lake for lake in tested if tables[lake.lake_id]])
            found += deep
        items = ask("storage.trash_list")["trash"]
        trash = _Trash(items)
        found += self._catalog(_Read(rows, lakes, items), lakes, trash)
        found += self._artifacts(ask, lakes, trash)
        held = _held(lakes, found, trash)
        found = [_blocked(f, held) for f in found]
        found = [f for f in found if named is None or f.lakes is None or named in f.lakes]
        return self._outcome(p, tested, tables, opened, found)

    def _outcome(
        self,
        p: DoctorParams,
        tested: Sequence[_Lake],
        tables: Mapping[str, int],
        opened: Mapping[str, int],
        found: Sequence[_Finding],
    ) -> Outcome:
        """The report: each lake tested, what the repair did; the findings as warnings
        (after a repair, those it did not fix)."""
        rows = [
            {
                "lake": lake.alias,
                "scope": lake.scope,
                "tables": tables[lake.lake_id],
                "opened": opened.get(lake.lake_id, 0),
                "issues": sum(1 for f in found if f.lakes is not None and lake.lake_id in f.lakes),
            }
            for lake in tested
        ]
        total = sum(row["tables"] for row in rows)
        not_opened = total - sum(row["opened"] for row in rows)
        report: dict[str, Any] = {"lakes": rows, "repaired": [], "not_opened": not_opened}
        if not p.deep and not_opened:
            report["notes"] = [_not_opened(not_opened)]
        warnings = [f.issue for f in found]
        metrics = {"lakes": len(rows), "tables": total, "issues": len(found)}
        if p.repair:
            warnings = []
            for f in found:
                done = _repaired(f)
                if isinstance(done, Issue):
                    warnings.append(done)
                else:
                    report["repaired"].append(done)
            metrics["repaired"] = len(report["repaired"])
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)

    # -- deep --------------------------------------------------------------------------

    def _inspect(self, lakes: Sequence[_Lake]) -> tuple[dict[str, int], list[_Finding]]:
        """Each lake's tables opened in a runtime (`dataset.inspect_tables`), and what it
        found. A call that failed in its runtime is that lake's INSPECT_FAILED, and the
        next lake is still opened. A runtime that can't start ends it: the lakes left are
        INSPECT_SKIPPED with that call's code and hint, and none tries again."""
        opened: dict[str, int] = {}
        found: list[_Finding] = []
        for n, lake in enumerate(lakes):
            res = self.context.dispatch("dataset.inspect_tables", check=False, lake=lake.alias)
            if res.ok:
                opened[lake.lake_id] = int(res.report["opened"])
                found += [_Finding(w, frozenset({lake.lake_id})) for w in res.warnings]
            elif _no_runtime(res):
                found.append(_Finding(_skipped(lakes[n:], res.errors[0]), None))
                break
            else:
                failed = _inspect_failed(
                    lake.alias, lake.scope, res.errors[0].code, res.errors[0].hint
                )
                found.append(_Finding(failed, frozenset({lake.lake_id})))
        return opened, found

    # -- the dataset catalog -----------------------------------------------------------

    def _catalog(self, read: _Read, lakes: Sequence[_Lake], trash: _Trash) -> list[_Finding]:
        """The catalog's rows against the lakes and the trash: a dropped table's row is fine
        while its trash item is there, a live one while its table is. What stands at a table's
        place and can't be read (a link) has a finding of its own: its row is left alone."""
        catalog = DatasetCatalog.existing(self.context.tenant)
        if catalog is None:
            return []
        with catalog:
            rows = catalog.entries()
        by_id = {lake.lake_id: lake for lake in lakes}
        found: list[_Finding] = []
        for row in rows:
            lake = by_id.get(row.key.lake_id)
            if row.trash_id is not None:
                if row.trash_id not in trash:
                    found.append(self._trash_gone(row, lake))
                continue
            here = _Seen.NONE if lake is None else lake.look(row.key.folder)
            if here is _Seen.NONE:
                found.append(self._orphan(row, lake, trash))
            elif lake is not None and row.entry.unreadable is not None:
                found.append(_unreadable(lake, row, row.entry.unreadable))
            elif lake is not None and here is _Seen.TABLE and row.entry.rules:
                found += _targets(read, row, row.entry.rules, lake)
        return found

    def _orphan(self, row: Stored, lake: _Lake | None, trash: _Trash) -> _Finding:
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
            return _Finding(Issue("CONTRACT_ORPHAN", message, _leaves(away.why())), mine)
        dropped = trash.table(row.key)
        if lake is None:
            message = (
                f"table {row.key.folder} of a lake that is gone (scope id {row.key.lake_id}) "
                "has a note or contract"
            )
            hint = f"{_GONE_FOR_GOOD} {REPAIR} removes them."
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
        return _Finding(issue, mine, what, partial(self._remove, row, lake))

    def _trash_gone(self, row: Stored, lake: _Lake | None) -> _Finding:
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
        message = (
            f"{what} keeps the note or contract of a dropped table whose trash item {tid} is gone"
        )
        return _Finding(
            Issue("ENTRY_TRASH_GONE", message, hint),
            frozenset({row.key.lake_id}),
            what,
            partial(self._remove, row, None),
        )

    def _remove(self, row: Stored, lake: _Lake | None) -> str:
        """Remove a row as it was listed: one that changed since stays, and an orphan (`lake`)
        whose table came back meanwhile."""
        held: AbstractContextManager[None] = contextlib.nullcontext()
        if lake is not None:
            if lake.look_now(row.key.folder) is not _Seen.NONE:
                return _LEFT
            # its first write would keep the contract: a repair waits for one under way
            ref = refs.TableRef(lake.alias, row.key.folder)
            held = locking.changing(refs.locate(Locating(self.context), ref, write=True))
        with held:
            if lake is not None and lake.look_now(row.key.folder) is not _Seen.NONE:
                return _LEFT
            with DatasetCatalog.for_tenant(self.context.tenant) as cat:
                return "removed" if cat.remove(row) else _LEFT

    # -- artifacts ---------------------------------------------------------------------

    def _artifacts(self, ask: Ask, lakes: Sequence[_Lake], trash: _Trash) -> list[_Finding]:
        """The lake_table artifacts, each list read once (`manage.FIND_LIMIT`, newest change
        first; DOCTOR_LIST_CUT when it is cut): archived ones whose trash is gone, active
        ones named after an alias no lake has."""
        limit = manage.FIND_LIMIT
        found: list[_Finding] = []
        listed: dict[str, list[Mapping[str, Any]]] = {}
        for status in ("active", "archived"):
            rows = ask("artifacts.find", type=LAKE_TABLE, status=status, limit=limit)
            listed[status] = rows["artifacts"]
            if len(listed[status]) >= limit:
                found.append(_Finding(_cut(status, limit), None))
        for row in listed["archived"]:
            found += self._dropped(row, lakes, trash)
        claimed: dict[str, str] = {}  # a new name, by the artifact that takes it
        for row in listed["active"]:  # newest first: the newest left behind takes the name
            found += self._alias_orphan(ask, row, lakes, claimed, trash)
        return found

    def _dropped(
        self, row: Mapping[str, Any], lakes: Sequence[_Lake], trash: _Trash
    ) -> list[_Finding]:
        """ARTIFACT_TRASH_GONE: an archived artifact a drop tagged, none of whose drops'
        trash items is left (two tags: its restore could not untag the first)."""
        tids = _tagged(row, manage.TRASH_TAG)
        if not tids or any(tid in trash for tid in tids):
            return []
        aid, what = str(row["id"]), f"{row['id']} ({row['name']})"
        message = (
            f"artifact {what} of a dropped table is archived, but its trash item "
            f"{', '.join(tids)} is gone"
        )
        hint = f"The table can't come back: {REPAIR} removes the artifact."
        return [
            _Finding(
                Issue("ARTIFACT_TRASH_GONE", message, hint),
                _lakes_of(row, lakes),
                what,
                partial(self._artifact_op, "artifacts.remove", "removed", id=aid),
            )
        ]

    def _alias_orphan(
        self,
        ask: Ask,
        row: Mapping[str, Any],
        lakes: Sequence[_Lake],
        claimed: dict[str, str],
        trash: _Trash,
    ) -> list[_Finding]:
        """ALIAS_ORPHAN: an active artifact named alias.table whose alias no lake has (after
        `storage mark --alias`). Its lake is the one its `lake-<id>` tag names; one without a
        tag (a user took it off) is of the lake that holds a table of its folder name: when
        two do, ALIAS_ORPHAN_AMBIGUOUS, never repaired. It is renamed only to a table that is
        there; with none, it is archived, unless its lake is in the trash, or what stands at
        its table's place can't be read."""
        name = str(row["name"])
        alias, _, folder = name.partition(".")
        if not folder or any(lake.alias == alias for lake in lakes):
            return []
        aid, what = str(row["id"]), f"{row['id']} ({name})"
        tagged = set(_tagged(row, refs.LAKE_TAG))
        own = [lake for lake in lakes if lake.lake_id in tagged] if tagged else lakes
        seen = {lake.lake_id: lake.look(folder) for lake in own}
        homes = [lake for lake in own if seen[lake.lake_id] is _Seen.TABLE]
        unclear = [lake for lake in own if seen[lake.lake_id] is _Seen.UNCLEAR]
        ids = frozenset(tagged) | {lake.lake_id for lake in (*homes, *unclear)}
        head = f"artifact {aid} is named {name}, but no lake has the alias {alias}"
        if unclear:  # one of these may hold its table
            shown = ", ".join(lake.alias for lake in unclear)
            why = f"toft can't read {folder} in lake {shown} (its own finding says why)."
            message = f"{head}, and its table can't be read"
            return [_Finding(Issue("ALIAS_ORPHAN", message, _leaves(why)), ids)]
        if len(homes) > 1:
            shown = ", ".join(lake.alias for lake in homes)
            hint = (
                "The doctor can't tell which lake it is of, so it leaves it. Archive it "
                f"(toft artifacts set-status {aid} archived): its table's next write "
                "registers it under its name."
            )
            message = f"{head}, and lakes {shown} each hold a table {folder}"
            return [_Finding(Issue("ALIAS_ORPHAN_AMBIGUOUS", message, hint), ids)]
        archive = partial(
            self._artifact_op, "artifacts.set_status", "archived", id=aid, status="archived"
        )
        if not homes:
            away = None if own else next(filter(None, map(trash.lake, sorted(tagged))), None)
            if away is not None:  # its lake may come back, with the alias
                message = f"{head}, and its lake {away.scope} (scope id {away.lake_id}) is in "
                message += "the trash"
                return [_Finding(Issue("ALIAS_ORPHAN", message, _leaves(away.why())), ids)]
            if tagged and own:  # its lake is there, its table is not
                message = f"{head}, and its lake {own[0].alias} holds no table {folder}"
                hint = f"{REPAIR} archives it."
            elif tagged:
                message = f"{head}, and its lake (scope id {', '.join(sorted(tagged))}) is gone"
                hint = f"{_GONE_FOR_GOOD} {REPAIR} archives it."
            else:  # it names no lake: the doctor can't tell where it was
                message = f"{head}, and no lake holds a table {folder}"
                hint = (
                    f"If its lake is in the trash and you will restore it ({manage.TRASH_LIST}), "
                    f"restore it first; otherwise {REPAIR} archives it."
                )
            return [_Finding(Issue("ALIAS_ORPHAN", message, hint), ids, what, archive)]
        new = f"{homes[0].alias}.{folder}"
        message = f"{head}: its table is {new}"
        if new in claimed:
            hint = f"{new} goes to {claimed[new]}, left behind later: {REPAIR} archives this one."
            fix = archive
        elif refs.artifact_id(ask, refs.TableRef(homes[0].alias, folder)) is not None:
            hint = f"{new} has an active artifact already: {REPAIR} archives this one."
            fix = archive
        else:
            claimed[new] = aid
            hint = f"{REPAIR} renames it to {new}."
            fix = partial(
                self._artifact_op, "artifacts.rename", f"renamed to {new}", id=aid, name=new
            )
        return [_Finding(Issue("ALIAS_ORPHAN", message, hint), ids, what, fix)]

    def _artifact_op(self, operation: str, done: str, **params: Any) -> str:
        """A repair through the artifacts module, as the owner (a failure raises)."""
        self.context.dispatch(operation, **params)
        return done


class InspectTables(DatasetHandler):
    """Open each table of a lake with deltalake, for dataset.doctor --deep.

    A table it can't open is BAD_TABLE, named with the error's type only."""

    name = "dataset.inspect_tables"
    params_cls = InspectParams
    runs_in = "runtime"  # every table of a lake, damaged ones too: never in main (ADR 0004)
    hidden = True
    history_keys = ("lake", "tables", "opened")

    @classmethod
    def plan(cls, params: InspectParams, planner: Planner) -> None:
        _lake_root(Planning(planner), params.lake)  # the lake's read path, from the ticket

    def on_handle(self, request: Request) -> Outcome:
        lake, root = _lake_root(Locating(self.context), request.params.lake)
        alias, scope = str(lake["alias"]), str(lake["name"])
        try:
            names = [name for name in refs.table_names(root) if refs.is_table_name(name)]
        except OSError as exc:  # this lake's folder can't be listed: its finding, by type
            return Outcome(
                report={"lake": alias, "tables": 0, "opened": 0},
                warnings=(_inspect_failed(alias, scope, type(exc).__name__),),
                metrics={"tables": 0, "opened": 0},
            )
        bad = []
        for name in names:
            failed = delta_engine().unopened(root / name)
            if failed is not None:
                bad.append(_bad_table(alias, scope, name, failed))
        opened = len(names) - len(bad)
        return Outcome(
            report={"lake": alias, "tables": len(names), "opened": opened},
            warnings=tuple(bad),
            metrics={"tables": len(names), "opened": opened},
        )


# -- a lake's folder ---------------------------------------------------------------------


def _lake(ask: refs.Locator, row: Mapping[str, Any]) -> _Lake:
    alias, scope, lake_id = str(row["alias"]), str(row["name"]), str(row["id"])
    try:
        return _Lake(alias, scope, lake_id, ask.path(scope))
    except HandlerError as exc:  # this lake's only: a link stands for its folder
        return _Lake(alias, scope, lake_id, None, exc)


def _lake_root(ask: refs.Locator, alias: str) -> tuple[Mapping[str, Any], ScopedPath]:
    """The lake `alias` (LAKE_NOT_FOUND otherwise) and its folder: the plan's and the
    runtime's same two questions."""
    lake = refs.find_lake(refs.lakes(ask), alias)
    return lake, ask.path(str(lake["name"]))


def _folder(lake: _Lake) -> tuple[int, list[_Finding]]:
    """How many tables the lake holds (well-named folders with a Delta log), and what else is
    in its folder, each entry judged on its own: STRAY_ENTRY, BAD_TABLE_NAME, one
    LOCKS_BLOCKED for what stands in its tables' locks' way, and one LAKE_UNREADABLE for those
    toft can't look into. A folder that is missing or can't be
    listed holds nothing the doctor can tell: LAKE_FOLDER_MISSING, LAKE_UNREADABLE (by the
    error's code or type only). It fills in `lake.listed`."""
    mine = frozenset({lake.lake_id})
    if lake.root is None:
        assert lake.unserved is not None  # why it has no root
        return 0, [_Finding(_folder_unreadable(lake, lake.unserved.code), mine)]
    try:
        entries = [entry for entry in refs.entries(lake.root) if entry.name not in _KNOWN]
    except FileNotFoundError:
        return 0, [_Finding(_folder_missing(lake), mine)]
    except OSError as exc:
        return 0, [_Finding(_folder_unreadable(lake, type(exc).__name__), mine)]
    except HandlerError as exc:
        return 0, [_Finding(_folder_unreadable(lake, exc.code), mine)]
    tables = 0
    stray: list[Issue] = []
    misnamed: list[Issue] = []
    unread: list[tuple[str, str]] = []
    for entry in entries:
        # quoted: a name in the folder is whatever its maker typed (a newline, a space)
        where = repr(f"{lake.scope}/{entry.name}")
        seen = _Seen.TABLE if entry.table else _Seen.NONE
        try:
            if entry.error is not None:
                raise entry.error
            if entry.table and refs.is_table_name(entry.name):
                tables += 1
            elif entry.table:
                misnamed.append(_bad_name(where))
            else:
                stray.append(_stray(where, lake.scope))
        except HandlerError as exc:
            seen = _Seen.UNCLEAR
            stray.append(_stray(where, lake.scope, link=exc.code in _LINKED))
        except OSError as exc:
            seen = _Seen.UNCLEAR
            unread.append((where, type(exc).__name__))
        lake.listed[entry.name] = seen
    found = [*_few(stray, partial(_more_stray, lake.scope))]
    found += _few(misnamed, partial(_more_misnamed, lake.scope))
    try:
        blocked = locking.in_the_way(lake.root)
    except OSError as exc:
        unread.append((repr(f"{lake.scope}/{locking.LOCKS}"), type(exc).__name__))
    else:
        found += [_locks_blocked(lake, blocked)] if blocked else []
    if unread:
        found.append(_folder_unreadable(lake, unread[0][1], unread[0][0], len(unread) - 1))
    return tables, [_Finding(issue, mine) for issue in found]


def _few(issues: Sequence[Issue], more: Callable[[int], Issue]) -> list[Issue]:
    """The first SHOWN of `issues`, then one that counts the rest: a folder of many thousand
    files that are no tables is one mistake, not as many findings."""
    left = len(issues) - SHOWN
    return [*issues] if left <= 0 else [*issues[:SHOWN], more(left)]


# -- a contract --------------------------------------------------------------------------


def _targets(
    read: _Read, row: Stored, rules: Sequence[Mapping[str, Any]], lake: _Lake
) -> list[_Finding]:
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
        return [_Finding(issue, frozenset({lake.lake_id}))]
    return []


def _unreadable(lake: _Lake, row: Stored, why: str) -> _Finding:
    """CONTRACT_UNREADABLE: the table's contract can't be read (damaged), named by the
    error's code or type only (the rules can hold anything). Never repaired: every write to
    the table is refused until it is set again."""
    refused = contract_unreadable(f"{lake.alias}.{row.key.folder}")
    issue = Issue(refused.code, f"{refused.message} ({why})", refused.hint)
    return _Finding(issue, frozenset({lake.lake_id}))


# -- the repair --------------------------------------------------------------------------


def _held(lakes: Sequence[_Lake], found: Sequence[_Finding], trash: _Trash) -> dict[str, str]:
    """The lakes whose findings are not repaired, by scope id, each with why: a folder that
    is missing (moved away, it may come back with its tables) or can't be read (what is in
    it is not known), or a lake in the trash (its restore brings them back)."""
    alias = {lake.lake_id: lake.alias for lake in lakes}
    held = {
        lake_id: f"The folder of lake {alias[lake_id]} {_FOLDER_HELD[f.issue.code]}"
        for f in found
        if f.issue.code in _FOLDER_HELD
        for lake_id in f.lakes or ()
    }
    for lake_id in {i for f in found if f.fix is not None for i in f.lakes or ()} - set(alias):
        away = trash.lake(lake_id)
        if away is not None:
            held[lake_id] = away.why()
    return held


def _blocked(f: _Finding, held: Mapping[str, str]) -> _Finding:
    """The finding without its repair when it is of a lake `_held` holds: nothing of that
    lake is changed until it is back."""
    why = [held[i] for i in sorted(f.lakes or ()) if i in held]
    if f.fix is None or not why:
        return f
    return _Finding(Issue(f.issue.code, f.issue.message, _leaves(" ".join(why))), f.lakes, f.what)


def _leaves(why: str) -> str:
    return f"{why} Until then the repair leaves this."


def _label(row: Stored, lake: _Lake | None) -> str:
    """A catalog row's table as a finding names it: alias.table, or, when its lake is gone,
    the folder and the lake's scope id."""
    if lake is None:
        return f"{row.key.folder} (scope id {row.key.lake_id})"
    return f"{lake.alias}.{row.key.folder}"


def _repaired(f: _Finding) -> dict[str, str] | Issue:
    """What the repair did, or the finding again when it has none (a folder, a contract),
    or REPAIR_FAILED (its code only) when it failed."""
    if f.fix is None:
        return f.issue
    try:
        done = f.fix()
    except HandlerError as exc:
        return Issue(
            "REPAIR_FAILED",
            f"{f.issue.code} of {f.what} was not repaired ({exc.code})",
            exc.hint or f.issue.hint,
        )
    return {"code": f.issue.code, "what": f.what, "done": done}


def _tagged(row: Mapping[str, Any], prefix: str) -> list[str]:
    """The ids that follow `prefix` in an artifacts.find row's tags (given joined with ", ":
    a tag has no comma): the trash ids of `trash-<id>`, the lake ids of `lake-<id>`. A user's
    tag of that shape with no id after the dash (`trash-later`) is not toft's."""
    tags = str(row["tags"] or "").split(", ")
    ids = (tag.removeprefix(prefix) for tag in tags if tag.startswith(prefix))
    return [i for i in ids if is_id(i)]


def _lakes_of(row: Mapping[str, Any], lakes: Sequence[_Lake]) -> frozenset[str]:
    """The lake an artifact is of: its `lake-<id>` tag, else its name's alias, if a lake
    has it (none: a run that names a lake leaves it out)."""
    tagged = _tagged(row, refs.LAKE_TAG)
    if tagged:
        return frozenset(tagged)
    alias = str(row["name"]).partition(".")[0]
    return frozenset(lake.lake_id for lake in lakes if lake.alias == alias)


# -- what each finding says --------------------------------------------------------------


def _stray(where: str, scope: str, *, link: bool = False) -> Issue:
    what = (
        "is a link: a lake holds only tables, each in its own folder"
        if link
        else "is not a Delta table: a lake holds only tables"
    )
    return Issue("STRAY_ENTRY", f"{where} {what}", _move_out(scope))


def _more_stray(scope: str, count: int) -> Issue:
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


def _bad_name(where: str) -> Issue:
    return Issue(
        "BAD_TABLE_NAME", f"{where} holds a Delta table, but its name is no table name", _RENAME
    )


def _more_misnamed(scope: str, count: int) -> Issue:
    return Issue(
        "BAD_TABLE_NAME",
        f"{count} more entries of {scope!r} hold a Delta table under a name that is no table name",
        _RENAME,
    )


_RENAME = (
    "Rename the folder by hand to 1-100 characters of a-z, 0-9, '_' or '-', starting with a "
    "letter or digit (and not a name Windows reserves): a table is named alias.table."
)


def _folder_unreadable(lake: _Lake, why: str, entry: str | None = None, more: int = 0) -> Issue:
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


def _locks_blocked(lake: _Lake, odd: Sequence[str]) -> Issue:
    where = repr(f"{lake.scope}/{odd[0]}") + (f" and {len(odd) - 1} more" if odd[1:] else "")
    return Issue(
        "LOCKS_BLOCKED",
        f"{where} stands where lake {lake.alias} keeps its tables' locks, so writes are refused",
        f"While nothing writes the lake, delete it by hand (toft storage show {lake.scope} shows "
        "where the folder is): toft makes its own again.",
    )


def _folder_missing(lake: _Lake) -> Issue:
    return Issue(
        "LAKE_FOLDER_MISSING",
        f"the folder of lake {lake.alias} ({lake.scope}) is missing",
        f"Put it back where it was (toft storage show {lake.scope} shows where), or, if the "
        f"lake is gone for good, trash it: toft storage trash {lake.scope}. Until then the "
        "doctor repairs none of its notes, contracts or artifacts.",
    )


def _bad_table(alias: str, scope: str, name: str, failed: str) -> Issue:
    return Issue(
        "BAD_TABLE",
        f"{alias}.{name} cannot be opened ({failed})",
        f"Its Delta log or files in {scope}/{name} are damaged: put the folder back from a "
        f"backup, or drop the table to the trash: toft dataset drop {alias}.{name}",
    )


def _not_opened(count: int) -> DoctorNote:
    return {
        "code": "TABLES_NOT_OPENED",
        "message": f"{count} table{'s' * (count != 1)} not opened: this run tested folders, "
        "notes, contracts and artifacts only",
        "hint": f"{DEEP} opens each with deltalake, in a runtime.",
    }


def _no_runtime(res: ExecutionResult) -> bool:
    """Whether a failed inspect never ran its worker, as every lake's would fail: the runtime
    could not be made ready (planning, creating or installing it failed, so the result
    names no runtime) or no worker could start in it."""
    return "runtime" not in res.executor_keys or res.errors[0].code in _NO_WORKER


def _skipped(lakes: Sequence[_Lake], error: Issue) -> Issue:
    """The lakes whose tables were not opened, with the failed call's code and hint (the
    Dispatcher gives every failed call an error)."""
    shown = refs.listed([lake.alias for lake in lakes])
    hint = error.hint or "The runtime call failed."
    return Issue(
        "INSPECT_SKIPPED",
        f"the tables of lake(s) {shown} were not opened ({error.code})",
        f"{hint} The rest was tested; once it is fixed, run: {DEEP}",
    )


def _inspect_failed(alias: str, scope: str, why: str, hint: str | None = None) -> Issue:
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


def _cut(status: str, limit: int) -> Issue:
    return Issue(
        "DOCTOR_LIST_CUT",
        f"only the {limit} newest {status} lake_table artifacts were tested",
        "Older ones were not. Archive or remove the ones you no longer need (toft artifacts "
        f"find --type {LAKE_TABLE} --status {status}), then run the doctor again.",
    )


HANDLERS: tuple[type[Handler], ...] = (Doctor, InspectTables)
