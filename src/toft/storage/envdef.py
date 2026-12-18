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
import platform
import re
import sys
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from toft.core import checkout as source
from toft.core.checkout import PYPROJECT, RUN, feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import NAME, normal
from toft.core.paths import shown_home
from toft.core.scoped_paths import ScopedPath
from toft.storage import template, wheels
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
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_A_CHECKOUT",
            "toft does not run from a source checkout, which runtimes install toft and its "
            "plugins from",
            "Clone the repository, run uv sync --all-packages --all-extras in it, and start "
            "toft from that checkout: uv run toft.",
        )
    return found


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
    lines += [f"python = {toml_str(d.python)}", f"source = {toml_str(d.source)}", ""]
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
    )


def _bad_runtime_toml(path: ScopedPath, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_RUNTIME_TOML",
        f"runtime.toml of {path.scope} can't be read: {why}",
        "runtime.toml is written by toft: undo the change made by hand, or remove the "
        "runtime and create it again (toft runtimes remove NAME, then toft runtimes "
        "create NAME).",
    )


# -- the checkout and its plugins ------------------------------------------------------------


def venv_python(root: Path) -> Path:
    """The runtime's Python, in its `.venv`."""
    return root / VENV / template.venv_python()


def plugins(ck: Path) -> list[str]:
    folder = ck / "plugins"
    found = folder.iterdir() if folder.is_dir() else ()
    return sorted(p.name for p in found if (p / PYPROJECT).is_file())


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
    against the checkout's plugins."""
    wanted: dict[str, set[str]] = {}
    for t in texts:
        plugin, extras = split_feature(t)
        wanted.setdefault(plugin, set()).update(extras)
    return {p: _feature(ck, p, extras) for p, extras in sorted(wanted.items())}


def _feature(ck: Path, plugin: str, extras: set[str]) -> Feature:
    path = ck / "plugins" / plugin
    try:
        project = tomllib.loads((path / PYPROJECT).read_text(encoding="utf-8"))["project"]
        declared = tuple(sorted(project.get("optional-dependencies", {})))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        known = plugins(ck)
        near = difflib.get_close_matches(plugin, known, n=1)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FEATURE_UNKNOWN",
            f"no plugin {plugin!r} in the checkout",
            (f"Did you mean {near[0]}? " if near else "")
            + f"The features are the plugins in {shown_home(ck / 'plugins')}: "
            f"{', '.join(known) or 'none'}.",
        ) from None
    unknown = sorted(extras - set(declared))
    if unknown:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FEATURE_UNKNOWN",
            f"the {plugin} plugin has no extra {unknown[0]!r}",
            f"Its extras: {', '.join(declared) or 'none'}. Name one as {plugin}[EXTRA].",
        )
    dist = str(project.get("name") or f"{PLUGIN_PREFIX}{plugin}")
    return Feature(plugin, tuple(sorted(extras)), dist, path, declared)


# -- plain packages --------------------------------------------------------------------------


def package_name(spec: str) -> str:
    found = NAME.match(spec)
    return normal(found[0] if found else spec)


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
    """`stale` as a report gives it: {what: {runtime, main}}."""
    return {k: {"runtime": c.runtime, "main": c.main} for k, c in stale.items()}


def drift(d: RuntimeDef, ck: Path) -> Drift:
    """Where runtime `d` no longer matches the checkout `ck`: the checkout it was built from
    (`source`), and each of its plugins' pyproject.toml (`plugins/<name>/pyproject.toml`: a
    change may change its dependencies). Hashes are shortened to 12 characters; a plugin
    gone from the checkout has none. Such a runtime is rebuilt from runtime.toml, never
    changed in place."""
    stale: Drift = {}
    if d.source and d.source != str(ck):
        stale["source"] = Change(d.source, str(ck))
    for plugin in sorted({split_feature(t)[0] for t in d.features}):
        path = ck / "plugins" / plugin / PYPROJECT
        main = wheels.sha256_file(path) if path.is_file() else None
        had = d.plugin_hashes.get(plugin)
        if had is None or main is None or had.lower() != main:
            stale[f"plugins/{plugin}/{PYPROJECT}"] = Change(had and had[:12], main and main[:12])
    return stale


def requirements(feats: Mapping[str, Feature], packages: Sequence[str]) -> list[str]:
    return [TOFT, *(f.requirement for f in feats.values()), *packages]


def this_system() -> str:
    """The PEP 508 marker of main's Python, which the store's wheels are resolved for (the
    download compiles with `--python sys.executable`)."""
    return (
        f"sys_platform == {sys.platform!r} and platform_machine == {platform.machine()!r} "
        f"and implementation_name == {sys.implementation.name!r}"
    )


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
        data = tomllib.loads(project.read_text())
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        return None
    try:
        pins = data["tool"]["uv"]["constraint-dependencies"]
    except (KeyError, TypeError):
        return None
    if not isinstance(pins, list) or not all(isinstance(p, str) for p in pins):
        return None
    return {package_name(p) for p in pins}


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
