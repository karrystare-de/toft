"""What the runtimes module's tests share: a fake storage module whose runtime operations
record every call and keep each runtime's definition in memory, and a fake checkout with
plugins and kits.

`ok(result)` gives a success's report; `err(result, code)` a failure's first error, which must
have a hint."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Issue, Status
from toft.core import checkout as core_checkout
from toft.core.checkout import feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import normal
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.runs import MODULE as RUNS
from toft.runs.catalog import RunsConfig
from toft.runtimes import MODULE as RUNTIMES
from toft.runtimes import common as runtimes_common
from toft.runtimes import handlers as runtimes_handlers
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.sessions import MODULE as SESSIONS
from toft.storage import envhandlers as real_env
from toft.storage import handlers as real
from toft.storage.configs import StorageConfig
from toft.storage.envdef import pin_at
from toft.storage.envgc import UNUSED
from toft.testing import MemorySecrets
from toft.vault import MODULE as VAULT
from toft.vault.configs import VaultConfig

# yesterday and today: by the real clock a runtime is unused, or expires, some days after these
RESET_AT = datetime.now(UTC).isoformat(timespec="seconds")
BUILT_AT = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
STORE = "runtimes/store"
DEV = "runtimes/dev"


@dataclass
class Defined:
    """A runtime's definition, as runtime.toml would hold it."""

    features: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    expires_after_days: int | None = None
    built_at: str | None = None


@dataclass
class FakeStorage:
    """What the fake storage module did: every call (operation, caller, params), its scopes
    (name -> kind) and each runtime's definition. `hooks[op]()` runs first when `op` runs;
    `fail[op]` is then raised instead of running; `pinned` are the package names the
    workspace lock pins for a runtime."""

    calls: list[tuple[str, str | None, dict[str, Any]]] = field(default_factory=list)
    scopes: dict[str, str] = field(default_factory=dict)
    defs: dict[str, Defined] = field(default_factory=dict)
    hooks: dict[str, Callable[[], None]] = field(default_factory=dict)
    fail: dict[str, HandlerError] = field(default_factory=dict)
    # with `fail`: whether the operation says that it had changed the runtime by then
    changed: dict[str, bool] = field(default_factory=dict)
    pinned: set[str] = field(default_factory=lambda: {"pyarrow"})
    # what env_status reports as stale, by scope (envdef.drift)
    stale: dict[str, dict[str, dict[str, str | None]]] = field(default_factory=dict)
    # env_status of these scopes as storage gives it when a file can't be read: its warnings,
    # and the pins (generated pyproject.toml) or the installed versions (uv.lock) unknown
    status_warnings: dict[str, list[Issue]] = field(default_factory=dict)
    pins_unread: set[str] = field(default_factory=set)
    lock_unread: set[str] = field(default_factory=set)
    # what a look into the venv of these scopes finds that is not whole
    damaged: dict[str, list[str]] = field(default_factory=dict)
    doctor_warnings: dict[str, list[Issue]] = field(default_factory=dict)  # env_doctor's
    sizes: dict[str, int] = field(default_factory=dict)  # storage.show --size, by scope
    trashed: list[str] = field(default_factory=list)  # scopes storage.trash moved away
    # the store's wheels for env_gc_store: wheel -> (bytes, the runtimes using it, how many
    # days ago a fetch last needed it)
    wheels: dict[str, tuple[int, tuple[str, ...], int]] = field(default_factory=dict)
    # env_download's `unused`: the wheels it needed that no runtime uses
    unused: list[str] = field(default_factory=lambda: ["fake.whl"])

    def ops(self) -> list[str]:
        return [op for op, _, _ in self.calls]

    def last(self, op: str) -> dict[str, Any]:
        return [params for name, _, params in self.calls if name == op][-1]

    def runtime(self, scope: str) -> Defined:
        if self.scopes.get(scope) != "runtime":
            raise HandlerError(
                ErrorCategory.INVALID_INPUT, "NOT_A_RUNTIME", f"{scope} is no runtime", "fix"
            )
        return self.defs[scope]


def _name(spec: str) -> str:
    return normal(spec.split("=")[0].split(">")[0].split("<")[0].split(";")[0].strip())


def _merged(features: list[str], more: tuple[str, ...]) -> list[str]:
    """`features` with `more`, one per plugin and its extras merged, as storage merges them."""
    held: dict[str, set[str]] = {}
    for text in [*features, *more]:
        plugin, extras = split_feature(text)
        held.setdefault(plugin, set()).update(extras)
    return [feature_text(p, x) for p, x in sorted(held.items())]


@dataclass(frozen=True)
class _Definition:
    """Stands in for the path of a runtime's runtime.toml."""

    text: str

    def read_text(self) -> str:
        return self.text


def fake_storage(state: FakeStorage) -> ModuleSpec:
    """A `storage` module with the operations the runtimes module calls, taking the real
    params classes, so a call that real storage would refuse is refused here too."""

    class _Fake(Handler):
        module = "storage"
        safety_tier = "S1"
        hidden = True

        def on_handle(self, request: Request) -> Outcome:
            state.calls.append((self.name, request.caller, dataclasses.asdict(request.params)))
            if self.name in state.hooks:
                state.hooks[self.name]()
            if self.name in state.fail:
                exc = state.fail[self.name]
                if self.name not in state.changed:
                    raise exc
                report = {"changed": state.changed[self.name]}
                return Outcome(Status.FAILED, report, errors=(Issue.from_error(exc),))
            got = self.run(request.params)
            return got if isinstance(got, Outcome) else Outcome(report=got)

        def run(self, p: Any) -> dict[str, Any] | Outcome:
            raise NotImplementedError

    class Show(_Fake):
        name = "storage.show"
        params_cls = real.ShowParams
        safety_tier = "S0"
        reads_only = True

        def run(self, p):
            if p.scope not in state.scopes:
                raise no_scope(p.scope)
            size = {"bytes": state.sizes.get(p.scope, 0)} if p.size else {}
            return {"name": p.scope, "kind": state.scopes[p.scope], **size}

    class List(_Fake):
        name = "storage.list"
        params_cls = real.ListParams
        safety_tier = "S0"
        reads_only = True

        def run(self, p):
            found = {name: kind for name, kind in state.scopes.items() if p.kind in (None, kind)}
            return {"scopes": [{"id": n, "name": n, "kind": k} for n, k in found.items()]}

    class ReadPath(_Fake):
        name = "storage.read_path"
        params_cls = real.ReadPathParams
        safety_tier = "S0"

        def run(self, p):
            state.runtime(p.scope)
            return Outcome(value=_Definition(f'toft_version = "0.1.0"  # {p.scope}/{p.relative}\n'))

    class Create(_Fake):
        name = "storage.create"
        params_cls = real.CreateParams

        def run(self, p):
            if p.scope in state.scopes:
                raise HandlerError(
                    ErrorCategory.CONFLICT, "SCOPE_EXISTS", f"{p.scope!r} exists", "fix"
                )
            state.scopes[p.scope] = p.kind
            if p.kind == "runtime":
                state.defs[p.scope] = Defined()
            return {"name": p.scope, "kind": p.kind}

    class EnvAdd(_Fake):
        name = "storage.env_add"
        params_cls = real_env.EnvAddParams

        def run(self, p):
            d = state.runtime(p.scope)
            before = (list(d.features), list(d.packages))
            d.features = _merged(d.features, p.features)
            d.packages = [*d.packages, *(s for s in p.packages if s not in d.packages)]
            added = [f for f in d.features if f not in before[0]]
            added += [s for s in d.packages if s not in before[1]]
            if p.expires_after_days is not None:  # 0 clears it, as storage does
                d.expires_after_days = p.expires_after_days or None
            report = {
                "scope": p.scope,
                "features": list(d.features),
                "packages": list(d.packages),
                "expires_after_days": d.expires_after_days,
                "added": added,
                "fetched": len(added),
            }
            if not added and d.built_at is not None:
                return {**report, "note": "nothing to add: the runtime has these already"}
            d.built_at = d.built_at or BUILT_AT
            return report

    class EnvRemove(_Fake):
        name = "storage.env_remove"
        params_cls = real_env.EnvRemoveParams

        def run(self, p):
            d = state.runtime(p.scope)
            held = dict(split_feature(t) for t in d.features)
            for text in p.features:
                plugin, extras = split_feature(text)
                if plugin not in held or not extras <= held[plugin]:
                    raise not_in(text, p.scope)
                if extras:
                    held[plugin] = held[plugin] - extras
                else:
                    del held[plugin]
            names = {_name(s) for s in p.packages}
            for spec in p.packages:
                if _name(spec) not in {_name(s) for s in d.packages}:
                    raise not_in(spec, p.scope)
            d.features = [feature_text(x, e) for x, e in sorted(held.items())]
            d.packages = [s for s in d.packages if _name(s) not in names]
            return {
                "scope": p.scope,
                "features": list(d.features),
                "packages": list(d.packages),
                "removed": [*p.features, *p.packages],
                "rebuilt": False,
            }

    class EnvStatus(_Fake):
        name = "storage.env_status"
        params_cls = real_env.EnvStatusParams
        safety_tier = "S0"

        def run(self, p):
            d = state.runtime(p.scope)
            installed = {"toft": "0.1.0", **{_name(s): "1.0" for s in d.packages}}
            if not d.built_at:
                installed = {}
            loose = [s for s in d.packages if _name(s) not in state.pinned and "==" not in s]
            if p.scope in state.pins_unread:  # every package looks loose
                loose = list(d.packages)
            if p.scope in state.lock_unread:  # no installed version is known
                installed = {}
            report = {
                "scope": p.scope,
                "built": d.built_at is not None,
                "features": list(d.features),
                "packages": list(d.packages),
                "expires_after_days": d.expires_after_days,
                "built_at": d.built_at,
                "python": "3.12",  # what it is, or will be, built with
                "source": "~/src/toft",  # storage shows the home folder as ~
                "stale": dict(state.stale.get(p.scope, {})),
                "installed": installed,
                "not_pinned": loose,
                "pins_read": p.scope not in state.pins_unread,
                "pin_now": {s: pin_at(s, "1.0") for s in loose if installed},  # storage's
            }
            report["damaged"] = state.damaged.get(p.scope, []) if p.look_inside else None
            warnings = tuple(state.status_warnings.get(p.scope, ()))
            return Outcome(report=report, warnings=warnings)

    class EnvReset(_Fake):
        name = "storage.env_reset"
        params_cls = real_env.EnvResetParams

        def run(self, p):
            d = state.runtime(p.scope)
            report = {"scope": p.scope, "features": list(d.features), "packages": list(d.packages)}
            doomed = [".venv", "pyproject.toml", "uv.lock"] if d.built_at else []
            if p.dry_run:
                return {**report, "dry_run": True, "would_delete": doomed}
            d.built_at = RESET_AT
            fetched = len(d.features) + len(d.packages)
            return {**report, "dry_run": False, "deleted": doomed, "fetched": fetched}

    class EnvSync(_Fake):
        name = "storage.env_sync"
        params_cls = real_env.EnvScopeParams

        def run(self, p):
            d = state.runtime(p.scope)
            state.stale.pop(p.scope, None)  # in line with the checkout again
            d.built_at = d.built_at or BUILT_AT  # a missing environment is made again
            return {"scope": p.scope, "features": list(d.features), "packages": list(d.packages)}

    class EnvDownload(_Fake):
        name = "storage.env_download"
        params_cls = real_env.EnvDownloadParams

        def run(self, p):
            if state.scopes.get(p.store) != "store":
                raise no_scope(p.store)
            got = [*p.features, *p.packages]
            report = {"store": p.store, "features": list(p.features), "fetched": len(got)}
            return {**report, "unused": list(state.unused)}

    class EnvDoctor(_Fake):
        name = "storage.env_doctor"
        params_cls = real_env.EnvScopeParams
        safety_tier = "S0"

        def run(self, p):
            d = state.runtime(p.scope)
            stale = dict(state.stale.get(p.scope, {}))
            warnings = tuple(state.doctor_warnings.get(p.scope, ()))
            report = {
                "scope": p.scope,
                "ok": not stale and not warnings,
                "python": "3.12",
                "toft": "0.1.0",
                "packages": {_name(s): "1.0" for s in d.packages},
                "failed": {},
                "stale": stale,
            }
            return Outcome(report=report, warnings=warnings)

    class EnvTest(_Fake):
        name = "storage.env_test"
        params_cls = real_env.EnvTestParams

        def run(self, p):
            state.runtime(p.scope)
            return {"scope": p.scope, "plugin": p.plugin, "exit_code": 0, "passed": True}

    class Trash(_Fake):
        name = "storage.trash"
        params_cls = real.TrashParams

        def run(self, p):
            if p.scope not in state.scopes:
                raise no_scope(p.scope)
            report = {
                "scope": p.scope,
                "kind": "scope",
                "path": None,
                "bytes": state.sizes.get(p.scope, 0),
                "store_wheels": 2,
                "test_logs": [f"test-{p.scope.rsplit('/', 1)[-1]}-echo.log"],
            }
            if p.dry_run:
                return {**report, "dry_run": True}
            del state.scopes[p.scope]
            state.defs.pop(p.scope, None)
            state.trashed.append(p.scope)
            tid = f"T{len(state.trashed)}"
            return {"trash_id": tid, **report, "restore": f"toft storage restore {tid}"}

    class EnvGcStore(_Fake):
        name = "storage.env_gc_store"
        params_cls = real_env.EnvGcStoreParams

        def run(self, p):
            if STORE not in state.scopes:
                raise HandlerError(
                    ErrorCategory.NOT_FOUND, "STORE_NOT_FOUND", "no store", "toft runtimes create"
                )
            live = {s for s, kind in state.scopes.items() if kind == "runtime"} - set(p.gone)
            unused = [
                (w, size, age)
                for w, (size, users, age) in sorted(state.wheels.items())
                if not live & set(users)
            ]
            gone = [
                {"wheel": w, "bytes": size, "age_days": age,
                 "reason": f"{UNUSED}, fetched {age} days ago"}
                for w, size, age in unused
                if age >= p.keep_days
            ]  # fmt: skip
            kept = [
                {"wheel": w, "bytes": size, "age_days": age,
                 "reason": f"{UNUSED}, but fetched {age} days ago (kept {p.keep_days} days)"}
                for w, size, age in unused
                if age < p.keep_days
            ]  # fmt: skip
            report = {"store": STORE, "dry_run": p.dry_run, "keep_days": p.keep_days}
            report |= {"wheels": gone, "kept": kept, "bytes": sum(i["bytes"] for i in gone)}
            if p.dry_run:
                return report
            for item in gone:
                del state.wheels[item["wheel"]]
            return {**report, "removed": len(gone)}

    handlers = (
        Show,
        ReadPath,
        Create,
        EnvAdd,
        EnvRemove,
        EnvStatus,
        EnvSync,
        EnvReset,
        EnvDownload,
    )
    handlers += (List, EnvDoctor, EnvTest, Trash, EnvGcStore)
    return ModuleSpec("storage", StorageConfig, handlers)


def no_scope(scope: str) -> HandlerError:
    return HandlerError(ErrorCategory.NOT_FOUND, "SCOPE_NOT_FOUND", f"no scope {scope!r}", "fix")


def not_in(what: str, scope: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "NOT_IN_RUNTIME",
        f"{what} is not installed in runtime {scope}",
        "It has features: ...",
    )


def failure(code: str, category: ErrorCategory = ErrorCategory.EXTERNAL) -> HandlerError:
    return HandlerError(category, code, f"storage says {code}", f"fix {code}")


# -- a checkout with plugins and kits ----------------------------------------------------------


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(f'"{v}"' for v in values) + "]"


def add_plugin(
    ck: Path,
    name: str,
    *,
    extras: dict[str, list[str]] | None = None,
    features: dict[str, str] | None = None,
    internal: bool = False,
    tags: tuple[str, ...] = (),
) -> Path:
    folder = ck / "plugins" / name
    folder.mkdir(parents=True)
    lines = [
        "[project]",
        f'name = "toft-{name}"',
        'version = "0.1.0"',
        'dependencies = ["toft"]',
        "",
        "[project.optional-dependencies]",
        *(f"{k} = {_toml_list(v)}" for k, v in (extras or {"run": []}).items()),
        "",
        "[tool.toft]",
        *(["internal = true"] if internal else []),
        f'title = "{name.title()}"',
        f'summary = "The {name} plugin."',
        f'module = "{name}"',
        f"tags = {_toml_list(list(tags))}",
    ]
    if features:
        lines += ["", "[tool.toft.features]", *(f'{k} = "{v}"' for k, v in features.items())]
    (folder / "pyproject.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


def add_kit(
    ck: Path, where: str, name: str, deps: list[str], *, tags: tuple[str, ...] = ()
) -> Path:
    folder = ck / "toolkit" / where / name
    folder.mkdir(parents=True)
    kind = '\nkind = "utility"\nshape = "check"' if where == "utils" else ""
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "kit-{name}"\nversion = "0.1.0"\ndependencies = {_toml_list(deps)}\n'
        f'\n[tool.kit]\ntitle = "{name.title()} kit"\nsummary = "What {name} does."\n'
        f'script = "{name}.py"{kind}\ntags = {_toml_list(list(tags))}\n',
        encoding="utf-8",
    )
    return folder


def make_checkout(ck: Path, *, toolkit: bool = True) -> Path:
    """db (oracle, postgres), dataset, the internal echo and, with `toolkit`, the toolkit
    plugin; kits activemq (a tool), csvdoctor and fixedwidth (utilities)."""
    add_plugin(
        ck,
        "db",
        extras={
            "run": ["pyarrow>=26,<27"],
            "oracle": ["oracledb>=3,<4"],
            "postgres": ["psycopg>=3"],
        },
        features={"oracle": "Oracle databases (oracledb)", "postgres": "PostgreSQL (psycopg)"},
        tags=("sql",),
    )
    add_plugin(ck, "dataset", extras={"run": ["deltalake>=1,<2"]})
    add_plugin(ck, "echo", internal=True)
    if toolkit:
        add_plugin(ck, "toolkit", features={"run": "The toolkit's catalog."})
    add_kit(ck, "tools", "activemq", ["stomp-py>=8.1,<10"], tags=("messaging",))
    add_kit(ck, "utils", "csvdoctor", [])
    add_kit(ck, "utils", "fixedwidth", ["pyarrow>=26,<27"])
    (ck / "toolkit" / "tools" / "README.md").write_text("not a kit\n", encoding="utf-8")
    return ck


# -- fixtures -----------------------------------------------------------------------------------


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str) -> Issue:
    assert result.status is Status.FAILED, result.report
    assert result.errors[0].code == code, result.errors
    assert result.errors[0].hint
    return result.errors[0]


@pytest.fixture(name="storage")
def storage_fixture() -> FakeStorage:
    return FakeStorage()


@pytest.fixture(name="checkout")
def checkout_fixture(tmp_path, monkeypatch) -> Path:
    """A checkout of its own (`make_checkout`): the runtimes module reads its catalog there."""
    ck = make_checkout(tmp_path / "checkout")
    monkeypatch.setattr(runtimes_common, "checkout", lambda: ck)
    monkeypatch.setattr(core_checkout, "checkout", lambda: ck)
    return ck


def acme() -> TenantContext:
    """Tenant acme, which the `tenant` fixture creates: where every test's runtimes live."""
    return TenantContext.at(toft_home(), "acme")


def row(name: str) -> RuntimeRow | None:
    """Runtime `name`'s row in acme's catalog, as it is now."""
    with RuntimeCatalog.for_tenant(acme()) as cat:
        return cat.get(name)


def rows() -> list[RuntimeRow]:
    with RuntimeCatalog.for_tenant(acme()) as cat:
        return cat.all()


def set_row(name: str, **changes: Any) -> None:
    """Change runtime `name`'s row in place, as a test's setup (no lock, no storage)."""
    with RuntimeCatalog.for_tenant(acme()) as cat:
        cat.update(name, **changes)


def ago(days: float) -> str:
    """The time `days` before now, as the catalog writes one."""
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")


def free(name: str = "default") -> None:
    """Nothing holds runtime `name`: a change gets it at once."""
    with locks.for_change(locks.folder(acme(), name), wait_s=0.1) as gate:
        gate.drain()


@pytest.fixture
def on_wait(monkeypatch) -> Callable[[Callable[[str], None]], None]:
    """`on_wait(then)`: `then(line)` runs each time a runtime lock's wait starts, after its
    line is said on stderr (`runtime NAME: waiting for ...`): the signal a test waits on."""

    def install(then: Callable[[str], None]) -> None:
        real = runtimes_handlers.progress

        def said(name: str, what: str) -> None:
            real(name, what)
            if what.startswith("waiting for "):
                then(what)

        monkeypatch.setattr(runtimes_handlers, "progress", said)

    return install


@pytest.fixture
def tenant(create) -> TenantContext:
    create("acme")
    return acme()


@pytest.fixture(name="spawns")
def spawns_fixture():
    """What the fake `storage.env_spawn` starts (`executor_helpers.Spawns`)."""
    from .executor_helpers import Spawns  # imported here: it imports this module's fakes

    return Spawns()


@pytest.fixture(name="make_d")
def make_d_fixture(storage, checkout, tenant, spawns) -> Iterator[Callable[..., Dispatcher]]:
    """make_d(**configs): a Dispatcher for tenant acme with the runtimes module (and its
    executor), the fake storage with the real temp-scope operations and a fake env_spawn
    (`spawns`), the real artifacts module, run history, the vault (its secrets in memory,
    never the OS keyring), the sessions module (its jobs' grant records) and the echo
    plugin, whose runtime calls run in the fake workers. `history=False` records no run;
    `archived=True` is a session opened once acme was archived."""
    from .executor_helpers import executor_storage  # imported here, as in `spawns`

    made: list[Dispatcher] = []
    secrets = MemorySecrets()  # shared by its Dispatchers

    def make(*, history: bool = True, archived: bool = False, **configs: Any) -> Dispatcher:
        configs.setdefault("vault", VaultConfig(secret_store=secrets))
        runs = RUNS.run_store(tenant, RunsConfig()) if history else NullRunStore()
        disp = Dispatcher(dataclasses.replace(tenant, archived=archived), configs, runs)
        specs = (executor_storage(storage, spawns), RUNTIMES, ARTIFACTS, RUNS, VAULT, SESSIONS)
        for spec in specs:
            disp.register(spec)
        disp.register(toft_echo.MODULE)
        made.append(disp)
        return disp

    yield make
    for disp in made:
        disp.close()


@pytest.fixture(name="d")
def d_fixture(make_d) -> Dispatcher:
    return make_d()
