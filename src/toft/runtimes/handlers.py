"""The runtimes module's operations (the design, "The `runtimes` module (main)"): the processor
catalog, runtimes made by hand (create, install, uninstall, reset, list, show), and filling
the package store ahead of time (download).

The module never touches a runtime's folder, runs uv or starts a process: every change is one
of storage's runtime operations (`storage.env_*`), dispatched as a child run (the scope
`runtimes/<name>`, the package store `runtimes/store`). Its own record is a row in the
runtimes catalog, which it reads back from storage (`storage.env_status`) after each
change. Every change runs under the runtime's change lock (`locks`), so none runs while a
call, an open cursor or another change uses it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, cast

from toft.contracts import Issue, Status
from toft.core.checkout import feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import package_name, plain_packages, toft_version
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.core.shell import word
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandlerContext, Outcome, Request
from toft.dispatch.handler import child_result
from toft.runtimes import locks
from toft.runtimes.catalog import MadeBy, RuntimeCatalog, RuntimeRow
from toft.runtimes.common import (
    DRY_RUN_HELP,
    FEATURES_HELP,
    REMOVING,
    RUNTIME_ARG,
    Behind,
    NameParams,
    behind,
    checkout_processors,
    failure_code,
    install_command,
    is_draft,
    not_being_removed,
    not_found,
    of_pipeline,
    progress,
    summary,
    timestamp,
)
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.names import ARTIFACT_TYPE, MODULE_NAME, STORE, check_name, scope_of
from toft.runtimes.processors import normalized, taken_out_of, wanted

# What storage refuses before it changes a runtime, where it doesn't say itself whether it did (the
# report's `changed`), or what the Dispatcher refuses before storage begins: a runtime that was
# ready stays ready. Any other failure may have left it half-changed, so it is broken. The first
# build of one that failed so is run again.
REFUSED_FIRST = frozenset(
    {
        "TENANT_ARCHIVED",
        "HANDLER_INIT_FAILED",
        "ENV_CONFLICT",
        "PACKAGES_UNAVAILABLE",
        "INVALID_PARAMS",
        "FEATURE_UNKNOWN",
        "NOT_IN_RUNTIME",
        "BAD_PROCESSOR",
        "HASH_MISMATCH",
        "NOT_INSTALLED",
        "UV_TOO_OLD",
    }
)
FEATURE = {"help": FEATURES_HELP, "complete": "feature"}
JOBS_LEFT = "sessions.jobs_left"  # the jobs that go on in a runtime without their main
NOT_RUN = "a dry run: nothing was changed; run it again without --dry-run to do it"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _expiry(built_at: str | None, days: int | None) -> str | None:
    if built_at is None or not days:
        return None
    return (datetime.fromisoformat(built_at) + timedelta(days=days)).isoformat()


def _days(given: int | None, flag: str = "--expires-after") -> int | None:
    """`given` days, when it is 0 or more (0: the runtime never expires)."""
    if given is not None and given < 0:
        raise _invalid(
            f"a runtime expires 1 or more days after its build, not {given}",
            f"Give {flag} 1 or more days, or 0: it never expires.",
        )
    return given


# -- params -----------------------------------------------------------------------------------


def _plain(specs: Sequence[str]) -> tuple[str, ...]:
    # in __post_init__, before the run is recorded: a URL may hold a token
    return plain_packages(specs, flag="--package")


KIT = {"help": "Kits, e.g. fixedwidth (toft runtimes plugins --kind kit).", "complete": "kit"}
PACKAGE = {
    "help": 'Plain libraries from the index, e.g. "requests>=2.31". They mark nothing as '
    "runnable and are not pinned by the lock."
}


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    name: str = field(
        metadata={"help": "A new runtime's name (its folder is runtimes/NAME).", "positional": True}
    )
    features: tuple[str, ...] = field(default=(), metadata=FEATURE)
    expires_after: int | None = field(
        default=None,
        metadata={
            "help": "Days from its last build to its expiry (1 or more; 0: it never expires). "
            "Default: the expire_after_days config, which is no expiry."
        },
    )
    dry_run: bool = field(default=False, metadata={"help": DRY_RUN_HELP})

    def __post_init__(self) -> None:
        _days(self.expires_after)


@dataclass(frozen=True, kw_only=True)
class ChangeParams(Params):
    name: str = field(metadata=RUNTIME_ARG)
    features: tuple[str, ...] = field(default=(), metadata={**FEATURE, "positional": True})
    kit: tuple[str, ...] = field(default=(), metadata=KIT)
    package: tuple[str, ...] = field(default=(), metadata=PACKAGE)
    dry_run: bool = field(default=False, metadata={"help": DRY_RUN_HELP})

    def __post_init__(self) -> None:
        object.__setattr__(self, "package", _plain(self.package))


@dataclass(frozen=True, kw_only=True)
class UninstallParams(ChangeParams):
    features: tuple[str, ...] = field(
        default=(),
        metadata=FEATURE
        | {
            "help": "Features to take out, e.g. db[oracle] (toft runtimes show NAME lists them).",
            "positional": True,
        },
    )
    kit: tuple[str, ...] = field(
        default=(), metadata=KIT | {"help": "Kits to take out, e.g. fixedwidth."}
    )
    package: tuple[str, ...] = field(
        default=(), metadata={"help": "Plain libraries to take out, by name, e.g. requests."}
    )


@dataclass(frozen=True, kw_only=True)
class InstallParams(ChangeParams):
    expires_after: int | None = field(
        default=None,
        metadata={
            "help": "Set its expiry: days from its last build (1 or more), or 0: it never "
            "expires. Default: keep the expiry it has."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _days(self.expires_after)


@dataclass(frozen=True, kw_only=True)
class ResetParams(NameParams):
    dry_run: bool = field(default=False, metadata={"help": DRY_RUN_HELP})


@dataclass(frozen=True, kw_only=True)
class DownloadParams(Params):
    features: tuple[str, ...] = field(default=(), metadata={**FEATURE, "positional": True})
    kit: tuple[str, ...] = field(default=(), metadata=KIT)
    package: tuple[str, ...] = field(default=(), metadata=PACKAGE)

    def __post_init__(self) -> None:
        object.__setattr__(self, "package", _plain(self.package))


@dataclass(frozen=True, kw_only=True)
class ProcessorsParams(Params):
    kind: Literal["plugin", "kit"] | None = field(
        default=None, metadata={"help": "Only plugins, or only kits."}
    )
    internal: bool = field(
        default=False, metadata={"help": "Also list the plugins only tests use (echo)."}
    )


# -- the one place a runtime changes ----------------------------------------------------------


@dataclass(frozen=True)
class Changed:
    """What `change` did: the runtime's row now, the report of storage's operation, the
    warnings to pass on, and the runtime's artifact (None when it could not be registered)."""

    row: RuntimeRow
    storage_report: dict[str, Any]
    warnings: tuple[Issue, ...]
    artifact_id: str | None


@dataclass(frozen=True)
class Held:
    """What a runtime holds: its features and its plain packages."""

    features: tuple[str, ...]
    packages: tuple[str, ...]

    def lacks(self, features: Sequence[str], packages: Sequence[str]) -> list[str]:
        """Those of `features` and `packages` it does not hold: a feature by its plugin and
        extras (they merge), a package by its name (`Requests` is `requests`)."""
        have = dict(map(split_feature, self.features))
        out = []
        for text in features:
            plugin, extras = split_feature(text)
            if plugin not in have or not extras <= have[plugin]:
                out.append(feature_text(plugin, extras))
        names = {package_name(s) for s in self.packages}
        return out + [s for s in packages if package_name(s) not in names]


def runtime_row(cat: RuntimeCatalog | None, name: str) -> RuntimeRow:
    """Runtime `name`'s row; RUNTIME_NOT_FOUND with the closest name when it has none."""
    row = None if cat is None else cat.get(name)
    if row is None:
        raise not_found([] if cat is None else cat.names(), name)
    return row


class Configured:
    """The module's config, for whatever has its `context`: a handler, or the executor."""

    context: HandlerContext

    @property
    def config(self) -> RuntimesConfig:
        return cast(RuntimesConfig, self.context.config)  # the Dispatcher checked its class

    @property
    def archived(self) -> bool:
        return self.context.tenant is not None and self.context.tenant.archived


class RuntimeChanges(Configured):
    """The one place a runtime changes (`change`) and is made (`make`). It needs only
    `context`: a handler's, or the executor's (`toft.runtimes.ensure`)."""

    def change_lock(self, name: str) -> locks.ChangeLock:
        """Runtime `name`'s change lock: no other change and no new call until it is
        released. Waits up to `busy_wait_s` for another change to end, and later (`drain`)
        for the calls using it, and the jobs a session that is gone left running in it
        (RUNTIME_BUSY), saying on stderr when a wait starts."""
        where = locks.folder(cast(TenantContext, self.context.tenant), name)
        return locks.for_change(
            where,
            wait_s=self.config.busy_wait_s,
            say=lambda what: progress(name, what),
            left=lambda: self.jobs_left(name),
        )

    def in_use(self, name: str) -> bool:
        """Whether a call, a cursor or such a job uses runtime `name` now, for a look alone."""
        where = locks.folder(cast(TenantContext, self.context.tenant), name)
        return locks.in_use(where, lambda: self.jobs_left(name))

    def jobs_left(self, name: str) -> locks.Jobs:
        """The jobs that a session that is gone left running in runtime `name`."""
        return locks.Jobs(**self.context.dispatch(JOBS_LEFT, runtime=name).report)

    def change(
        self,
        cat: RuntimeCatalog,
        row: RuntimeRow,
        op: str,
        *,
        lock: locks.ChangeLock | None = None,
        artifact_id: str | None = None,
        whole: bool = True,
        **params: Any,
    ) -> Changed:
        """Run storage's runtime operation `op` on runtime `row`, then read what the
        runtime now holds (`storage.env_status`) into its row, and register its artifact
        when it has none (a create that failed before it could).

        It runs under the runtime's change lock: `lock` when the caller holds it already,
        else taken here. Calls and cursors using the runtime end first (RUNTIME_BUSY after
        `busy_wait_s`), and the row is read again under the lock. A runtime a remove marked
        (REMOVING) is refused before the lock and under it (RUNTIME_BEING_REMOVED).

        The row is `building` meanwhile. When `op` fails, however it fails (Ctrl-C too), the
        row keeps its status if storage changed nothing (its report's `changed`, or the code:
        REFUSED_FIRST), else it is `broken`; either way it records the code (`failure_code`).
        It is `ready` once `op` worked, or as broken as before when `op` does not make it
        `whole`. When `op` worked but the read-back fails, the runtime is `ready` with what `op`
        reported, and a RUNTIME_UNREAD warning says why the rest is not up to date."""
        if lock is None:
            not_being_removed(row)  # before the lock, which a running remove holds
            with self.change_lock(row.name) as taken:
                how: dict[str, Any] = {"lock": taken, "artifact_id": artifact_id, "whole": whole}
                return self.change(cat, row, op, **how, **params)
        row = not_being_removed(self.drained(cat, row.name, lock))
        cat.update(row.name, status="building")
        changed: bool | None = None
        try:
            got = self.context.dispatch(op, check=False, scope=row.scope, **params)
            changed = got.report.get("changed")
            child_result(got)  # its error raised
        except BaseException as exc:
            code = failure_code(exc)
            as_it_was = code in REFUSED_FIRST if changed is None else not changed
            kept = as_it_was and row.status != "building"
            cat.update(row.name, status=row.status if kept else "broken", last_error_code=code)
            raise
        said = dict(got.report)
        cat.update(
            row.name,
            status="ready" if whole else "broken",
            features=said.get("features", row.features),
            packages=said.get("packages", row.packages),
            toft_version=toft_version(),
            last_error_code=None if whole else row.last_error_code or "INTERRUPTED",
        )
        warnings = tuple(got.warnings) + self.read_back(cat, row)
        warnings += _lost(row, runtime_row(cat, row.name), params.get("packages", ()))
        if artifact_id is None:
            artifact_id, more = self.artifact(row.name)
            warnings += more
        return Changed(runtime_row(cat, row.name), said, warnings, artifact_id)

    def drained(self, cat: RuntimeCatalog, name: str, lock: locks.ChangeLock) -> RuntimeRow:
        """Runtime `name`'s row once no call or cursor uses it (RUNTIME_BUSY after
        `busy_wait_s`; `lock` is its change lock, which the caller holds), read again under
        the lock: another process may have changed it meanwhile."""
        lock.drain()
        return runtime_row(cat, name)

    def read_back(self, cat: RuntimeCatalog, row: RuntimeRow) -> tuple[Issue, ...]:
        try:
            now = self.context.dispatch("storage.env_status", scope=row.scope).report
        except HandlerError as exc:
            return (
                Issue(
                    "RUNTIME_UNREAD",
                    f"runtime {row.name} was changed, but reading it back failed "
                    f"({exc.code}: {exc.message}), so its build time and expiry are not up "
                    "to date",
                    exc.hint,
                ),
            )
        cat.update(
            row.name,
            features=now["features"],
            packages=now["packages"],
            built_at=now["built_at"],
            expires_at=_expiry(now["built_at"], now["expires_after_days"]),
        )
        return ()

    def artifact(self, name: str) -> tuple[str | None, tuple[Issue, ...]]:
        """The runtime's active artifact, registered now when it has none."""
        got = self.context.dispatch("artifacts.get", check=False, type=ARTIFACT_TYPE, name=name)
        if got.ok and got.report["module"] == MODULE_NAME and got.report["status"] == "active":
            return str(got.report["id"]), ()
        try:
            return self.register(name)
        except HandlerError as exc:
            missing = Issue(
                "ARTIFACT_MISSING",
                f"runtime {name} has no artifact, so @last and completion miss it: {exc.message}",
                exc.hint,
            )
            return None, (missing,)

    def register(self, name: str) -> tuple[str, tuple[Issue, ...]]:
        """Register the runtime's artifact. An active one left by a runtime whose row is gone
        (the catalog said there is none) is archived first, with a warning."""
        art = {"type": ARTIFACT_TYPE, "name": name}
        try:
            return str(self.context.dispatch("artifacts.register", **art).report["id"]), ()
        except HandlerError as exc:
            if exc.code != "ARTIFACT_EXISTS":
                raise
            old = self.context.dispatch("artifacts.get", **art).report
            if old["module"] != MODULE_NAME or old["status"] != "active":
                raise
        self.context.dispatch("artifacts.set_status", id=old["id"], status="archived")
        new = str(self.context.dispatch("artifacts.register", **art).report["id"])
        note = Issue(
            "ARTIFACT_REPLACED",
            f"the runtime artifact {old['id']} named {name!r} belonged to no runtime, so it "
            "was archived",
            f"Nothing to do; it is still there: toft artifacts get {old['id']}",
        )
        return new, (note,)

    def expiry_days(self, given: int | None) -> int | None:
        """A new runtime's expiry: `given` (0: none), else the expire_after_days config
        (0 or None: none, as on the command line)."""
        if given is not None:
            return given
        return self.config.expire_after_days or None

    def make(
        self,
        cat: RuntimeCatalog,
        name: str,
        *,
        lock: locks.ChangeLock,
        made_by: MadeBy,
        pipeline: str | None = None,
        features: Sequence[str] = (),
        days: int | None = None,
    ) -> tuple[Changed, tuple[Issue, ...]]:
        """Make runtime `name`, which has no row, under its change lock `lock`: the package
        store if it is missing, its scope, its row (`building`; a pipeline's own runtime
        names its `pipeline`), its artifact, then `env_add` with `features`. Returns the
        change and the warnings about what it took over. When it fails, the row stays,
        broken. RUNTIME_EXISTS, with nothing left of it, when `pipeline` has a runtime of another
        name by then: a second run of a pipeline that was renamed meanwhile makes one too."""
        self.make_store()
        scope = scope_of(name)
        adopted = self.make_scope(scope)
        row = RuntimeRow(
            name=name,
            scope=scope,
            status="building",
            made_by=made_by,
            made_for=pipeline,
            toft_version=toft_version(),
            created_at=timestamp(),
        )
        try:
            cat.add(row)
        except HandlerError as exc:
            if exc.code != "CATALOG_DUPLICATE":
                raise
            if cat.get(name) is None:  # its pipeline has another
                self.context.dispatch("storage.trash", scope=scope)
            raise _exists(name) from None  # made meanwhile, by another process
        try:
            # registered first, so a runtime kept broken is still found (and @last works)
            artifact_id, replaced = self.register(name)
            changed = self.change(
                cat,
                row,
                "storage.env_add",
                lock=lock,
                artifact_id=artifact_id,
                features=list(features),
                packages=[],
                expires_after_days=days,
            )
        except BaseException as exc:  # Ctrl-C too: no row is left building
            if (left := cat.get(name)) is not None and left.status == "building":
                cat.update(name, status="broken", last_error_code=failure_code(exc))
            raise
        return changed, adopted + replaced

    def make_store(self) -> bool:
        """The package store, made with the first runtime (or the first download). Whether it
        was made now."""
        seen = self.context.dispatch("storage.show", check=False, scope=STORE)
        if seen.ok:
            return False
        if not seen.errors or seen.errors[0].code != "SCOPE_NOT_FOUND":
            seen.raise_for_error()
        try:
            self.context.dispatch("storage.create", scope=STORE, kind="store")
        except HandlerError as exc:
            if exc.code != "SCOPE_EXISTS":  # else another create made it meanwhile
                raise
            return False
        return True

    def make_scope(self, scope: str) -> tuple[Issue, ...]:
        """The runtime's scope. One left by a create that stopped before its catalog row was
        written (the catalog said there is none) is taken over, with a warning."""
        try:
            self.context.dispatch("storage.create", scope=scope, kind=ARTIFACT_TYPE)
            return ()
        except HandlerError as exc:
            if exc.code != "SCOPE_EXISTS":
                raise
            seen = self.context.dispatch("storage.show", check=False, scope=scope)
            if not seen.ok or seen.report.get("kind") != ARTIFACT_TYPE:
                raise
        name = scope.rsplit("/", 1)[1]
        return (
            Issue(
                "RUNTIME_ADOPTED",
                f"{scope} was left by a create that stopped; runtime {name} takes it over, with "
                "what it already holds",
                f"Nothing to do. If it misbehaves, rebuild it: toft runtimes reset {name}",
            ),
        )

    def held(self, row: RuntimeRow) -> Held:
        """What runtime `row` holds now, as storage reads it (`storage.env_status`, which
        starts nothing), or as its row says when storage can't."""
        got = self.context.dispatch("storage.env_status", check=False, scope=row.scope)
        if got.ok:
            return Held(tuple(got.report["features"]), tuple(got.report["packages"]))
        return Held(row.features, row.packages)


def _exists(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "RUNTIME_EXISTS",
        f"runtime {name!r} already exists",
        f"Install into it: toft runtimes install {name} FEATURE; or pick another name.",
    )


def _lost(row: RuntimeRow, now: RuntimeRow, asked: Sequence[str]) -> tuple[Issue, ...]:
    """A warning for the plain packages that runtime `row` held and does not hold `now`, though
    nobody asked for it (`asked`): its folder, with its runtime.toml, was deleted by hand. Its
    features come back by themselves, with the first call that needs them."""
    known = {package_name(spec) for spec in (*now.packages, *asked)}
    lost = [spec for spec in row.packages if package_name(spec) not in known]
    if not lost:
        return ()
    said = " ".join(f"--package {word(spec)}" for spec in lost)
    return (
        Issue(
            "PACKAGES_GONE",
            f"runtime {row.name} was built without {', '.join(lost)}: its runtime.toml names "
            f"{'it' if len(lost) == 1 else 'them'} no more",
            f"If you still need {'it' if len(lost) == 1 else 'them'}: "
            f"toft runtimes install {row.name} {said}",
        ),
    )


def _finish_hint(hint: str | None, name: str, features: Sequence[str], days: int | None) -> str:
    """A failed create's hint: storage's fix, then the install command that finishes the
    runtime kept broken, with the expiry it asked for (which was not set)."""
    note = f" Its expiry ({days} days) was not set." if days else ""
    return (
        f"{hint or ''} Runtime {name} is kept, marked broken.{note} Once that is fixed, "
        f"finish it with: {install_command(name, features, days)}"
    ).strip()


def outcome(changed: Changed, report: dict[str, Any], warnings: tuple[Issue, ...] = ()) -> Outcome:
    """A change's outcome: the runtime now, `report`, and its artifact (so @last finds it)."""
    art = changed.artifact_id
    return Outcome(
        report={**summary(changed.row), **report, "artifact_id": art},
        warnings=warnings + changed.warnings,
        artifacts=(art,) if art else (),
    )


def _dry_run(row: RuntimeRow, **report: Any) -> dict[str, Any]:
    return {**summary(row), "dry_run": True, **report, "note": NOT_RUN}


# -- handlers ---------------------------------------------------------------------------------


class CatalogHandler(Configured, Handler):
    """An operation on the tenant's runtimes catalog: `run(cat, params)`."""

    module = MODULE_NAME

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every runtimes operation needs one

    def on_handle(self, request: Request) -> Outcome:
        with RuntimeCatalog.for_tenant(self.tenant) as cat:
            got = self.run(cat, request.params)
        return got if isinstance(got, Outcome) else Outcome(report=got)

    def run(self, cat: RuntimeCatalog, p: Any) -> dict[str, Any] | Outcome:
        raise NotImplementedError

    def whose(self, row: RuntimeRow) -> str | None:
        """The pipeline whose own runtime `row` is, by the name it has now: `pipeline:sales`, and
        `pipeline:sales (archived)` when it is archived, as another may have the name then; by its
        id once it is gone, and None for a runtime that is no pipeline's."""
        owner = self.owner(row)
        if owner is None or owner["state"] in ("draft", "gone"):
            return row.made_for
        archived = " (archived)" if owner["state"] == "archived" else ""
        return f"pipeline:{owner['name']}{archived}"

    def owner(self, row: RuntimeRow) -> dict[str, str] | None:
        """The same in parts, for a page that links to it: its `name`, and its `state`: `open`,
        `archived`, `draft` (never saved, only dry run) or `gone` (its name is its id then)."""
        if row.made_for is None:
            return None
        name = row.made_for.partition(":")[2]
        if is_draft(row.made_for):
            return {"name": name, "state": "draft"}
        got = self.context.dispatch("artifacts.get", check=False, id=name)
        if not got.ok:
            return {"name": name, "state": "gone"}
        archived = got.report["status"] == "archived"
        return {"name": str(got.report["name"]), "state": "archived" if archived else "open"}


class CatalogLook(CatalogHandler):
    """One that only reads: it makes no catalog where there is none. `cat` is None then."""

    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        there = RuntimeCatalog.existing(self.tenant)
        if there is None:
            got = self.run(None, request.params)
        else:
            with there as cat:
                got = self.run(cat, request.params)
        return got if isinstance(got, Outcome) else Outcome(report=got)

    def run(self, cat: RuntimeCatalog | None, p: Any) -> dict[str, Any] | Outcome:
        raise NotImplementedError


class RuntimeChange(RuntimeChanges, CatalogHandler):
    """An operation that makes or changes runtimes, through storage."""

    safety_tier = "S1"


class ProcessorList(Handler):
    """List the plugins and kits a runtime can install, with their features."""

    name = "runtimes.plugins"
    module = MODULE_NAME
    params_cls = ProcessorsParams
    safety_tier = "S0"
    tables = {"features": dict.fromkeys(("feature", "kind", "name", "title", "help", "tags"), str)}

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        found = checkout_processors(internal=p.internal)
        rows = [
            {
                "feature": feature,
                "kind": info.kind,
                "name": info.name,
                "title": info.title,
                "help": help_,
                "tags": ", ".join(info.tags),
            }
            for info in found
            if p.kind in (None, info.kind)
            for feature, help_ in info.features.items()
        ]
        return Outcome(report={"features": rows}, warnings=found.warnings())


class Create(RuntimeChange):
    """Make a runtime by hand, with the features it should run."""

    name = "runtimes.create"
    params_cls = CreateParams
    history_keys = ("name", "status", "artifact_id", "dry_run")

    def run(self, cat: RuntimeCatalog, p: CreateParams) -> Outcome:
        check_name(p.name, taken=cat.names())
        days = self.expiry_days(p.expires_after)
        if (old := cat.get(p.name)) is not None:
            raise _exists(not_being_removed(old).name)
        found = checkout_processors()
        feats = wanted(found, p.features, ())
        found.refuse_changes()
        if p.dry_run:
            report = {
                "name": p.name,
                "scope": scope_of(p.name),
                "dry_run": True,
                "would_install": feats,
                "expires_after_days": days or None,
                "note": NOT_RUN,
            }
            return Outcome(report=report, warnings=found.warnings())
        with self.change_lock(p.name) as lock:
            if (old := cat.get(p.name)) is not None:  # made meanwhile, by another process
                raise _exists(not_being_removed(old).name)
            try:
                changed, taken = self.make(
                    cat, p.name, lock=lock, made_by="manual", features=feats, days=days
                )
            except HandlerError as exc:
                if exc.code != "RUNTIME_EXISTS" and cat.get(p.name) is not None:  # kept, broken
                    exc.hint = _finish_hint(exc.hint, p.name, feats, days)
                raise
        fetched = {"fetched": changed.storage_report.get("fetched", 0)}
        return outcome(changed, fetched, found.warnings() + taken)


class Install(RuntimeChange):
    """Install features, kits or plain libraries into a runtime, or set its expiry."""

    name = "runtimes.install"
    params_cls = InstallParams
    history_keys = ("name", "status", "fetched", "dry_run")

    def run(self, cat: RuntimeCatalog, p: InstallParams) -> Outcome:
        row = not_being_removed(runtime_row(cat, p.name))
        if row.made_by == "pipeline" and (p.features or p.kit or p.package):
            raise of_pipeline(row, "nothing is installed in it by hand")
        found = checkout_processors()
        with taken_out_of(row, found, normalized(p.features, p.kit)):
            feats = wanted(found, p.features, p.kit)
        found.refuse_changes()
        if p.dry_run:
            would = self.held(row).lacks(feats, p.package)
            report = _dry_run(row, would_add=would)
            if p.expires_after is not None:  # 0: it would never expire
                report["would_set_expires_after_days"] = p.expires_after
            return Outcome(report=report, warnings=found.warnings())
        changed = self.change(
            cat,
            row,
            "storage.env_add",
            features=feats,
            packages=list(p.package),
            expires_after_days=p.expires_after,
        )
        said = changed.storage_report
        report = {"added": said.get("added", []), "fetched": said.get("fetched", 0)}
        report |= {"note": said["note"]} if "note" in said else {}
        return outcome(changed, report, found.warnings())


class Uninstall(RuntimeChange):
    """Uninstall features, kits or plain libraries from a runtime."""

    name = "runtimes.uninstall"
    params_cls = UninstallParams
    history_keys = ("name", "status", "dry_run")

    def run(self, cat: RuntimeCatalog, p: UninstallParams) -> Outcome:
        row = not_being_removed(runtime_row(cat, p.name))
        if row.made_by == "pipeline":
            raise of_pipeline(row, "nothing is uninstalled from it by hand")
        feats = normalized(p.features, p.kit)
        pkgs = list(p.package)
        if not feats and not pkgs:
            raise _invalid(
                "nothing to uninstall",
                f"Name features, kits or packages: toft runtimes uninstall {p.name} "
                f"{word('db[oracle]')} --kit KIT --package PKG. See what it holds: "
                f"toft runtimes show {p.name}",
            )
        checkout_processors().refuse_changes()
        if p.dry_run:
            if self.held(row).lacks(feats, pkgs):
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "NOT_IN_RUNTIME",
                    f"runtime {row.name} does not hold one of these",
                    f"See what it holds: toft runtimes show {row.name}",
                )
            return Outcome(report=_dry_run(row, would_remove=[*feats, *pkgs]))
        changed = self.change(cat, row, "storage.env_remove", features=feats, packages=pkgs)
        return outcome(changed, {"removed": changed.storage_report.get("removed", [])})


class Reset(RuntimeChange):
    """Rebuild a runtime from its runtime.toml, and start its expiry again.

    Everything else in it is deleted and made again."""

    name = "runtimes.reset"
    asks_first = "Everything in the runtime but its runtime.toml is deleted; then it is made again."
    params_cls = ResetParams
    history_keys = ("name", "status", "fetched", "dry_run")

    def run(self, cat: RuntimeCatalog, p: ResetParams) -> Outcome:
        row = not_being_removed(runtime_row(cat, p.name))
        checkout_processors().refuse_changes()
        if p.dry_run:
            said = self.context.dispatch("storage.env_reset", scope=row.scope, dry_run=True)
            return Outcome(report=_dry_run(row, would_delete=said.report["would_delete"]))
        changed = self.change(cat, row, "storage.env_reset", dry_run=False)
        said = changed.storage_report
        report = {"deleted": said.get("deleted", []), "fetched": said.get("fetched", 0)}
        return outcome(changed, report)


class Download(RuntimeChange):
    """Fill the package store ahead of time, e.g. before going offline.

    It fetches the wheels the features, kits and libraries named need, and toft's own."""

    name = "runtimes.download"
    params_cls = DownloadParams
    history_keys = ("fetched",)

    def run(self, cat: RuntimeCatalog, p: DownloadParams) -> Outcome:
        found = checkout_processors()
        feats = wanted(found, p.features, p.kit)
        found.refuse_changes()
        self.make_store()
        said = self.context.dispatch(
            "storage.env_download", store=STORE, features=feats, packages=list(p.package)
        )
        report = dict(said.report)
        if unused := report.get("unused"):
            install = install_command("NAME", feats)
            install += "".join(f" --package {word(spec)}" for spec in p.package)
            report["note"] = (
                f"no runtime uses {len(unused)} of these wheels yet, so `toft runtimes gc` "
                f"deletes them keep_unused_days ({self.config.keep_unused_days}) after this "
                f"download, unless a runtime installs them first: {install}"
            )
        return Outcome(report=report, warnings=found.warnings() + said.warnings)


class ListRuntimes(CatalogHandler):
    """List runtimes: status, features, packages, size, how and when each was made and used.

    One that is `stale` is behind toft's checkout, which its next call mends first.
    The size is storage's walk of each runtime's folder, which counts a file uv linked from
    its cache once per runtime: what toft storage gc frees may be less."""

    name = "runtimes.list"
    safety_tier = "S0"
    tables = {
        "runtimes": {
            "name": str,
            "status": str,
            "stale": bool,
            "features": list,
            "packages": list,
            "size": str,
            "bytes": int,
            "made_by": str,
            "made_for": str,
            "built_at": str,
            "expires_at": str,
            "last_used_at": str,
            "last_error_code": str,
        }
    }

    def run(self, cat: RuntimeCatalog, p: Params) -> Outcome:
        columns = self.tables["runtimes"]
        rows, warnings = [], []
        for r in cat.all():
            size, issue = self.size(r)
            warnings += [issue] if issue else []
            got = {**r.to_dict(), "size": None if size is None else human_size(size)}
            got["made_for"] = self.whose(r)
            got["stale"] = self.is_stale(r)
            rows.append({k: v for k, v in {**got, "bytes": size}.items() if k in columns})
        return Outcome(report={"runtimes": rows}, warnings=tuple(warnings))

    def is_stale(self, row: RuntimeRow) -> bool | None:
        """Whether a ready runtime is behind the checkout, so that its next call brings it up to
        date first; None for any other, and for one storage can't read."""
        if row.status != "ready":
            return None
        seen = self.context.dispatch("storage.env_status", check=False, scope=row.scope)
        return any(behind(row, seen.report, archived=self.archived)) if seen.ok else None

    def size(self, row: RuntimeRow) -> tuple[int | None, Issue | None]:
        """The runtime's bytes on disk, as storage measures its scope (one walk of the
        folder per runtime, its venv included); None, with why, when storage can't say. A
        runtime whose remove stopped is not measured: its folder may be in the trash."""
        name = row.name
        if row.last_error_code == REMOVING:
            why = f"runtime {name}'s size is unknown: a remove of it stopped part-way"
            return None, Issue(
                "SIZE_UNKNOWN", why, f"Finish the remove: toft runtimes remove {name}"
            )
        seen = self.context.dispatch("storage.show", check=False, scope=row.scope, size=True)
        if seen.ok:
            return int(seen.report["bytes"]), None
        error = seen.errors[0]
        if error.code == "SCOPE_NOT_FOUND":  # storage's close name would be its own name
            hint = (
                f"Its folder is gone: remove the runtime (toft runtimes remove {name}), then "
                "make it again if you need it"
            )
        else:
            hint = error.hint or f"See what is wrong: toft runtimes doctor {name}"
        why = f"runtime {name}'s size is unknown: {error.code}: {error.message}"
        return None, Issue("SIZE_UNKNOWN", why, hint)


RECENT_RUNS = 10  # the runs `runtimes show` lists


class Show(CatalogLook):
    """Show a runtime: its definition, installed versions, unpinned packages and last runs.

    The last runs are the 10 newest that ran in it."""

    name = "runtimes.show"
    params_cls = NameParams
    history_keys = ("name", "status")
    tables = {
        "packages": {"package": str, "lock": str},
        "installed": {"name": str, "version": str},
        "recent_runs": {"run_id": str, "operation": str, "status": str, "started": str},
    }

    def run(self, cat: RuntimeCatalog | None, p: NameParams) -> Outcome:
        row = runtime_row(cat, p.name)
        report = {**row.to_dict(), "made_for": self.whose(row), "owner": self.owner(row)}
        report["is_default"] = row.name == self.config.default
        report["definition"] = self.definition(row)
        report["packages"] = [{"package": s, "lock": "unknown"} for s in row.packages]
        report["installed"] = []
        report["recent_runs"], unread = self.recent_runs(row.name)
        try:
            got = self.context.dispatch("storage.env_status", scope=row.scope)
        except HandlerError as exc:  # the row still says what the module knows
            warnings = (*unread, Issue.from_error(exc))
            return Outcome(Status.PARTIAL, report=report, warnings=warnings)
        now = got.report
        loose = set(now["not_pinned"])
        report.update(
            built=now["built"],
            features=now["features"],
            packages=[
                {"package": s, "lock": "not pinned" if s in loose else "pinned"}
                for s in now["packages"]
            ],
            installed=[{"name": n, "version": v} for n, v in now["installed"].items()],
            expires_after_days=now["expires_after_days"],
            python=now["python"],
            source=now["source"],  # storage shows the home folder as ~
            stale=sorted(now["stale"]),
        )
        warnings = (*unread, *got.warnings)
        if now["stale"] and behind(row, now, archived=self.archived) != Behind():
            said = ", ".join(sorted(now["stale"]))
            warnings += (
                Issue(
                    "RUNTIME_STALE",
                    f"runtime {row.name} does not match the checkout: {said}",
                    f"Rebuild it: toft runtimes reset {row.name}",
                ),
            )
        return Outcome(report=report, warnings=warnings)

    def definition(self, row: RuntimeRow) -> str | None:
        """The text of its runtime.toml; None when it can't be read, which env_status says too."""
        got = self.context.dispatch(
            "storage.read_path", check=False, scope=row.scope, relative="runtime.toml"
        )
        if not got.ok:
            return None
        path: ScopedPath = got.value
        try:
            return path.read_text()
        except (OSError, UnicodeDecodeError):
            return None

    def recent_runs(self, name: str) -> tuple[list[dict[str, Any]], tuple[Issue, ...]]:
        """The last RECENT_RUNS runs that ran in runtime `name` (their history records
        `runtime`, as the executor's do), newest first, from the runs module."""
        got = self.context.dispatch(
            "runs.list", check=False, where=f"runtime={name}", all=True, limit=RECENT_RUNS
        )
        if not got.ok:
            return [], tuple(got.errors)
        keep = ("run_id", "operation", "status", "started")
        return [{k: r[k] for k in keep} for r in got.report["runs"]], ()


HANDLERS = (ProcessorList, Create, Install, Uninstall, Reset, Download, ListRuntimes, Show)
