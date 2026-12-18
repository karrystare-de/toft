"""The processor catalog (the design, "The plugin catalog"): what a runtime can install, read
from the checkout main runs from (`toft.core.checkout.described`). A plugin is `plugins/<name>/`
(`[tool.toft]`); its features are `<name>` and `<name>[<extra>]`. A kit is a folder under
`toolkit/tools/` or `toolkit/utils/` (`[tool.kit]`); it runs through the toolkit plugin, so its
feature is `toolkit[<kit>]`."""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.checkout import RUN, Described, described, feature_text, split_feature
from toft.core.errors import ErrorCategory, HandlerError

TOOLKIT = "toolkit"  # the plugin that runs kits
PLUGINS = "plugins"
KIT_FOLDERS = ("toolkit/tools", "toolkit/utils")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
KIT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
PLUGINS_HINT = "See them all: toft runtimes plugins"
KITS_HINT = "See them all: toft runtimes plugins --kind kit"

ProcessorKind = Literal["plugin", "kit"]


@dataclass(frozen=True, kw_only=True)
class ProcessorInfo:
    """A plugin or a kit, and the features it gives a runtime (feature -> one-line help)."""

    name: str
    kind: ProcessorKind
    title: str
    summary: str
    features: Mapping[str, str]
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Processors:
    """The processors in a checkout (iterate it), and the ones left out because their
    pyproject.toml is broken: (kind, name) -> why, as a BAD_PROCESSOR issue."""

    processors: tuple[ProcessorInfo, ...] = ()
    broken: Mapping[tuple[ProcessorKind, str], Issue] = field(default_factory=dict)

    def __iter__(self) -> Iterator[ProcessorInfo]:
        return iter(self.processors)

    def warnings(self) -> tuple[Issue, ...]:
        """One warning per broken processor: the rest of the catalog still works."""
        return tuple(
            Issue(i.code, f"{i.message}, so it is left out", i.hint) for i in self.broken.values()
        )

    def refuse(self, kind: ProcessorKind, name: str) -> None:
        """Raise why `name` is left out, when it is broken."""
        if (i := self.broken.get((kind, name))) is not None:
            raise HandlerError(ErrorCategory.INVALID_INPUT, i.code, i.message, i.hint)


def plugin_catalog(checkout: Path, *, internal: bool = False) -> Processors:
    """Every plugin (sorted by name), then every kit, in `checkout`. Plugins only tests use
    (`[tool.toft] internal = true`) are left out unless `internal`. A plugin or kit whose
    pyproject.toml is broken is left out too, and named in `broken`: it blocks only itself."""
    broken: dict[tuple[ProcessorKind, str], Issue] = {}
    plugins: list[ProcessorInfo] = []
    for d in described(PLUGINS, "toft", checkout):
        if d.problem is not None:
            broken[("plugin", d.name)] = _bad(d)
        elif internal or d.tool.get("internal") is not True:
            plugins.append(_plugin(d))
    kits: dict[str, ProcessorInfo] = {}
    for where in KIT_FOLDERS:  # the toolkit's rules keep a tool's and a utility's names apart
        for d in described(where, "kit", checkout):
            if d.name in kits or ("kit", d.name) in broken:
                continue
            if d.problem is not None:
                broken[("kit", d.name)] = _bad(d)
            else:
                kits[d.name] = _kit(d)
    return Processors(tuple(plugins + sorted(kits.values(), key=lambda k: k.name)), broken)


def _bad(d: Described) -> Issue:
    return Issue(
        "BAD_PROCESSOR",
        f"{d.file} {d.problem}",
        "Fix the file, or restore it from git: a plugin describes itself in [tool.toft] "
        "(plugins/README.md), a kit in [tool.kit] (toolkit/tools/README.md).",
    )


def _text(value: Any, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _tags(value: Any) -> tuple[str, ...]:
    return tuple(t for t in value if isinstance(t, str)) if isinstance(value, list) else ()


def _installs(requirements: Any) -> str:
    names = [m[0] for r in requirements or () if isinstance(r, str) and (m := PACKAGE.match(r))]
    return f"installs {', '.join(names)}" if names else "installs nothing beyond toft"


def _plugin(d: Described) -> ProcessorInfo:
    extras = d.project.get("optional-dependencies")
    extras = extras if isinstance(extras, dict) else {}
    helps = d.tool.get("features") if isinstance(d.tool.get("features"), dict) else {}
    features = {d.name: _text(helps.get(RUN), _installs(extras.get(RUN)))}
    for extra in sorted(e for e in extras if e != RUN):
        features[feature_text(d.name, [extra])] = _text(helps.get(extra), _installs(extras[extra]))
    return ProcessorInfo(
        name=d.name,
        kind="plugin",
        title=_text(d.tool.get("title"), d.name),
        summary=_text(d.tool.get("summary"), ""),
        features=features,
        tags=_tags(d.tool.get("tags")),
    )


def _kit(d: Described) -> ProcessorInfo:
    return ProcessorInfo(
        name=d.name,
        kind="kit",
        title=_text(d.tool.get("title"), d.name),
        summary=_text(d.tool.get("summary"), ""),
        features={kit_feature(d.name): _installs(d.project.get("dependencies"))},
        tags=_tags(d.tool.get("tags")),
    )


def kit_feature(kit: str) -> str:
    return f"{TOOLKIT}[{kit}]"


# -- naming what to install -------------------------------------------------------------------


def wanted(catalog: Processors, features: Iterable[str], kits: Iterable[str]) -> list[str]:
    """The features to install, normalized (`DB[oracle,run]` -> `db[oracle]`) and checked
    against the catalog, then each kit as its toolkit feature. Unknown ones are
    FEATURE_UNKNOWN with the close names; a broken one is BAD_PROCESSOR; a kit with no
    toolkit plugin is KIT_NOT_READY."""
    plugins = {p.name: p for p in catalog if p.kind == "plugin"}
    known_kits = {k.name: k for k in catalog if k.kind == "kit"}
    out: list[str] = []
    for text in features:
        plugin, extras = split_feature(text)
        if plugin == TOOLKIT:
            for kit in sorted(extras):
                _known_kit(kit, known_kits, catalog)
            _toolkit_ready(sorted(extras), plugins, catalog)
        elif plugin not in plugins:
            catalog.refuse("plugin", plugin)
            raise _no_plugin(plugin, plugins, known_kits)
        else:
            _known_extras(plugins[plugin], extras)
        out.append(feature_text(plugin, extras))
    named = [_known_kit(kit_name(k), known_kits, catalog) for k in kits]
    if named:
        _toolkit_ready(named, plugins, catalog)
    out += [kit_feature(k) for k in named]
    return list(dict.fromkeys(out))


def normalized(features: Iterable[str], kits: Iterable[str]) -> list[str]:
    """What to uninstall, normalized but not checked: a runtime may hold a feature the
    checkout no longer has, and storage says what it does not hold."""
    out = [feature_text(*split_feature(t)) for t in features]
    out += [kit_feature(kit_name(k)) for k in kits]
    return list(dict.fromkeys(out))


def kit_name(text: str) -> str:
    """A kit's name, in lower case; INVALID_PARAMS for what is no kit's name, never repeating
    it."""
    kit = text.strip().lower()
    if KIT_NAME.fullmatch(kit) is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a kit is not named so",
            "A kit is named after its folder in toolkit/tools or toolkit/utils: fixedwidth. "
            f"{KITS_HINT}",
        )
    return kit


def _known_kit(kit: str, kits: Mapping[str, ProcessorInfo], catalog: Processors) -> str:
    if kit in kits:
        return kit
    catalog.refuse("kit", kit)
    near = difflib.get_close_matches(kit, sorted(kits), n=3)
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "FEATURE_UNKNOWN",
        f"no kit {kit!r} in the toolkit",
        (f"Did you mean {' or '.join(near)}? " if near else "") + KITS_HINT,
    )


def _no_plugin(
    plugin: str, plugins: Mapping[str, ProcessorInfo], kits: Mapping[str, ProcessorInfo]
) -> HandlerError:
    if plugin in kits:
        hint = (
            f"{plugin} is a kit, not a plugin: install it with --kit {plugin} (the feature "
            f"{kit_feature(plugin)})."
        )
    else:
        near = difflib.get_close_matches(plugin, sorted(plugins), n=3)
        hint = (f"Did you mean {' or '.join(near)}? " if near else "") + PLUGINS_HINT
    return HandlerError(
        ErrorCategory.NOT_FOUND, "FEATURE_UNKNOWN", f"no plugin {plugin!r} in the checkout", hint
    )


def _known_extras(plugin: ProcessorInfo, extras: Iterable[str]) -> None:
    for extra in sorted(extras):
        text = feature_text(plugin.name, [extra])
        if text in plugin.features:
            continue
        near = difflib.get_close_matches(text, list(plugin.features), n=1)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FEATURE_UNKNOWN",
            f"the {plugin.name} plugin has no feature {text}",
            (f"Did you mean {near[0]}? " if near else "")
            + f"Its features: {', '.join(plugin.features)}. {PLUGINS_HINT}",
        )


def _toolkit_ready(
    kits: Sequence[str], plugins: Mapping[str, ProcessorInfo], catalog: Processors
) -> None:
    if TOOLKIT not in plugins:
        catalog.refuse("plugin", TOOLKIT)
        raise _kits_not_ready(kits)


def _kits_not_ready(kits: Sequence[str]) -> HandlerError:
    first = kits[0] if kits else "KIT"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "KIT_NOT_READY",
        f"kits run in a runtime through the {TOOLKIT} plugin, which this checkout does not "
        "have yet",
        f"Run the kit on its own meanwhile: uv run --project toolkit kit show {first} "
        "lists its run commands.",
    )
