"""Making a runtime ready for a call (the design, "Choosing a runtime", and "Settled when it
was built (Task 15a)"). `ensure_runtime` is what the executor calls before it runs a ticket:

1. It chooses the runtime: the plan's own (`Plan.runtime`, from `planner.use_runtime`), else
   one that has every feature (`select.select`), else `default`.
2. It takes that runtime's change lock, so no other process changes it meanwhile, and looks
   at it again under the lock: a second call that waited for the first one's build finds it
   built and changes nothing. A ready runtime's drift test (`storage.env_status`) runs
   before the lock, so calls that find nothing to change never queue on it just to look;
   under the lock it runs again only when it found drift or the runtime changed meanwhile.
3. It makes the runtime what the call needs, each step one change through storage
   (`RuntimeChanges.change`), with a line on stderr saying what and why:
   - a missing runtime is created (`default` with nothing but toft, `auto-*` with the
     features `default` can't take, a pipeline's own for its pipeline);
   - one left `building` by a process that died, `broken` by a failed change, or past its
     expiry is rebuilt (`env_reset`), and so is one built from another checkout; one whose
     first build storage refused before changing anything is built again (`env_add`); one a
     remove left marked (`REMOVING`) is refused (RUNTIME_BEING_REMOVED), never rebuilt;
   - one built for another toft version, whose plugins' `pyproject.toml` changed, or whose
     venv is missing, is synced (`env_sync`);
   - what it lacks is installed (`env_add`), after a rebuild too: a runtime whose create
     storage refused has no definition, so its rebuild holds toft alone. When uv can't
     install that next to what `default` holds (ENV_CONFLICT), the features get a runtime
     of their own, `auto-<hash>`; PACKAGES_UNAVAILABLE never makes one;
   - last, a pipeline's own loses what its latest revision no longer needs (`env_remove`), when
     that is what runs (`Plan.exact`). The run needs none of it, so it waits for nobody (`tidy`):
     only a runtime nobody else uses then loses it, and a removal that fails is a warning.
   What a pipeline's own holds beyond the call's features is never what refuses the call: when
   the runtime can't be rebuilt, synced or filled with it (its plugin is gone, a clash), it goes
   first, whichever revision runs.
   Each change first waits for the calls using the runtime to end, saying so on stderr.
   A pipeline's own runtime is found by the pipeline it was made for, whatever it is called,
   so a rename keeps it, and the catalog takes no second one for it; a name that another runtime
   has gets a number (`_dedicated`).
   With `auto_install` off nothing is installed into `default` (a `default` the call makes
   holds toft alone), with `auto_create` off no `default` or `auto-*` runtime is made: the
   call fails with FEATURE_MISSING and the command that would. A pipeline's own runtime is
   made and filled either way.
4. It turns the change lock into a use lock (no change can slip in between) and returns the
   runtime with it, in `Ready`. The call keeps the lock while it runs, or hands it to the
   cursor it opens; releasing it lets changes in again."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.checkout import split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import fetch_hint, toft_version
from toft.core.shell import word
from toft.dispatch import HandlerContext
from toft.dispatch.ahead import TWO_PIPELINES, clash_of, refuse_conflict
from toft.runtimes import locks
from toft.runtimes.catalog import MadeBy, RuntimeCatalog, RuntimeRow
from toft.runtimes.common import (
    REMOVING,
    install_command,
    not_being_removed,
    not_found,
    progress,
    timestamp,
)
from toft.runtimes.handlers import REFUSED_FIRST, RuntimeChanges, of_pipeline, runtime_row
from toft.runtimes.locks import ChangeLock, UseLock
from toft.runtimes.names import check_name, free_name
from toft.runtimes.select import auto_name, expired, features_of, fits, lacking, select, units

# selected: chosen as it is, only kept up to date; named: the plan's runtime, which must
# have every feature; default, auto and dedicated (a pipeline's own) are made and filled
Kind = Literal["selected", "named", "default", "auto", "dedicated"]

# what storage refuses a rebuild or a sync with for one of the features it installs, before it
# changes anything: without that feature it may be done
WITH_ALL = frozenset({"ENV_CONFLICT", "FEATURE_UNKNOWN", "PACKAGES_UNAVAILABLE"})
# what the catalog says when the pipeline has a runtime by now: as one is made, or taken over
TAKEN = frozenset({"RUNTIME_EXISTS", "CATALOG_DUPLICATE"})


@dataclass(frozen=True)
class Ready:
    """The runtime a call runs in, held for it: `lock` is the use lock the call (or the cursor
    it opens) keeps until it ends; release it once (`lock.release()`). `installed` is what
    was installed for the call, `removed` what its pipeline no longer needs, and `warnings` what
    the changes on the way warned."""

    row: RuntimeRow
    lock: UseLock
    installed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    warnings: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class _Rules:
    """What a call may do to a runtime of one kind: the one place that says so.

    `create`: whether a call that finds none makes it (always, never, or only with that
    config flag on); `install`: the same for installing what it lacks; `toft_only`: a new one
    is built with toft alone (else with the call's features, in one build); `made_by`: what
    its row says made it; `recheck`: it was chosen for what it had, so a change since makes
    the call go to `default`; `gives_way`: ENV_CONFLICT sends the call to an `auto-*`
    runtime instead of failing it."""

    create: Literal["always", "never", "auto_create"]
    install: Literal["always", "never", "auto_install"]
    toft_only: bool = False
    made_by: MadeBy = "auto"
    recheck: bool = False
    gives_way: bool = False


RULES: dict[Kind, _Rules] = {
    # the plan's own runtime, by name: the call never makes or fills it
    "named": _Rules(create="never", install="never"),
    # chosen for having every feature: it lacks nothing
    "selected": _Rules(create="auto_create", install="always", recheck=True),
    "default": _Rules(create="auto_create", install="auto_install", toft_only=True, gives_way=True),
    # made for the features default can't take, and for nothing else
    "auto": _Rules(create="auto_create", install="always"),
    # a pipeline's own: made and filled for it whatever the config says
    "dedicated": _Rules(create="always", install="always", made_by="pipeline"),
}


@dataclass(frozen=True)
class _Asked:
    """The runtime a plan asks for (`Plan.runtime`; None: any that fits). A pipeline's own is the
    one `made_for` it, called `name` unless another runtime is, or else the one of `takes_over`,
    its draft. `exact`: it is to hold what the call needs, and nothing else."""

    name: str | None = None
    made_for: str | None = None
    takes_over: str | None = None
    exact: bool = False


@dataclass(frozen=True)
class _Target:
    name: str
    kind: Kind
    why: str = ""  # what it is made for: "creating it <why>"
    asked: _Asked = _Asked()

    @property
    def rules(self) -> _Rules:
        return RULES[self.kind]


@dataclass(frozen=True)
class Foreseen:
    """What `ensure_runtime` would do for a call, worked out without doing it (`runtimes
    explain`): the runtime; `create`, why it would be made ("" when it exists), with
    `create_with`; a rebuild, sync or build `first`, as (verb, why); what it would `install` then;
    what it would `remove`, once nobody else uses the runtime, or with `apart` before it installs
    anything, as the two can't stand side by side; the `auto-*` runtime an ENV_CONFLICT would make
    instead (`conflict`); and the error the call would stop with (`refused`; then the rest says how
    far it would get)."""

    runtime: str
    create: str = ""
    create_with: tuple[str, ...] = ()
    first: tuple[str, str] | None = None
    install: tuple[str, ...] = ()
    remove: tuple[str, ...] = ()
    apart: bool = False
    conflict: str | None = None
    refused: HandlerError | None = None


def ensure_runtime(
    context: HandlerContext,
    features: Iterable[str],
    *,
    runtime: str | None = None,
    made_for: str | None = None,
    takes_over: str | None = None,
    exact: bool = False,
    waits: bool = False,
) -> Ready:
    """Make a runtime ready for a call that needs `features`, and hold it for the call.
    `runtime` and `made_for` are the plan's own runtime (`Plan.runtime`, `Plan.made_for`):
    with `made_for` it is made and filled for the plan (or taken over from `takes_over`), and
    with `exact` (`Plan.exact`) loses what the plan does not need, if nobody else uses it now;
    with `waits` once nobody does (RUNTIME_BUSY after `busy_wait_s`). Without `made_for` it must
    have every feature. `context` is the runtimes module's (the executor's): every change is its
    child run."""
    asked = _Asked(runtime, made_for, takes_over, exact)
    return _Ensure(context, features, waits=waits).run(asked)


def foresee(
    context: HandlerContext,
    features: Iterable[str],
    *,
    runtime: str | None = None,
    made_for: str | None = None,
    takes_over: str | None = None,
    exact: bool = False,
) -> Foreseen:
    """What `ensure_runtime` would do with the same arguments, by the same rules, doing none
    of it: nothing is made (not the catalog either), changed, marked (not an expiry, not a lost
    build) or locked. It reads the catalog, and the chosen runtime's `storage.env_status` when it
    would check it for drift. An archived tenant refuses whatever would be done."""
    return _Ensure(context, features).foresee(_Asked(runtime, made_for, takes_over, exact))


@dataclass(frozen=True)
class _Look:
    """A drift test that found none, made before the change lock, and the runtime's row as
    it was then: it stands under the lock while the row is the same."""

    key: tuple[Any, ...]
    status: Mapping[str, Any]


def _key(row: RuntimeRow) -> tuple[Any, ...]:
    """What a change of the runtime changes in its row (not `last_used_at`: every call sets
    it, so another call running in it would void the look)."""
    return (row.scope, row.status, row.built_at, row.toft_version, row.features, row.packages)


class _Ensure(RuntimeChanges):
    def __init__(
        self, context: HandlerContext, features: Iterable[str], *, waits: bool = False
    ) -> None:
        self.context = context
        self.waits = waits
        self.needed = features_of(units(features))  # INVALID_PARAMS for a malformed one
        self.warnings: list[Issue] = []
        self.removed: list[str] = []
        self.looked: _Look | None = None

    def run(self, asked: _Asked) -> Ready:
        now = datetime.now(UTC)
        with RuntimeCatalog.for_tenant(self.context.tenant) as cat:  # type: ignore[arg-type]
            for row in cat.all():  # past its expiry: never chosen again until rebuilt
                if row.status == "ready" and row.expires_at and expired(row, now):
                    cat.mark_expired(row.name, row.expires_at)
            target = self.first(cat.all(), asked, now)
            # a chosen runtime that changed meanwhile, then a conflict: twice at most; and a
            # pipeline's own as often as another process takes the name it is about to have, or
            # makes the pipeline's own under another
            while True:
                got = self.attempt(cat, target, now)
                if isinstance(got, Ready):
                    return got
                target = got

    def foresee(self, asked: _Asked) -> Foreseen:
        now = datetime.now(UTC)
        there = RuntimeCatalog.existing(self.context.tenant)  # type: ignore[arg-type]
        rows: list[RuntimeRow] = []
        if there is not None:
            with there as cat:
                rows = cat.all()
        target: _Target | None = None
        try:
            target = self.first(rows, asked, now)
            seen = self.foreseen(rows, target, now)
        except HandlerError as exc:
            name = target.name if target is not None else asked.name or self.config.default
            return Foreseen(name, refused=exc)
        return dataclasses.replace(seen, refused=self.refused_in_archived(seen))

    def refused_in_archived(self, seen: Foreseen) -> HandlerError | None:
        """Why an archived tenant stops the call: it has no runtime that is ready for it."""
        tenant = self.context.tenant
        if tenant is None or not tenant.archived:
            return None
        if seen.create:
            what, so = "there is no runtime for it yet", "none can be made"
        elif seen.first is not None:
            verb = {"rebuild": "rebuilt", "sync": "synced", "build": "built"}[seen.first[0]]
            what = f"runtime {seen.runtime} has to be {verb} first"
            so = "nothing in it can be changed"
        elif seen.install:
            what = f"runtime {seen.runtime} lacks {', '.join(seen.install)}"
            so = "nothing can be installed"
        else:
            return None
        return HandlerError(
            ErrorCategory.PERMISSION,
            "TENANT_ARCHIVED",
            f"{what}, and tenant {tenant.name!r} is archived: {so}",
            f"toft tenant unarchive {tenant.name}",
        )

    def foreseen(self, rows: Sequence[RuntimeRow], target: _Target, now: datetime) -> Foreseen:
        """`attempt` and `prepare` for `target`, as far as a call would get, read only; an
        error the call would stop with is raised."""
        conflict = auto_name(self.needed) if target.rules.gives_way else None
        row = next((row for row in rows if row.name == target.name), None)
        if row is None:
            rules = target.rules
            if rules.create == "never":
                raise not_found([row.name for row in rows], target.name)
            if rules.create == "auto_create" and not self.config.auto_create:
                raise _missing(target, self.needed, exists=False, flag="auto_create")
            made_with = () if rules.toft_only else self.needed
            todo = lacking(self.needed, made_with)
            self.may_install(target, todo)
            return Foreseen(
                target.name,
                create=target.why,
                create_with=made_with,
                install=todo,
                conflict=conflict if todo else None,
            )
        self.usable(target, row)
        todo = lacking(self.needed, row.features)
        self.may_install(target, todo)
        step: tuple[str, str] | None = None
        if row.status == "building":  # its builder may still run: the call waits for it
            step = ("rebuild", "a change of it stopped part-way (or runs: the call waits)")
        elif (renew := self.renewal(row, now)) != ("", ""):
            step = ("rebuild", renew[0]) if renew[0] else ("sync", renew[1])
        elif row.status == "broken":  # a first build storage refused: built again
            step = ("build", f"its first build was refused ({row.last_error_code})")
        extra = _beyond(row.features, self.needed) if target.kind == "dedicated" else ()
        apart = self.at_odds(target, row)
        return Foreseen(
            target.name,
            first=step,
            install=todo,
            remove=extra if target.asked.exact or apart else (),
            apart=apart,
            conflict=conflict if todo else None,
        )

    def first(self, rows: Sequence[RuntimeRow], asked: _Asked, now: datetime) -> _Target:
        if asked.name is not None:
            check_name(asked.name)
            if asked.made_for is None:
                return _Target(asked.name, "named")
            refuse_conflict(self.needed)
            return _dedicated(rows, asked)
        default = self.config.default
        chosen = select(frozenset(self.needed), rows, default=default, now=now)
        return self.default() if chosen == default else _Target(chosen, "selected")

    def default(self) -> _Target:
        return _Target(self.config.default, "default", why="with toft only (first runtime call)")

    def auto(self, conflicted: str) -> _Target:
        said = ", ".join(self.needed)
        why = f"for {said}, which runtime {conflicted} can't take (ENV_CONFLICT)"
        return _Target(auto_name(self.needed), "auto", why=why)

    def attempt(self, cat: RuntimeCatalog, target: _Target, now: datetime) -> Ready | _Target:
        """Make `target` ready under its change lock and hold it, or say which runtime to
        try instead: a selected one that changed since it was chosen gives way to
        `default`, `default` that can't take the features (ENV_CONFLICT) to `auto-*`, and a
        pipeline's own whose name another runtime got meanwhile to the next name, or to the one
        that another run of the pipeline made meanwhile.
        One a remove left marked (REMOVING) is refused, before the lock and under it: only
        remove (or gc) finishes it."""
        before = cat.get(target.name)
        if target.rules.create == "never" and before is None:
            # before its lock: a typo leaves no lock folder
            raise not_found(cat.names(), target.name)
        if before is not None and not target.rules.recheck:
            self.usable(target, before)  # before its lock, which a running remove holds
        self.look(cat, target.name, now)
        gate = self.change_lock(target.name)
        try:
            row = cat.get(target.name)
            if target.rules.recheck and not (
                row is not None and fits(row, units(self.needed), now, toft_version())
            ):
                gate.release()
                return self.default()  # it changed since it was chosen (a remove marked it)
            if target.kind == "dedicated":
                again = _dedicated(cat.all(), target.asked)
                if again.name != target.name:
                    gate.release()
                    return again
                if row is not None and row.made_for != target.asked.made_for:  # its draft's
                    cat.update(row.name, made_for=target.asked.made_for)
                    row = runtime_row(cat, row.name)
            if row is not None:
                self.usable(target, row)
            installed = self.prepare(cat, target, row, gate, now)
            use = gate.downgrade()
        except HandlerError as exc:
            gate.release()
            if exc.code == "ENV_CONFLICT" and target.rules.gives_way:
                return self.auto(target.name)
            if exc.code in TAKEN and target.kind == "dedicated":  # another run made it meanwhile
                if cat.get(target.name) is None:
                    locks.remove(gate.where)  # one that is held stays for gc
                return _dedicated(cat.all(), target.asked)
            if exc.code == "ENV_CONFLICT" and target.kind == "dedicated":
                exc.hint = TWO_PIPELINES  # storage's is for a runtime made by hand
            raise
        except BaseException:
            gate.release()
            raise
        try:
            cat.update(target.name, last_used_at=timestamp())
            row = runtime_row(cat, target.name)
            return Ready(row, use, installed, tuple(self.removed), tuple(self.warnings))
        except BaseException:
            use.release()
            raise

    def prepare(
        self,
        cat: RuntimeCatalog,
        target: _Target,
        row: RuntimeRow | None,
        gate: ChangeLock,
        now: datetime,
    ) -> tuple[str, ...]:
        """Create, rebuild or sync the runtime as it needs, then install what it lacks.
        Returns what was installed."""
        made_with: tuple[str, ...] = ()
        if row is None:
            rules = target.rules
            if rules.create == "never":
                raise not_found(cat.names(), target.name)
            if rules.create == "auto_create" and not self.config.auto_create:
                raise _missing(target, self.needed, exists=False, flag="auto_create")
            progress(target.name, f"creating it {target.why}")
            # default starts with toft alone (the design); the others are made for these
            # features, in one build: a clash among them leaves it broken and never built,
            # and the next such call tries that build again (`renewal`)
            made_with = () if rules.toft_only else self.needed
            try:
                changed, taken = self.make(
                    cat,
                    target.name,
                    lock=gate,
                    made_by=rules.made_by,
                    pipeline=target.asked.made_for,
                    features=made_with,
                    days=self.expiry_days(None),
                )
            except HandlerError as exc:
                if exc.code != "PACKAGES_UNAVAILABLE" or made_with:
                    raise
                # the store lacks toft itself: download what the call needs too, so the
                # install that follows the build works offline as well
                raise HandlerError(
                    exc.category, exc.code, exc.message, fetch_hint(self.needed)
                ) from None
            self.warnings += [*taken, *changed.warnings]
            row = changed.row
        else:
            self.may_install(target, lacking(self.needed, row.features))
            row = self.made_whole(cat, target, row, gate, now)
        installed = self.fill(cat, target, row, gate)
        self.tidy(cat, target, gate, now)
        return (*made_with, *installed)

    def made_whole(
        self,
        cat: RuntimeCatalog,
        target: _Target,
        row: RuntimeRow,
        gate: ChangeLock,
        now: datetime,
    ) -> RuntimeRow:
        """`renew` the runtime, and give its row then. When it can't be, for what a feature asks
        (WITH_ALL), and a pipeline's own holds some that this run does not need, those go first."""
        try:
            self.renew(cat, row, gate, now)
            return runtime_row(cat, row.name)
        except HandlerError as exc:
            row = runtime_row(cat, row.name)  # one left building is marked broken now
            extra = self.extra(target, row) if exc.code in WITH_ALL else ()
            if not extra:
                raise
            why = f"this run does not need: that may be what stops it ({exc.code})"
        row = self.take_away(cat, row, extra, gate, why)
        self.renew(cat, row, gate, now)  # nothing, when taking them away made it whole
        return runtime_row(cat, row.name)

    def fill(
        self, cat: RuntimeCatalog, target: _Target, row: RuntimeRow, gate: ChangeLock
    ) -> tuple[str, ...]:
        """Install what the runtime lacks. What a pipeline's own holds for another of its
        revisions gives way when it can't stand beside this one's: at once when the checkout says
        so, else when uv does (ENV_CONFLICT)."""
        if not self.at_odds(target, row):
            try:
                return self.install(cat, target, row, gate)
            except HandlerError as exc:
                if exc.code != "ENV_CONFLICT" or not self.extra(target, row):
                    raise
        extra = self.extra(target, row)
        row = self.take_away(cat, row, extra, gate, "this run can't have beside its own")
        return self.install(cat, target, row, gate)

    def at_odds(self, target: _Target, row: RuntimeRow) -> bool:
        """Whether a pipeline's own runtime holds something that the checkout declares can't stand
        beside what it lacks for this run (whose own features never clash: `first`)."""
        if target.kind != "dedicated" or not lacking(self.needed, row.features):
            return False
        return bool(clash_of((*self.needed, *row.features)))

    def extra(self, target: _Target, row: RuntimeRow) -> tuple[str, ...]:
        """What a pipeline's own runtime holds that this run does not need."""
        return _beyond(self.holds(row), self.needed) if target.kind == "dedicated" else ()

    def tidy(self, cat: RuntimeCatalog, target: _Target, gate: ChangeLock, now: datetime) -> None:
        """Take away what the pipeline's latest revision no longer needs, when that is what runs.
        The runtime has all this run needs by now, so nothing here is worth a wait (but for `waits`)
        or a refusal: while someone else uses the runtime it stays as it is, for the next run, and
        a removal that fails is a warning. One that left the runtime broken is mended for this run,
        which is refused only if that can't be done."""
        row = runtime_row(cat, target.name)
        extra = _beyond(row.features, self.needed) if target.asked.exact else ()
        if not extra:
            return
        if self.waits:
            gate.drain()
        elif not gate.free():
            return
        try:
            self.take_away(cat, row, extra, gate, "its pipeline no longer needs")
        except HandlerError as exc:
            self.warnings.append(
                Issue(
                    "FEATURES_NOT_REMOVED",
                    f"runtime {row.name} still holds {', '.join(extra)}, which its pipeline no "
                    f"longer needs: taking {'it' if len(extra) == 1 else 'them'} away failed "
                    f"({exc.code}: {exc.message})",
                    "The run has all it needs, and the pipeline's next run tries again. "
                    f"{exc.hint or ''}".strip(),
                )
            )
            self.renew(cat, runtime_row(cat, row.name), gate, now)

    def install(
        self, cat: RuntimeCatalog, target: _Target, row: RuntimeRow, gate: ChangeLock
    ) -> tuple[str, ...]:
        """Install what the runtime lacks (`env_add`), or build it again when storage refused
        its first build. Returns what was installed."""
        todo = lacking(self.needed, row.features)
        self.may_install(target, todo)
        if todo or row.status == "broken":  # broken still: a first build storage refused
            gate.drain()  # said only once the runtime can be changed
            if todo:
                progress(target.name, f"installing {', '.join(todo)} (first use)")
            else:
                why = f"its first build was refused ({row.last_error_code})"
                progress(target.name, f"building it, as {why}")
            changed = self.change(
                cat,
                row,
                "storage.env_add",
                lock=gate,
                features=list(todo),
                packages=[],
                expires_after_days=None,
            )
            self.warnings += changed.warnings
        return todo

    def take_away(
        self,
        cat: RuntimeCatalog,
        row: RuntimeRow,
        features: tuple[str, ...],
        gate: ChangeLock,
        why: str,
    ) -> RuntimeRow:
        """Remove `features` from a pipeline's own runtime, and give its row then. One that is not
        whole (a change of it failed, or stopped part-way) is no more so for it: it stays broken
        until it is rebuilt."""
        gate.drain()  # said only once the runtime can be changed
        progress(row.name, f"removing {', '.join(features)}, which {why}")
        whole = row.status not in ("broken", "building")
        changed = self.change(
            cat,
            row,
            "storage.env_remove",
            lock=gate,
            whole=whole,
            features=list(features),
            packages=[],
        )
        self.warnings += changed.warnings
        self.removed += features
        return changed.row

    def usable(self, target: _Target, row: RuntimeRow) -> None:
        """Refuse a runtime that is being removed, and a pipeline's own to a call that only
        names it."""
        not_being_removed(row)
        if target.kind == "named" and row.made_by == "pipeline":
            raise of_pipeline(row, "it can't be named for another call")

    def may_install(self, target: _Target, todo: tuple[str, ...]) -> None:
        """FEATURE_MISSING when the call may not install `todo` itself: into the plan's named
        runtime, or into `default` with auto_install off. `auto-*` and pipeline runtimes are
        made for their features and get them either way; a selected one lacks nothing."""
        if not todo:
            return
        rules = target.rules
        if rules.install == "never":
            raise _missing(target, todo, exists=True, flag=None)
        if rules.install == "auto_install" and not self.config.auto_install:
            raise _missing(target, todo, exists=True, flag="auto_install")

    def renew(self, cat: RuntimeCatalog, row: RuntimeRow, gate: ChangeLock, now: datetime) -> None:
        """Rebuild (`env_reset`) or sync (`env_sync`) the runtime when it needs it."""
        rebuild, sync = self.needs(cat, row, now)
        if not (rebuild or sync):
            return
        gate.drain()  # said only once the runtime can be changed
        if rebuild:
            progress(row.name, f"rebuilding it, as {rebuild}")
            done = self.change(cat, row, "storage.env_reset", lock=gate, dry_run=False)
        else:
            progress(row.name, f"syncing it, as {sync}")
            done = self.change(cat, row, "storage.env_sync", lock=gate)
        self.warnings += done.warnings

    def look(self, cat: RuntimeCatalog, name: str, now: datetime) -> None:
        """Check a ready runtime for drift before its change lock. Only a look that finds no
        drift is kept: drift is looked at again under the lock (another call may have synced
        it meanwhile), and a failed look leaves the check to the lock's."""
        self.looked = None
        row = cat.get(name)
        if row is None or row.status != "ready" or expired(row, now):
            return
        status = self.context.dispatch("storage.env_status", check=False, scope=row.scope)
        if status.ok and status.report["built"] and not status.report["stale"]:
            self.looked = _Look(_key(row), status.report)

    def status(self, row: RuntimeRow) -> Mapping[str, Any]:
        """The runtime's env_status: the look before the lock while the row is the same,
        else a fresh one."""
        if self.looked is not None and self.looked.key == _key(row):
            return self.looked.status
        return self.context.dispatch("storage.env_status", scope=row.scope).report

    def holds(self, row: RuntimeRow) -> tuple[str, ...]:
        """The features the runtime's own files say it has. A row says what they were before a
        change that was killed."""
        if self.looked is not None and self.looked.key == _key(row):
            return tuple(self.looked.status["features"])
        return self.held(row).features

    def needs(self, cat: RuntimeCatalog, row: RuntimeRow, now: datetime) -> tuple[str, str]:
        """Why the runtime must be rebuilt, else why it must be synced ("" for neither).
        Under the change lock, a row still `building` has lost its builder (its process
        died): it is marked broken (INTERRUPTED) here, then rebuilt."""
        if row.status == "building":
            cat.update(row.name, status="broken", last_error_code="INTERRUPTED")
            return "an earlier change of it was interrupted", ""
        return self.renewal(row, now)

    def renewal(self, row: RuntimeRow, now: datetime) -> tuple[str, str]:
        """`needs` for a runtime that is not `building` (it reads env_status). A broken one
        that was never built, whose build storage refused before it changed anything
        (REFUSED_FIRST), is not rebuilt: `prepare` runs that build again."""
        refused = row.last_error_code in REFUSED_FIRST
        if row.status == "broken" and row.built_at is None and refused:
            return "", ""
        if row.status == "broken":
            return f"its last change failed ({row.last_error_code or 'UNEXPECTED_ERROR'})", ""
        if expired(row, now):
            return "it expired" + (f" on {row.expires_at[:10]}" if row.expires_at else ""), ""
        return behind(row, self.status(row))


def _dedicated(rows: Sequence[RuntimeRow], asked: _Asked) -> _Target:
    """A pipeline's own runtime: the one made for it, whatever it is called (a pipeline that was
    renamed keeps it); else the one it takes over, in which its draft was tried before it was saved
    (not one that is being removed: that is finished, and stops no run); else a new one, called as
    `asked`, with a number when another runtime has that name."""
    assert asked.name is not None and asked.made_for is not None  # `first` saw to it
    own = {row.made_for: row for row in rows if row.made_for is not None}
    row = own.get(asked.made_for)
    if row is None and asked.takes_over is not None:
        tried = own.get(asked.takes_over)
        row = tried if tried is not None and tried.last_error_code != REMOVING else None
    name = row.name if row is not None else free_name(asked.name, [row.name for row in rows])
    return _Target(name, "dedicated", why="for its pipeline alone", asked=asked)


def _beyond(held: Iterable[str], needed: Iterable[str]) -> tuple[str, ...]:
    """The features `held` beyond those `needed`, as `storage.env_remove` takes them: a plugin
    that is not needed at all by its name alone, which takes its extras with it."""
    kept = {plugin for plugin, _ in units(needed)}
    whole = {plugin for plugin, _ in units(held)} - kept
    extras = lacking((text for text in held if split_feature(text)[0] in kept), needed)
    return tuple(sorted((*whole, *extras)))


def behind(row: RuntimeRow, status: Mapping[str, Any]) -> tuple[str, str]:
    """Why a ready runtime, unexpired, must be rebuilt, else why it must be synced ("" for
    neither), from its row and its `storage.env_status`."""
    stale = status["stale"]
    if "source" in stale:
        return "it was built from another checkout", ""
    why = []
    if row.toft_version != (main := toft_version()):
        why.append(f"it was built for toft {row.toft_version} (main: {main})")
    files = sorted(k for k in stale if k != "source")  # plugins/<name>/pyproject.toml
    if changed := [k for k in files if stale[k]["main"] is not None]:
        why.append(f"{', '.join(changed)} changed")
    if gone := [k.rpartition("/")[0] for k in files if stale[k]["main"] is None]:
        why.append(f"{', '.join(gone)} is gone from the checkout, so it is left out from then on")
    if not status["built"]:
        why.append("its venv is missing")
    return "", "; ".join(why)


def _missing(
    target: _Target, todo: tuple[str, ...], *, exists: bool, flag: str | None
) -> HandlerError:
    """FEATURE_MISSING, ending with the command that fixes it (the CLI parses it as is)."""
    said = ", ".join(todo)
    if exists:
        message = f"runtime {target.name} lacks {said}"
        fix = f"Install {'it' if len(todo) == 1 else 'them'}: {install_command(target.name, todo)}"
    else:
        message = f"runtime {target.name} does not exist; it would be made {target.why}"
        made = ["toft runtimes create", target.name, *(f"--features {word(f)}" for f in todo)]
        fix = f"Make it: {' '.join(made)}"
    if flag == "auto_install":
        why = "auto_install is off in the runtimes config, so a call installs nothing itself."
    elif flag == "auto_create":
        why = "auto_create is off in the runtimes config, so a call makes no runtime itself."
    else:
        why = f"The call's plan names runtime {target.name}, so nothing is installed for it."
    return HandlerError(ErrorCategory.NOT_FOUND, "FEATURE_MISSING", message, f"{why} {fix}")
