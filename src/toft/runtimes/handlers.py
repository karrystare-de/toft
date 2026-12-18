"""The runtimes module's operations (the design, "The `runtimes` module (main)"): the plugin
catalog, and runtimes made by hand (create, install, uninstall, list, show).

The module never touches a runtime's folder, runs uv or starts a process: every change is one
of storage's environment operations, dispatched as a child run (the scope `runtimes/<name>`,
the package store `runtimes/store`). Its own record is a row in the runtimes catalog, which it
reads back from storage (`storage.env_status`) after each change."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, cast

from toft.contracts import Issue, Status
from toft.core.checkout import feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import NAME, normal, plain_packages
from toft.core.params import Params
from toft.core.paths import shown_home
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandlerContext, Outcome, Request
from toft.runtimes.catalog import MadeBy, RuntimeCatalog, RuntimeRow
from toft.runtimes.common import (
    FEATURES_HELP,
    RUNTIME_ARG,
    NameParams,
    failure_code,
    install_command,
    not_found,
    plugins,
    summary,
    timestamp,
    toft_version,
)
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.names import (
    ARTIFACT_TYPE,
    MODULE_NAME,
    STORE,
    check_name,
    scope_of,
)
from toft.runtimes.plugins import normalized, wanted

# Storage refuses these before it changes a runtime's environment, so a runtime that was
# ready stays ready; any other failure may have left it half-changed, so it is broken.
KEEPS = frozenset(
    {"ENV_CONFLICT", "PACKAGES_UNAVAILABLE", "INVALID_PARAMS", "FEATURE_UNKNOWN", "NOT_IN_RUNTIME"}
)
FEATURE = {"help": FEATURES_HELP, "complete": "feature"}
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

    def __post_init__(self) -> None:
        _days(self.expires_after)


@dataclass(frozen=True, kw_only=True)
class ChangeParams(Params):
    name: str = field(metadata=RUNTIME_ARG)
    features: tuple[str, ...] = field(default=(), metadata={**FEATURE, "positional": True})
    kit: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Kits, e.g. fixedwidth (toft runtimes plugins --kind kit).",
            "complete": "kit",
        },
    )
    package: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "Plain libraries from the index, e.g. 'requests>=2.31'. They mark nothing "
            "as runnable and are not pinned by the lock."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say what would change; change nothing."}
    )

    def __post_init__(self) -> None:
        # before the run is recorded: a URL may hold a token
        object.__setattr__(self, "package", plain_packages(self.package, flag="--package"))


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
class PluginsParams(Params):
    kind: Literal["plugin", "kit"] | None = field(
        default=None, metadata={"help": "Only plugins, or only kits."}
    )
    internal: bool = field(
        default=False, metadata={"help": "Also list the plugins only tests use (echo)."}
    )


# -- the one place a runtime changes ----------------------------------------------------------


@dataclass(frozen=True)
class Changed:
    """What `change` did: the runtime's row now, the environment operation's report, the
    warnings to pass on, and the runtime's artifact (None when it could not be registered)."""

    row: RuntimeRow
    done: dict[str, Any]
    warnings: tuple[Issue, ...]
    artifact_id: str | None


class RuntimeChanges:
    """The one place a runtime changes (`change`) and is made (`make`). It needs only
    `context`: a handler's (and, from ticket 27, the executor's)."""

    context: HandlerContext

    @property
    def config(self) -> RuntimesConfig:
        return cast(RuntimesConfig, self.context.config)  # the Dispatcher checked its class

    def row(self, cat: RuntimeCatalog, name: str) -> RuntimeRow:
        row = cat.get(name)
        if row is None:
            raise not_found(cat, name)
        return row

    def change(
        self,
        cat: RuntimeCatalog,
        row: RuntimeRow,
        op: str,
        *,
        artifact_id: str | None = None,
        **params: Any,
    ) -> Changed:
        """Run storage's environment operation `op` on runtime `row`, then read what the
        runtime now holds (`storage.env_status`) into its row, and register its artifact
        when it has none (a create that failed before it could).

        The row is `building` meanwhile. When `op` fails, however it fails (Ctrl-C too), the
        row keeps its status if storage refused before changing anything (KEEPS), else it is
        `broken`; either way it records the code (`failure_code`). When `op` worked but the
        read-back fails, the runtime is `ready` with what `op` reported, and a RUNTIME_UNREAD
        warning says why the rest is not up to date."""
        cat.update(row.name, status="building")
        try:
            got = self.context.dispatch(op, scope=row.scope, **params)
        except BaseException as exc:
            code = failure_code(exc)
            kept = code in KEEPS and row.status != "building"
            cat.update(row.name, status=row.status if kept else "broken", last_error_code=code)
            raise
        done = dict(got.report)
        cat.update(
            row.name,
            status="ready",
            features=done.get("features", row.features),
            packages=done.get("packages", row.packages),
            toft_version=toft_version(),
            last_error_code=None,
        )
        warnings = tuple(got.warnings) + self.read_back(cat, row)
        if artifact_id is None:
            artifact_id, more = self.artifact(row.name)
            warnings += more
        return Changed(self.row(cat, row.name), done, warnings, artifact_id)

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
        made_by: MadeBy,
        made_for: str | None = None,
        features: Sequence[str] = (),
        days: int | None = None,
    ) -> tuple[Changed, tuple[Issue, ...]]:
        """Make runtime `name`, which has no row: the package store if it is missing, its
        scope, its row (`building`), its artifact, then `env_add` with `features`. Returns
        the change and the warnings about what it took over. When it fails, the row stays,
        broken."""
        self.make_store()
        scope = scope_of(name)
        adopted = self.make_scope(scope)
        row = RuntimeRow(
            name=name,
            scope=scope,
            status="building",
            made_by=made_by,
            made_for=made_for,
            toft_version=toft_version(),
            created_at=timestamp(),
        )
        try:
            cat.add(row)
        except HandlerError as exc:
            if exc.code != "CATALOG_DUPLICATE":
                raise
            raise _exists(name) from None  # made meanwhile, by another process
        try:
            # registered first, so a runtime kept broken is still found (and @last works)
            artifact_id, replaced = self.register(name)
            changed = self.change(
                cat,
                row,
                "storage.env_add",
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

    def make_store(self) -> None:
        """The package store, made with the first runtime."""
        seen = self.context.dispatch("storage.show", check=False, scope=STORE)
        if seen.ok:
            return
        if not seen.errors or seen.errors[0].code != "SCOPE_NOT_FOUND":
            seen.raise_for_error()
        try:
            self.context.dispatch("storage.create", scope=STORE, kind="store")
        except HandlerError as exc:
            if exc.code != "SCOPE_EXISTS":  # else another create made it meanwhile
                raise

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

    def held(self, cat: RuntimeCatalog, row: RuntimeRow) -> tuple[list[str], list[str]]:
        """What runtime `row` holds now: its features and packages as storage reads them
        (`storage.env_status`, which starts nothing), or as its row says when storage can't."""
        got = self.context.dispatch("storage.env_status", check=False, scope=row.scope)
        if got.ok:
            return list(got.report["features"]), list(got.report["packages"])
        return list(row.features), list(row.packages)


def _exists(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "RUNTIME_EXISTS",
        f"runtime {name!r} already exists",
        f"Install into it: toft runtimes install {name} FEATURE; or pick another name.",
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


def _package_name(spec: str) -> str:
    found = NAME.match(spec)
    return normal(found[0] if found else spec)


def _new_features(held: Sequence[str], features: Sequence[str]) -> list[str]:
    """The features of `features` that `held` does not give yet (a plugin's extras merge)."""
    have = {p: x for p, x in map(split_feature, held)}
    out = []
    for text in features:
        plugin, extras = split_feature(text)
        if plugin not in have or not extras <= have[plugin]:
            out.append(feature_text(plugin, extras))
    return out


def _not_held(
    held: tuple[list[str], list[str]], features: Sequence[str], packages: Sequence[str]
) -> bool:
    """Whether a runtime holding `held` (its features and its packages) lacks one of
    `features` or `packages`, as storage would find it does."""
    have, names = held[0], {_package_name(s) for s in held[1]}
    return bool(_new_features(have, features)) or any(
        _package_name(s) not in names for s in packages
    )


# -- handlers ---------------------------------------------------------------------------------


class Runtimes(RuntimeChanges, Handler):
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


class Plugins(Handler):
    """List the plugins and kits a runtime can install, with their features."""

    name = "runtimes.plugins"
    module = MODULE_NAME
    params_cls = PluginsParams
    safety_tier = "S0"
    tables = {"features": dict.fromkeys(("feature", "kind", "name", "title", "help", "tags"), str)}

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        found = plugins(internal=p.internal)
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


class Create(Runtimes):
    """Make a runtime by hand, with the features it should run."""

    name = "runtimes.create"
    params_cls = CreateParams
    safety_tier = "S1"
    history_keys = ("name", "status", "artifact_id")

    def run(self, cat: RuntimeCatalog, p: CreateParams) -> Outcome:
        check_name(p.name)
        days = self.expiry_days(p.expires_after)
        if cat.get(p.name) is not None:
            raise _exists(p.name)
        found = plugins()
        feats = wanted(found, p.features, ())
        try:
            changed, taken = self.make(cat, p.name, made_by="manual", features=feats, days=days)
        except HandlerError as exc:
            if exc.code != "RUNTIME_EXISTS" and cat.get(p.name) is not None:  # kept, broken
                exc.hint = _finish_hint(exc.hint, p.name, feats, days)
            raise
        report = {
            **summary(changed.row),
            "artifact_id": changed.artifact_id,
            "fetched": changed.done.get("fetched", 0),
        }
        warnings = found.warnings() + taken + changed.warnings
        art = changed.artifact_id
        return Outcome(report=report, warnings=warnings, artifacts=(art,) if art else ())


class Install(Runtimes):
    """Install features, kits or plain libraries into a runtime, or set its expiry."""

    name = "runtimes.install"
    params_cls = InstallParams
    safety_tier = "S1"
    history_keys = ("name", "status", "fetched", "dry_run")

    def run(self, cat: RuntimeCatalog, p: InstallParams) -> Outcome:
        row = self.row(cat, p.name)
        found = plugins()
        feats = wanted(found, p.features, p.kit)
        if p.dry_run:
            features, packages = self.held(cat, row)
            would = _new_features(features, feats) + [s for s in p.package if s not in packages]
            report = {**summary(row), "dry_run": True, "would_add": would, "note": NOT_RUN}
            if p.expires_after is not None:
                report["would_set_expires_after_days"] = p.expires_after or None
            return Outcome(report=report, warnings=found.warnings())
        changed = self.change(
            cat,
            row,
            "storage.env_add",
            features=feats,
            packages=list(p.package),
            expires_after_days=p.expires_after,
        )
        done = changed.done
        report = {"added": done.get("added", []), "fetched": done.get("fetched", 0)}
        report |= {"note": done["note"]} if "note" in done else {}
        return outcome(changed, report, found.warnings())


class Uninstall(Runtimes):
    """Uninstall features, kits or plain libraries from a runtime."""

    name = "runtimes.uninstall"
    params_cls = ChangeParams
    safety_tier = "S1"
    history_keys = ("name", "status", "dry_run")

    def run(self, cat: RuntimeCatalog, p: ChangeParams) -> Outcome:
        row = self.row(cat, p.name)
        feats = normalized(p.features, p.kit)
        pkgs = list(p.package)
        if not feats and not pkgs:
            raise _invalid(
                "nothing to uninstall",
                f"Name features, kits or packages: toft runtimes uninstall {p.name} db[oracle] "
                f"(--kit KIT, --package PKG). See what it holds: toft runtimes show {p.name}",
            )
        if p.dry_run:
            if _not_held(self.held(cat, row), feats, pkgs):
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "NOT_IN_RUNTIME",
                    f"runtime {row.name} does not hold one of these",
                    f"See what it holds: toft runtimes show {row.name}",
                )
            report = {**summary(row), "dry_run": True, "would_remove": [*feats, *pkgs]}
            return Outcome(report=report | {"note": NOT_RUN})
        changed = self.change(cat, row, "storage.env_remove", features=feats, packages=pkgs)
        return outcome(changed, {"removed": changed.done.get("removed", [])})


class ListRuntimes(Runtimes):
    """List runtimes: status, features, packages, how each was made, when built and used."""

    name = "runtimes.list"
    safety_tier = "S0"
    tables = {
        "runtimes": dict.fromkeys(
            (
                "name",
                "status",
                "features",
                "packages",
                "made_by",
                "made_for",
                "built_at",
                "expires_at",
                "last_used_at",
                "last_error_code",
            ),
            str,
        )
    }

    def run(self, cat: RuntimeCatalog, p: Params) -> dict[str, Any]:
        rows = [
            {
                "name": r.name,
                "status": r.status,
                "features": ", ".join(r.features),
                "packages": ", ".join(r.packages),
                "made_by": r.made_by,
                "made_for": r.made_for,
                "built_at": r.built_at,
                "expires_at": r.expires_at,
                "last_used_at": r.last_used_at,
                "last_error_code": r.last_error_code,
            }
            for r in cat.all()
        ]
        return {"runtimes": rows}


class Show(Runtimes):
    """Show a runtime: its row, its definition, its installed versions, unpinned packages."""

    name = "runtimes.show"
    params_cls = NameParams
    safety_tier = "S0"
    history_keys = ("name", "status")
    tables = {
        "packages": {"package": str, "lock": str},
        "installed": {"name": str, "version": str},
    }

    def run(self, cat: RuntimeCatalog, p: NameParams) -> Outcome:
        row = self.row(cat, p.name)
        report = row.to_dict()
        report["packages"] = [{"package": s, "lock": "unknown"} for s in row.packages]
        report["installed"] = []
        try:
            got = self.context.dispatch("storage.env_status", scope=row.scope)
        except HandlerError as exc:  # the row still says what the module knows
            return Outcome(Status.PARTIAL, report=report, warnings=(Issue.from_error(exc),))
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
            source=shown_home(now["source"]) if now["source"] else None,
            stale=sorted(now["stale"]),
        )
        warnings = tuple(got.warnings)
        if now["stale"]:
            said = ", ".join(sorted(now["stale"]))
            warnings += (
                Issue(
                    "RUNTIME_STALE",
                    f"runtime {row.name} does not match the checkout: {said}",
                    f"Rebuild it: toft runtimes reset {row.name}",
                ),
            )
        return Outcome(report=report, warnings=warnings)


HANDLERS = (Plugins, Create, Install, Uninstall, ListRuntimes, Show)
