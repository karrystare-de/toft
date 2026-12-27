"""The dataset operations that list, drop and restore tables. They move folders and change
artifacts, and never open a table, so they need no driver. Storage does the moving: a lake's
tables go to the trash and back only as the dataset module's (`storage.trash` inside a lake,
`storage.restore` of a lake table); the `lake_table` artifact is archived with its table,
tagged with the trash id (`trash-<trash_id>`), and that tag finds it again when the table is
restored."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.dispatch import Handler, Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft.dispatch.fetch import LAKE_TABLE, Ask
from toft_dataset import locking, refs
from toft_dataset.catalog import DatasetCatalog, Key, key_of
from toft_dataset.handlers import DatasetHandler, Locating, Reading, delta_engine
from toft_dataset.params import DropParams, RestoreParams, TablesParams

TRASH_LIST = "toft storage trash-list"
# the active lake_table artifacts `tables` reads in one ask; past it, it asks the tables the
# list missed one by one, so a cut list never makes a table look unregistered
FIND_LIMIT = 10_000


class Restored(StrEnum):
    """How a restored table's artifact came back (`dataset.restore`'s `artifact`)."""

    ACTIVE = "active"  # it was never archived, or an active one of the name was found
    REACTIVATED = "reactivated"  # the one its drop archived is active again
    REGISTERED = "registered"  # it had none: a new one, tagged as a write tags one
    MISSING = "missing"  # that failed: the table is back, with ARTIFACT_MISSING


class ArtifactBack(NamedTuple):
    """The restored table's artifact (None when it is missing), how it came back, and what
    went wrong on the way."""

    id: str | None
    how: Restored
    warnings: tuple[Issue, ...] = ()


class Tables(DatasetHandler):
    """List the lakes' tables: each folder that holds a Delta log, its level and artifact.

    `registered` is false for a table folder with no active lake_table artifact (made by
    hand, or its artifact was archived); its next write registers it. A lake whose folder is
    gone is a warning (LAKE_FOLDER_MISSING), as it is no empty lake."""

    name = "dataset.tables"
    params_cls = TablesParams
    safety_tier = "S0"
    reads_only = True
    # no history_keys: the report is the list, never stored; history keeps the params (the
    # lake) and the count (the `tables` metric)
    tables = {
        "tables": {
            "lake": str, "table": str, "artifact_id": str, "level": str, "registered": bool
        }
    }  # fmt: skip

    def on_handle(self, request: Request) -> Outcome:
        p: TablesParams = request.params
        ask = Reading(self.context)
        lakes: Sequence[Mapping[str, Any]] = refs.lakes(ask)
        if p.lake is not None:
            lakes = [refs.find_lake(lakes, p.lake)]
        artifacts = active_artifacts(ask)
        rows = []
        warnings: list[Issue] = []
        for lake in sorted(lakes, key=lambda row: str(row["alias"])):
            root = ask.path(str(lake["name"]))
            names, skipped = refs.scan(root)
            if not names and not root.is_dir():
                warnings.append(refs.folder_missing(str(lake["alias"]), str(lake["name"])))
            warnings += [
                _not_listed(f"{lake['name']}/{name}", exc) for name, exc in skipped.items()
            ]
            for name in names:
                ref = refs.TableRef(str(lake["alias"]), name)
                artifact = artifacts(ref)
                rows.append(
                    {
                        "lake": ref.alias,
                        "table": ref.name,
                        "artifact_id": artifact,
                        "level": str(refs.level_of(lake)),
                        "registered": artifact is not None,
                    }
                )
        return Outcome(
            report={"tables": rows}, warnings=tuple(warnings), metrics={"tables": len(rows)}
        )


def _not_listed(where: str, exc: HandlerError | OSError) -> Issue:
    """TABLE_SKIPPED: an entry of a lake `tables` can't tell of (a link), by the error's code
    or type. It is named as its maker typed it, quoted."""
    why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
    return Issue(
        "TABLE_SKIPPED",
        f"{where!r} is not listed: toft can't read it ({why})",
        "See what is wrong with: toft dataset doctor",
    )


def active_artifacts(ask: Ask) -> Callable[[refs.TableRef], str | None]:
    """The active lake_table artifact of a table, by its name: one `artifacts.find` for all,
    and, when that list is cut at its limit, an exact ask for a table it missed."""
    found = ask("artifacts.find", type=LAKE_TABLE, limit=FIND_LIMIT)["artifacts"]
    by_name = {str(a["name"]): str(a["id"]) for a in found}
    cut = len(found) >= FIND_LIMIT

    def artifact(ref: refs.TableRef) -> str | None:
        known = by_name.get(ref.name)
        return refs.artifact_id(ask, ref) if known is None and cut else known

    return artifact


TRASH_TAG = "trash-"  # with the trash id: what trash_tag gives


def trash_tag(trash_id: str) -> str:
    """The tag a dropped table's artifact gets: one word, 32 characters with a trash id,
    within the 50 a tag may have."""
    return f"{TRASH_TAG}{trash_id}"


class Drop(DatasetHandler):
    """Drop a lake table: move its folder, every version, to the trash and archive its artifact.

    Its note and contract are hidden with it. `toft dataset restore TRASH_ID` brings all of
    it back, until the trash is emptied (`toft storage gc`). A write to the table goes first:
    a drop waits a moment for it, then is TABLE_BUSY, naming its run. `dry_run=True` shows
    what would go and changes nothing."""

    name = "dataset.drop"
    asks_first = (
        "The table goes to the trash, every version of it. toft dataset restore puts it "
        "back, until the trash is emptied (toft storage gc)."
    )
    params_cls = DropParams
    safety_tier = "S1"
    history_keys = ("table", "trash_id", "bytes", "artifact_id", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: DropParams = request.params
        ref = refs.parse_table(p.table)
        refs.no_version(ref, "a drop takes every version of the table")
        ask = Locating(self.context)
        found = refs.locate(ask, ref, write=not p.dry_run)
        refs.require_table(found)
        # no write is under way and none starts until the note, the contract and the artifact
        # have followed the folder: a new table of the name has none of them
        with contextlib.nullcontext() if p.dry_run else locking.changing(found):
            return self._dropped(p, found, ask)

    def _dropped(self, p: DropParams, found: refs.Located, ask: Ask) -> Outcome:
        ref = found.ref
        refs.require_table(found)  # another drop may have taken it since
        delta_engine().refuse_unlisted_log(found)  # storage would name the scope, not the table
        artifact = refs.artifact_id(ask, ref)
        # the folder first: a failed move (a file held open) leaves the rest as it was
        trashed = self.context.dispatch(
            "storage.trash", scope=found.scope, path=ref.table, dry_run=p.dry_run
        ).report
        report: dict[str, Any] = {
            "table": ref.name,
            "scope": found.scope,
            "bytes": trashed["bytes"],
            "artifact_id": artifact,
            "dry_run": p.dry_run,
        }
        if p.dry_run:
            return Outcome(report=report)
        tid = str(trashed["trash_id"])
        report.update(trash_id=tid, restore=f"toft dataset restore {tid}")
        warnings = self._mark(found, tid)
        if artifact is not None:
            warnings += self._archive(ref, artifact, tid)
        return Outcome(report=report, warnings=warnings, artifacts=refs.touched(artifact))

    def _mark(self, found: refs.Located, tid: str) -> tuple[Issue, ...]:
        """Hide the table's note and contract with its trash id. The table is in the trash
        already, which is the drop, so a mark that fails is ENTRY_NOT_MARKED, a warning: the
        entry stays live (fail-closed), a new table of the name is checked against it, and a
        restore finds it where it was."""
        try:
            catalog = DatasetCatalog.existing(self.context.tenant)
            if catalog is not None:
                with catalog:
                    catalog.mark(key_of(found), tid)
        except HandlerError as exc:
            return (
                Issue(
                    "ENTRY_NOT_MARKED",
                    f"{found.ref.name} is in the trash, but its note and contract stayed live "
                    f"({exc.code}): a new table of the name is checked against them",
                    f"toft dataset restore {tid} brings the table back to them; to clear them "
                    "while it is dropped, run toft dataset doctor --repair, which finds the "
                    "entry this drop left live.",
                ),
            )
        return ()

    def _archive(self, ref: refs.TableRef, artifact: str, tid: str) -> tuple[Issue, ...]:
        """Tag the dropped table's artifact with its trash id, so restore finds this one and
        not a later table's of the same name, then archive it. ARTIFACT_MISSING if either
        fails (the table is in the trash already, which is the drop), naming what is left."""
        tag = trash_tag(tid)
        steps = (
            ("artifacts.tag", {"tags": [tag]}, f"toft artifacts tag {artifact} {tag}"),
            (
                "artifacts.set_status",
                {"status": "archived"},
                f"toft artifacts set-status {artifact} archived",
            ),
        )
        for done, (operation, params, _) in enumerate(steps):
            res = self.context.dispatch(operation, check=False, id=artifact, **params)
            if not res.ok:
                left = "; ".join(fix for _, _, fix in steps[done:])
                return (
                    Issue(
                        "ARTIFACT_MISSING",
                        f"{ref.name} is in the trash, but its artifact was not archived "
                        f"({res.errors[0].code})",
                        f"Archive it: {left}",
                    ),
                )
        return ()


class Restore(DatasetHandler):
    """Put a dropped lake table back from the trash, every version, and its artifact with it.

    Its note and contract come back too, as they were when it was dropped. The archived
    lake_table artifact is made active again; a table that has none left is registered
    anew."""

    name = "dataset.restore"
    params_cls = RestoreParams
    safety_tier = "S1"
    history_keys = ("trash_id", "table", "artifact_id", "artifact")

    def on_handle(self, request: Request) -> Outcome:
        p: RestoreParams = request.params
        ask = Locating(self.context)
        lakes = refs.lakes(ask)
        item = dropped(ask("storage.trash_list")["trash"], p.trash_id)
        lake = next((row for row in lakes if row["name"] == item["scope"]), None)
        held: AbstractContextManager[None] = contextlib.nullcontext()
        if lake is not None:  # else its lake is gone, and storage refuses the restore
            ref = refs.TableRef(str(lake["alias"]), str(item["path"]))
            held = locking.changing(refs.locate(ask, ref, write=True))
        with held:
            return self._restored(p, ask, item, lakes)

    def _restored(
        self,
        p: RestoreParams,
        ask: refs.Locator,
        item: Mapping[str, Any],
        lakes: Sequence[Mapping[str, Any]],
    ) -> Outcome:
        aliases = {row["name"]: str(row["alias"]) for row in lakes}
        ids = {row["name"]: str(row["id"]) for row in lakes}
        # its contract first, then the table: a restore cut short leaves no table unchecked
        hidden = self._unmark(item["trash_id"])
        res = self.context.dispatch(
            "storage.restore",
            check=False,
            trash_id=item["trash_id"],
            allow_classification=p.allow_classification,
        )
        if not res.ok:  # its lake is there for a conflict: only a table in a lake clashes
            table = f"{aliases.get(item['scope'], item['scope'])}.{item['path']}"
            refused = _refused(res.errors[0], item["trash_id"], table)
            raise self._marked_again(refused, hidden, item["trash_id"])
        back = res.report
        ref = refs.TableRef(aliases[back["scope"]], str(back["path"]))
        artifact, how, warnings = self._artifact(ask, ref, ids[back["scope"]], item["trash_id"])
        report: dict[str, Any] = {
            "trash_id": item["trash_id"],
            "table": ref.name,
            "scope": back["scope"],
            "artifact_id": artifact,
            "artifact": how.value,
        }
        if "classification_override" in back:
            report["classification_override"] = back["classification_override"]
        return Outcome(report=report, warnings=warnings, artifacts=refs.touched(artifact))

    def _unmark(self, tid: str) -> Key | None:
        """Make the note and contract this drop hid live again: whose they are, or None."""
        catalog = DatasetCatalog.existing(self.context.tenant)
        if catalog is None:
            return None
        with catalog:
            return catalog.unmark(tid)

    def _marked_again(self, refused: HandlerError, hidden: Key | None, tid: str) -> HandlerError:
        """The refusal, once the entry a refused restore made live is hidden again; one that
        cannot be is named in its hint."""
        if hidden is None:
            return refused
        try:
            with DatasetCatalog.for_tenant(self.context.tenant) as cat:
                cat.mark(hidden, tid)
        except HandlerError as exc:
            left = (
                f"{refused.hint or ''} Its note and contract stayed live ({exc.code}): toft "
                "dataset doctor --repair clears them."
            ).lstrip()
            return HandlerError(refused.category, refused.code, refused.message, left)
        return refused

    def _artifact(self, ask: Ask, ref: refs.TableRef, lake_id: str, tid: str) -> ArtifactBack:
        """The restored table's artifact, how it came back, and ARTIFACT_MISSING if that
        failed (the table is back either way). The one its drop tagged with this trash id
        comes back (`reactivated`; `active` if it was never archived) and loses the tag.
        Without one (the drop's archive failed, or the table had none): an active artifact
        of the name (`active`), else a new one (`registered`, tagged with its lake's id as a
        write tags one)."""
        tag = trash_tag(tid)
        found = ask("artifacts.find", type=LAKE_TABLE, tags=[tag], status="all", limit=1)
        tagged = found["artifacts"]
        if tagged:
            return self._reactivate(ref, str(tagged[0]["id"]), tagged[0]["status"], tag)
        active = refs.artifact_id(ask, ref)
        if active is not None:
            return ArtifactBack(active, Restored.ACTIVE)
        res = self.context.dispatch(
            "artifacts.register",
            check=False,
            type=LAKE_TABLE,
            name=ref.name,
            tags=[refs.lake_tag(lake_id)],
        )
        if res.ok:
            return ArtifactBack(str(res.report["id"]), Restored.REGISTERED)
        fix = "The table's next write registers it (dataset.write, or fetch_all with to=)."
        missing = _missing(ref, "registered", res.errors[0].code, fix)
        return ArtifactBack(None, Restored.MISSING, (missing,))

    def _reactivate(self, ref: refs.TableRef, artifact: str, status: str, tag: str) -> ArtifactBack:
        """Make the tagged artifact active again, then take its tag off."""
        how = Restored.ACTIVE
        if status != "active":
            res = self.context.dispatch(
                "artifacts.set_status", check=False, id=artifact, status="active"
            )
            if not res.ok:
                fix = (
                    f"Make it active: toft artifacts set-status {artifact} active; then "
                    f"toft artifacts untag {artifact} {tag}"
                )
                missing = _missing(ref, "reactivated", res.errors[0].code, fix)
                return ArtifactBack(None, Restored.MISSING, (missing,))
            how = Restored.REACTIVATED
        res = self.context.dispatch("artifacts.untag", check=False, id=artifact, tags=[tag])
        if res.ok:
            return ArtifactBack(artifact, how)
        left = Issue(
            "ARTIFACT_TAG_LEFT",
            f"{ref.name}'s artifact is back, but keeps the tag {tag} ({res.errors[0].code})",
            f"Remove it: toft artifacts untag {artifact} {tag}",
        )
        return ArtifactBack(artifact, how, (left,))


class WhereIs(DatasetHandler):
    """Where the table of an artifact is: there, in the trash, or gone from it.

    What dropped it tagged the artifact with the id of its trash item."""

    name = "dataset.whereabouts"
    params_cls = WhereaboutsParams
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        id_ = request.params.id
        tags = self.context.dispatch("artifacts.get", id=id_).report["tags"]
        return Outcome(report={"id": id_, **self._of(tags).report()})

    def _of(self, tags: Sequence[str]) -> Whereabouts:
        drops = {tag.removeprefix(TRASH_TAG) for tag in tags if tag.startswith(TRASH_TAG)}
        if not drops:  # no drop put it away
            return Whereabouts(Where.THERE)
        said = self.context.dispatch("storage.trash_list").report
        for item in said["trash"]:
            if str(item["trash_id"]) in drops:
                until = datetime.fromisoformat(item["deleted_at"])
                until += timedelta(days=said["trash_days"])
                restore = f"toft dataset restore {item['trash_id']}"
                return Whereabouts(Where.TRASH, stamp(until), restore)
        return Whereabouts(Where.GONE)


def _missing(ref: refs.TableRef, what: str, code: str, fix: str) -> Issue:
    return Issue(
        "ARTIFACT_MISSING",
        f"{ref.name} is back, but its artifact was not {what} ({code})",
        fix,
    )


def dropped(items: Sequence[Mapping[str, Any]], tid: str) -> Mapping[str, Any]:
    """The trash item `tid` (any case), which must be a dropped lake table: TRASH_NOT_FOUND
    (with the closest dropped table's id) or NOT_A_LAKE_TABLE otherwise. The `dropped_table`
    completion offers the same items."""
    wanted = tid.strip().upper()
    item = next((i for i in items if str(i["trash_id"]).upper() == wanted), None)
    if item is None:
        tables = [str(i["trash_id"]) for i in items if i.get("lake_table")]
        near = did_you_mean(wanted, tables)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TRASH_NOT_FOUND",
            f"no trash item {tid}",
            f"{near} Dropped tables are the trash items whose lake_table is true: "
            f"{TRASH_LIST}".lstrip(),
        )
    if item.get("lake_table"):
        return item
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_LAKE_TABLE",
        f"trash item {item['trash_id']} is a {item['kind']} from {item['scope']}, not a "
        "dropped lake table",
        f"Restore it with: toft storage restore {item['trash_id']}",
    )


def _refused(problem: Issue, tid: str, table: str) -> HandlerError:
    """Storage's refusal of the restore, with a hint a dataset user can follow: of a taken name
    storage's own names `toft storage restore --as`, which a lake table cannot take."""
    hint = problem.hint
    if problem.code == "RESTORE_CONFLICT":
        hint = (
            "A table of that name was made since the drop. Drop it first (it goes to the "
            f"trash too): toft dataset drop {table}; then run: toft dataset restore {tid}"
        )
    return HandlerError(problem.category, problem.code, problem.message, hint)


HANDLERS: tuple[type[Handler], ...] = (Tables, Drop, Restore, WhereIs)
