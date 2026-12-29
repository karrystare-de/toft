"""Storage's environment operations (`env_*`, the design, "Environment operations"): hidden
from the CLI, and for the runtimes module only (`SCOPE_OWNED` for any other caller; storage
itself may call `env_download`, as the child run its own operations make to fetch what they
need). Each is recorded in run history. The work is in `toft.storage.envs.EnvOps`."""

from __future__ import annotations

import subprocess
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, ClassVar

from toft.contracts import Issue, Status
from toft.core.checkout import split_feature
from toft.core.errors import HandlerError
from toft.core.packages import plain_packages
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import envgc, envs, projects, scopes, uv
from toft.storage.base import StorageHandler
from toft.storage.catalog import read_catalog
from toft.storage.writing import invalid_params

_RUNTIME = {"help": "The runtime's scope, e.g. runtimes/dev.", "positional": True,
            "complete": "scope"}  # fmt: skip
_FEATURES = {"help": "Plugins with their extras, e.g. echo db[oracle]."}
_PACKAGES = {"help": "Plain libraries from the index, e.g. 'requests>=2.31'."}


def _features(features: Sequence[str]) -> tuple[str, ...]:
    """Each a feature (INVALID_PARAMS otherwise), before the run is recorded."""
    for text in features:
        split_feature(text)
    return tuple(features)


@dataclass(frozen=True, kw_only=True)
class _WithPackages(Params):
    """Features and plain packages, each checked as the params are made: before the run is
    recorded, so a URL with a token in it never reaches run history."""

    features: tuple[str, ...] = field(default=(), metadata=_FEATURES)
    packages: tuple[str, ...] = field(default=(), metadata=_PACKAGES)

    def __post_init__(self) -> None:
        object.__setattr__(self, "features", _features(self.features))
        object.__setattr__(self, "packages", plain_packages(self.packages, flag="package"))


@dataclass(frozen=True, kw_only=True)
class EnvDownloadParams(_WithPackages):
    store: str = field(metadata={"help": f"The package store's scope ({scopes.STORE}).",
                                 "positional": True, "complete": "scope"})  # fmt: skip
    runtime: str | None = field(
        default=None,
        metadata={
            "help": "The runtime they are for: store.toml lists it as a user.",
            "complete": "scope",
        },
    )
    refresh: bool = field(
        default=False,
        metadata={
            "help": "Resolve from the index first (newer releases of packages without an "
            "exact version), not from the store."
        },
    )


@dataclass(frozen=True, kw_only=True)
class EnvAddParams(_WithPackages):
    scope: str = field(metadata=_RUNTIME)
    expires_after_days: int | None = field(
        default=None,
        metadata={
            "help": "Set the runtime's expiry in days (1 or more), from its last build; 0 "
            "clears it. Default: keep it."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        days = self.expires_after_days
        if days is not None and days < 0:
            raise invalid_params(
                f"expires_after_days must be a whole number of days, 0 or more (not {days})",
                "Give 1 or more: the runtime expires that many days after its last build; 0 "
                "clears it (no expiry). Leave it out to keep the runtime's expiry (none by "
                "default).",
            )


@dataclass(frozen=True, kw_only=True)
class EnvRemoveParams(_WithPackages):
    scope: str = field(metadata=_RUNTIME)


@dataclass(frozen=True, kw_only=True)
class EnvScopeParams(Params):
    scope: str = field(metadata=_RUNTIME)


@dataclass(frozen=True, kw_only=True)
class EnvStatusParams(EnvScopeParams):
    look_inside: bool = field(
        default=False,
        metadata={"help": "Look for each file of the packages that its lock installs."},
    )


@dataclass(frozen=True, kw_only=True)
class EnvResetParams(Params):
    scope: str = field(metadata=_RUNTIME)
    dry_run: bool = field(default=False, metadata={"help": "Only show what would be deleted."})


@dataclass(frozen=True, kw_only=True)
class EnvTestParams(Params):
    scope: str = field(metadata=_RUNTIME)
    plugin: str = field(metadata={"help": "The plugin whose tests run, e.g. echo."})


@dataclass(frozen=True, kw_only=True)
class EnvGcStoreParams(Params):
    dry_run: bool = field(
        default=False, metadata={"help": "Only list the wheels it would delete, with their size."}
    )
    gone: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "With --dry-run: runtime scopes to count as removed already (the ones "
            "runtimes gc would remove first).",
            "complete": "scope",
        },
    )
    keep_days: int = field(
        default=30,
        metadata={
            "help": "Keep a wheel no runtime uses while its last fetch is fewer than this many "
            "days ago (runtimes gc passes keep_unused_days); 0 keeps none."
        },
    )

    def __post_init__(self) -> None:
        if self.gone and not self.dry_run:
            raise invalid_params(
                "gone is only for a dry run: a gc deletes only what no runtime that exists uses",
                "Remove those runtimes first (toft runtimes remove NAME); with --dry-run, gone "
                "says what removing them would free.",
            )
        if self.keep_days < 0:
            raise invalid_params(
                f"keep_days is {self.keep_days}: an unused wheel can't be kept for fewer than "
                "0 days",
                "Give keep_days 0 or more (0: delete every wheel no runtime uses).",
            )


@dataclass(frozen=True, kw_only=True)
class EnvSpawnParams(Params):
    scope: str = field(metadata=_RUNTIME)
    argv: tuple[str, ...] = field(
        metadata={"help": 'Arguments for its Python: ["-m", "toft.worker"].'}
    )
    temp: str = field(metadata={"help": "The call's temp scope (made for the runtimes module)."})
    outlives_main: bool = field(
        default=False,
        metadata={
            "help": "A job's worker that outlives main: its stderr goes to the temp scope's "
            "worker.log, and the report names it for any process (pid, start time, job "
            "object) and says whether it ends with main anyway (ends_with_main)."
        },
    )


type Report = dict[str, Any]
type Done = tuple[Report, subprocess.Popen[bytes] | None]  # the report, and the value


RUNTIME_GOES_ON = "a runtime that is changed only in part is broken."


class EnvHandler[P: Params](StorageHandler):
    """A runtime operation: hidden, and for the runtimes module only. Each starts uv (and
    any process) through `spawn_in`, which hides the call's network secrets."""

    hidden = True
    params_cls = EnvScopeParams
    callers: ClassVar[tuple[str, ...]] = (scopes.RUNTIMES,)
    # why its programs can't be cancelled; None for an operation that leaves the runtime as it is
    goes_on: ClassVar[str | None] = RUNTIME_GOES_ON

    def on_handle(self, request: Request) -> Outcome:
        if request.caller not in self.callers:
            raise envs.not_for(self.name, request.caller)
        # a fetch that storage asks for is the first step of a change
        self._goes_on = RUNTIME_GOES_ON if request.caller == "storage" else self.goes_on
        ops = envs.EnvOps(
            self.tenant,
            self,
            self.context.dispatch,
            self.context.dispatcher.session_id,
            self.context.mark_secret,
        )
        try:
            report, value = self.env(ops, request.params, request)
        except HandlerError as exc:
            # whether the runtime is as it was is a fact of this call's, which its code can't say
            error = Issue(exc.code, exc.message, exc.hint, exc.category)
            return Outcome(
                Status.FAILED, {"changed": ops.changed}, tuple(ops.warnings), errors=(error,)
            )
        return Outcome(report=report, warnings=tuple(ops.warnings), value=value)

    def env(self, ops: envs.EnvOps, p: P, request: Request) -> Done:
        """The operation's work, on `ops`, with its params `p`."""
        raise NotImplementedError

    def spawn_in(
        self,
        root: Path,
        argv: Sequence[str],
        env: Mapping[str, str],
        *,
        tail: deque[str] | None = None,
        stdout: IO[bytes] | None = None,
        keeps: str | None = None,
        show: uv.Show | None = None,
    ) -> int:
        keeps = keeps or self._goes_on
        return projects.spawn_hiding(
            self.context, root, argv, env, tail=tail, stdout=stdout, keeps=keeps, show=show
        )


class EnvDownload(EnvHandler[EnvDownloadParams]):
    """Download what runtimes need into the package store: the lock's versions, checked
    against their hashes. The only operation that downloads packages for runtimes."""

    name = "storage.env_download"
    params_cls = EnvDownloadParams
    # storage itself, too: its env_add, env_remove, env_sync, env_reset and env_test fetch
    # what they need as a child run
    callers = (scopes.RUNTIMES, "storage")
    goes_on = None  # what a fetch brings is moved into the store once it is whole
    history_keys = ("store", "runtime", "refresh", "wheels", "present", "fetched")

    def env(self, ops: envs.EnvOps, p: EnvDownloadParams, request: Request) -> Done:
        return ops.download(p.store, p.features, p.packages, p.runtime, p.refresh), None


class EnvAdd(EnvHandler[EnvAddParams]):
    """Install features and packages in a runtime, offline from the package store."""

    name = "storage.env_add"
    params_cls = EnvAddParams
    history_keys = ("scope", "fetched", "expires_after_days")

    def env(self, ops: envs.EnvOps, p: EnvAddParams, request: Request) -> Done:
        return ops.add(p.scope, p.features, p.packages, p.expires_after_days), None


class EnvRemove(EnvHandler[EnvRemoveParams]):
    """Remove features and packages from a runtime."""

    name = "storage.env_remove"
    params_cls = EnvRemoveParams
    history_keys = ("scope", "rebuilt")

    def env(self, ops: envs.EnvOps, p: EnvRemoveParams, request: Request) -> Done:
        return ops.remove(p.scope, p.features, p.packages), None


class EnvSync(EnvHandler[EnvScopeParams]):
    """Bring a runtime in line with its runtime.toml and the checkout, offline."""

    name = "storage.env_sync"
    history_keys = ("scope", "fetched")

    def env(self, ops: envs.EnvOps, p: EnvScopeParams, request: Request) -> Done:
        return ops.sync(p.scope), None


class EnvReset(EnvHandler[EnvResetParams]):
    """Delete everything in a runtime but runtime.toml, then rebuild it from that."""

    name = "storage.env_reset"
    params_cls = EnvResetParams
    history_keys = ("scope", "dry_run", "fetched")

    def env(self, ops: envs.EnvOps, p: EnvResetParams, request: Request) -> Done:
        return ops.reset(p.scope, p.dry_run), None


class EnvStatus(EnvHandler[EnvStatusParams]):
    """What a runtime is, from its files alone: definition, staleness, the versions its lock
    installs and the hand-added packages the workspace lock does not pin. Starts nothing."""

    name = "storage.env_status"
    params_cls = EnvStatusParams
    safety_tier = "S0"
    reads_only = True
    history_keys = ("scope", "built")

    def env(self, ops: envs.EnvOps, p: EnvStatusParams, request: Request) -> Done:
        return ops.status(p.scope, p.look_inside), None


class EnvDoctor(EnvHandler[EnvScopeParams]):
    """The worker's doctor in a runtime: imports, and versions against main's."""

    name = "storage.env_doctor"
    safety_tier = "S0"
    history_keys = ("scope", "ok", "python", "toft")
    goes_on = None

    def env(self, ops: envs.EnvOps, p: EnvScopeParams, request: Request) -> Done:
        return ops.doctor(p.scope), None


class EnvTest(EnvHandler[EnvTestParams]):
    """Run a plugin's tests from the checkout inside a runtime (not integration)."""

    name = "storage.env_test"
    params_cls = EnvTestParams
    history_keys = ("scope", "plugin", "exit_code", "passed")
    goes_on = None

    def env(self, ops: envs.EnvOps, p: EnvTestParams, request: Request) -> Done:
        return ops.test(p.scope, p.plugin), None


class EnvGcStore(EnvHandler[EnvGcStoreParams]):
    """Delete the package store's wheels no runtime uses (runtimes gc): none of their users
    is a runtime that exists, or store.toml does not record them (a fetch that died between
    moving them in and recording them), once they were fetched `keep_days` or more days ago.
    --dry-run lists them with their size; it may count the runtimes `gone` as removed."""

    name = "storage.env_gc_store"
    params_cls = EnvGcStoreParams
    history_keys = ("dry_run", "bytes", "removed")

    def env(self, ops: envs.EnvOps, p: EnvGcStoreParams, request: Request) -> Done:
        store = ops.store().files
        with read_catalog(ops.tenant) as cat:
            live = {r.name for r in cat.scopes("runtime")} if cat is not None else set()
        report, warnings = envgc.gc_store(
            store,
            live,
            dry_run=p.dry_run,
            gone=p.gone,
            keep_days=p.keep_days,
            now=datetime.now(UTC),
        )
        ops.warnings += warnings
        return report, None


class EnvSpawn(EnvHandler[EnvSpawnParams]):
    """Start the runtime's Python in the call's temp scope; its handle (a subprocess.Popen,
    stdin and stdout each a pipe, stderr a pipe or, for a job, the temp scope's worker.log)
    is the value."""

    name = "storage.env_spawn"
    params_cls = EnvSpawnParams
    safety_tier = "S0"
    history_keys = ("scope", "pid")

    def env(self, ops: envs.EnvOps, p: EnvSpawnParams, request: Request) -> Done:
        return ops.spawn(p.scope, p.argv, p.temp, request.caller, outlives_main=p.outlives_main)


HANDLERS = (
    EnvDownload,
    EnvAdd,
    EnvRemove,
    EnvSync,
    EnvReset,
    EnvStatus,
    EnvDoctor,
    EnvTest,
    EnvGcStore,
    EnvSpawn,
)
