"""`toolkit.zip` and what goes with it, all in main: a kit as a zip for another computer, in one of
three sizes, which toft keeps for seven days where only it puts something (`kept_zips`).

What `toolkit.bundle` builds into a scope of the owner's is the owner's, and stays. Of these there
is one for each kit as its files are, each size and each system: asked for again, it is the one that
is there. What one is built from stays in the cache the two share, each part compared with its hash
before it is used, so after a Stop only what is missing is downloaded."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, NamedTuple

from toft.contracts import Issue, Status
from toft.core import checkout
from toft.core.ages import now, stamp
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.locks import unlock
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.dispatch.calls import own_temp
from toft_toolkit.bundling import Builder, uncommitted
from toft_toolkit.cache import CACHE, PART, cache_held, locks, tidy
from toft_toolkit.getting import Getting, being_made
from toft_toolkit.inputs import invalid
from toft_toolkit.kept_zips import RECORD, ZIPS, Cleaned, Found, KeptZip, KeptZips, in_use
from toft_toolkit.kits import Kit
from toft_toolkit.package import (
    KIT_FIELD,
    SIZES,
    SYSTEMS,
    CatalogHandler,
    Size,
    System,
    say,
    toft_kit,
)
from toft_toolkit.weights import needs, weigh

if TYPE_CHECKING:
    from toft_kit.catalog import Kit as Source
    from toft_kit.downloads import CachedDownloads

    from toft.core.scoped_paths import ScopedPath

TRIES = 3  # a kit that is changed while it is zipped is zipped again, this often in all
ZIP_MEDIA = "application/zip"
_KEPT = {"id": str, "file": str, "bytes": int, "made_at": str, "last_day": str}
SEE_ZIPS = "Those that are there: toft toolkit zips"
KEPT_ZIP = "kept_zip"  # the type that Tab completes: `module.py` says where they are listed


class Key(NamedTuple):
    """What tells a zip from any other, as one `hash`: the kit's name and its files as they are,
    whether git lacks them (`dirty`), the size and the system."""

    hash: str
    dirty: bool


class _ZipHandler(CatalogHandler):
    """Base of what looks at the kept zips, or takes one away."""

    def looked_at(self) -> KeptZips:
        """Those that are there, to read: a look makes nothing."""
        return KeptZips(self._to_read(ZIPS), locks(self.context), now())

    def to_change(self) -> KeptZips:
        return KeptZips(self._own_folder(ZIPS), locks(self.context), now())

    # these need `toft_kit`, which main may lack: in the block of `with toft_kit():`

    def source(self, kit: Kit) -> Source:
        """The kit as `toft_kit` has it, with the files that go into a zip."""
        from toft_kit.catalog import find_source, get_kit

        return get_kit(find_source(cwd=self._where()), kit.name)

    def key(self, kit: Kit, size: Size, system: System | None) -> Key:
        from toft_kit.bundle import git_state, source_sha256

        of = self.source(kit)
        _, dirty = git_state(of.path)
        whole = f"{source_sha256(of)} {dirty} {size} {system}".encode()
        return Key(hashlib.sha256(whole).hexdigest(), dirty)

    def cached(self) -> CachedDownloads:
        """The cache that bundles are built from, to look what it has."""
        from toft_kit.downloads import NO_CACHE, CachedDownloads

        cache = self._to_read(CACHE)
        return CachedDownloads(NO_CACHE if cache is None else cache.os_path_to_read())

    def lock(self) -> Mapping[str, Any] | None:
        """toft's own `uv.lock`, which knows what a kit's packages weigh."""
        try:
            return None if self.root is None else checkout.lock(self.root)
        except (OSError, ValueError):  # it is for a size that is about right, no more
            return None


@dataclass(frozen=True, kw_only=True)
class ZipParams(Params):
    name: str = field(metadata={"help": "The kit.", **KIT_FIELD})
    size: Size = field(
        default="box",
        metadata={
            "help": "slim: the tool alone. box: with uv, which downloads the rest there. package: "
            "with uv, Python and every package, for a computer with no network."
        },
    )
    system: System | None = field(
        default=None,
        metadata={"help": "The system it is for (default: this one's); slim runs on both."},
    )


class Zip(_ZipHandler, Builder):
    """Make a zip of a kit, to run it on another computer, and say where it is.

    toft keeps it for seven days; until then the same call gives the same file. A box and a package
    download uv, Python and packages once, into the toolkit's cache: toft toolkit zip-sizes NAME
    says how much. To put one into a scope of yours: toft toolkit bundle."""

    name = "toolkit.zip"
    params_cls = ZipParams
    safety_tier = "S1"
    full_help = True
    history_keys = ("file", "bytes", "last_day", "already")

    def on_handle(self, request: Request[ZipParams]) -> Outcome:
        p = request.params
        kit = self._kit(p.name)
        self._stopped, self._told = threading.Event(), list[Issue]()
        said = ""
        with self.context.waits_for(self._stopped.set):
            try:
                with toft_kit():
                    from toft_kit.errors import KitError

                    system = self._system(p)
                    self._told += self.to_change().clean().stays
                    try:
                        zip_, already = self._zip(request, kit, p.size, system)
                    except KitError as exc:
                        said = exc.message
                        raise
            except HandlerError as exc:  # a program's own words are for who asked, and not kept
                report = {"said": said} if exc.code == "COMMAND_FAILED" else {}
                errors = (Issue.from_error(exc),)
                return Outcome(Status.FAILED, report, errors=errors, warnings=tuple(self._told))
            except OSError as exc:
                raise self.not_built(kit, exc, "the zip") from None
        return self._answer(zip_, already)

    @staticmethod
    def _system(p: ZipParams) -> System | None:
        from toft_kit.bundle import default_target

        if p.size == "slim":
            return None
        system = p.system or default_target()
        if system is None:
            raise invalid(
                "a zip with uv is for Windows or for Linux, and this computer has neither",
                "Say which: --system windows, or --system linux. --size slim runs on both.",
            )
        return system

    def _zip(
        self, request: Request, kit: Kit, size: Size, system: System | None
    ) -> tuple[KeptZip, bool]:
        """The zip of the kit as it is now, and whether it was there already."""
        zips = self.looked_at()
        there = zips.find(self.key(kit, size, system).hash)
        if there is not None and zips.is_whole(there):
            return there, True  # also while another call holds the cache
        if size == "slim":
            return self._as_it_is(request, kit, size, system)
        with cache_held(self.context, self._own_folder(CACHE), self._look):
            return self._as_it_is(request, kit, size, system)

    def _as_it_is(
        self, request: Request, kit: Kit, size: Size, system: System | None
    ) -> tuple[KeptZip, bool]:
        for _ in range(TRIES):
            key, zips = self.key(kit, size, system), self.to_change()
            there = zips.find(key.hash)
            if there is not None:
                if zips.is_whole(there):  # another call made it meanwhile
                    return there, True
                zips.spoil(there)
                self._told += zips.clean().stays
            with own_temp(self.context, request, purpose="zip") as temp:
                id_ = new_id()
                staged: ScopedPath = temp.folder / id_
                staged.mkdir()
                made = self._build(kit, size, system, staged, request.run_id)
                if made is None or self.key(kit, size, system) != key:
                    say("the kit was changed while it was zipped: once more")
                    continue
                zip_ = KeptZip(
                    id=id_, kit=kit.name, size=size, system=system,
                    file=PurePath(made["path"]).name, bytes=made["bytes"], sha256=made["sha256"],
                    run=made["run_command"], made_at=stamp(now()),
                    key=key.hash, dirty=key.dirty,
                )  # fmt: skip
                (staged / RECORD).write_bytes(zip_.record())
                there = zips.add(zip_, staged)
                return there, there is not zip_
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "KIT_CHANGING",
            f"kit {kit.name} was changed each time while it was zipped, so there is no zip",
            "Save the kit's files, then run it again.",
        )

    def _build(
        self, kit: Kit, size: Size, system: System | None, staged: ScopedPath, run_id: str
    ) -> Mapping[str, Any] | None:
        """Build it in `staged`, and look it over as `toolkit.verify` does; None when the kit's
        files are others by now. `run_id`: of the call, which who watches it can stop."""
        from toft_kit import api

        getting = None
        if system is not None:
            needs_ = needs(self.cached(), self.source(kit), size, system, self.lock())
            about = {"kit": kit.name, "size": size, "system": system, "run_id": run_id}
            getting = Getting(self.context, self._own_folder(CACHE), about, needs_)

        def added(_: int) -> None:
            self._look()
            if getting is not None:
                getting.packing()

        made = api.bundle_kit(
            kit.name, mode=size, target=system, out_dir=staged.os_path_to_write(),
            cwd=self._where(), added=added,
            downloads=None if getting is None else getting.downloads,
        )  # fmt: skip
        zip_ = staged / PurePath(made["path"]).name
        found = api.verify_zip(zip_.os_path_to_read(), cwd=self._where())
        if found["ok"]:
            return made
        if found["stale"]:
            return None
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "ZIP_NOT_WHOLE",
            "the zip that was made is not what was written, so it was not kept",
            "Look at the disk that holds TOFT_HOME, then run it again.",
        )

    def _look(self) -> None:
        """Ctrl-C comes by itself; Cancel, from another thread, is looked for."""
        if self._stopped.is_set():
            raise KeyboardInterrupt

    def _answer(self, zip_: KeptZip, already: bool) -> Outcome:
        zips = self.looked_at()
        report = {
            **zip_.report(zips.at),
            "sha256": zip_.sha256,
            "already": already,
            "path": str(zips.file(zip_).os_path_to_read()),
        }
        dirty = [uncommitted(zip_.kit, "zip")] if zip_.dirty else []
        return Outcome(report=report, warnings=(*dirty, *self._told))


@dataclass(frozen=True, kw_only=True)
class ZipsParams(Params):
    kit: str | None = field(
        default=None, metadata={"help": "Only this kit's zips.", "complete": "kit"}
    )


class Zips(_ZipHandler):
    """List the zips that toft keeps, with the last day of each and what is being made just now."""

    name = "toolkit.zips"
    params_cls = ZipsParams
    reads_only = True
    recorded = False
    tables = {"zips": _KEPT}
    none_found = "toft toolkit zip NAME makes one of a kit, for another computer"

    def on_handle(self, request: Request[ZipsParams]) -> Outcome:
        kit = request.params.kit
        zips, cache = self.looked_at(), self._to_read(CACHE)
        rows = [zip_.report(zips.at) for zip_ in zips.all() if kit in (None, zip_.kit)]
        if kit is not None and not rows and kit not in self.kits.by_name:
            self._kit(kit)  # says which is meant; one that is gone may have left a zip
        making = None if cache is None else being_made(self.context, cache)
        if making is None or kit not in (None, making["kit"]):
            return Outcome(report={"zips": rows})
        return Outcome(report={"zips": rows, "making": making})


@dataclass(frozen=True, kw_only=True)
class ZipSizesParams(Params):
    name: str = field(metadata={"help": "The kit.", **KIT_FIELD})


class ZipSizes(_ZipHandler):
    """Say how large each zip of a kit gets and what has to be downloaded for it, before it is made.

    All of it is about that much. What the toolkit's cache has is not counted as a download, and a
    zip that toft still keeps needs none."""

    name = "toolkit.zip_sizes"
    params_cls = ZipSizesParams
    reads_only = True
    recorded = False
    full_help = True
    tables = {
        "sizes": {"size": str, "system": str, "bytes": int, "downloads": str, "last_day": str}
    }

    def on_handle(self, request: Request[ZipSizesParams]) -> Outcome:
        kit = self._kit(request.params.name)
        zips, rows = self.looked_at(), list[dict[str, Any]]()
        with toft_kit():
            source, lock, cached = self.source(kit), self.lock(), self.cached()
            for size in SIZES:
                for system in (None,) if size == "slim" else SYSTEMS:
                    there = zips.find(self.key(kit, size, system).hash)
                    kept = {"id": None, "last_day": None}
                    if there is not None:
                        kept = {"id": there.id, "last_day": there.last_day(zips.at).isoformat()}
                    row = weigh(cached, source, size, system, lock).report(there)
                    rows.append({"size": size, "system": system, **row, **kept})
        return Outcome(report={"kit": kit.name, "sizes": rows})


@dataclass(frozen=True, kw_only=True)
class OneZipParams(Params):
    zip: str = field(
        metadata={
            "positional": True,
            "complete": KEPT_ZIP,
            "help": "Its id, or its file's name when one zip has it: toft toolkit zips.",
        }
    )


class ZipDelete(_ZipHandler):
    """Delete a zip that toft keeps before its last day is over; the same call makes it again."""

    name = "toolkit.zip_delete"
    params_cls = OneZipParams
    safety_tier = "S1"
    history_keys = ("id", "file", "bytes")
    asks_first = "The zip is deleted now, and not after its last day. toft can make it again."

    def on_handle(self, request: Request[OneZipParams]) -> Outcome:
        zip_ = one_of(self.looked_at(), request.params.zip)
        stays = self.to_change().remove(Found.of(zip_))
        report = {"id": zip_.id, "kit": zip_.kit, "file": zip_.file, "bytes": zip_.bytes}
        return Outcome(report=report, warnings=() if stays is None else (stays,))


class ZipOpen(_ZipHandler):
    """Give a zip that toft keeps, to read: for a download.

    One that is not what its hash says is given to nobody."""

    name = "toolkit.zip_open"
    params_cls = OneZipParams
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request[OneZipParams]) -> Outcome:
        zips = self.looked_at()
        zip_ = one_of(zips, request.params.zip)
        if not zips.is_whole(zip_):
            system = "" if zip_.system is None else f" --system {zip_.system}"
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "ZIP_NOT_WHOLE",
                f"{zip_.file} can't be read, or is not what toft made: something changed it since",
                f"Make it again: toft toolkit zip {zip_.kit} --size {zip_.size}{system}",
            )
        report = {"id": zip_.id, "name": zip_.file, "media": ZIP_MEDIA, "bytes": zip_.bytes}
        return Outcome(report=report, value=zips.file(zip_))


def one_of(zips: KeptZips, given: str) -> KeptZip:
    """The kept zip with the id or the file's name `given`."""
    there = zips.all()
    found = [zip_ for zip_ in there if given in (zip_.id, zip_.file)]
    if not found:
        near = did_you_mean(given, [name for zip_ in there for name in (zip_.id, zip_.file)])
        hint = f"{near} {SEE_ZIPS}".strip()
        raise HandlerError(ErrorCategory.NOT_FOUND, "ZIP_NOT_FOUND", "toft keeps no such zip", hint)
    if len(found) > 1:
        ids = ", ".join(zip_.id for zip_ in found)
        raise invalid(f"{len(found)} zips have that name", f"Give one by its id: {ids}")
    return found[0]


@dataclass(frozen=True, kw_only=True)
class GcParams(Params):
    dry_run: bool = field(default=False, metadata={"help": "Say which would go."})


class Gc(_ZipHandler):
    """Delete the zips whose last day is over, and what a killed call left half downloaded.

    `anew`: the zips from a later time than now, as the clock was put back. Their seven days begin
    now. `runs.gc` and the console as it starts call it."""

    name = "toolkit.gc"
    params_cls = GcParams
    safety_tier = "S1"
    hidden = True
    history_keys = ("deleted", "anew", "halves", "dry_run")

    def on_handle(self, request: Request[GcParams]) -> Outcome:
        halves = self._halves()
        if request.params.dry_run:
            zips = self.looked_at()
            would = {"deleted": sum(one.has_zip for one in zips.past()), "anew": len(zips.ahead())}
            return Outcome(report={**would, "halves": halves, "dry_run": True})
        # a look first: where there are none, no folder is made for them
        done = Cleaned() if self._to_read(ZIPS) is None else self.to_change().clean()
        if halves and (gate := locks(self.context).take_gate()) is not None:
            try:
                tidy(self._own_folder(CACHE))
            finally:
                unlock(gate)
        if done.in_use:
            done.stays.append(Issue.from_error(in_use(f"{done.in_use} old zip(s)")))
        report = {"deleted": done.deleted, "anew": done.anew, "halves": halves, "dry_run": False}
        return Outcome(report=report, warnings=tuple(done.stays))

    def _halves(self) -> bool:
        """Whether a killed call left parts that are not whole."""
        cache = self._to_read(CACHE)
        if cache is None or not (cache / PART).is_dir():
            return False
        return not locks(self.context).gate_held()


ZIP_HANDLERS: tuple[type[CatalogHandler], ...] = (Zip, Zips, ZipSizes, ZipDelete, ZipOpen, Gc)
