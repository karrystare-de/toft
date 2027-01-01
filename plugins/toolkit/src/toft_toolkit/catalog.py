"""`toolkit.list`, `toolkit.show` and `toolkit.doctor`, all in main. What they know of the kits is
what each one's `pyproject.toml` says; `show` alone loads a script, of a kit with a platform,
whose settings only the script knows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.checkout import plugin_project
from toft.core.config import field_default, required, type_text
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.programs import find_program
from toft.dispatch import DoctorNote, Handler, Outcome, Request
from toft_toolkit.bundling import Bundle, Cache, Verify
from toft_toolkit.kits import MODULE, Kit, Kits
from toft_toolkit.package import KIT_FIELD, CatalogHandler, toft_kit
from toft_toolkit.script import script_of, slip
from toft_toolkit.zips import ZIP_HANDLERS


def _about(kit: Kit) -> dict[str, Any]:
    return {
        "name": kit.name,
        "kind": kit.kind,
        "title": kit.title,
        "summary": kit.summary,
        "engine": kit.engine,
        "tags": list(kit.tags),
        **_calling(kit),
    }


def _calling(kit: Kit) -> dict[str, Any]:
    """What calling it through toft takes."""
    return {
        "operation": kit.operation,
        "ready": kit.ready,
        "runs_in": kit.runs_in,
        "feature": kit.feature,
        "platform": None if kit.marks is None else kit.marks.platform,
        "standalone": kit.standalone,
    }


def _profile_of(kit: Kit) -> tuple[dict[str, Any], tuple[Issue, ...]]:
    """What a vault profile for `kit` holds, and why that can't be said: only the script
    knows, so a kit with a platform has it loaded."""
    said: dict[str, Any] = {"settings": None, "secrets": None}
    if kit.marks is None or kit.marks.platform is None:
        return said, ()
    try:
        script = script_of(kit)
    except HandlerError as exc:
        return said, (Issue.from_error(exc),)
    said["settings"] = [
        {
            "name": name,
            "type": type_text(script.config_types[f.name]),
            "default": None if required(f) else str(field_default(f)),
            "help": f.metadata.get("help", ""),
        }
        for name, f in script.settings.items()
    ]
    said["secrets"] = list(script.secrets)
    return said, ()


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    kind: Literal["tool", "utility"] | None = field(
        default=None, metadata={"help": "Only the tools (they test a system) or the utilities."}
    )
    tag: str | None = field(default=None, metadata={"help": "Only the kits with this tag."})
    engine: str | None = field(default=None, metadata={"help": "Only the kits for this engine."})
    ready: bool | None = field(
        default=None,
        metadata={"help": "Only the kits toft can run (with --no-ready, the ones it can't yet)."},
    )


class ListKits(CatalogHandler):
    """List the kits: what each does, where it runs, and whether toft can run it yet.

    Any kit runs without toft too, with the `standalone` command of its row."""

    name = "toolkit.list"
    params_cls = ListParams
    reads_only = True  # the kits' files alone: `show` loads a kit's script
    history_keys = ("count",)

    def on_handle(self, request: Request) -> Outcome:
        p: ListParams = request.params

        def wanted(kit: Kit) -> bool:
            return (
                (p.kind is None or kit.kind == p.kind)
                and (p.tag is None or p.tag.casefold() in map(str.casefold, kit.tags))
                and (p.engine is None or p.engine.casefold() == kit.engine.casefold())
                and (p.ready is None or p.ready == kit.ready)
            )

        now, stale = self.kits.as_they_are()
        kits = [_about(kit) for kit in now if wanted(kit)]
        warnings = tuple(Issue.from_error(e) for e in (*now.problems(), *stale))
        return Outcome(report={"count": len(kits), "kits": kits}, warnings=warnings)


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    name: str = field(metadata={"help": "The kit.", **KIT_FIELD})
    file: str | None = field(
        default=None, metadata={"help": "One of its files to print, e.g. pyproject.toml."}
    )


class ShowKit(CatalogHandler):
    """Show one kit: its files, packages and .env keys, what a profile gives it, how it runs."""

    name = "toolkit.show"
    params_cls = ShowParams

    def on_handle(self, request: Request) -> Outcome:
        p: ShowParams = request.params
        kit = self._kit(p.name)
        with toft_kit() as api:
            found = api.show_kit(kit.name, file=p.file, cwd=self._where())
        del found["source"]  # the folder toft runs from
        settings, problems = _profile_of(kit)
        return Outcome(report={**found, **_calling(kit), **settings}, warnings=problems)


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    network: bool = field(
        default=False,
        metadata={"help": "Also try what boxes and packages download from (PyPI, GitHub)."},
    )


class Doctor(CatalogHandler):
    """Look over the kits, each problem with its fix. It changes nothing.

    It finds a kit whose file can't be used, one whose name can be no operation's, one no
    runtime could install, and of the kits toft can run the scripts that aren't Python."""

    name = "toolkit.doctor"
    params_cls = DoctorParams

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        now, stale = self.kits.as_they_are()
        slips = [e for kit in now if kit.ready and (e := slip(kit)) is not None]
        found = [Issue.from_error(e) for e in (*now.problems(), *stale, *slips)]
        found += self._stale_extras()
        notes: list[DoctorNote] = []
        try:
            with toft_kit() as api:
                reached = api.network_checks() if p.network else []
        except HandlerError as exc:
            found.append(Issue.from_error(exc))
            reached = []
        found += [
            Issue(
                "NOT_REACHED",
                f"{site['name']} can't be reached",
                "A box and a package download from it: check the network, and the proxy "
                "(HTTPS_PROXY).",
            )
            for site in reached
            if site["status"] != "ok"
        ]
        if find_program("git") is None:
            notes.append(
                DoctorNote(
                    code="GIT_MISSING",
                    message="git is not on PATH, so a bundle does not say which commit it is",
                    hint="Install git: https://git-scm.com/downloads",
                )
            )
        report: Mapping[str, Any] = {
            "kits": len(self.kits.by_name),
            "ready": sum(kit.ready for kit in now) - len(slips),
            "network": reached,
            "notes": notes,
        }
        return Outcome(report=report, warnings=tuple(found))

    def _stale_extras(self) -> list[Issue]:
        """KIT_EXTRAS_STALE when a kit was added and the plugin has no extra of its name: what
        a runtime would install for it."""
        if self.root is None:
            return []
        own = plugin_project(self.root, MODULE)
        if own is None or own.problem is not None:
            return []  # `runtimes.plugins` says so
        extras = own.project.get("optional-dependencies")
        held = extras.keys() if isinstance(extras, dict) else set()
        lacking = [k.name for k in self.kits if k.name not in held]
        if not lacking:
            return []
        shown = ", ".join(lacking[:5]) + (", ..." if len(lacking) > 5 else "")
        return [
            Issue(
                "KIT_EXTRAS_STALE",
                f"{len(lacking)} kit(s) have no extra in plugins/toolkit/pyproject.toml, so no "
                f"runtime can install them: {shown}",
                "Run: uv run python scripts/gen_kit_extras.py, then: uv lock",
            )
        ]


_HANDLERS = (ListKits, ShowKit, Bundle, Verify, Cache, *ZIP_HANDLERS, Doctor)


def catalog_of(kits: Kits, root: Path | None) -> tuple[type[Handler], ...]:
    """The toolkit's own operations on `kits`, the ones of checkout `root`."""
    return tuple(
        type(c.__name__, (c,), {"__doc__": c.__doc__, "__module__": __name__,
                                "kits": kits, "root": root})
        for c in _HANDLERS
    )  # fmt: skip
