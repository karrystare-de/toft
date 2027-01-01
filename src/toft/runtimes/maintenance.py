"""Runtime maintenance (the design, "Operations" and "Settled when it was built (Task 16a)"):
`doctor NAME`, `test`, `remove` and `gc` (`reset` and `download` are `handlers`). Like the
module's other operations they touch no folder themselves: each is one of storage's
environment operations, or `storage.trash` for a removal (only the runtimes module, the
scope's owner, may trash a runtime), dispatched as a child run.

A remove holds the runtime's change lock and waits for the calls and cursors using it
(`RuntimeChanges`); `doctor NAME` and `test` hold a use lock, as a call does. A removed
runtime's files stay in the tenant's trash until `toft storage gc` empties it.

Ported from debox 1291f13: src/debox/runtimes/maintenance.py (its `check` is `doctor NAME`,
which `doctor` runs; its `fetch` is `download`)."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from toft.contracts import Issue, Status
from toft.core import ages
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import personal_part
from toft.core.shell import quoted, word
from toft.core.sizes import human_size
from toft.dispatch import HandlerContext, Outcome
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.runtimes.common import (
    REMOVING,
    RUNTIME_ARG,
    NameParams,
    aware,
    checkout_processors,
    is_draft,
    not_being_removed,
    not_found,
    progress,
)
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.handlers import CatalogHandler, RuntimeChange, runtime_row
from toft.runtimes.names import ARTIFACT_TYPE, MODULE_NAME
from toft.runtimes.processors import known_plugin, taken_out_of
from toft.runtimes.select import AUTO, expired

Keep = Callable[[RuntimeRow], bool]  # a runtime that must stay, seen under its change lock

# a plain `toft storage gc` empties only what went to the trash trash_days (7) ago or more
GC_NOTE = (
    "free the disk now with toft storage gc --older-than 0s, which empties the tenant's "
    "whole trash (without --older-than it empties only what went there 7 days ago or more)"
)


# -- params -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PluginTestParams(Params):
    name: str = field(metadata=RUNTIME_ARG)
    plugin: str = field(
        metadata={
            "help": "The plugin whose tests run, e.g. echo (one the runtime has).",
            "positional": True,
            "complete": "plugin",
        }
    )


@dataclass(frozen=True, kw_only=True)
class RemoveParams(NameParams):
    dry_run: bool = field(
        default=False, metadata={"help": "Only show what would be removed; change nothing."}
    )


@dataclass(frozen=True, kw_only=True)
class GcParams(Params):
    dry_run: bool = field(
        default=False, metadata={"help": "Only list what would be removed, each with why."}
    )


# -- handlers ---------------------------------------------------------------------------------


class RuntimeUse(CatalogHandler):
    """What `doctor NAME` and `test` share: a runtime held for use, as a call holds it. They
    never change one, so they have none of `RuntimeChanges`' machinery."""

    @contextmanager
    def held(self, cat: RuntimeCatalog, name: str) -> Iterator[RuntimeRow]:
        """Runtime `name`'s row, read again under a use lock, which it holds as a call does:
        no change runs meanwhile. Waits up to `busy_wait_s` for a change to end
        (RUNTIME_BUSY). One removed before the lock was taken is RUNTIME_NOT_FOUND, and the
        lock folder the lock made again goes (when one stays, its hint says why); one being
        removed is RUNTIME_BEING_REMOVED."""
        not_being_removed(runtime_row(cat, name))  # before the lock: a typo makes no folder
        where = locks.folder(self.tenant, name)
        use = locks.for_use(
            where, wait_s=self.config.busy_wait_s, say=lambda what: progress(name, what)
        )
        with use:
            row = cat.get(name)
            if row is not None:
                yield not_being_removed(row)
                return
        stays = locks.remove(where)  # its lock released first: remove takes the change lock
        gone = not_found(cat.names(), name)
        if stays is not None:
            gone.hint += f"; its lock folder stays: {stays} (the next toft runtimes gc deletes it)"
        raise gone

    def doctor_in(self, cat: RuntimeCatalog, name: str) -> Outcome:
        """`runtimes doctor NAME`: the worker's doctor in runtime `name` (storage's
        `env_doctor`), under a use lock. One that does not pass is PARTIAL, with storage's
        warnings, or RUNTIME_DOCTOR_FAILED when storage gave none."""
        with self.held(cat, name) as row:
            got = self.context.dispatch("storage.env_doctor", scope=row.scope)
        report = {"name": row.name, **{k: v for k, v in got.report.items() if k != "scope"}}
        warnings = tuple(got.warnings)
        if report["ok"]:
            return Outcome(report=report, warnings=warnings)
        if not warnings:  # storage says what failed when it can tell
            warnings = (
                Issue(
                    "RUNTIME_DOCTOR_FAILED",
                    f"runtime {row.name}'s doctor did not pass",
                    f"Rebuild it: toft runtimes reset {row.name}; if that does not help, run "
                    f"a plugin's tests there: toft runtimes test {row.name} PLUGIN",
                ),
            )
        return Outcome(Status.PARTIAL, report=report, warnings=warnings)


class PluginTests(RuntimeUse):
    """Run a plugin's tests from the checkout inside a runtime (pytest, not integration)."""

    name = "runtimes.test"
    safety_tier = "S1"
    params_cls = PluginTestParams
    history_keys = ("name", "plugin", "passed")

    def run(self, cat: RuntimeCatalog, p: PluginTestParams) -> Outcome:
        found = checkout_processors()
        with taken_out_of(runtime_row(cat, p.name), found, (p.plugin,)):
            known_plugin(found, p.plugin)  # else its hint would install it
        with self.held(cat, p.name) as row:
            got = self.context.dispatch("storage.env_test", scope=row.scope, plugin=p.plugin)
        report = {"name": row.name, "plugin": p.plugin}
        report |= {"passed": got.report["passed"], "exit_code": got.report["exit_code"]}
        return Outcome(report=report, warnings=tuple(got.warnings))


class Removing(RuntimeChange):
    """What remove and gc share: one way to remove a runtime."""

    def remove(
        self, cat: RuntimeCatalog, name: str, *, unless: Keep | None = None
    ) -> tuple[dict[str, Any], tuple[Issue, ...]]:
        """Remove runtime `name` under its change lock, once no call or cursor uses it
        (RUNTIME_BUSY after `busy_wait_s`; nothing is stopped or killed). Its row is marked
        first (broken, REMOVING), so no call picks it; then its scope goes to the trash
        through storage, which also drops it from store.toml's users and clears its test
        logs; then its artifact; then its row, last. A remove that stops part-way, even
        killed, leaves a runtime that remove finds and finishes. Its lock folder goes once
        the lock is released. An empty report when `unless(row)` keeps it: asked under the
        lock before it waits for the calls using it (one a call took since gc listed it is
        kept at once), and again once they ended."""
        trashed: dict[str, Any] | None = None
        with self.change_lock(name) as lock:
            if unless is not None and unless(runtime_row(cat, name)):
                return {}, ()
            row = self.drained(cat, name, lock)
            if unless is not None and unless(row):
                return {}, ()
            cat.update(name, status="broken", last_error_code=REMOVING)
            try:
                trashed, warnings = self.trash(row)
                artifact_id = self.artifact_of(name)
                if artifact_id is not None:
                    self.context.dispatch("artifacts.remove", id=artifact_id)
                cat.delete(name)
            except BaseException as exc:
                _stopped(cat, row, exc, trashed=trashed is not None)
                raise
        stays = locks.remove(locks.folder(self.tenant, name))
        size = trashed.get("bytes", 0)
        if trashed:
            note = f"its files ({human_size(size)}) are in the tenant's trash: {GC_NOTE}"
        else:
            note = "its folder was in the tenant's trash already (a remove that stopped): "
            note += GC_NOTE
        if row.made_by == "pipeline":
            note += ". The next run of its pipeline that needs one makes it again"
        else:
            note += f". To have it again, make it anew: {_again(row, ages.now())}"
        if stays is not None:
            note += f". Its lock folder stays ({stays}): the next gc deletes it (toft runtimes gc)"
        report = {
            "name": name,
            "scope": row.scope,
            "dry_run": False,
            "trash_id": trashed.get("trash_id"),
            "bytes": size,
            "store_wheels": trashed.get("store_wheels", 0),
            "test_logs": trashed.get("test_logs", []),
            "artifact_id": artifact_id,
            "note": note,
        }
        return report, warnings

    def trash(self, row: RuntimeRow) -> tuple[dict[str, Any], tuple[Issue, ...]]:
        """storage.trash of the runtime's scope, as its owner: its report and warnings, or
        nothing when an earlier remove that stopped part-way trashed it already."""
        try:
            got = self.context.dispatch("storage.trash", scope=row.scope)
        except HandlerError as exc:
            if exc.code != "SCOPE_NOT_FOUND":
                raise
            return {}, ()
        return dict(got.report), tuple(got.warnings)

    def preview(self, row: RuntimeRow) -> dict[str, Any]:
        """What removing runtime `row` would remove: nothing changes, nothing is locked."""
        seen = self.context.dispatch("storage.trash", check=False, scope=row.scope, dry_run=True)
        if not seen.ok and seen.errors[0].code != "SCOPE_NOT_FOUND":
            seen.raise_for_error()
        trash = seen.report if seen.ok else {}
        return {
            "bytes": trash.get("bytes", 0),
            "store_wheels": trash.get("store_wheels", 0),
            "test_logs": trash.get("test_logs", []),
            "artifact_id": self.artifact_of(row.name),
        }

    def artifact_of(self, name: str) -> str | None:
        """The runtime's active artifact (archived ones stay, as history)."""
        got = self.context.dispatch("artifacts.get", check=False, type=ARTIFACT_TYPE, name=name)
        if not got.ok:
            if got.errors[0].code == "ARTIFACT_NOT_FOUND":
                return None
            got.raise_for_error()
        mine = got.report["module"] == MODULE_NAME and got.report["status"] == "active"
        return str(got.report["id"]) if mine else None


class Remove(Removing):
    """Remove a runtime into the tenant's trash, from where toft storage gc deletes it.

    Its artifact and its record go too. The default runtime can only be reset."""

    name = "runtimes.remove"
    asks_first = (
        "The runtime goes to the trash, and its artifact and record with it. No call puts it "
        "back: make it again with toft runtimes create."
    )
    deletes_for_good = ()
    params_cls = RemoveParams
    safety_tier = "S2"
    history_keys = ("name", "dry_run", "trash_id", "bytes")

    def run(self, cat: RuntimeCatalog, p: RemoveParams) -> Outcome | dict[str, Any]:
        if p.name == self.config.default:
            raise _default_only(p.name)
        row = runtime_row(cat, p.name)
        if not p.dry_run:
            report, warnings = self.remove(cat, row.name)
            return Outcome(report=report, warnings=warnings)
        seen = self.preview(row)
        note = f"removing it moves its files ({human_size(seen['bytes'])}) to the tenant's "
        note += f"trash, once the calls using it end; {GC_NOTE}"
        has = {
            "features": list(row.features),
            "packages": list(row.packages),
        }  # gone with its record
        return {
            "name": row.name, "scope": row.scope, "dry_run": True, **has, **seen, "note": note,
        }  # fmt: skip


def _stopped(cat: RuntimeCatalog, row: RuntimeRow, exc: BaseException, *, trashed: bool) -> None:
    """A remove of runtime `row` (its row before the remove) that failed. Storage refused the
    trash on purpose (it puts back what it moved): the runtime is put back as it was. Anything
    else proves nothing: a bug's error (UNEXPECTED_ERROR, an INTERNAL one) or Ctrl-C may come
    after its folder moved, and so may any failure once it is in the trash. It stays marked
    (broken, REMOVING), as a killed remove leaves it: calls refuse it and only remove or gc
    act on it. The failure's code is the remove's own (its error, its run); the hint says to
    run the remove again."""
    if not trashed and _refused(exc):
        cat.update(row.name, status=row.status, last_error_code=row.last_error_code)
        return
    if isinstance(exc, HandlerError):
        exc.hint = (
            f"{exc.hint or ''} Runtime {row.name} may be in the trash already; once that is "
            f"fixed, finish removing it: toft runtimes remove {row.name}"
        ).strip()


def _refused(exc: BaseException) -> bool:
    """Whether storage refused on purpose: a HandlerError it raised, which changed nothing. A
    bug's error is INTERNAL (the dispatcher's UNEXPECTED_ERROR)."""
    return isinstance(exc, HandlerError) and exc.category is not ErrorCategory.INTERNAL


def _again(row: RuntimeRow, now: datetime) -> str:
    """The commands that make runtime `row` again, with its features, its expiry and its
    packages, then which days the expiry is: a removed runtime's scope is the runtimes
    module's, so storage restore refuses it."""
    make = [f"toft runtimes create {row.name}", *(f"--features {word(f)}" for f in row.features)]
    expiry = _expiry_days(row, now)
    if expiry is not None:
        make.append(f"--expires-after {expiry[0]}")
    said = " ".join(make)
    if row.packages:
        said += f"; then toft runtimes install {row.name} "
        said += " ".join(f"--package {quoted(p)}" for p in row.packages)
    if expiry is not None:
        said += f" (--expires-after {expiry[0]}: {expiry[1]})"
    return said


def _expiry_days(row: RuntimeRow, now: datetime) -> tuple[int, str] | None:
    """The days runtime `row` expires after, and which days they are. Its expiry counts from
    its build, so the days it was made with are the gap between the two; a row that keeps no
    build time gives the days it had left, rounded up. None: no expiry, or none left."""
    if row.expires_at is None:
        return None
    ends = aware(row.expires_at)
    if row.built_at is not None:
        made = ends - aware(row.built_at)
        if made > timedelta(0) and made % timedelta(days=1) == timedelta(0):
            return made.days, "the days it was made with"
    left = math.ceil((ends - now) / timedelta(days=1))
    return (left, "the days it had left, rounded up") if left > 0 else None


def _default_only(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "DEFAULT_RESET_ONLY",
        f"runtime {name} is the default runtime, which calls use when no other fits: it can "
        "only be reset",
        f"Rebuild it from its runtime.toml: toft runtimes reset {name}; drop features from it: "
        f"toft runtimes uninstall {name} FEATURE",
    )


class GcRules:
    """Which runtimes gc removes, and why (`runtimes doctor` names them before it does).
    Mixed into a runtimes handler: it reads the module's config and asks artifacts."""

    config: RuntimesConfig
    context: HandlerContext

    def why(self, row: RuntimeRow, now: datetime) -> str | None:
        """Why gc removes runtime `row`, or None: it stays. Raises when that can't be told, as the
        pipelines can't be read (`orphaned`, `named`)."""
        if row.name == self.config.default:
            return None  # rebuilt when it expires, never removed (nor marked: remove refuses it)
        if row.last_error_code == REMOVING:  # someone asked for it: finished as remove would
            return "a remove that did not finish"
        if row.made_by == "pipeline" and not is_draft(row.made_for):
            return self.orphaned(row)  # rebuilt when it expires, as long as its pipeline is
        draft = is_draft(row.made_for)  # one's own as well: nothing says when it is gone
        if expired(row, now) and not draft:
            if row.made_by == "manual" and row.name in self.named():
                return None  # rebuilt when it expires, as long as a pipeline runs in it
            return f"expired ({row.expires_at})" if row.expires_at else "expired"
        if draft or (row.made_by == "auto" and row.name.startswith(AUTO)):
            last = row.last_used_at or row.built_at or row.created_at
            days = (now - aware(last)).days
            keep = self.config.keep_unused_days
            if days >= keep:
                return f"unused for {days} days (keep_unused_days {keep})"
        return None

    def named(self) -> frozenset[str]:
        """The runtimes that this level's pipelines name now, in the documents their runs take:
        asked each time, as a session keeps its handler, and one may be saved meanwhile. Raises
        when one can't be read: it may name any."""
        listed = self.context.dispatch("pipeline.list", check=False, inputs=False)
        if not listed.ok:
            if listed.errors[0].code == "UNKNOWN_OPERATION":  # this toft has no pipelines
                return frozenset()
            listed.raise_for_error()
        own = (p["name"] for p in listed.report["pipelines"] if personal_part(p["name"]) is None)
        named = set()
        for name in own:
            loaded = self.context.dispatch("pipeline.load", check=False, name=name)
            if loaded.ok:
                named.add(loaded.report["document"].get("runtime"))
            elif loaded.errors[0].code != "PIPELINE_NOT_FOUND":  # removed since it was listed
                loaded.raise_for_error()
        return frozenset(named - {None})

    def orphaned(self, row: RuntimeRow) -> str | None:
        """Why a pipeline's runtime goes: its pipeline (`made_for`, `pipeline:ID`) is no
        artifact any more. It stays while the pipeline is archived (it can be restored), and when
        it was renamed. A lookup that fails otherwise raises: gc can't tell, so the caller keeps
        it with a warning."""
        pipeline = (row.made_for or "").partition(":")[2]
        got = self.context.dispatch("artifacts.get", check=False, id=pipeline)
        if got.ok:
            return None
        if got.errors[0].code != "ARTIFACT_NOT_FOUND":
            got.raise_for_error()
        return "its pipeline is gone"


class Gc(GcRules, Removing):
    """Remove expired, unused and orphaned runtimes, and the wheels no runtime uses.

    Expired: not default, a pipeline's own or one a pipeline names, which are rebuilt. Unused:
    auto-* runtimes, and those of pipelines that were never saved, unused for keep_unused_days.
    Orphaned: the runtimes of pipelines that are gone. It also finishes a remove that stopped.
    Wheels: once their last fetch is keep_unused_days old. A busy runtime is skipped, with a
    warning."""

    name = "runtimes.gc"
    asks_first = (
        "The runtimes that are expired, unused or orphaned are removed, and the wheels none "
        "uses. A dry run lists them."
    )
    deletes_for_good = ("items",)
    params_cls = GcParams
    history_keys = ("dry_run", "removed", "bytes")
    tables = {
        "items": {"kind": str, "name": str, "reason": str, "bytes": int},
        "kept": {"kind": str, "name": str, "reason": str, "bytes": int},
        "lock_folders_kept": {"name": str, "reason": str},
    }

    def run(self, cat: RuntimeCatalog, p: GcParams) -> Outcome:
        now = ages.now()
        doomed, unknown = self.doomed(cat, now)
        if p.dry_run:
            items = [_item("runtime", r.name, why, self.preview(r)["bytes"]) for r, why in doomed]
            wheels, kept, left = self.wheels(dry_run=True, gone=[r.scope for r, _ in doomed])
            report = {"dry_run": True, "items": items + wheels, "kept": kept}
            warnings = (*unknown, *left)
            return self.done(report, warnings, partial=bool(warnings))
        items: list[dict[str, Any]] = []
        found: list[Issue] = list(unknown)
        skipped = bool(unknown)
        for r, why in doomed:
            try:  # looked at again under its lock: one used or rebuilt meanwhile stays
                got, more = self.remove(
                    cat, r.name, unless=lambda seen: self.why(seen, now) is None
                )
            except HandlerError as exc:  # a busy one first of all: gc goes on
                if exc.code == "RUNTIME_NOT_FOUND":  # another remove did it meanwhile
                    continue
                skipped = True
                message = f"runtime {r.name} was not removed ({why}): {exc.message}"
                found.append(Issue(exc.code, message, exc.hint))
                continue
            if got:
                items.append(_item("runtime", r.name, why, got["bytes"]))
                found += more
        wheels, kept, left = self.wheels(dry_run=False, gone=[])
        report: dict[str, Any] = {"dry_run": False, "items": items + wheels, "kept": kept}
        report["lock_folders_kept"] = self.drop_leftovers(cat)
        if items:
            report["note"] = f"the runtimes' files are in the tenant's trash: {GC_NOTE}"
        return self.done(report, (*found, *left), partial=skipped or bool(left))

    @staticmethod
    def done(report: dict[str, Any], warnings: Sequence[Issue], *, partial: bool) -> Outcome:
        report["bytes"] = sum(i["bytes"] for i in report["items"])
        if not report["dry_run"]:
            report["removed"] = len(report["items"])
        status = Status.PARTIAL if partial else Status.SUCCESS
        return Outcome(status, report=report, warnings=tuple(warnings))

    def doomed(
        self, cat: RuntimeCatalog, now: datetime
    ) -> tuple[list[tuple[RuntimeRow, str]], list[Issue]]:
        """The runtimes gc removes, each with why, and a warning for each it can't judge (its
        pipeline could not be looked up): those stay."""
        found, unknown = [], []
        for r in cat.all():
            try:
                why = self.why(r, now)
            except HandlerError as exc:
                what = "its pipeline is gone" if r.made_by == "pipeline" else "a pipeline names it"
                message = f"runtime {r.name} is kept: whether {what} is unknown ({exc.message})"
                unknown.append(Issue(exc.code, message, exc.hint))
                continue
            if why is not None:
                found.append((r, why))
        return found, unknown

    def wheels(
        self, *, dry_run: bool, gone: list[str]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], tuple[Issue, ...]]:
        """The store's wheels no runtime uses: those whose last fetch is keep_unused_days old
        (deleted, unless a dry run), those kept as they were fetched since, each with why,
        and the warnings."""
        try:
            got = self.context.dispatch(
                "storage.env_gc_store",
                dry_run=dry_run,
                gone=tuple(gone),
                keep_days=self.config.keep_unused_days,
            )
        except HandlerError as exc:
            if exc.code == "STORE_NOT_FOUND":  # no runtime was ever made
                return [], [], ()
            issue = Issue(exc.code, f"the package store was not cleaned: {exc.message}", exc.hint)
            return [], [], (issue,)

        def said(key: str) -> list[dict[str, Any]]:
            return [_item("wheel", w["wheel"], w["reason"], w["bytes"]) for w in got.report[key]]

        return said("wheels"), said("kept"), tuple(got.warnings)

    def drop_leftovers(self, cat: RuntimeCatalog) -> list[dict[str, str]]:
        """Delete the lock folders of runtimes that are gone (a remove left one someone
        held); those that stay, each with why (the next gc tries again)."""
        kept = []
        for where in locks.folders(self.tenant):
            if cat.get(where.name) is None and (why := locks.remove(where)) is not None:
                kept.append({"name": where.name, "reason": why})
        return kept


def _item(kind: str, name: str, reason: str, size: int) -> dict[str, Any]:
    return {"kind": kind, "name": name, "reason": reason, "bytes": size}


HANDLERS = (PluginTests, Remove, Gc)
