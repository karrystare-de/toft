"""The toolkit's own operations, all in main: `list`, `show`, `bundle`, `verify`, `cache` and
`doctor`. What they know of the kits is what each one's `pyproject.toml` says; no kit's script
is loaded.

A bundle is a zip of one kit for another machine, with uv, Python and its packages in it when
asked. Building one downloads those, into `cache/` in the toolkit's own scope: they are what
the zip is for, not what toft installs, so no runtime and no `storage.env_download` is in it.
The zips are built in a temp scope and written by storage, to `dist/` in the toolkit's scope
or into a scope the call names.

Building, reading and verifying one is `toft_kit`'s, the package behind the `kit` command,
loaded when an operation needs it.

Ported from debox dc3289409f21: src/debox/toolkit/handlers.py, with its `fetch` as `bundle`
(in toft "fetch" means reading rows).
"""

from __future__ import annotations

import errno
import re
import shutil
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from toft.contracts import Issue, Status
from toft.core.checkout import plugin_project
from toft.core.classification import DEFAULT_LEVEL, Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath, scope_path
from toft.dispatch import DoctorNote, Handler, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.files import (
    IF_EXISTS_FIELD,
    IfExists,
    check_folder,
    disk_full,
    download_row,
    fill_dir_template,
)
from toft_toolkit import inputs
from toft_toolkit.kits import MODULE, Kit, Kits, as_now
from toft_toolkit.placing import when_of

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

DIST = "dist"  # in the toolkit's own scope: its bundles
CACHE = "cache"  # and what they were built from
CacheTarget = Literal["all", "uv", "python", "wheels", "instantclient"]
KIT_FIELD = {"positional": True, "complete": "kit"}
SEE_KITS = "The kits: toft toolkit list"


# -- the package behind `kit` -----------------------------------------------------------------


@contextmanager
def _toft_kit() -> Iterator[Any]:
    """`toft_kit.api`; what it raises is toft's error, its hints with toft's commands."""
    try:
        from toft_kit import api
        from toft_kit.errors import KitError
    except ImportError:
        raise _missing() from None
    try:
        yield api
    except KitError as exc:
        raise _refusal(exc.exit_code, exc.code, exc.message, exc.hint) from None


def _missing() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "TOOLKIT_MISSING",
        "the package that builds and reads bundles, toft-kit, is not installed",
        "Install it with main's other packages: uv sync --extra main",
    )


# what another program said is no text to keep: it may hold anything
_NOT_KEPT = {"COMMAND_FAILED": "a program that builds the bundle failed"}
_COMMANDS = (
    (re.compile(r"\bkit cache clean\b"), "toft toolkit cache --clean all"),
    (re.compile(r"\bkit (?=(?:list|show|bundle|verify|doctor)\b)"), "toft toolkit "),
    (re.compile(r"\btoft toolkit doctor\b"), "toft toolkit doctor --network"),
)


def _refusal(exit_code: int, code: str, message: str, hint: str) -> HandlerError:
    for command, own in _COMMANDS:
        hint = command.sub(own, hint)
    category = ErrorCategory.INVALID_INPUT if exit_code == 2 else ErrorCategory.EXTERNAL
    return HandlerError(category, code, _NOT_KEPT.get(code, message), hint)


def _say(message: str) -> None:
    """One line on stderr of what is being done, which can take minutes: `toolkit: getting
    wheels for linux`."""
    print(f"toolkit: {message}", file=sys.stderr, flush=True)


# -- the operations ---------------------------------------------------------------------------


class CatalogHandler(Handler):
    """The base of the toolkit's own operations: the checkout's kits, and where they are."""

    module = MODULE
    safety_tier = "S0"
    kits: ClassVar[Kits]
    root: ClassVar[Path | None]

    def _kit(self, name: str) -> Kit:
        """UNKNOWN_KIT when none is called that, with the closest one's name."""
        kit = self.kits.by_name.get(name)
        if kit is None:
            near = did_you_mean(name, self.kits.by_name)
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "UNKNOWN_KIT",
                "no kit has the name given",
                f"{near} {SEE_KITS}".strip(),
            )
        if kit.problem is not None:
            raise kit.problem
        return as_now(kit)

    def _where(self) -> Path | None:
        """The folder `toft_kit` looks for the kits from."""
        return None if self.root is None else self.root / "toolkit"

    def _own_folder(self, name: str) -> ScopedPath:
        """Folder `name` of the toolkit's own scope, both made when missing."""
        folder = self.context.dispatch(
            "storage.path", scope=MODULE, relative=name, write=True
        ).value
        folder.mkdir(parents=True, exist_ok=True)
        return folder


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
    """Show one kit: its files, its packages, the keys of its .env and how it runs."""

    name = "toolkit.show"
    params_cls = ShowParams

    def on_handle(self, request: Request) -> Outcome:
        p: ShowParams = request.params
        kit = self._kit(p.name)
        with _toft_kit() as api:
            found = api.show_kit(kit.name, file=p.file, cwd=self._where())
        del found["source"]  # the folder toft runs from
        return Outcome(report={**found, **_calling(kit)})


@dataclass(frozen=True, kw_only=True)
class BundleParams(Params):
    names: tuple[str, ...] = field(
        default=(), metadata={"help": "The kits to bundle, a zip each.", **KIT_FIELD}
    )
    all: bool = field(default=False, metadata={"help": "Bundle every kit."})
    kind: Literal["tool", "utility"] | None = field(
        default=None, metadata={"help": "With --all, only the tools or the utilities."}
    )
    mode: Literal["slim", "box", "package"] = field(
        default="slim",
        metadata={
            "help": "slim: the kit alone. box: with uv, which downloads the rest there. "
            "package: with uv, Python and every package, for a machine with no network."
        },
    )
    target: Literal["linux", "windows"] | None = field(
        default=None,
        metadata={"help": "The system a box or a package is for (default: this one's)."},
    )
    with_client: bool = field(
        default=False, metadata={"help": "Put Oracle Instant Client in a package of oracle."}
    )
    to_scope: str | None = field(
        default=None,
        metadata={
            "help": "The storage scope to write into (default: dist/ in the toolkit's own).",
            "complete": "scope",
        },
    )
    to_dir: str = field(
        default="",
        metadata={"help": "The folder inside it, made if missing; may use {date} and {time}."},
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write the bundles up to this level into a laxer scope, once."},
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say which files would be written; build nothing."}
    )


class Bundle(CatalogHandler):
    """Build a zip of a kit for another machine, where it runs without toft.

    Each has its checksum in a .sha256 file next to it, for `toft toolkit verify`. A box and a
    package download uv, Python and packages once, into the toolkit's cache."""

    name = "toolkit.bundle"
    params_cls = BundleParams
    safety_tier = "S1"
    history_keys = ("count", "failed_count", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: BundleParams = request.params
        kits = self._chosen(p)
        scope, folder = self._place(p, request)
        names = self._names(p, kits)
        self._write(p, scope, folder, names, dry_run=True)  # refused before any download
        if p.dry_run:
            rows = [{"to_scope": scope, "to_dir": folder, "to_name": n} for n in names]
            return Outcome(report={"dry_run": True, "count": len(kits), "would_write": rows})
        with own_temp(self.context, request, purpose="bundle") as temp:
            outcome = self._bundle(p, kits, scope, folder, temp.folder / DIST)
        warnings = (*outcome.warnings, *temp.left)
        return Outcome(outcome.status, outcome.report, warnings=warnings, errors=outcome.errors)

    def _chosen(self, p: BundleParams) -> list[Kit]:
        if p.all and p.names:
            raise _invalid("`names` and `all` both say which kits", "Give one of them, not both.")
        if not p.all and not p.names:
            raise _invalid(
                "no kit is named", f"Name kits, or pass --all (all=True) for every one. {SEE_KITS}"
            )
        if p.kind is not None and not p.all:
            raise _invalid("`kind` goes with `all`", "Pass --all too, or leave out --kind.")
        if p.target is not None and p.mode == "slim":
            raise _invalid(
                "`target` is for a box or a package: a slim bundle runs on every system",
                "Leave out --target, or pass --mode box or --mode package.",
            )
        if p.all:
            return [k for k in self.kits if k.problem is None and p.kind in (None, k.kind)]
        return [self._kit(name) for name in dict.fromkeys(p.names)]

    def _place(self, p: BundleParams, request: Request) -> tuple[str, str]:
        """The scope and the folder in it. The toolkit's own scope is made when missing."""
        if p.to_scope is None:
            if p.to_dir:
                raise _invalid(
                    "`to_dir` is a folder in a scope, and no scope is given",
                    "Give to_scope too, or leave both out for dist/ in the toolkit's scope.",
                )
            if not p.dry_run:
                self._own_folder(DIST)
            return MODULE, DIST
        folder = fill_dir_template(p.to_dir, **when_of(request))
        check_folder(folder, "to_dir")
        return p.to_scope, folder

    def _names(self, p: BundleParams, kits: Iterable[Kit]) -> list[str]:
        """The files the bundles will be."""
        with _toft_kit():
            from toft_kit.bundle import default_target, zip_name

            target = p.target or default_target()
            zips = [zip_name(kit.name, p.mode, target) for kit in kits]
        return [name for zip_ in zips for name in (zip_, f"{zip_}.sha256")]

    def _write(
        self, p: BundleParams, scope: str, folder: str, names: Sequence[str], **more: Any
    ) -> Any:
        if scope == MODULE and more.get("dry_run") and p.dry_run:
            return None  # its scope may not be there yet
        return self.context.dispatch(
            "storage.write_files",
            scope=scope,
            dir=folder,
            names=list(names),
            if_exists=p.if_exists,
            classification=DEFAULT_LEVEL,
            allow_classification=p.allow_classification,
            **more,
        )

    def _bundle(
        self, p: BundleParams, kits: Sequence[Kit], scope: str, folder: str, staged: ScopedPath
    ) -> Outcome:
        """Build each in `staged`, then have storage write what was built. One that fails keeps
        none of the others from being written."""
        staged.mkdir()
        made: list[dict[str, Any]] = []
        failed: list[dict[str, str]] = []
        errors: list[Issue] = []
        for kit in kits:
            if len(kits) > 1:
                _say(kit.name)
            found, problem, said = self._build(p, kit, staged)
            if problem is None:
                made.append(found)
            else:
                failed.append({"kit": kit.name, "said": said})
                errors.append(
                    Issue(problem.code, f"kit {kit.name}: {problem.message}", problem.hint,
                          category=problem.category)
                )  # fmt: skip
        report: dict[str, Any] = {"count": len(made), "failed_count": len(failed)}
        if made:
            sizes = {path.name: path.stat().st_size for path in staged.iterdir()}
            names, built = sorted(sizes), str(staged.os_path_to_read())
            done = self._write(p, scope, folder, names, staged=built)
            errors += done.errors
            shas = {b["zip"]: b["sha256"] for b in made}
            report["files"] = [
                download_row(None, scope, path, size=sizes[name], sha256=shas.get(name),
                             action=action)
                for action in ("written", "skipped")
                for path in done.report[action]
                for name in [path.rpartition("/")[2]]
            ]  # fmt: skip
        report |= {"bundles": made, "failed": failed}
        warnings = tuple(
            Issue(
                "UNCOMMITTED_CHANGES",
                f"kit {b['kit']} has changes git does not have, and the bundle has them",
                "Commit them and bundle it again, so that the bundle says which commit it is.",
            )
            for b in made
            if b["dirty"]
        )
        status = Status.SUCCESS if not errors else Status.PARTIAL if made else Status.FAILED
        return Outcome(status, report=report, warnings=warnings, errors=tuple(errors))

    def _build(
        self, p: BundleParams, kit: Kit, staged: ScopedPath
    ) -> tuple[dict[str, Any], HandlerError | None, str]:
        """One kit's bundle; or why there is none, and what a program said of it."""
        said = ""
        try:
            with _toft_kit() as api:
                from toft_kit.errors import KitError

                try:
                    found = api.bundle_kit(
                        kit.name,
                        mode=p.mode,
                        target=p.target,
                        out_dir=staged.os_path_to_write(),
                        with_client=p.with_client,
                        cwd=self._where(),
                        downloads=self._downloads(p),
                        progress=_say,
                    )
                except KitError as exc:
                    said = exc.message
                    raise
        except HandlerError as exc:
            return {}, exc, said
        except OSError as exc:
            if exc.errno != errno.ENOSPC:
                raise
            return {}, disk_full("the bundle"), ""
        keep = ("kit", "mode", "target", "files", "bytes", "commit", "dirty", "run_command")
        zip_ = PurePath(found["path"]).name
        return {**{k: found[k] for k in keep}, "zip": zip_, "sha256": found["sha256"]}, None, ""

    def _downloads(self, p: BundleParams) -> Any:
        """What a box and a package are built from, kept in the toolkit's cache."""
        if p.mode == "slim":
            return None
        from toft_kit import downloads

        cache = self._own_folder(CACHE).os_path_to_write()
        return downloads.CachedDownloads(cache, notice=_say)


@dataclass(frozen=True, kw_only=True)
class VerifyParams(Params):
    zip: OutsidePath = field(
        metadata={
            "help": "The bundle: SCOPE:DIR/NAME (toolkit:dist/NAME), or a path outside toft. "
            "Its .sha256 file is read too when it lies next to it.",
            "positional": True,
            "outside": Outside(scope_paths=True),
        }
    )


class Verify(CatalogHandler):
    """Check a bundle: its checksum, its .env and whether the kit has changed since.

    Its .env may hold no real value. It exits 5 when something is wrong."""

    name = "toolkit.verify"
    params_cls = VerifyParams
    history_keys = ("ok",)

    def on_handle(self, request: Request) -> Outcome:
        p: VerifyParams = request.params
        held = scope_path(p.zip.given)
        given = (
            inputs.Given("zip", "zip", outside=p.zip)
            if held is None
            else inputs.Given("zip", "zip", *held)
        )
        (file,) = inputs.find([given], inputs.asked_by(self.context))
        with _toft_kit() as api:
            found = api.verify_zip(file.path, cwd=self._where())
        report = {**found, "path": file.label}
        count = len(found["problems"])
        if not count:
            return Outcome(report=report)
        problem = Issue(
            "BUNDLE_PROBLEM",
            f"the bundle has {count} problem(s)",
            "They are in the report, under `problems`. To make a new one: toft toolkit bundle "
            "NAME --if-exists overwrite",
            category=ErrorCategory.INVALID_INPUT,
        )
        return Outcome(Status.PARTIAL, report=report, errors=(problem,))


@dataclass(frozen=True, kw_only=True)
class CacheParams(Params):
    clean: CacheTarget | None = field(
        default=None,
        metadata={"help": "Delete this part of it, or `all`: the next bundle downloads it again."},
    )
    dry_run: bool = field(
        default=False, metadata={"help": "With --clean, say what would be deleted."}
    )


class Cache(CatalogHandler):
    """Show what bundles were built from (uv, Python, packages, Oracle's client), or delete it.

    It is `cache/` in the toolkit's own scope. The `kit` command keeps its own, elsewhere."""

    name = "toolkit.cache"
    params_cls = CacheParams
    safety_tier = "S1"
    history_keys = ("bytes", "removed_bytes", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: CacheParams = request.params
        root = self._own_folder(CACHE).os_path_to_write()
        with _toft_kit() as api:
            report: dict[str, Any] = {}
            if p.clean is not None and not p.dry_run:
                report["removed_bytes"] = self._clean(api, p.clean, root)
            info = api.cache_info(root)
        info["folder"] = f"{MODULE}:{CACHE}"
        del info["path"]
        if p.clean is not None and p.dry_run:
            parts = [part for part in info["parts"] if p.clean in ("all", part["name"])]
            report |= {"dry_run": True, "would_remove_bytes": sum(part["bytes"] for part in parts)}
        return Outcome(report={**info, **report})

    @staticmethod
    def _clean(api: Any, what: str, root: Path) -> int:
        try:
            return api.cache_clean(what, root)["bytes"]
        except OSError as exc:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "CACHE_BUSY",
                f"a file of the cache could not be deleted ({type(exc).__name__})",
                "Something may have it open, such as a bundle being built: try again once it "
                "is done.",
            ) from None


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    network: bool = field(
        default=False,
        metadata={"help": "Also try what boxes and packages download from (PyPI, GitHub)."},
    )


class Doctor(CatalogHandler):
    """Look over the kits, each problem with its fix. It changes nothing.

    It finds a kit whose file can't be used, one whose name can be no operation's, and one no
    runtime could install."""

    name = "toolkit.doctor"
    params_cls = DoctorParams

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        now, stale = self.kits.as_they_are()
        found = [Issue.from_error(e) for e in (*now.problems(), *stale)]
        found += self._stale_extras()
        notes: list[DoctorNote] = []
        try:
            with _toft_kit() as api:
                checks = api.network_checks() if p.network else []
        except HandlerError as exc:
            found.append(Issue.from_error(exc))
            checks = []
        found += [
            Issue(
                "NOT_REACHED",
                f"{c['name']} can't be reached",
                "A box and a package download from it: check the network, and the proxy "
                "(HTTPS_PROXY).",
            )
            for c in checks
            if c["status"] != "ok"
        ]
        if shutil.which("git") is None:
            notes.append(
                DoctorNote(
                    code="GIT_MISSING",
                    message="git is not on PATH, so a bundle does not say which commit it is",
                    hint="Install git: https://git-scm.com/downloads",
                )
            )
        ready = sum(kit.ready for kit in self.kits)
        report: Mapping[str, Any] = {
            "kits": len(self.kits.by_name),
            "ready": ready,
            "checks": checks,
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


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


_HANDLERS = (ListKits, ShowKit, Bundle, Verify, Cache, Doctor)


def catalog_of(kits: Kits, root: Path | None) -> tuple[type[Handler], ...]:
    """The toolkit's own operations on `kits`, the ones of checkout `root`."""
    return tuple(
        type(c.__name__, (c,), {"__doc__": c.__doc__, "__module__": __name__,
                                "kits": kits, "root": root})
        for c in _HANDLERS
    )  # fmt: skip
