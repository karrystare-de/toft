"""`toolkit.bundle`, `toolkit.verify` and `toolkit.cache`, all in main.

A bundle is a zip of one kit for another machine, with uv, Python and its packages in it when
asked. Building one downloads those, into `cache/` in the toolkit's own scope: they are what
the zip is for, not what toft installs, so no runtime and no `storage.env_download` is in it.
The zips are built in a temp scope and written by storage, to `dist/` in the toolkit's scope
or into a scope the call names. Building, reading and verifying one is `toft_kit`'s.

Ported from debox dc3289409f21: src/debox/toolkit/handlers.py, with its `fetch` as `bundle`
(in toft "fetch" means reading rows).
"""

from __future__ import annotations

import errno
from collections.abc import Iterable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any, Literal, get_args

from toft.contracts import Issue, Status
from toft.core.classification import DEFAULT_LEVEL, Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import unlock, wait_for
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath, scope_path
from toft.dispatch import Outcome, Request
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
from toft_toolkit.getting import PART, cache_held, locks, say
from toft_toolkit.inputs import invalid
from toft_toolkit.kits import MODULE, Kit
from toft_toolkit.package import KIT_FIELD, SEE_KITS, CatalogHandler, toft_kit
from toft_toolkit.placing import when_of

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

DIST = "dist"  # in the toolkit's own scope: its bundles
CACHE = "cache"  # and what they were built from
CacheTarget = Literal["all", "uv", "python", "wheels", "instantclient"]


def _inside(exc: OSError, folder: Path) -> str | None:
    """The file `exc` names, as its path in `folder`; None for one that is elsewhere."""
    try:
        return PurePath(str(exc.filename)).relative_to(folder).as_posix()
    except ValueError:
        return None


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
        metadata={"help": "Write the bundles up to this classification into a laxer scope, once."},
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say which files would be written; build nothing."}
    )


def uncommitted(kit: str, what: str) -> Issue:
    return Issue(
        "UNCOMMITTED_CHANGES",
        f"kit {kit} has changes git does not have, and the {what} has them",
        f"Commit them and make it again, so that the {what} says which commit it is.",
    )


class Builder(CatalogHandler):
    """Base of what builds a zip from the cache."""

    def not_built(self, kit: Kit, exc: OSError, what: str = "the bundle") -> HandlerError:
        """Why a file kept `what`, of `kit`, from being built: one of the cache, of the kit or of
        itself, named from its folder on, and never as Windows or Linux says it."""
        if exc.errno == errno.ENOSPC:
            return disk_full(what)
        cache = self._own_folder(CACHE).os_path_to_read()
        inside = _inside(exc, cache)
        if inside is not None:
            where = f"{MODULE}:{CACHE}/{inside}"
        else:
            of_kit = _inside(exc, kit.script.parent)
            folder = kit.shown.rpartition("/")[0]
            where = f"a file of kit {kit.name}" if of_kit is None else f"{folder}/{of_kit}"
        found = inputs.unreadable(exc, where)
        if found is not None or inside is None:
            return found or HandlerError(
                ErrorCategory.EXTERNAL,
                "BUNDLE_NOT_BUILT",
                f"{where} could not be read or written ({type(exc).__name__})",
                "Look at the kit's folder and at the disk that holds TOFT_HOME, then run it again.",
            )
        return HandlerError(
            ErrorCategory.CONFLICT,
            "CACHE_NOT_USABLE",
            f"{where} is not what the cache keeps there ({type(exc).__name__})",
            "Delete the cache, and the next bundle downloads what it needs again: toft toolkit "
            "cache --clean all",
        )


class Bundle(Builder):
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
        slim = p.mode == "slim"
        alone = nullcontext() if slim else cache_held(self.context, self._own_folder(CACHE))
        with alone, own_temp(self.context, request, purpose="bundle") as temp:
            outcome = self._bundle(p, kits, scope, folder, temp.folder / DIST)
        warnings = (*outcome.warnings, *temp.left)
        return Outcome(outcome.status, outcome.report, warnings=warnings, errors=outcome.errors)

    def _chosen(self, p: BundleParams) -> list[Kit]:
        if p.all and p.names:
            raise invalid("`names` and `all` both say which kits", "Give one of them, not both.")
        if not p.all and not p.names:
            raise invalid(
                "no kit is named", f"Name kits, or pass --all (all=True) for every one. {SEE_KITS}"
            )
        if p.kind is not None and not p.all:
            raise invalid("`kind` goes with `all`", "Pass --all too, or leave out --kind.")
        if p.target is not None and p.mode == "slim":
            raise invalid(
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
                raise invalid(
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
        with toft_kit():
            from toft_kit.bundle import default_target, zip_name

            target = p.target or default_target()
            zips = [zip_name(kit.name, p.mode, target) for kit in kits]
        return [name for zip_ in zips for name in (zip_, f"{zip_}.sha256")]

    def _write(
        self, p: BundleParams, scope: str, folder: str, names: Sequence[str], **more: Any
    ) -> Any:
        try:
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
        except HandlerError as exc:
            if p.dry_run and scope == MODULE and exc.code == "SCOPE_NOT_FOUND":
                return None  # the toolkit's own scope, which the call would make
            raise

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
                say(kit.name)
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
        warnings = tuple(uncommitted(b["kit"], "bundle") for b in made if b["dirty"])
        status = Status.SUCCESS if not errors else Status.PARTIAL if made else Status.FAILED
        return Outcome(status, report=report, warnings=warnings, errors=tuple(errors))

    def _build(
        self, p: BundleParams, kit: Kit, staged: ScopedPath
    ) -> tuple[dict[str, Any], HandlerError | None, str]:
        """One kit's bundle; or why there is none, and what a program said of it."""
        said = ""
        try:
            with toft_kit() as api:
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
                        progress=say,
                    )
                except KitError as exc:
                    said = exc.message
                    raise
        except HandlerError as exc:
            return {}, exc, said
        except OSError as exc:
            return {}, self.not_built(kit, exc), ""
        keep = ("kit", "mode", "target", "files", "bytes", "commit", "dirty", "run_command")
        zip_ = PurePath(found["path"]).name
        return {**{k: found[k] for k in keep}, "zip": zip_, "sha256": found["sha256"]}, None, ""

    def _downloads(self, p: BundleParams) -> Any:
        """What a box and a package are built from, kept in the toolkit's cache."""
        if p.mode == "slim":
            return None
        from toft_kit import downloads

        cache = self._own_folder(CACHE).os_path_to_write()
        part = (self._own_folder(CACHE) / PART).os_path_to_write()
        return downloads.CachedDownloads(cache, notice=say, part=part)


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
    """Look over a bundle: its checksum, its .env and whether the kit has changed since.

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
        with toft_kit() as api:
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
        metadata={
            "help": "Delete this part of it, or `all`: the next bundle downloads it again.",
            "asks_first": dict.fromkeys(
                get_args(CacheTarget),
                "It is deleted from the cache: the next bundle that needs it downloads it again.",
            ),
        },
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
        there = self._is_there(CACHE)
        with toft_kit() as api:
            report: dict[str, Any] = {}
            if there:
                root = self._own_folder(CACHE).os_path_to_write()
                if p.clean is not None and not p.dry_run:
                    report["removed_bytes"] = self._clean(api, p.clean, root)
                info = api.cache_info(root)
                del info["path"]
            else:
                parts = [{"name": part, "entries": [], "bytes": 0} for part in api.CACHE_PARTS]
                info = {"parts": parts, "bytes": 0}
                if p.clean is not None and not p.dry_run:
                    report["removed_bytes"] = 0
        info["folder"] = f"{MODULE}:{CACHE}"
        if p.clean is not None and p.dry_run:
            parts = [part for part in info["parts"] if p.clean in ("all", part["name"])]
            report |= {"dry_run": True, "would_remove_bytes": sum(part["bytes"] for part in parts)}
        return Outcome(report={**info, **report})

    def _clean(self, api: Any, what: str, root: Path) -> int:
        gate = wait_for(locks(self.context).take_gate, wait_s=1)  # a look holds it a moment too
        if gate is None:
            raise _cache_busy("a zip is being built from the cache, so nothing of it was deleted")
        try:
            return api.cache_clean(what, root)["bytes"]
        except OSError as exc:
            why = f"a file of the cache could not be deleted ({type(exc).__name__})"
            raise _cache_busy(why) from None
        finally:
            unlock(gate)


def _cache_busy(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "CACHE_BUSY",
        why,
        "Something may have it open, such as a bundle being built: try again once it is done.",
    )
