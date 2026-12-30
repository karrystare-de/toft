"""Storage's runtime operations (the design, "Environment operations"): the work of its env_*
operations. The handlers (`toft.storage.envhandlers`) check the caller, then hand over to
`EnvOps`. A runtime's definition (`runtime.toml`, its features, the generated
`pyproject.toml`) is `toft.storage.envdef`; uv runs through `toft.storage.envuv`, on the
runner of every uv call toft makes (`toft.storage.uv.run_uv`); the package store and its
fetch are `toft.storage.wheels`.

Every install is offline from the store (`--offline --no-index --find-links
<store>/index.html`), with the store's own uv cache and no uv config file; only
`env_download` downloads. Right before it, every wheel in the store is checked against
store.toml and the index written from what matched (`wheels.checked_store`). Every
write in a runtime or the store goes through the runtimes module's writer, which only these
operations pass (`scopes.scoped(runtime_writer=...)`)."""

from __future__ import annotations

import json
import re
import tempfile
from collections import deque
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from importlib import metadata
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.checkout import LOCK, PLUGINS, feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import normal, package_name, plain_packages, toft_version
from toft.core.paths import TEMP, home_hidden, path_too_long, shown_home
from toft.core.redact import redact
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch.jobs import LOG_FILE
from toft.storage import halfway, lockpins, procs, projects, scopes, temp, temp_folders, wheels
from toft.storage import uv as uvmod
from toft.storage.catalog import ScopeRow, StorageCatalog, now, read_catalog
from toft.storage.envdef import (
    PLUGIN_PREFIX,
    PYPROJECT,
    PYTHON,
    RUNTIME_TOML,
    TOFT,
    VENV,
    Change,
    Drift,
    Feature,
    RuntimeDef,
    buildable,
    checkout,
    drift,
    drift_report,
    features_of,
    known_features,
    locks_for_this_system,
    merge_packages,
    pin_at,
    pinned,
    pinned_names,
    plugin_hashes,
    pyproject_text,
    pytest_pin,
    read_runtime_toml,
    requirements,
    short,
    shown_source,
    shown_stale,
    venv_python,
    write_runtime_toml,
)
from toft.storage.envuv import UNTOUCHED, EnvUv, Ran, failure, refuse_an_old_uv, too_long
from toft.storage.tree import remove_tree
from toft.storage.writing import invalid_params

# The runtime's Python runs isolated: no current folder, script folder, PYTHON* variable or
# user site on its path, so a module dropped in a temp scope can't shadow the venv's.
ISOLATED = "-I"
# what writes in a runtime or the store: the runtimes module, for which these operations act
WRITER = scopes.Requester(scopes.RUNTIMES, {}, {})


@contextmanager
def restoring(path: ScopedPath) -> Iterator[None]:
    """Put `path` back as it was (or remove it) when the block fails."""
    before = path.read_bytes() if path.is_file() else None
    try:
        yield
    except BaseException:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(before)
        raise


@dataclass(frozen=True)
class ScopeFolder:
    """A runtime or the store: its row, its folder (`root`, checked) and the same folder to
    write through (`files`)."""

    row: ScopeRow
    root: Path
    files: ScopedPath

    @property
    def name(self) -> str:
        return self.row.name


@dataclass(frozen=True)
class Fetched:
    """What a child env_download gave: how many wheels it downloaded, the lock's pins the
    project constrains to, and the build backend's wheels it needed."""

    fetched: int
    pins: tuple[str, ...]
    build_wheels: tuple[str, ...]


def spawn_variables(temp: Path) -> dict[str, str]:
    """What the runtime's Python starts with: main's system variables in `ENV_ALLOW` and
    nothing else (no `TOFT_*`, no `PYTHONPATH`), toft's own folders off `PATH`, and `TEMP`,
    `TMP` and `TMPDIR` set to `temp`, the call's temp scope."""
    env = projects.clean_variables(temp)
    env.pop("UV_NO_CONFIG")  # toft's own uv runs need it; the worker runs no uv of toft's
    return env


# -- the operations -------------------------------------------------------------------------


class EnvOps:
    """The env_* operations for one call. `runner` starts uv (hiding the call's network
    secrets), `dispatch` makes a child run, `session` is the calling session's id; `warnings`
    collects what the call reports."""

    def __init__(
        self,
        tenant: TenantContext,
        runner: uvmod.Runner,
        dispatch: Callable[..., Any],
        session: str,
        mark_secret: Callable[[str], None],
    ) -> None:
        self.tenant, self.runner, self.dispatch = tenant, runner, dispatch
        self.session, self.mark_secret = session, mark_secret
        self.warnings: list[Issue] = []
        self.changed = False  # whether the runtime may be another than it was

    # -- scopes ---------------------------------------------------------------------------

    def row_of(self, scope: str) -> ScopeRow:
        """The catalog's row of `scope` (SCOPE_NOT_FOUND when there is none)."""
        name = scopes.validate_scope_name(scope)
        with read_catalog(self.tenant) as cat:
            return scopes.find_scope(cat, name)

    def folder_of(self, row: ScopeRow) -> ScopeFolder:
        """The folder of the runtime or store `row`, checked, and written through the
        runtimes module's writer."""
        root = scopes.checked_folder(self.tenant, row.name)
        files = scopes.scoped(self.tenant, row, writable=True, runtime_writer=WRITER)
        return ScopeFolder(row, root, files)

    def runtime(self, scope: str) -> ScopeFolder:
        """The runtime's folder, refused for any other kind of scope."""
        row = self.row_of(scope)
        if row.kind != "runtime":
            raise _not_a_runtime(f"{row.name} is a {row.kind}, not a runtime")
        return self.folder_of(row)

    def store(self, name: str = scopes.STORE) -> ScopeFolder:
        with read_catalog(self.tenant) as cat:
            missing = cat is None or cat.scope(name) is None
        if missing and name == scopes.STORE:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "STORE_NOT_FOUND",
                f"the package store {scopes.STORE} does not exist",
                "The runtimes module makes it with the first runtime: toft runtimes create NAME",
            )
        row = self.row_of(name)
        if row.kind != "store":
            raise _not_a_runtime(
                f"{row.name} is a {row.kind}, not the package store {scopes.STORE}"
            )
        return self.folder_of(row)

    def made(self, at: ScopeFolder) -> ScopeFolder:
        """`at`, for what changes it: its folder is made again when it was deleted by hand. Such a
        runtime is one that is not built yet, and such a store holds nothing yet."""
        scopes.make_folders(self.tenant.files_root, at.root)
        return at

    def still_there(self, name: str, d: RuntimeDef) -> RuntimeDef:
        """`d`, the definition of runtime `name`, without the plugins and extras that the checkout
        has no more (an update dropped or renamed one, or another branch had it): what is built
        next holds none of them, and a warning names them."""
        kept, gone = known_features(checkout(), d.features)
        if gone:
            which = ", ".join(gone)
            them = "it is" if len(gone) == 1 else "they are"
            again = f"toft runtimes install {short(name)} FEATURE"
            self.warnings.append(
                Issue(
                    "FEATURE_GONE",
                    f"runtime {short(name)} held {which}, which the checkout has no more: {them} "
                    "left out of it",
                    "Nothing to do, unless it has another name now (toft runtimes plugins): "
                    f"{again}",
                )
            )
        return replace(d, features=kept)

    def scratch(self) -> Path:
        """`temp/envs/`: where uv's TEMP points, and env_test's logs are kept."""
        return Path(temp_folders.made(self.tenant, temp_folders.ENVS).os_path_to_write())

    def uv(self, at: ScopeFolder, store: ScopeFolder) -> EnvUv:
        """uv acting on `at` (a runtime, or the store), with the clean variables (`ENV_ALLOW`,
        no `TOFT_*`, TEMP in the tenant's `temp/envs/`, `UV_NO_CONFIG=1`) and the store's own
        cache, so no tenant installs from another's."""
        found = projects.uv_command()
        env = {
            **projects.clean_variables(self.scratch()),
            "UV_CACHE_DIR": str(store.root / wheels.UV_CACHE),
        }
        refuse_an_old_uv(found, lambda: self.asked(found, env))
        project = uvmod.Project(at.row, at.root, at.files, PYTHON, found, env)
        return EnvUv(self.runner, project, store.root / wheels.INDEX)

    def asked(self, uv: str, env: Mapping[str, str]) -> str:
        """What program `uv` says of its version; "" when it doesn't run."""
        with tempfile.TemporaryFile(dir=self.scratch()) as out:
            try:
                self.runner.spawn_in(self.scratch(), [uv, "--version"], env, stdout=out)
            except OSError:
                return ""
            out.seek(0)
            return out.read().decode("utf-8", "replace")

    def install(
        self, uv: EnvUv, words: Sequence[str], rt: ScopeFolder, d: RuntimeDef, what: str
    ) -> None:
        """uv `words` in the runtime, for definition `d`; why it failed raised. From here on the
        runtime is `changed`, unless uv refused before it touched the venv. A package that lost a
        file since is installed again."""
        self.changed = halfway.drop_half_installed(rt.files / VENV) or self.changed
        ran = uv.install(words, rt.root)
        if ran.code != 0:
            failed = _failed(ran, what, d, rt.name)
            self.changed = self.changed or failed.code not in UNTOUCHED
            raise failed
        self.changed = True

    def checked(self, store: ScopeFolder, d: RuntimeDef) -> None:
        """Right before an install: every wheel in the store checked against store.toml
        (HASH_MISMATCH when one changed) and the index the install reads written."""
        with wheels.store_lock(store.files):
            wheels.checked_store(store.files, d.features, d.packages)

    def fetch_child(self, scope: str | None, d: RuntimeDef, *, refresh: bool = False) -> Fetched:
        """env_download for `d`, as a child run of this one (storage may call it for its own
        operations; nobody else but the runtimes module may)."""
        got = self.dispatch(
            "storage.env_download",
            store=scopes.STORE,
            features=tuple(d.features),
            packages=tuple(d.packages),
            runtime=scope,
            refresh=refresh,
        )
        report = got.report
        return Fetched(int(report["fetched"]), tuple(report["pins"]), tuple(report["build_wheels"]))

    # -- env_download ---------------------------------------------------------------------

    def download(
        self,
        store_name: str,
        features: Sequence[str],
        packages: Sequence[str],
        runtime: str | None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        store = self.made(self.store(store_name))
        user = None if runtime is None else self.runtime(runtime).name
        ck = checkout()
        feats = features_of(ck, features)
        env_uv = self.uv(store, store)
        dists = [wheels.Dist(TOFT, (), ck)]
        dists += [wheels.Dist(f.dist, f.lock_extras, f.path) for f in feats.values()]
        texts = [f.text for f in feats.values()]
        (store.files / wheels.WHEELS).mkdir(exist_ok=True)
        staging = store.files / wheels.STAGING
        staging.mkdir(exist_ok=True)
        with wheels.store_lock(store.files):
            for left in list(staging.iterdir()):  # a fetch that died: nobody else runs
                remove_tree(staging, left.name)
            mine = new_id().lower()
            (staging / mine).mkdir()
            try:
                scratch = Path((staging / mine).os_path_to_write())
                fetch = wheels.Fetch(env_uv, ck, store.files, dists, texts, packages, scratch)
                got = fetch.run(user, refresh=refresh)
            finally:
                remove_tree(staging, mine)
        return {"store": store.name, "runtime": user, "refresh": refresh, **got}

    # -- env_add / env_remove -------------------------------------------------------------

    def add(
        self, scope: str, features: Sequence[str], packages: Sequence[str], expires: int | None
    ) -> dict[str, Any]:
        rt, store, ck = self.made(self.runtime(scope)), self.made(self.store()), checkout()
        written = read_runtime_toml(rt.files / RUNTIME_TOML)
        old = self.still_there(rt.name, written)
        have = features_of(ck, old.features)
        feats = features_of(ck, [*old.features, *features])
        pkgs = merge_packages(old.packages, packages)
        changed = [f for p, f in feats.items() if have.get(p) != f]
        new_pkgs = [s for s in pkgs if s not in old.packages]
        d = replace(
            old,
            features=tuple(f.text for f in feats.values()),
            packages=pkgs,
            # None keeps the expiry; 0 clears it
            expires_after_days=old.expires_after_days if expires is None else expires or None,
        )
        report: dict[str, Any] = {
            "scope": rt.name,
            "features": list(d.features),
            "packages": list(d.packages),
            "expires_after_days": d.expires_after_days,
            "added": [f.text for f in changed] + new_pkgs,
            "fetched": 0,
        }
        if not report["added"]:
            whole = written == old and old.built_at is not None and venv_python(rt.root).is_file()
            gone = self.gone_of(rt, features, packages) if whole else []
            if whole and not gone:
                if d != old:
                    write_runtime_toml(rt.files / RUNTIME_TOML, d)
                return {**report, "note": "nothing to add: the runtime has these already"}
            # never built, or its venv, a plugin or a package is gone: build it as it is
            report["fetched"] = self.rebuild(rt, store, d)
            it = "it was" if len(gone) == 1 else "they were"
            note = f"put back {', '.join(gone)}: {it} gone from the runtime, or not whole"
            return {**report, "note": note} if gone else report
        env_uv = self.uv(rt, store)
        # a new package without an exact version may have a newer release than the store's
        fetched = self.fetch_child(rt.name, d, refresh=not all(map(pinned, new_pkgs)))
        self.checked(store, d)
        with restoring(rt.files / PYPROJECT):
            text = pyproject_text(
                rt.name, ck, requirements(have, old.packages), feats.values(), fetched.pins
            )
            (rt.files / PYPROJECT).write_text(text)
            words = ["add", "--raw", *(f.requirement for f in changed), *new_pkgs]
            self.install(env_uv, words, rt, d, "add")
        self.built(rt, store, d, feats, reset=False, build=fetched.build_wheels)
        return {**report, "fetched": fetched.fetched}

    def gone_of(
        self, rt: ScopeFolder, features: Sequence[str], packages: Sequence[str]
    ) -> list[str]:
        """What is not whole in the runtime's venv, of `features` and `packages`, which it has, and
        of what these need."""
        asked = [f"{PLUGIN_PREFIX}{split_feature(text)[0]}" for text in features]
        asked += map(package_name, packages)
        needed = wheels.lock_closure(_text(rt.files / LOCK) or "", asked)
        return halfway.not_whole(rt.files / VENV, needed)

    def remove(
        self, scope: str, features: Sequence[str], packages: Sequence[str]
    ) -> dict[str, Any]:
        if not features and not packages:
            raise invalid_params(
                "nothing to remove", "Name features (echo, db[oracle]) or packages (requests)."
            )
        rt, store = self.runtime(scope), self.made(self.store())
        old = read_runtime_toml(rt.files / RUNTIME_TOML)
        have = dict(split_feature(t) for t in old.features)
        kept = {p: set(x) for p, x in have.items()}
        whole: list[str] = []
        removed: list[str] = []
        for text in features:
            plugin, extras = split_feature(text)
            if plugin not in kept or not extras <= kept[plugin]:
                raise _not_in(rt.name, old, feature_text(plugin, extras))
            if extras:  # the extras named go; the plugin stays, with any others it has
                kept[plugin] -= extras
            else:
                del kept[plugin]
                whole.append(f"{PLUGIN_PREFIX}{plugin}")  # the plugins' naming rule
            removed.append(feature_text(plugin, extras))
        names = [package_name(s) for s in packages]
        for spec, name in zip(packages, names, strict=True):
            if name not in {package_name(s) for s in old.packages}:
                raise _not_in(rt.name, old, spec)
            removed.append(spec)
        d = replace(
            old,
            features=tuple(feature_text(p, x) for p, x in sorted(kept.items())),
            packages=tuple(s for s in old.packages if package_name(s) not in names),
        )
        d = self.still_there(rt.name, d)
        ck = buildable(checkout())  # before uv removes anything
        fewer = any(p in kept and kept[p] != set(x) for p, x in have.items())
        emptied = not (store.files / wheels.STORE_TOML).is_file()
        differs = drift(old, ck, _text(rt.files / LOCK))
        moved = differs or not locks_for_this_system(rt.files / PYPROJECT)
        rebuilt = bool(fewer or emptied or moved)
        if rebuilt:
            # fewer extras, a store that was deleted by hand (uv installs from it alone), or a
            # project uv remove would keep from another checkout (its paths and pins) or from
            # before Python or the system was updated: write the project from runtime.toml and sync
            self.rebuild(rt, store, d)
        else:
            env_uv = self.uv(rt, store)
            self.checked(store, d)
            with restoring(rt.files / PYPROJECT):
                self.install(env_uv, ["remove", *whole, *names], rt, d, "remove")
            self.built(rt, store, d, features_of(ck, d.features), reset=False, build=None)
        return {
            "scope": rt.name,
            "features": list(d.features),
            "packages": list(d.packages),
            "removed": removed,
            "rebuilt": rebuilt,
        }

    # -- env_sync / env_reset -------------------------------------------------------------

    def sync(self, scope: str) -> dict[str, Any]:
        rt, store = self.made(self.runtime(scope)), self.made(self.store())
        d = self.still_there(rt.name, read_runtime_toml(rt.files / RUNTIME_TOML))
        fetched = self.rebuild(rt, store, d)
        return {"scope": rt.name, "features": list(d.features), "fetched": fetched}

    def reset(self, scope: str, dry_run: bool) -> dict[str, Any]:
        rt, store = self.runtime(scope), self.store()
        d = self.still_there(rt.name, read_runtime_toml(rt.files / RUNTIME_TOML))
        there = rt.files.iterdir() if rt.files.is_dir() else ()  # deleted by hand: nothing
        doomed = sorted(p.name for p in there if p.name != RUNTIME_TOML)
        report = {"scope": rt.name, "features": list(d.features), "packages": list(d.packages)}
        if dry_run:
            return {**report, "dry_run": True, "would_delete": doomed}
        rt, store = self.made(rt), self.made(store)
        # a broken definition, a missing uv or a failed fetch stops it before the delete
        features_of(checkout(), d.features)
        _plain(d.packages, rt.name)
        self.uv(rt, store)
        fetched = self.fetch_child(rt.name, d, refresh=True)  # a rebuild takes newer releases
        self.checked(store, d)
        self.changed = True
        for name in doomed:
            _delete(rt.files, name, rt.name)
        self.sync_project(rt, store, d, fetched, reset=True)
        return {**report, "dry_run": False, "deleted": doomed, "fetched": fetched.fetched}

    def rebuild(self, rt: ScopeFolder, store: ScopeFolder, d: RuntimeDef) -> int:
        """Fetch what `d` needs, then write the project and sync it. Returns the wheels
        fetched."""
        fetched = self.fetch_child(rt.name, d)
        self.checked(store, d)
        self.sync_project(rt, store, d, fetched, reset=False)
        return fetched.fetched

    def sync_project(
        self, rt: ScopeFolder, store: ScopeFolder, d: RuntimeDef, fetched: Fetched, *, reset: bool
    ) -> None:
        """Write the project from `d` with the fetch's pins and sync it offline (the caller
        checked the store first)."""
        ck = checkout()
        feats = features_of(ck, d.features)
        env_uv = self.uv(rt, store)
        with restoring(rt.files / PYPROJECT):
            text = pyproject_text(
                rt.name, ck, requirements(feats, d.packages), feats.values(), fetched.pins
            )
            (rt.files / PYPROJECT).write_text(text)
            self.install(env_uv, ["sync"], rt, d, "sync")
        self.built(rt, store, d, feats, reset=reset, build=fetched.build_wheels)

    def built(
        self,
        rt: ScopeFolder,
        store: ScopeFolder,
        d: RuntimeDef,
        feats: Mapping[str, Feature],
        *,
        reset: bool,
        build: Collection[str] | None,
    ) -> None:
        """After a successful install: the definition, then the store's users. `build`
        is the build backend's wheels the fetch for it needed (None: there was none)."""
        write_runtime_toml(
            rt.files / RUNTIME_TOML,
            replace(
                d,
                built_at=now() if reset or d.built_at is None else d.built_at,
                python=PYTHON,
                source=str(checkout()),
                plugin_hashes=plugin_hashes(feats),
                **lockpins.kept(checkout(), d.features),
            ),
        )
        self.refresh_users(store, rt, build)

    def refresh_users(
        self, store: ScopeFolder, rt: ScopeFolder, build: Collection[str] | None
    ) -> None:
        """store.toml's users from the runtime's lock: it uses the wheels its lock installs,
        and the build backend's wheels its last fetch needed (an editable install builds
        with them). Without a fetch (`build` None) it keeps the build wheels it had."""
        scope = rt.name
        names = wheels.lock_wheels(_text(rt.files / LOCK))
        if names is None:
            self.warnings.append(
                Issue(
                    "STORE_USERS_STALE",
                    f"{scope}'s uv.lock can't be read, so store.toml keeps the wheels it used",
                    f"Rebuild the runtime: toft runtimes reset {short(scope)}",
                )
            )
            return

        def uses(n: str, w: wheels.StoreWheel) -> bool:
            builds = n in build if build is not None else w.build and scope in w.users
            return n in names or builds

        try:
            with wheels.store_lock(store.files):
                wheels.record_users(store.files, scope, uses)
        except HandlerError as exc:
            if exc.code != "STORE_BUSY":
                raise
            # the runtime is installed; its fetch listed it as a user of what it needed
            self.warnings.append(
                Issue(
                    "STORE_USERS_STALE",
                    f"runtime {short(scope)} is installed, but store.toml could not be updated "
                    "with the wheels it uses: another toft process holds the package store",
                    "Nothing to fix now: the next install, uninstall or reset of runtime "
                    f"{short(scope)} records them.",
                )
            )

    # -- env_status / env_doctor / env_test -------------------------------------------------

    def status(self, scope: str, look_inside: bool = False) -> dict[str, Any]:
        """What the runtime is, read from its files only (no process starts): its
        definition, what makes it stale, what its lock installs, the packages added by hand
        that neither the workspace lock nor one exact version pins (`not_pinned`; every one
        when `pins_read` is false), and the exact spec that would pin each at the version
        installed now (`pin_now`). `damaged`: with `look_inside`, the packages of its lock that its
        venv lacks, or has not whole; None when it did not look."""
        rt = self.runtime(scope)
        d = read_runtime_toml(rt.files / RUNTIME_TOML)
        built = venv_python(rt.root).is_file()
        lock = _text(rt.files / LOCK)
        installed = wheels.lock_versions(lock) if lock is not None else None
        if installed is None:
            installed = {}
            if built or lock is not None:
                self.warnings.append(_unreadable(rt.name, LOCK, "its installed versions"))
        read = pinned_names(rt.files / PYPROJECT)
        if read is None:
            self.warnings.append(_unreadable(rt.name, PYPROJECT, "which packages the lock pins"))
        pins = read or set()  # unread: every package added by hand counts as not pinned
        loose = [s for s in d.packages if package_name(s) not in pins and not pinned(s)]
        return {
            "scope": rt.name,
            "built": built,
            "features": list(d.features),
            "packages": list(d.packages),
            "expires_after_days": d.expires_after_days,
            "built_at": d.built_at,
            "python": d.python,
            "source": shown_source(d.source),  # where it was built from, as a message shows it
            "stale": drift_report(drift(d, checkout(), lock)),
            "installed": installed,
            "damaged": halfway.not_whole(rt.files / VENV, installed)
            if look_inside and built
            else None,
            "not_pinned": loose,
            "pins_read": read is not None,
            "pin_now": {
                s: pin_at(s, installed[package_name(s)])
                for s in loose
                if package_name(s) in installed
            },
        }

    def doctor(self, scope: str) -> dict[str, Any]:
        """The worker's doctor in the runtime: its stdout must be exactly one JSON object of
        the doctor's shape, whatever its exit code (an import that calls `os._exit` ends it
        before it writes one). It runs as uv does, through the runner, which hides the
        network variables' values in what it shows and marks them secret."""
        rt = self.runtime(scope)
        py = self.python(rt)
        d = read_runtime_toml(rt.files / RUNTIME_TOML)
        env = spawn_variables(self.scratch())
        out = self.scratch() / f"doctor-{new_id().lower()}.json"
        tail: deque[str] = deque(maxlen=uvmod.TAIL_LINES)
        try:
            with open(out, "wb") as fh:
                argv = [str(py), ISOLATED, "-m", "toft.worker", "--doctor"]
                code = self.runner.spawn_in(rt.root, argv, env, tail=tail, stdout=fh)
            said = out.read_bytes()
        except OSError as exc:
            if path_too_long(exc):
                raise too_long(f"runtime {short(rt.name)}'s Python can't start") from None
            raise _doctor_failed(rt.name, f"gave no answer ({type(exc).__name__})", "") from None
        finally:
            out.unlink(missing_ok=True)
        got = read_answer(said)
        if isinstance(got, str):
            raise _doctor_failed(rt.name, f"{got} (exit {code})", "".join(tail))
        stale = _stale(got, d, checkout(), _text(rt.files / LOCK))
        # nothing in an archived tenant can be changed, and other versions alone stop no call
        wrong = {} if self.tenant.archived and set(stale) == {LOCK} else stale
        if wrong:
            self.warnings.append(_stale_issue(rt.name, wrong))
        if got.failed:
            self.warnings.append(
                Issue(
                    "IMPORT_FAILED",
                    f"in runtime {short(rt.name)}, {', '.join(sorted(got.failed))} failed to "
                    "import",
                    f"Rebuild it: toft runtimes reset {short(rt.name)}; if that does not help, "
                    f"run the plugin's tests there: toft runtimes test {short(rt.name)} PLUGIN",
                )
            )
        return {
            "scope": rt.name,
            "ok": not wrong and not got.failed and code == 0,
            "python": got.python,
            "toft": got.toft,
            "packages": got.packages,
            "failed": got.failed,
            "stale": drift_report(stale),
        }

    def test(self, scope: str, plugin: str) -> dict[str, Any]:
        rt, store = self.runtime(scope), self.store()
        d = read_runtime_toml(rt.files / RUNTIME_TOML)
        name = short(rt.name)
        if plugin not in {split_feature(t)[0] for t in d.features}:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "PLUGIN_NOT_INSTALLED",
                f"the {plugin} plugin is not installed in runtime {name}",
                f"Install it first: toft runtimes install {name} {plugin}",
            )
        if d.built_at is None or not venv_python(rt.root).is_file():
            raise _not_built(rt.name)
        ck = buildable(checkout())
        if stale := drift(d, ck, _text(rt.files / LOCK)):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "RUNTIME_STALE",
                f"runtime {name} does not match main: {_said(stale)}",
                f"Rebuild it first, then run the tests again: toft runtimes reset {name}",
            )
        tests = ck / PLUGINS / plugin / "tests"
        if not tests.is_dir():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "NO_TESTS",
                f"the {plugin} plugin has no tests folder",
                "A plugin's tests live in plugins/<name>/tests (plugins/README.md).",
            )
        pin = pytest_pin(ck)
        env_uv = self.uv(rt, store)
        # pytest runs from an overlay (uv run --with), so the runtime itself stays as it is
        try:
            self.fetch_child(None, RuntimeDef(packages=(pin,)))
        except HandlerError as exc:
            raise _without_pytest(exc, rt.name, plugin, pin) from None
        self.checked(store, d)
        ran = env_uv.run(
            ["run", *env_uv.offline, "--no-python-downloads", "--project", str(rt.root)]
            + ["--no-sync", "--with", pin, "python", "-m", "pytest", "-m", "not integration"]
            + ["-p", "no:cacheprovider", str(tests)],
            cwd=ck,  # the checkout's pytest settings and conftest.py, as in CI
        )
        if ran.code != 0 and re.search(r"(?m)^error:", ran.text):
            failed = failure(ran, what="run", features=[plugin], runtime=rt.name)
            raise _without_pytest(failed, rt.name, plugin, pin)
        if ran.code != 0:
            raise self.tests_failed(rt.name, plugin, ran, env_uv.project.env)
        return {"scope": rt.name, "plugin": plugin, "exit_code": 0, "passed": True}

    def tests_failed(
        self, scope: str, plugin: str, ran: Ran, env: Mapping[str, str]
    ) -> HandlerError:
        """TESTS_FAILED, saying where pytest's output is: above, as the call showed it, and
        its end (redacted) kept in the tenant's `temp/envs/`, for a notebook that shows
        none."""
        text = redact(ran.text, uvmod.network_secrets(env))
        log = temp_folders.made(self.tenant, temp_folders.ENVS) / _log_name(scope, plugin)
        log.write_text(text)
        message = f"the {plugin} plugin's tests failed in runtime {short(scope)} "
        message += f"(pytest exit {ran.code})"
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines:  # pytest's last line: how many failed
            message += f": {lines[-1][: uvmod.REASON_CHARS]}"
        compare = (
            f'Compare with main\'s own run: uv run pytest -m "not integration" '
            f"plugins/{plugin}/tests"
        )
        where = (
            "Their output is above, and its end is kept in "
            f"{shown_home(Path(log.os_path_to_read()))}."
        )
        return HandlerError(ErrorCategory.EXTERNAL, "TESTS_FAILED", message, f"{where} {compare}")

    # -- env_spawn ------------------------------------------------------------------------

    def spawn(
        self,
        scope: str,
        argv: Sequence[str],
        temp_scope: str,
        caller: str | None,
        *,
        outlives_main: bool = False,
    ) -> tuple[dict[str, Any], procs.RuntimeProcess]:
        """Start the runtime's Python, isolated (`-I`: no module from the temp folder or
        the user's site shadows the venv's), with `argv`, stdin, stdout and stderr as pipes,
        in the call's temp scope (TEMP, TMP and TMPDIR point at it) with the clean
        variables, outside main's console group (`procs.start`): a Ctrl+C in main's
        terminal reaches main alone, which stops the worker through its channel, and
        `kill()` ends what it started too. A cursor's ends with main; one that `outlives_main`
        (a job's) has its stderr appended to the temp scope's worker.log. The report names it
        for any process: `started` (its start time) and `job_object` (Windows: its job
        object's name), and says whether it ends with main (`ends_with_main`: it does not
        outlive main, or main's job object let it not break away)."""
        rt = self.runtime(scope)
        py = self.python(rt)
        holder = self.tenant.session_tenant  # where this session's temp scopes are
        with StorageCatalog.for_tenant(holder) as cat:
            row = cat.temp(temp_scope)
            if row is None:
                raise _no_temp_scope(cat, temp_scope, holder)
        temp.check_use(row, caller, self.session)
        place = temp_folders.folder(holder, temp_folders.SCOPES, row.name)
        if place is None:
            raise _temp_gone(row.name, rt.name)
        folder = Path(place.os_path_to_write())
        env = spawn_variables(folder)
        log = folder / LOG_FILE if outlives_main else None
        try:
            proc = procs.start(
                [str(py), ISOLATED, *argv], cwd=folder, env=env, log=log, outlive_main=outlives_main
            )
        except OSError as exc:
            raise _not_started(rt.name, row.name, folder, exc) from None
        report: dict[str, Any] = {"scope": rt.name, "temp": row.name, "pid": proc.pid}
        identity = proc.identity()
        report.update(
            started=identity.started,
            job_object=identity.job_object,
            ends_with_main=proc.ends_with_main,
        )
        return report, proc

    def python(self, rt: ScopeFolder) -> Path:
        py = venv_python(rt.root)
        if not py.is_file():
            raise _not_built(rt.name)
        return py


# -- small helpers --------------------------------------------------------------------------


def _text(path: ScopedPath) -> str | None:
    """`path`'s text, or None when there is none (or it can't be read as text)."""
    try:
        return path.read_text()
    except (FileNotFoundError, UnicodeDecodeError):
        return None


def _log_name(scope: str, plugin: str) -> str:
    """env_test's log of runtime `scope` and `plugin`: `test-<runtime>-<plugin>.log`."""
    return f"test-{short(scope)}-{plugin}.log"


def _plain(packages: Sequence[str], scope: str) -> None:
    """runtime.toml's packages, checked as a param's are, before a reset deletes anything."""
    try:
        plain_packages(packages, flag="runtime.toml package")
    except HandlerError as exc:
        raise HandlerError(
            exc.category,
            "BAD_RUNTIME_TOML",
            f"runtime.toml of {scope}: {exc.message}",
            exc.hint,
        ) from None


def _delete(holder: ScopedPath, name: str, scope: str) -> None:
    """Delete `name` in a runtime for env_reset. A failure leaves the runtime half-deleted:
    only a reset that succeeds makes it whole again."""
    try:
        remove_tree(holder, name)
    except OSError as exc:
        short_name = short(scope)
        if scopes.busy_error(exc, name) is not None:
            code, why = "RESOURCE_BUSY", "is open in another program"
            hint = (
                f"Close the session or notebook kernel using runtime {short_name}, then reset "
                f"it again: toft runtimes reset {short_name}"
            )
        else:
            code, why = "RESET_FAILED", f"could not be deleted ({type(exc).__name__})"
            hint = (
                f"Check that nothing holds the runtime's folder, then reset it again: toft "
                f"runtimes reset {short_name}"
            )
        raise HandlerError(
            ErrorCategory.RESOURCE,
            code,
            f"{name} in runtime {short_name} {why}, so the runtime is half-deleted until it "
            "is reset",
            hint,
        ) from None


def _no_temp_scope(cat: StorageCatalog, name: str, holder: TenantContext) -> HandlerError:
    """No temp scope `name` here: another tenant's, gone (its row too: a sweep), or a name
    that is no temp scope."""
    if temp_folders.NAME.fullmatch(name) and cat.scope(name) is None:
        if _another_tenants(holder, name):
            return HandlerError(
                ErrorCategory.PERMISSION,
                "OTHER_TENANT_TEMP_SCOPE",
                f"temp scope {name} is not one of tenant {holder.name}'s, so the runtime's "
                "Python can't start in it",
                "A call's runtime starts in a temp scope of the session's own tenant: make it "
                "with storage.temp_create in this session.",
            )
        return _temp_gone(name, None)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_TEMP_SCOPE",
        f"{temp_folders.shown(name)} is not a temp scope",
        "env_spawn runs a call in the temp scope made for it with storage.temp_create.",
    )


def _another_tenants(holder: TenantContext, name: str) -> bool:
    """Whether another tenant's temp folder holds a temp scope `name` (only whether: nothing
    of it is read)."""
    tenants = Path(holder.root).parent
    try:
        others = [t for t in tenants.iterdir() if t.name != holder.name]
    except OSError:
        return False
    return any((t / TEMP / temp_folders.SCOPES / name).is_dir() for t in others)


def _temp_gone(name: str, scope: str | None) -> HandlerError:
    which = f"runtime {short(scope)}'s Python" if scope else "the runtime's Python"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TEMP_SCOPE_GONE",
        f"temp scope {name} is gone, so {which} can't start in it",
        "Something deleted it while the call ran (a sweep, a cleanup, or by hand); the "
        "runtime is fine. Run the call again: it gets a new temp scope.",
    )


def _not_started(scope: str, temp_name: str, folder: Path, exc: OSError) -> HandlerError:
    """Why the runtime's Python did not start: a path too long, the call's temp folder gone
    (run the call again), the machine (no memory left for one: again too), or the runtime
    itself (rebuild it)."""
    if path_too_long(exc):
        return too_long(f"runtime {short(scope)}'s Python can't start")
    if not folder.is_dir():
        return _temp_gone(temp_name, scope)
    number = getattr(exc, "winerror", None)
    said = f"{type(exc).__name__}, Windows error {number}" if number else type(exc).__name__
    return HandlerError(
        ErrorCategory.RESOURCE,
        "SPAWN_FAILED",
        f"runtime {short(scope)}'s Python can't start ({said})",
        f"Run the call again. If that fails too, rebuild the runtime: toft runtimes reset "
        f"{short(scope)}",
    )


def _failed(ran: Ran, what: str, d: RuntimeDef, scope: str) -> HandlerError:
    return failure(ran, what=what, features=d.features, packages=d.packages, runtime=scope)


@dataclass(frozen=True)
class DoctorAnswer:
    """The worker's doctor's answer: toft's and Python's versions, each package's version,
    and what failed to import (its name to the error's type)."""

    toft: str
    python: str
    packages: dict[str, str]
    failed: dict[str, str]


def read_answer(out: bytes) -> DoctorAnswer | str:
    """The doctor's stdout as its answer, or what came instead of one JSON object of its
    shape (ticket 22's rule: anything else is a doctor that failed)."""
    text = out.decode("utf-8", "replace").strip()
    decoder = json.JSONDecoder()
    try:
        got, end = decoder.raw_decode(text)
    except ValueError:
        return "gave no answer"
    if rest := text[end:].strip():
        try:
            decoder.raw_decode(rest)
        except ValueError:
            return "printed text after its answer"
        return "gave more than one answer"
    if not isinstance(got, dict):
        return "gave an answer that is no JSON object"
    for key in ("toft", "python"):
        if not isinstance(got.get(key), str):
            return f"answered in another shape: its {key} is no text"
    for key in ("packages", "failed"):
        if not _names(got.get(key)):
            return f"answered in another shape: its {key} is no object of names and texts"
    return DoctorAnswer(got["toft"], got["python"], dict(got["packages"]), dict(got["failed"]))


def _names(value: object) -> bool:
    """Whether `value` is a JSON object of names and texts."""
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    )


def _stale(got: DoctorAnswer, d: RuntimeDef, ck: Path, own: str | None) -> Drift:
    """What differs between the runtime and main: toft's version and each plugin's (from
    the doctor's answer `got`), then what `drift` finds (the checkout it was built from,
    its plugins' pyproject.toml)."""
    stale: Drift = {}
    if got.toft != (main := toft_version()):
        stale[TOFT] = Change(got.toft, main)
    for name, version in got.packages.items():
        if not normal(name).startswith(PLUGIN_PREFIX):
            continue
        try:
            mine = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        if mine != version:
            stale[name] = Change(version, mine)
    return {**stale, **drift(d, ck, own)}


def _said(stale: Drift) -> str:
    """What is stale, in a message: a checkout's folder with the home folder as `~`."""
    return ", ".join(
        f"{k} {shown_stale(k, c.runtime) or 'not known'} (main: {shown_stale(k, c.main) or 'gone'})"
        for k, c in sorted(stale.items())
    )


def _stale_issue(scope: str, stale: Drift) -> Issue:
    return Issue(
        "RUNTIME_STALE",
        f"runtime {short(scope)} does not match main: {_said(stale)}",
        f"Rebuild it: toft runtimes reset {short(scope)}",
    )


def _unreadable(scope: str, file: str, what: str) -> Issue:
    return Issue(
        "LOCK_UNREADABLE",
        f"runtime {short(scope)}'s {file} can't be read or has another shape, so {what} "
        "can't be shown",
        f"Rebuild the runtime: toft runtimes reset {short(scope)}",
    )


def _without_pytest(exc: HandlerError, scope: str, plugin: str, pin: str) -> HandlerError:
    """`exc`, when the store lacks pytest (or what it needs) for env_test, with a hint that
    gets it there: `toft runtimes download` takes features, not pytest."""
    if exc.code != "PACKAGES_UNAVAILABLE":
        return exc
    hint = (
        f"The tests run with {pin} from the package store, which lacks it or a package it "
        f"needs. Run them once while online, which fetches it: toft runtimes test "
        f"{short(scope)} {plugin}. Behind a proxy or a package mirror, set HTTPS_PROXY (and "
        "SSL_CERT_FILE for its certificate) and UV_INDEX_URL in the shell that starts toft."
    )
    return HandlerError(exc.category, exc.code, exc.message, hint)


def _not_a_runtime(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_RUNTIME",
        message,
        "Environment operations change runtimes (runtimes/NAME) and fetch into the package "
        f"store ({scopes.STORE}); make a runtime with: toft runtimes create NAME. A project "
        "installs its own packages: toft storage run PROJECT",
    )


def _doctor_failed(scope: str, said: str, stderr: str) -> HandlerError:
    """DOCTOR_FAILED: what the doctor `said` instead of its answer, and the end of its
    stderr (each line scrubbed as it was shown)."""
    why = home_hidden(uvmod.reason(stderr))
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "DOCTOR_FAILED",
        f"the worker's doctor in runtime {short(scope)} {said}" + (f": {why}" if why else ""),
        f"Rebuild the runtime: toft runtimes reset {short(scope)}",
    )


def _not_built(scope: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "RUNTIME_NOT_BUILT",
        f"runtime {short(scope)} has no {VENV} yet",
        f"Build it: toft runtimes reset {short(scope)}",
    )


def _not_in(scope: str, d: RuntimeDef, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "NOT_IN_RUNTIME",
        f"{what} is not installed in runtime {short(scope)}",
        f"It has features: {', '.join(d.features) or 'none'}; packages: "
        f"{', '.join(d.packages) or 'none'}.",
    )


def not_for(operation: str, caller: str | None) -> HandlerError:
    """The refusal for any caller but the runtimes module."""
    who = f"the {caller} module" if caller else "a direct call"
    return HandlerError(
        ErrorCategory.PERMISSION,
        "SCOPE_OWNED",
        f"{operation} belongs to the {scopes.RUNTIMES} module; {who} can't run it",
        "Change runtimes with toft runtimes (toft runtimes --help); a plugin's call gets "
        "its runtime from the executor.",
    )
