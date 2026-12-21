"""The dataset operations that list, drop and restore tables. They move folders and change
artifacts, and never open a table, so they need no driver. Storage does the moving: a lake's
tables go to the trash and back only as the dataset module's (`storage.trash` inside a lake,
`storage.restore` of a lake table); the `lake_table` artifact is archived with its table,
tagged with the trash id (`trash-<trash_id>`), and that tag finds it again when the table is
restored."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from typing import Any, NamedTuple

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.fetch import Ask
from toft_dataset import refs
from toft_dataset.handlers import Asking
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


class InMain(Handler):
    """A dataset operation that runs in main: it never opens a table."""

    module = "dataset"


class Tables(InMain):
    """List the lakes' tables: each folder that holds a Delta log, its level and artifact.

    `registered` is false for a table folder with no active lake_table artifact (made by
    hand, or its artifact was archived); its next write registers it."""

    name = "dataset.tables"
    params_cls = TablesParams
    safety_tier = "S0"
    # no history_keys: the report is the list, never stored; history keeps the params (the
    # lake) and the count (the `tables` metric)
    tables = {
        "tables": {
            "lake": str, "table": str, "artifact_id": str, "level": str, "registered": bool
        }
    }  # fmt: skip

    def on_handle(self, request: Request) -> Outcome:
        p: TablesParams = request.params
        ask = Asking(self.context)
        lakes: Sequence[Mapping[str, Any]] = refs.lakes(ask)
        if p.lake is not None:
            lakes = [refs.find_lake(lakes, p.lake)]
        artifacts = _active_artifacts(ask)
        rows = []
        for lake in sorted(lakes, key=lambda row: str(row["alias"])):
            root = ask.path(str(lake["name"]))
            for name in refs.table_names(root):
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
        return Outcome(report={"tables": rows}, metrics={"tables": len(rows)})


def _active_artifacts(ask: Ask) -> Callable[[refs.TableRef], str | None]:
    """The active lake_table artifact of a table, by its name: one `artifacts.find` for all,
    and, when that list is cut at its limit, an exact ask for a table it missed."""
    found = ask("artifacts.find", type=refs.ARTIFACT_TYPE, limit=FIND_LIMIT)["artifacts"]
    by_name = {str(a["name"]): str(a["id"]) for a in found}
    cut = len(found) >= FIND_LIMIT

    def artifact(ref: refs.TableRef) -> str | None:
        known = by_name.get(ref.name)
        return refs.artifact_id(ask, ref) if known is None and cut else known

    return artifact


def trash_tag(trash_id: str) -> str:
    """The tag a dropped table's artifact gets: one word, 32 characters with a trash id,
    within the 50 a tag may have."""
    return f"trash-{trash_id}"


class Drop(InMain):
    """Drop a lake table: move its folder, every version, to the trash and archive its artifact.

    `toft dataset restore TRASH_ID` brings both back, until the trash is emptied
    (`toft storage gc`). `dry_run=True` shows what would go and changes nothing."""

    name = "dataset.drop"
    params_cls = DropParams
    safety_tier = "S1"
    history_keys = ("table", "trash_id", "bytes", "artifact_id", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: DropParams = request.params
        ref = refs.parse_table(p.table)
        refs.no_version(ref, "a drop takes every version of the table")
        ask = Asking(self.context)
        found = refs.find_table(ask, ref)
        artifact = refs.artifact_id(ask, ref)
        # the folder first: a failed move (a file held open) leaves the artifact as it was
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
        warnings = self._archive(ref, artifact, tid) if artifact is not None else ()
        return Outcome(report=report, warnings=warnings, artifacts=_touched(artifact))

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


class Restore(InMain):
    """Put a dropped lake table back from the trash, every version, and its artifact with it.

    The archived lake_table artifact is made active again; a table that has none left is
    registered anew."""

    name = "dataset.restore"
    params_cls = RestoreParams
    safety_tier = "S1"
    history_keys = ("trash_id", "table", "artifact_id", "artifact")

    def on_handle(self, request: Request) -> Outcome:
        p: RestoreParams = request.params
        ask = Asking(self.context)
        lakes = refs.lakes(ask)
        item = dropped(ask("storage.trash_list")["trash"], p.trash_id)
        aliases = {row["name"]: str(row["alias"]) for row in lakes}
        ids = {row["name"]: str(row["id"]) for row in lakes}
        res = self.context.dispatch(
            "storage.restore",
            check=False,
            trash_id=item["trash_id"],
            allow_classification=p.allow_classification,
        )
        if not res.ok:  # its lake is there for a conflict: only a table in a lake clashes
            table = f"{aliases.get(item['scope'], item['scope'])}.{item['path']}"
            raise _refused(res.errors[0], item["trash_id"], table)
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
        return Outcome(report=report, warnings=warnings, artifacts=_touched(artifact))

    def _artifact(self, ask: Ask, ref: refs.TableRef, lake_id: str, tid: str) -> ArtifactBack:
        """The restored table's artifact, how it came back, and ARTIFACT_MISSING if that
        failed (the table is back either way). The one its drop tagged with this trash id
        comes back (`reactivated`; `active` if it was never archived) and loses the tag.
        Without one (the drop's archive failed, or the table had none): an active artifact
        of the name (`active`), else a new one (`registered`, tagged with its lake's id as a
        write tags one)."""
        tag = trash_tag(tid)
        found = ask("artifacts.find", type=refs.ARTIFACT_TYPE, tags=[tag], status="all", limit=1)
        tagged = found["artifacts"]
        if tagged:
            return self._reactivate(ref, str(tagged[0]["id"]), tagged[0]["status"], tag)
        active = refs.artifact_id(ask, ref)
        if active is not None:
            return ArtifactBack(active, Restored.ACTIVE)
        res = self.context.dispatch(
            "artifacts.register",
            check=False,
            type=refs.ARTIFACT_TYPE,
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


def _missing(ref: refs.TableRef, what: str, code: str, fix: str) -> Issue:
    return Issue(
        "ARTIFACT_MISSING",
        f"{ref.name} is back, but its artifact was not {what} ({code})",
        fix,
    )


def _touched(artifact: str | None) -> tuple[str, ...]:
    """The artifacts a call touched (`@last`): the table's, when it has one."""
    return () if artifact is None else (artifact,)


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
    """Storage's refusal of the restore, with a hint a dataset user can follow: storage's
    own names `toft storage restore --as`, which a lake table cannot take."""
    hint = problem.hint
    if problem.code == "LAKE_NOT_FOUND":
        hint = (
            f"Restore the lake first (find it with: {TRASH_LIST}; then toft storage "
            f"restore ID), then run: toft dataset restore {tid}"
        )
    elif problem.code == "RESTORE_CONFLICT":
        hint = (
            "A table of that name was made since the drop. Drop it first (it goes to the "
            f"trash too): toft dataset drop {table}; then run: toft dataset restore {tid}"
        )
    return HandlerError(problem.category, problem.code, problem.message, hint)


HANDLERS: tuple[type[Handler], ...] = (Tables, Drop, Restore)
