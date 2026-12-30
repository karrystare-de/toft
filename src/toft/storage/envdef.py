"""A runtime's definition (the design, "Runtime scopes and the package store"): `runtime.toml`,
the checkout it installs toft and its plugins from, its features and plain packages, and the
`pyproject.toml` generated from them. Nothing here runs uv; the operations are in
`toft.storage.envs`.

A runtime is `runtimes/<name>`: `runtime.toml` (its whole definition), a generated
`pyproject.toml` (`package = false`, locked for this system only) that installs `toft` (no
extras) and its plugins as editable path installs from the checkout main runs from, `uv.lock`
and `.venv/`. `drift` says whether a runtime still matches the checkout."""

from __future__ import annotations

import difflib
import os
import platform
import re
import sys
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.core import checkout as source
from toft.core.checkout import (
    LOCK,
    PLUGINS,
    PYPROJECT,
    RUN,
    bad_project,
    feature_text,
    not_a_checkout,
    plugin_project,
    plugin_projects,
    split_feature,
)
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import package_name
from toft.core.paths import shown_home
from toft.core.scoped_paths import ScopedPath
from toft.storage import lockpins, template, wheels
from toft.storage.envuv import short
from toft.storage.scopes import toml_str

RUNTIME_TOML = "runtime.toml"
VENV = ".venv"
PYTHON = "3.12"
TOFT = "toft"
PLUGIN_PREFIX = "toft-"  # a plugin's distribution: toft-<name> (plugins/README.md)
HEAD = re.compile(r"\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*(\[[^\]]*\])?")  # a name, its extras


def checkout() -> Path:
    """The source checkout main runs from: runtimes install toft and its plugins from it, as
    editable path installs. NOT_A_CHECKOUT when main is not installed from one."""
    found = source.checkout()
    if found is None or not (found / "src").is_dir():
        raise not_a_checkout()
    return found


def buildable(ck: Path) -> Path:
    """`ck`, when uv can build runtimes from it. uv reads every plugin's pyproject.toml (each
    is a member of the checkout's workspace) to install any of them, toft too, so one it
    can't read stops every lock and sync: BAD_PROCESSOR, before anything changes."""
    for found in plugin_projects(ck):
        if found.stops_uv:
            raise bad_project(found)
    return ck


# -- runtime.toml ----------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RuntimeDef:
    """A runtime's whole definition: reset deletes everything else and rebuilds from it."""

    features: tuple[str, ...] = ()  # plugins with their extras: "db[oracle]", "echo"
    packages: tuple[str, ...] = ()  # plain libraries added by hand: "requests>=2"
    expires_after_days: int | None = None
    built_at: str | None = None  # when it was last built (ISO time, UTC)
    python: str = PYTHON
    source: str = ""  # the checkout it was built from
    plugin_hashes: Mapping[str, str] = field(default_factory=dict)  # plugin -> sha256
    lock_file: str = ""  # the sha256 of the checkout's uv.lock, and of what it takes from that
    lock_pins: str = ""


def runtime_toml_text(d: RuntimeDef) -> str:
    lines = [
        "# Written by toft: this runtime's whole definition. toft runtimes reset rebuilds",
        "# everything else from it; change it with toft runtimes install / uninstall.",
        "features = [" + ", ".join(toml_str(f) for f in d.features) + "]",
        "packages = [" + ", ".join(toml_str(p) for p in d.packages) + "]",
    ]
    if d.expires_after_days is not None:
        lines.append(f"expires_after_days = {d.expires_after_days}")
    if d.built_at is not None:
        lines.append(f"built_at = {toml_str(d.built_at)}")
    lines += [f"python = {toml_str(d.python)}", f"source = {toml_str(d.source)}"]
    if d.lock_pins:
        lines.append(f"lock_file = {toml_str(d.lock_file)}")
        lines.append(f"lock_pins = {toml_str(d.lock_pins)}")
    lines.append("")
    lines.append("[plugin_hashes]")
    lines += [f"{toml_str(k)} = {toml_str(v)}" for k, v in sorted(d.plugin_hashes.items())]
    return "\n".join(lines) + "\n"


def write_runtime_toml(path: ScopedPath, d: RuntimeDef) -> None:
    """Write `runtime.toml` whole (staged, then moved into place)."""
    path.write_text(runtime_toml_text(d))


def read_runtime_toml(path: ScopedPath) -> RuntimeDef:
    """The definition in `path`; a runtime nothing was installed in yet has none (empty).
    Fields it does not know are ignored."""
    try:
        data = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return RuntimeDef()
    except (OSError, ValueError) as exc:  # TOMLDecodeError and UnicodeDecodeError too
        raise _bad_runtime_toml(path, f"it is not TOML ({type(exc).__name__})") from None
    return runtime_def(data, path)


def runtime_def(data: Mapping[str, Any], path: ScopedPath) -> RuntimeDef:
    """`runtime.toml`'s fields, each of its type (BAD_RUNTIME_TOML otherwise)."""

    def texts(key: str) -> tuple[str, ...]:
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise _bad_runtime_toml(path, f"{key} must be a list of strings")
        return tuple(value)

    def text(key: str, default: str | None) -> str | None:
        value = data.get(key, default)
        if value is not None and not isinstance(value, str):
            raise _bad_runtime_toml(path, f"{key} must be a string")
        return value

    days = data.get("expires_after_days")
    if days is not None and (type(days) is not int or days < 1):
        raise _bad_runtime_toml(path, "expires_after_days must be a whole number of days")
    hashes = data.get("plugin_hashes", {})
    if not isinstance(hashes, dict) or not all(isinstance(v, str) for v in hashes.values()):
        raise _bad_runtime_toml(path, "plugin_hashes must map plugin names to strings")
    return RuntimeDef(
        features=texts("features"),
        packages=texts("packages"),
        expires_after_days=days,
        built_at=text("built_at", None),
        python=text("python", PYTHON) or PYTHON,
        source=text("source", "") or "",
        plugin_hashes=dict(hashes),
        lock_file=text("lock_file", "") or "",
        lock_pins=text("lock_pins", "") or "",
    )


def _bad_runtime_toml(path: ScopedPath, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_RUNTIME_TOML",
        f"runtime.toml of {path.scope} can't be read: {why}",
        "runtime.toml is written by toft: undo the change made by hand. Or delete it, which "
        f"empties the runtime, and rebuild it: toft runtimes reset {short(path.scope)}; then "
        f"install its features again: toft runtimes install {short(path.scope)} FEATURE",
    )


# -- the checkout and its plugins ------------------------------------------------------------


def venv_python(root: Path) -> Path:
    """The runtime's Python, in its `.venv`."""
    return root / VENV / template.venv_python()


def plugins(ck: Path) -> list[str]:
    return [p.name for p in plugin_projects(ck) if not p.stops_uv]


@dataclass(frozen=True)
class Feature:
    """A plugin a runtime installs, with the extras named for it (`db[oracle]`)."""

    plugin: str
    extras: tuple[str, ...]  # sorted, without `run` (always installed when declared)
    dist: str  # its distribution: toft-<plugin>
    path: Path  # its folder in the checkout
    declared: tuple[str, ...]  # every extra it has

    @property
    def text(self) -> str:
        return feature_text(self.plugin, self.extras)

    @property
    def lock_extras(self) -> tuple[str, ...]:
        return ((RUN,) if RUN in self.declared else ()) + self.extras

    @property
    def requirement(self) -> str:
        extras = self.lock_extras
        return self.dist + (f"[{','.join(extras)}]" if extras else "")


def features_of(ck: Path, texts: Iterable[str]) -> dict[str, Feature]:
    """The features named, one per plugin (extras merged, as uv merges them), checked
    against the checkout's plugins, which uv must be able to read (`buildable`)."""
    buildable(ck)
    wanted: dict[str, set[str]] = {}
    for t in texts:
        plugin, extras = split_feature(t)
        wanted.setdefault(plugin, set()).update(extras)
    return {p: _feature(ck, p, extras) for p, extras in sorted(wanted.items())}


def known_features(ck: Path, texts: Iterable[str]) -> tuple[tuple[str, ...], list[str]]:
    """The features of `texts` that the checkout still has, each without the extras it has no
    more; and what is gone (`mine`, `db[mssql]`). A plugin whose pyproject.toml can't be read is
    not gone: `buildable` says what is wrong with it."""
    kept, gone = [], []
    for text in texts:
        plugin, extras = split_feature(text)
        found = plugin_project(ck, plugin)
        if found is None:
            gone.append(feature_text(plugin, extras))
            continue
        declared = found.project.get("optional-dependencies")
        lost = extras - set(declared) if isinstance(declared, dict) else set(extras)
        if found.stops_uv:
            lost = set()
        kept.append(feature_text(plugin, extras - lost))
        gone += [feature_text(plugin, lost)] if lost else []
    return tuple(kept), gone


def _feature(ck: Path, plugin: str, extras: set[str]) -> Feature:
    found = plugin_project(ck, plugin)
    project = found.project if found is not None else {}
    optional = project.get("optional-dependencies")
    if not project or not isinstance(optional, dict | None):
        known = plugins(ck)
        near = difflib.get_close_matches(plugin, known, n=1)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FEATURE_UNKNOWN",
            f"no plugin {plugin!r} in the checkout",
            (f"Did you mean {near[0]}? " if near else "")
            + f"The features are the plugins in {shown_home(ck / PLUGINS)}: "
            f"{', '.join(known) or 'none'}.",
        )
    declared = tuple(sorted(optional or {}))
    unknown = sorted(extras - set(declared))
    if unknown:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FEATURE_UNKNOWN",
            f"the {plugin} plugin has no extra {unknown[0]!r}",
            f"Its extras: {', '.join(declared) or 'none'}. Name one as {plugin}[EXTRA].",
        )
    dist = str(project.get("name") or f"{PLUGIN_PREFIX}{plugin}")
    return Feature(plugin, tuple(sorted(extras)), dist, ck / PLUGINS / plugin, declared)


# -- plain packages --------------------------------------------------------------------------


def pinned(spec: str) -> bool:
    """Whether `spec` names one exact version (`requests==2.32.3`): the store can't hold an
    older release of it than the index, so it is resolved from the store first."""
    req = spec.split(";", 1)[0]
    found = wheels.PIN.search(req)
    return found is not None and "*" not in found[1] and "," not in req


def pin_at(spec: str, version: str) -> str:
    """`spec` pinned at one exact `version`, its name, extras and marker kept:
    `requests[socks]>=2` -> `requests[socks]==2.32.3`."""
    req, sep, marker = spec.partition(";")
    head = HEAD.match(req)
    named = head[0].replace(" ", "") if head else package_name(spec)
    return f"{named}=={version}" + (f";{marker}" if sep else "")


def merge_packages(old: Sequence[str], new: Sequence[str]) -> tuple[str, ...]:
    """`old` with `new` added; a package named again takes its new requirement."""
    merged = {package_name(s): s for s in old}
    merged.update({package_name(s): s for s in new})
    return tuple(merged[n] for n in sorted(merged))


# -- the generated project -------------------------------------------------------------------


def plugin_hashes(feats: Mapping[str, Feature]) -> dict[str, str]:
    """The SHA-256 of each plugin's pyproject.toml: a change means its dependencies may
    have changed, so the runtime needs a sync."""
    return {p: wheels.sha256_file(f.path / PYPROJECT) for p, f in feats.items()}


@dataclass(frozen=True)
class Change:
    """One way a runtime differs from main: what the runtime has, and what main has."""

    runtime: str | None
    main: str | None


type Drift = dict[str, Change]  # what differs (`source`, toft, a plugin) -> how


def drift_report(stale: Drift) -> dict[str, dict[str, str | None]]:
    """`stale` as a report gives it: {what: {runtime, main}}, a checkout's folder shown with
    the home folder as `~` (`shown_stale`)."""
    return {
        k: {"runtime": shown_stale(k, c.runtime), "main": shown_stale(k, c.main)}
        for k, c in stale.items()
    }


def shown_stale(key: str, value: str | None) -> str | None:
    """A stale value as a report or a message shows it: the checkout's folder (`source`)
    with the home folder as `~`, anything else as it is."""
    return shown_source(value) if key == "source" else value


def shown_source(source: str | None) -> str | None:
    """The checkout a runtime was built from, with the home folder as `~`."""
    return shown_home(Path(source)) if source else source


def drift(d: RuntimeDef, ck: Path, own: str | None) -> Drift:
    """Where runtime `d` no longer matches the checkout `ck`: the checkout it was built from
    (`source`), each of its plugins' pyproject.toml (`plugins/<name>/pyproject.toml`: a
    change may change its dependencies), and what it takes from the checkout's lock (`uv.lock`,
    `lockpins`: toft's own dependencies too). `own` is the runtime's own `uv.lock` (None: it can't
    be read), for one from before toft kept what it takes. Hashes are shortened to 12 characters; a
    plugin gone from the checkout has none, nor has the lock of such a runtime. One that no longer
    matches is rebuilt from runtime.toml, never changed in place."""
    stale: Drift = {}
    if d.source and d.source != str(ck):
        stale["source"] = Change(d.source, str(ck))
    for plugin in sorted({split_feature(t)[0] for t in d.features}):
        path = ck / PLUGINS / plugin / PYPROJECT
        main = wheels.sha256_file(path) if path.is_file() else None
        had = d.plugin_hashes.get(plugin)
        if had is None or main is None or had.lower() != main:
            stale[f"plugins/{plugin}/{PYPROJECT}"] = Change(had and had[:12], main and main[:12])

    def has() -> Mapping[str, str] | None:
        return None if own is None else wheels.lock_versions(own)

    if now := lockpins.changed(ck, d.features, d.lock_file, d.lock_pins, has, system()):
        stale[LOCK] = Change(d.lock_pins[:12] or None, now[:12])
    return stale


def requirements(feats: Mapping[str, Feature], packages: Sequence[str]) -> list[str]:
    return [TOFT, *(f.requirement for f in feats.values()), *packages]


def system() -> dict[str, str]:
    """The PEP 508 variables of main's Python on this system."""
    return {
        "sys_platform": sys.platform,
        "os_name": os.name,
        "platform_system": platform.system(),
        "platform_machine": platform.machine(),
        "platform_release": platform.release(),
        "platform_version": platform.version(),
        "implementation_name": sys.implementation.name,
        "implementation_version": _three(sys.implementation.version),
        "platform_python_implementation": platform.python_implementation(),
        "python_full_version": _three(sys.version_info),
    }


def this_system() -> str:
    """The PEP 508 marker of main's Python on this system, which the store's wheels are
    resolved for (the download compiles with `--python sys.executable`). It names every
    variable a package's own marker may (terminado's is `os_name != 'nt'`, cffi's
    `platform_python_implementation != 'PyPy'`): what it leaves open uv solves for as well,
    and the store has nothing for it."""
    return " and ".join(f"{variable} == {value!r}" for variable, value in system().items())


def _three(version: Sequence[Any]) -> str:
    """`3.12.4`: a build of one's own may say `3.12.4+` elsewhere, which is no version."""
    return ".".join(str(part) for part in version[:3])


def pyproject_text(
    scope: str, ck: Path, deps: Sequence[str], feats: Iterable[Feature], pins: Sequence[str]
) -> str:
    """The runtime's generated project: nothing to build itself (`package = false`), toft
    (without main's extras) and its plugins from the checkout, and the lock's versions as
    constraints. It locks for this system only (`environments`): the store holds this
    system's wheels, so a package only another system needs (`tzdata ; sys_platform ==
    'win32'` on Linux) is not there."""
    lines = [
        "# Written by toft from runtime.toml; toft runtimes reset writes it again.",
        "[project]",
        f"name = {toml_str('toft-runtime-' + short(scope))}",
        'version = "0"',
        f'requires-python = ">={PYTHON},<3.13"',
        "dependencies = [",
        *(f"    {toml_str(d)}," for d in deps),
        "]",
        "",
        "[tool.uv]",
        "package = false",
        f"environments = [{toml_str(this_system())}]",
        "constraint-dependencies = [",
        *(f"    {toml_str(p)}," for p in pins),
        "]",
        "",
        "[tool.uv.sources]",
        f"{TOFT} = {{ path = {toml_str(ck.as_posix())}, editable = true }}",
        *(
            f"{toml_str(f.dist)} = {{ path = {toml_str(f.path.as_posix())}, editable = true }}"
            for f in feats
        ),
    ]
    return "\n".join(lines) + "\n"


def pinned_names(project: ScopedPath) -> set[str] | None:
    """The packages the generated project constrains to the workspace lock's versions (its
    `[tool.uv] constraint-dependencies`): none before the runtime is first built (no
    project yet), None when the project can't be read or has another shape."""
    try:
        pins = _uv_table(project)["constraint-dependencies"]
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(pins, list) or not all(isinstance(p, str) for p in pins):
        return None
    return {package_name(p) for p in pins}


def locks_for_this_system(project: ScopedPath) -> bool:
    """Whether the generated project locks for main's Python and system as they are now. A
    new Python or system release ends that, and uv then refuses to run in the project; writing
    it again (`pyproject_text`) settles it."""
    try:
        return _uv_table(project)["environments"] == [this_system()]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _uv_table(project: ScopedPath) -> dict[str, Any]:
    return tomllib.loads(project.read_text())["tool"]["uv"]


def pytest_pin(ck: Path) -> str:
    """`pytest==<version>` from the checkout's lock: the version CI runs the tests with."""
    try:
        lock = source.lock(ck) or {}
        version = next(p["version"] for p in lock["package"] if p.get("name") == "pytest")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "PYTEST_NOT_LOCKED",
            "the checkout's uv.lock has no pytest",
            "Lock the dev dependencies in the checkout: uv lock",
        ) from None
    return f"pytest=={version}"
