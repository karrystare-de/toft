"""A level's backups, as folders: how one is made, found, read back and deleted (the design,
"Settled when it was built (ticket 79): what a backup is"). `toft-backup`'s operations are
built on it, since a plugin builds no path itself.

A backup of level `acme` is `<dir>/acme-2026-12-20T0805/`: `catalogs/`, `files/`,
`secrets.tftvault` (the vault's own encrypted export), `settings.json` (the level's settings, as
the tenants module gives them), `files.jsonl` (each file with its SHA-256) and `backup.json`, its
manifest. It is made as `.making-<name>/`, with a lock beside
it that its maker holds, and renamed when it is whole; one that is deleted is renamed to
`.deleting-<name>/` first. So a folder with a backup's name is always a whole one, and what a
killed process left is told from it (`leftovers`).

A level that a restore replaced is a backup too (`<level>/replaced/<name>/`, the core module
`level_swap`): its catalogs and files are the very folders that were moved there. They are read
through once the level is open again, for the same listing (`Level.seal`).

Whatever lies in the folder may come from anywhere (a synced folder, another machine), so
nothing in it is trusted: a manifest is read with a cap, one that toft did not write is refused,
by itself, and each name in it is held to the rule of what it names."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import platform
import re
import shutil
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import IO, Any, Protocol, Self

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.level_copy import (
    HELD,
    ROUNDS,
    SUFFIX,
    UNREADABLE,
    CatalogCopy,
    Classes,
    Copying,
    Files,
    LeftOut,
    Listed,
    Report,
    Shortfall,
    Skips,
    backup_in_use,
    catalog_names,
    damaged,
    disk_full,
    flush,
    held_by_a_program,
    look_through,
    measure_files,
    migrate_catalogs,
    needs_room,
    not_read,
    one_moment,
    open_plain,
    put_back,
    put_catalog_back,
    read_listing,
    settle_catalog,
    sha256_of,
)
from toft.core.level_swap import (
    REPLACED,
    ROOM,
    Restore,
    Unfinished,
    remove_folder,
    rename_folder,
    replaced,
    settle,
    unfinished,
)
from toft.core.locks import drop, try_lock, unlock
from toft.core.names import is_scope_name, is_segment
from toft.core.packages import toft_version
from toft.core.params import bind_outside_paths
from toft.core.paths import (
    CATALOGS,
    FILES,
    disks_of,
    is_full,
    long_form,
    make_private_folder,
    real_path,
    write_atomic,
)
from toft.core.scoped_paths import OutsidePath
from toft.core.tenant import TenantContext, toft_home

MANIFEST, SECRETS, LISTING = "backup.json", "secrets.tftvault", "files.jsonl"
SETTINGS = "settings.json"
MAKING, DELETING, USING, LOCK = ".making-", ".deleting-", ".using-", ".lock"
BEING_MADE = "it is being made now"
FORMAT, SCHEMA = "toft-backup", 1
MANIFEST_MAX = 8 * 1024 * 1024  # bytes; a manifest names scopes and profiles, never files
SECRETS_MAX = 64 * 1024 * 1024  # more than the vault takes back
SETTINGS_MAX = 8 * 1024 * 1024
CATALOG_MAX = 64 * 1024 * 1024  # of a catalog that is read into memory: a small module's
MARK_MAX = 20  # characters of a tenant's number or colour
NAMED = 200  # how many of the things left out a manifest names; it counts them all
SPARE = 32 * 1024 * 1024  # room a copy wants beside its own size
BACKUP_ROOM = ("the backup", "the backup folder")  # what a full disk has no room for, and where
_TIME = r"\d{4}-\d{2}-\d{2}T\d{4}"
_LEVEL = r"[a-z0-9][a-z0-9_-]{0,99}"
_NAME = re.compile(rf"{_LEVEL}-{_TIME}(-\d{{1,4}})?")  # a backup's name
_ASIDE = re.compile(rf"{_LEVEL}-{_TIME}-{REPLACED}(-\d{{1,4}})?")  # a replaced level's
_ANY = rf"-{_TIME}(-{REPLACED})?(-\d{{1,4}})?"  # either's, after the name of its level


@dataclass(frozen=True, kw_only=True)
class Holds:
    """What a level's backup holds besides its catalogs and files: the vault's export, the
    profiles whose secret it has and those whose secret was gone already; its settings, and how
    many values each has; a tenant's number and colour; the scopes a copy treats apart; and what
    else of the level no copy of its folders has."""

    secrets: bytes
    settings: bytes
    setting_sizes: Mapping[str, int]
    number: int | None = None
    colour: str | None = None
    with_secret: tuple[str, ...] = ()
    needs_secret: tuple[str, ...] = ()
    skips: Skips = field(default_factory=Skips)
    left_out: tuple[LeftOut, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Manifest:
    """What `backup.json` says of its backup. `origin` tells the levels of two TOFT_HOMEs, or
    of two machines, apart that have one name; `replaced`: it is a level a restore replaced."""

    level: str
    origin: str
    made_at: str
    toft: str | None
    catalogs: tuple[CatalogCopy, ...]
    files: int
    bytes: int  # of everything in it
    skips: Skips
    with_secret: tuple[str, ...]
    needs_secret: tuple[str, ...]
    settings: Mapping[str, int]  # how many values each setting has: what they are is told nowhere
    settings_sha256: str
    secrets_sha256: str | None  # None: a replaced level that was set aside without its secrets
    listing_sha256: str | None  # None: a replaced level that was not read through yet
    left_out: tuple[LeftOut, ...] = ()
    left_out_count: int = 0
    replaced: bool = False
    number: int | None = None  # with `colour`, the tenant's. None: personal's, or an older toft's
    colour: str | None = None

    @property
    def whole(self) -> bool:
        return self.left_out_count == 0

    @property
    def has_secrets(self) -> bool:
        """Whether the vault's export is in it, which its passphrase opens. A replaced level may
        be without: its secrets are in the OS keyring alone."""
        return self.secrets_sha256 is not None

    def text(self) -> bytes:
        body = asdict(self)
        body["skips"] = {k: sorted(v) for k, v in asdict(self.skips).items()}
        head = {"format": FORMAT, "schema_version": SCHEMA}
        return (json.dumps({**head, **body}, indent=2) + "\n").encode()

    @classmethod
    def parsed(cls, data: bytes) -> Self:
        """The manifest `data` holds. BACKUP_TOO_NEW for a later toft's, BACKUP_UNREADABLE for
        what no toft wrote; unknown fields are ignored."""
        try:
            read = json.loads(data)
            if read["format"] != FORMAT or type(read["schema_version"]) is not int:
                raise ValueError
            if read["schema_version"] > SCHEMA:
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED,
                    "BACKUP_TOO_NEW",
                    "a newer toft made this backup",
                    "Update toft here, then try again.",
                )
            return cls(
                level=_text(read["level"]),
                origin=_text(read["origin"]),
                made_at=_moment(read["made_at"]),
                toft=None if read.get("toft") is None else _text(read["toft"]),
                catalogs=tuple(_catalog(c) for c in _items(read["catalogs"])),
                files=_count(read["files"]),
                bytes=_count(read["bytes"]),
                skips=Skips(
                    **{k: _scopes(read["skips"][k]) for k in _SKIPS},
                    # a path in a scope, as a scope's name is one; an older toft's has none
                    made_again=_scopes(read["skips"].get("made_again", [])),
                ),
                with_secret=_names(read["with_secret"]),
                needs_secret=_names(read["needs_secret"]),
                settings={_text(k): _count(v) for k, v in read["settings"].items()},
                settings_sha256=_text(_digest(read["settings_sha256"])),
                secrets_sha256=_digest(read["secrets_sha256"]),
                listing_sha256=_digest(read["listing_sha256"]),
                left_out=tuple(
                    LeftOut(_text(o["path"]), _text(o["why"])) for o in _items(read["left_out"])
                ),
                left_out_count=_count(read["left_out_count"]),
                replaced=read["replaced"] is True,
                number=_mark(int, read.get("number"), 0),
                colour=_mark(str, read.get("colour"), ""),
            )
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise _unreadable() from None


_SKIPS = ("runtimes", "stores", "projects", "lakes")
_DIGEST = re.compile(r"[0-9a-f]{64}")


def _unreadable() -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "BACKUP_UNREADABLE",
        f"the backup's {MANIFEST} can't be read, so toft can't tell what is in it",
        "Restore another one: toft backup list shows them.",
    )


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError
    return value


def _count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise TypeError
    return value


def _mark[T: (int, str)](kind: type[T], value: object, no_tenants: T) -> T | None:
    """The tenant's number or colour that a manifest says. One of another type is given as one
    that no tenant has: the restore says that it is no use, and brings back all the rest."""
    if value is None:
        return None
    return value if type(value) is kind and len(str(value)) <= MARK_MAX else no_tenants


def _items(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError
    return value


def _names(value: object) -> tuple[str, ...]:
    return tuple(_text(v) for v in _items(value))


def _scopes(value: object) -> frozenset[str]:
    """The names of scopes in a manifest: BACKUP_DAMAGED for one that no scope can have, as a path
    is."""
    names = _names(value)
    if not all(is_scope_name(name) for name in names):
        raise damaged(f"its {MANIFEST} names a scope as no scope can be named")
    return frozenset(names)


def _digest(value: object) -> str | None:
    if value is not None and not (isinstance(value, str) and _DIGEST.fullmatch(value)):
        raise TypeError
    return value


def _moment(value: object) -> str:
    moment = datetime.fromisoformat(_text(value))
    if moment.tzinfo is None:
        raise ValueError
    return stamp(moment)  # one form, so that moments compare as text


def _catalog(value: Any) -> CatalogCopy:
    name = _text(value["name"])
    if not is_segment(name):  # it becomes a file's name
        raise ValueError
    return CatalogCopy(
        name=name,
        bytes=_count(value["bytes"]),
        sha256=_text(value["sha256"]),
        version=_count(value["version"]),
    )


@dataclass(frozen=True)
class Backup:
    """A backup there is: its name, its folder, and what its manifest says. `gone`: what that names
    and the folder has no more, by path; its files are looked for one by one only by a restore
    (`Level.lacks`). `only_here`: of one that was made just now, what some other system can't hold
    the name of."""

    name: str
    folder: Path
    manifest: Manifest
    gone: tuple[str, ...] = ()
    only_here: tuple[LeftOut, ...] = ()

    @property
    def whole(self) -> bool:
        """Whether it has all of its level, as far as a look at its folder tells."""
        return self.manifest.whole and not self.gone


@dataclass(frozen=True)
class Unreadable:
    """A folder with the name of this level's backup that can't be read as one."""

    name: str
    error: HandlerError


@dataclass(frozen=True)
class Spared:
    """A backup that is not deleted though it is old, and why."""

    name: str
    why: str


@dataclass(frozen=True)
class Pruning:
    """What pruning does to the backups a level made: those it keeps as the newest, the older ones
    it deletes, and those it spares for another reason."""

    keep: list[Backup]
    old: list[Backup]
    spared: list[Spared]


@dataclass(frozen=True)
class Measured:
    """What a backup made now would hold."""

    catalogs: tuple[str, ...]
    catalog_bytes: int
    files: Files

    @property
    def bytes(self) -> int:
        return self.catalog_bytes + self.files.bytes


class KeptIn(Protocol):
    """The config that names the folder backups go to: backup's `BackupConfig`, a dataclass
    whose field `dir` says how it is used (`Outside`)."""

    dir: OutsidePath


class Level:
    """The backups of the level `name`, whose own folder is `root`: those in `place`, the real
    path of the folder it is configured to keep them in, and the earlier states its restores set
    aside."""

    def __init__(self, name: str, root: Path, place: Path) -> None:
        self.name = name
        # where it really is, as `place` is: each file that is opened is held to its own path, so
        # that no link in the level is followed, and TOFT_HOME may itself lie behind one
        self.root = Path(real_path(root))
        self._named = root  # which a link may lead away from
        self.place = place
        self.origin = _origin(self.root)

    @classmethod
    def of(cls, tenant: TenantContext, config: KeptIn) -> Self:
        """The backups of `tenant`'s level, kept in the folder `config.dir`, which is outside
        TOFT_HOME (INSIDE_TOFT_HOME) and in no git worktree (PATH_IN_SOURCE_TREE)."""
        place = bind_outside_paths(config, toft_home(), tenant.name).dir
        if (place / "in").in_git_worktree():  # the folder itself, and every one above it
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PATH_IN_SOURCE_TREE",
                "`dir`, the folder backups go to, is inside a git worktree",
                "Keep backups outside source control: set TOFT_BACKUP_DIR to a folder such as "
                "~/.toft-backups, or unset it. A backup holds all of a level's data and its "
                "secrets, and git holds source only.",
            )
        return cls(tenant.name, tenant.root, Path(place.os_path_to_write()))

    # -- finding -----------------------------------------------------------------------------

    def is_there(self) -> bool:
        """Whether the folder that backups go to is there: a drive may be taken out."""
        return self.place.is_dir()

    def has_drive(self) -> bool:
        """Whether the drive of that folder is there, as far as its path tells."""
        return Path(self.place.anchor).is_dir()

    def shares_its_disk(self) -> bool:
        """Whether the backups lie on a disk that the level itself is on, or will once the first one
        makes their folder: what loses the one loses the other. False too when the system doesn't
        tell."""
        there = next((at for at in (self.place, *self.place.parents) if at.is_dir()), self.place)
        ours, theirs = disks_of(self.root), disks_of(there)
        return bool(ours and theirs and ours & theirs)

    def found(self) -> tuple[list[Backup], list[Unreadable]]:
        """The level's backups, newest first, and the folders that should be one and can't be
        read. A folder of another level's backup, or of anything else, is none of them."""
        settle(self.root)  # what a restore sets aside is no backup until it is through
        backups: list[Backup] = []
        unreadable: list[Unreadable] = []
        own = re.compile(rf"{re.escape(self.name)}-{_TIME}(-\d{{1,4}})?")
        names = [self.place / n for n in _folders(self.place) if own.fullmatch(n)]
        for folder in [*names, *replaced(self.root)]:
            try:
                manifest = self._manifest_in(folder)
            except HandlerError as exc:
                unreadable.append(Unreadable(folder.name, exc))
                continue
            if manifest.level == self.name:
                backups.append(Backup(folder.name, folder, manifest, _gone(folder, manifest)))
        backups.sort(key=lambda b: (b.manifest.made_at, b.name), reverse=True)
        return backups, unreadable

    def get(self, name: str) -> Backup:
        """The backup `name`: BACKUP_NOT_FOUND, with the closest name; BACKUP_UNREADABLE or
        BACKUP_TOO_NEW; BACKUP_IN_USE; BACKUP_OF_ANOTHER_LEVEL."""
        settle(self.root)
        folder = self._folder(name)
        if folder is None and name in self.being_made():
            raise backup_in_use(BEING_MADE)
        if folder is None:
            near = did_you_mean(name, [b.name for b in self.found()[0]])
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "BACKUP_NOT_FOUND",
                "this level has no such backup",
                f"{near} toft backup list shows them.".strip(),
            )
        manifest = self._manifest_in(folder)
        if manifest.level != self.name:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "BACKUP_OF_ANOTHER_LEVEL",
                "the backup is another level's, and a backup goes back only into the level it "
                "was made of",
                "Run it at that level: --tenant NAME, or no tenant for personal.",
            )
        return Backup(name, folder, manifest, _gone(folder, manifest))

    def has(self, name: str) -> bool:
        """Whether a backup of this name is there, good or not."""
        return self._folder(name) is not None

    def _folder(self, name: str) -> Path | None:
        if _ASIDE.fullmatch(name):
            return next((f for f in replaced(self.root) if f.name == name), None)
        there = _NAME.fullmatch(name) and name in _folders(self.place)  # nothing else is a path
        return self.place / name if there else None

    def _manifest_in(self, folder: Path) -> Manifest:
        """The manifest of the backup in `folder`. Where it lies says whether it is a level that a
        restore replaced, so BACKUP_DAMAGED for one that says otherwise."""
        manifest = _read_manifest(folder)
        if manifest.replaced is not (folder.parent == self.root / REPLACED):
            raise damaged(f"its {MANIFEST} is that of another kind of backup")
        return manifest

    def is_from_here(self, backup: Backup) -> bool:
        """Whether this very level made it: not one of that name in another TOFT_HOME, or on
        another machine, that keeps its backups in the same folder."""
        return backup.manifest.origin == self.origin

    def made_here(self, backups: Sequence[Backup], moment: datetime) -> list[Backup]:
        """Those of `backups` that this level made itself: no level that a restore set aside, and
        none that is dated later than `moment`, now, as a wrong clock dated it."""
        today = stamp(moment)
        return [b for b in self._own(backups) if b.manifest.made_at <= today]

    def _own(self, backups: Sequence[Backup]) -> list[Backup]:
        return [b for b in backups if self.is_from_here(b) and not b.manifest.replaced]

    def to_prune(self, keep_last: int, moment: datetime) -> Pruning:
        """The backups that pruning keeps and those it deletes, `moment` being now: of those this
        level made, the newest `keep_last` stay, and the newest whole one when none of them is
        whole. One dated later than now is of a wrong clock: it is not counted, as it would push
        out a newer one, nor deleted. A level set aside by a restore is none of these."""
        own = self._own(self.found()[0])
        mine = self.made_here(own, moment)
        spared = [
            Spared(b.name, f"it is dated {_here(b.manifest.made_at)}, which is still to come")
            for b in own
            if b not in mine
        ]
        keep, old = mine[:keep_last], mine[keep_last:]
        if not any(b.whole for b in keep):
            whole = next((b for b in old if b.whole), None)
            if whole is not None:
                keep.append(whole)
                old.remove(whole)
        needed = {b.name: why for b in old if (why := self.needed(b)) is not None}
        spared += [Spared(name, why) for name, why in needed.items()]
        spared += [Spared(name, BEING_MADE) for name in self.being_made()]
        return Pruning(keep, [b for b in old if b.name not in needed], spared)

    # -- who needs one -------------------------------------------------------------------------

    def needed(self, backup: Backup) -> str | None:
        """Why `backup` may not be deleted now, or None. Nothing is written to find out."""
        left = self.unfinished()
        if left is not None and left.backup == backup.name:
            return f"its restore has not put its {left.waits_for} back yet"
        if _held(_beside(backup.folder, USING)):
            return "a restore reads it now, or another call deletes it"
        return None

    def being_made(self) -> list[str]:
        """The names of this level's backups that are being made just now."""
        own = re.compile(rf"{re.escape(MAKING)}({re.escape(self.name)}-{_TIME}(-\d{{1,4}})?)")
        making = [m for n in _folders(self.place) if (m := own.fullmatch(n))]
        return [m[1] for m in making if _held(self.place / f"{m[0]}{LOCK}")]

    @contextlib.contextmanager
    def using(self, backup: Backup) -> Iterator[None]:
        """Let nobody delete `backup` for the `with` block, on this machine or on another that has
        the folder too, as far as its locks go there. BACKUP_IN_USE while another call uses it."""
        path = _beside(backup.folder, USING)
        try:
            lock = try_lock(path)
        except OSError:  # a folder that can't be written to: nothing is deleted from it either
            yield
            return
        if lock is None:
            raise backup_in_use("a restore reads it now, or another call deletes it")
        try:
            yield
        finally:
            drop(lock, path)

    # -- making ------------------------------------------------------------------------------

    def measure(self, skips: Skips, *, opened: bool = False) -> Measured:
        """What a backup made now would hold; nothing is read but names and sizes. With `opened`
        it is held to what the copy itself is: each file is opened, and CATALOG_CORRUPT for a
        damaged catalog."""
        folder = self.root / CATALOGS
        names = catalog_names(folder)
        if opened:
            self.check_catalogs()
        # with what is still in each one's -wal file
        size = sum(_size(folder / f"{n}{SUFFIX}{part}") for n in names for part in ("", "-wal"))
        return Measured(tuple(names), size, measure_files(self.root / FILES, skips, opened=opened))

    def check_catalogs(self) -> None:
        """CATALOG_CORRUPT when one of the level's catalogs is damaged; none is changed."""
        with one_moment(self.root / CATALOGS) as now:
            now.check()

    def make(self, holds: Holds, moment: datetime, report: Report) -> Backup:
        """Back the level up as it is now, `moment` being now: see the module. DISK_FULL when
        the disk has no room, BACKUP_NOT_WRITTEN when the folder refuses it; nothing of it
        stays then."""
        try:
            os.makedirs(self.place, mode=0o700, exist_ok=True)
            _refuse_no_room(self.place, self.measure(holds.skips).bytes, *BACKUP_ROOM)
            name, making, lock = self._begin(moment)
        except OSError as exc:
            raise _not_written(exc) from None
        try:
            manifest, only_here = self._fill(making, holds, moment, report)
            write_atomic(making / MANIFEST, manifest.text(), flush=True)
            rename_folder(making, self.place / name)
        except BaseException as exc:
            remove_folder(making)
            if isinstance(exc, OSError):
                raise _not_written(exc) from None
            raise
        finally:
            drop(lock, self.place / f"{MAKING}{name}{LOCK}")
        return Backup(name, self.place / name, manifest, only_here=only_here)

    def _begin(self, moment: datetime) -> tuple[str, Path, IO[bytes]]:
        """The new backup's name, its folder, made, and the lock held on it."""
        for name in _numbered(f"{self.name}-{moment.astimezone():%Y-%m-%dT%H%M}"):
            lock = try_lock(self.place / f"{MAKING}{name}{LOCK}")
            if lock is None:
                continue  # another process is making it
            making = self.place / f"{MAKING}{name}"
            taken = os.path.lexists(self.place / name) or remove_folder(making) is not None
            if not taken:
                try:
                    make_private_folder(making)
                    return name, making, lock
                except BaseException:
                    drop(lock, self.place / f"{MAKING}{name}{LOCK}")
                    raise
            drop(lock, self.place / f"{MAKING}{name}{LOCK}")
        raise AssertionError("names never end")

    def _fill(
        self, making: Path, holds: Holds, moment: datetime, report: Report
    ) -> tuple[Manifest, tuple[LeftOut, ...]]:
        write_atomic(making / SECRETS, holds.secrets, flush=True)
        write_atomic(making / SETTINGS, holds.settings, flush=True)
        make_private_folder(making / CATALOGS)
        self.check_catalogs()
        copying = Copying(self.root / FILES, making / FILES, holds.skips, report)
        copying.round()  # the long one
        for last in (n == ROUNDS for n in range(2, ROUNDS + 1)):
            # a round that finds nothing moved shows the files as the catalogs before it know them
            with one_moment(self.root / CATALOGS) as now:
                moved = copying.round(last=last)
                if last or not moved:
                    catalogs = now.copy(making / CATALOGS, report)
                    break
        if moved:
            copying.look()
        with open(making / LISTING, "x", encoding="ascii", newline="\n") as listing:
            copying.write(listing)
        flush(making / LISTING)
        files = copying.files()
        manifest = self._manifest(
            holds,
            moment,
            catalogs=catalogs,
            files=files,
            listing_sha256=sha256_of(making / LISTING),
            other_bytes=_size(making / LISTING),
        )
        return manifest, tuple(files.only_here)

    def _manifest(
        self,
        holds: Holds,
        moment: datetime,
        *,
        catalogs: tuple[CatalogCopy, ...],
        files: Files,
        listing_sha256: str | None = None,
        other_bytes: int = 0,
    ) -> Manifest:
        size = sum(c.bytes for c in catalogs) + files.bytes + other_bytes
        size += len(holds.secrets) + len(holds.settings)
        secrets = hashlib.sha256(holds.secrets).hexdigest() if holds.secrets else None
        left_out = [*holds.left_out, *files.left_out]
        return Manifest(
            level=self.name,
            origin=self.origin,
            made_at=stamp(moment),
            toft=toft_version(),
            catalogs=catalogs,
            files=files.files,
            bytes=size,
            skips=holds.skips,
            with_secret=holds.with_secret,
            needs_secret=holds.needs_secret,
            settings=dict(holds.setting_sizes),
            settings_sha256=hashlib.sha256(holds.settings).hexdigest(),
            secrets_sha256=secrets,
            listing_sha256=listing_sha256,
            left_out=tuple(left_out[:NAMED]),
            left_out_count=len(left_out),
            number=holds.number,
            colour=holds.colour,
        )

    # -- restoring -----------------------------------------------------------------------------

    @contextlib.contextmanager
    def restoring(self) -> Iterator[Restore]:
        """A restore of the level (`level_swap`), for the `with` block. RESTORE_RUNNING while
        another runs; DISK_FULL when the level's disk has no room, for its journal say."""
        with needs_room(*ROOM), Restore.begin(self.root) as restore:
            yield restore

    def unfinished(self) -> Unfinished | None:
        """The restore that ended before its secrets and settings were back, if one did."""
        return unfinished(self.root)

    def refuse_blocked(self) -> None:
        """TENANT_FOLDER_BLOCKED when what stands where a folder of the level goes, or one that it
        is in, is none. A link to a disk that is not there is the owner's: the level would be made
        at the place it leads to, and hidden there once the disk is back."""
        for folder in (self._named / CATALOGS, self._named / FILES):
            for at in (folder, *folder.parents):
                if at.is_dir():
                    break
                if os.path.lexists(at):
                    raise HandlerError(
                        ErrorCategory.CONFLICT,
                        "TENANT_FOLDER_BLOCKED",
                        f"a link that leads nowhere, or a file, is where the folder {at.name} goes",
                        f"Connect the disk that it leads to. If that is lost, move {at} aside, "
                        "then restore again.",
                    )

    def room_to_restore(self, backup: Backup) -> None:
        """DISK_FULL when the level's disk can't hold the backup beside the level."""
        there = next((at for at in (self.root, *self.root.parents) if at.is_dir()), self.root)
        _refuse_no_room(there, backup.manifest.bytes, *ROOM)

    def lacks(self, backup: Backup) -> Shortfall:
        """What of the files of `backup` a restore on this system would not bring back, by a look
        at their names alone. Nothing of a level that was not read through yet, which has no
        listing, or of one that lost that, which no restore takes."""
        if backup.manifest.listing_sha256 is None or LISTING in backup.gone:
            return Shortfall()
        with _reading(LISTING), self._listing(backup) as lines:
            return look_through(backup.folder / FILES, lines)

    def stage(
        self, restore: Restore, backup: Backup, classes: Classes, report: Report
    ) -> Shortfall:
        """Copy `backup`, which has its hashes, into the stage of `restore`, each file the one that
        was backed up, and bring its catalogs to this toft's; what of it does not come back.
        BACKUP_DAMAGED for any that is not, BACKUP_IN_USE for one that another program holds."""
        with _reading(LISTING):
            for held in backup.manifest.catalogs:
                put_catalog_back(backup.folder / CATALOGS, held, restore.catalogs)
                report(held.bytes)
            with self._listing(backup) as lines:
                short = put_back(backup.folder / FILES, lines, restore.files, report)
        migrate_catalogs(restore.catalogs, classes)
        return short

    @contextlib.contextmanager
    def _listing(self, backup: Backup) -> Iterator[Iterable[Listed]]:
        """The lines of the list of files that `backup` was made with, to go over as often as one
        likes; BACKUP_DAMAGED for any other list."""
        with open_plain(long_form(backup.folder / LISTING)) as listing:
            # first: a list cut short would only restore less
            digest = hashlib.file_digest(listing, "sha256").hexdigest()
            if digest != backup.manifest.listing_sha256:
                raise damaged("its list of files is not the one that was made")
            with io.TextIOWrapper(listing, encoding="ascii") as text:
                yield _Lines(text)

    def set_aside(self, restore: Restore, holds: Holds, moment: datetime) -> str:
        """Make the folder the level as it is goes to as `restore` replaces it, with the
        manifest, the secrets and the settings that make it a backup. Returns its name."""
        folder = self.root / CATALOGS
        measured = self.measure(holds.skips)
        catalogs = tuple(
            CatalogCopy(name=n, bytes=_size(folder / f"{n}{SUFFIX}"), sha256="", version=0)
            for n in measured.catalogs
        )
        manifest = self._manifest(holds, moment, catalogs=catalogs, files=measured.files)
        # nothing is left out of a folder that is moved whole; `seal` says what is of its restore
        manifest = replace(manifest, replaced=True, left_out=(), left_out_count=0)
        taken = {f.name for f in replaced(self.root)}
        names = _numbered(f"{self.name}-{moment.astimezone():%Y-%m-%dT%H%M}-{REPLACED}")
        name = next(n for n in names if n not in taken)
        files = {MANIFEST: manifest.text(), SETTINGS: holds.settings}
        if holds.secrets:
            files[SECRETS] = holds.secrets
        restore.keep(name, files)
        return name

    def seal(self, aside: Backup, report: Report = lambda _: None) -> Backup:
        """Read `aside`, a level that a restore replaced, through: from now on its manifest and its
        listing say what each file of it must be, as any backup's do, and what a restore of it
        will not bring back. Until then nothing tells whether a file of it changed. What another
        program holds is no part of that: BACKUP_IN_USE, or CATALOG_UNAVAILABLE, and nothing is
        written."""
        folder, left_out = aside.folder, []
        catalogs = []
        for name in catalog_names(folder / CATALOGS):
            try:
                catalogs.append(settle_catalog(folder / CATALOGS, name))
            except HandlerError as exc:
                if exc.code not in UNREADABLE:
                    raise
                left_out.append(LeftOut(f"{CATALOGS}/{name}{SUFFIX}", "it is damaged"))
        reading = Copying(folder / FILES, None, aside.manifest.skips, report)
        reading.round()
        staged, files = folder / f".{LISTING}", reading.files()
        if held := next((one for one in files.left_out if one.why == HELD), None):
            raise held_by_a_program(held.path)  # it is there: never write down that it is lacking
        with open(staged, "w", encoding="ascii", newline="\n") as listing:
            reading.write(listing)
        flush(staged)
        left_out += files.left_out
        digest, size = sha256_of(staged), _size(staged)
        os.replace(staged, folder / LISTING)
        kept = sum(_size(folder / name) for name in (SECRETS, SETTINGS))
        manifest = replace(
            aside.manifest,
            catalogs=tuple(catalogs),
            files=files.files,
            bytes=sum(c.bytes for c in catalogs) + files.bytes + size + kept,
            listing_sha256=digest,
            left_out=tuple(left_out[:NAMED]),
            left_out_count=len(left_out),
        )
        write_atomic(folder / MANIFEST, manifest.text(), flush=True)
        return Backup(aside.name, folder, manifest)

    # -- deleting ------------------------------------------------------------------------------

    def delete(self, backup: Backup) -> None:
        """Delete `backup`. BACKUP_NEEDED, or BACKUP_IN_USE, and all of it stays, when a restore
        still needs it or a program has a file of it open; a kill half way leaves nothing with a
        backup's name."""
        self.refuse_needed(backup)
        going = backup.folder.with_name(f"{DELETING}{backup.name}")
        with self.using(backup):
            remove_folder(going)
            try:
                rename_folder(backup.folder, going)
            except OSError as exc:
                raise backup_in_use(
                    f"it can't be deleted ({type(exc).__name__}): a program has it open, or the "
                    "folder is read-only"
                ) from None
            remove_folder(going)

    def refuse_needed(self, backup: Backup) -> None:
        """BACKUP_NEEDED or BACKUP_IN_USE when `backup` may not be deleted now."""
        if (why := self.needed(backup)) is None:
            return
        left = self.unfinished()
        if left is None or left.backup != backup.name:
            raise backup_in_use(why)
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "BACKUP_NEEDED",
            f"the backup is still needed: {why}",
            f"Run it again, which puts them back: {left.command}. Then the backup can be deleted.",
        )

    def leftovers(self) -> list[str]:
        """What killed processes left of this level's backups, half made or half deleted."""
        return [folder.name for folder, _ in self._dead(remove=False)]

    def clear_leftovers(self) -> list[str]:
        """Remove what killed processes left; the names of what went. The files of their locks go
        too, unnamed: they hold nothing."""
        gone = [folder.name for folder, gone in self._dead(remove=True) if gone]
        kinds = f"{re.escape(MAKING)}|{re.escape(USING)}"
        own = re.compile(rf"({kinds}){re.escape(self.name)}{_ANY}{re.escape(LOCK)}")
        for parent in (self.place, self.root / REPLACED):
            for path in parent.glob(f".*{LOCK}") if parent.is_dir() else ():
                if own.fullmatch(path.name):
                    with contextlib.suppress(OSError):  # held, or not ours to remove
                        if (lock := try_lock(path, denied_s=0)) is not None:
                            drop(lock, path)
        return gone

    def _dead(self, *, remove: bool) -> Iterator[tuple[Path, bool]]:
        """Each folder nobody works on any more, and whether it went. One that is being made
        is held by a lock; one that is being deleted has nothing anyone needs."""
        kinds = f"{re.escape(MAKING)}|{re.escape(DELETING)}"
        own = re.compile(rf"({kinds}){re.escape(self.name)}{_ANY}")
        for parent in (self.place, self.root / REPLACED):
            for name in _folders(parent):
                if not own.fullmatch(name):
                    continue
                folder, held = parent / name, parent / f"{name}{LOCK}"
                making = name.startswith(MAKING)
                try:
                    lock = try_lock(held) if making else None
                except OSError:
                    continue  # it can't be told whether it is dead
                if making and lock is None:
                    continue
                try:
                    yield folder, remove and remove_folder(folder) is None
                finally:
                    if lock is not None:
                        drop(lock, held)


@dataclass(frozen=True)
class _Lines:
    """The lines of a listing, read anew each time that they are gone over."""

    text: io.TextIOWrapper

    def __iter__(self) -> Iterator[Listed]:
        self.text.seek(0)
        return read_listing(self.text)


@contextlib.contextmanager
def _reading(file: str) -> Iterator[None]:
    """What the system says of a backup's `file` in the `with` block: BACKUP_IN_USE when another
    program holds it, else BACKUP_DAMAGED. Of a disk that is full `Level.restoring` says it."""
    try:
        yield
    except OSError as exc:
        if is_full(exc):
            raise
        failed = damaged(f"it can't be read ({type(exc).__name__})")
        raise not_read(exc, file, failed) from None


def read_secrets(backup: Backup) -> bytes | None:
    """The vault's export in `backup`, or None when it has none (`Manifest.has_secrets`).
    BACKUP_DAMAGED unless it is the one that was made."""
    digest = backup.manifest.secrets_sha256
    return None if digest is None else _read(backup, SECRETS, digest, SECRETS_MAX, "secrets")


def read_settings(backup: Backup) -> bytes:
    """The level's settings in `backup`: BACKUP_DAMAGED unless they are the ones it was made
    with."""
    return _read(backup, SETTINGS, backup.manifest.settings_sha256, SETTINGS_MAX, "settings")


def read_catalog(backup: Backup, name: str) -> bytes | None:
    """The bytes of catalog `name` in `backup`, for a look into it that changes nothing
    (`Catalog.in_memory`), or None when it has none. BACKUP_DAMAGED unless they are the ones that
    were backed up; of a replaced level that was not read through yet, nothing tells."""
    held = next((c for c in backup.manifest.catalogs if c.name == name), None)
    if held is None:
        return None
    file, what = f"{CATALOGS}/{name}{SUFFIX}", f"{name} catalog's bytes"
    return _read(backup, file, held.sha256 or None, CATALOG_MAX, what)


def _read(backup: Backup, file: str, digest: str | None, most: int, what: str) -> bytes:
    try:
        with open_plain(long_form(backup.folder / file)) as fh:
            data = fh.read(most + 1)
    except FileNotFoundError:
        raise damaged(f"{file} is gone from its folder") from None
    except OSError as exc:
        failed = damaged(f"its {what} can't be read ({type(exc).__name__})")
        raise not_read(exc, file, failed) from None
    if len(data) > most or digest not in (None, hashlib.sha256(data).hexdigest()):
        raise damaged(f"its {what} are not the ones that were backed up")
    return data


def _beside(folder: Path, kind: str) -> Path:
    """The lock file of a backup's folder, beside it."""
    return folder.with_name(f"{kind}{folder.name}{LOCK}")


def _held(path: Path) -> bool:
    """Whether someone holds the lock at `path`; no lock file is made to find out."""
    if not os.path.lexists(path):
        return False
    try:
        lock = try_lock(path, denied_s=0)
    except OSError:
        return False
    if lock is None:
        return True
    unlock(lock)
    return False


def _here(made_at: str) -> str:
    """A stamp in local time, as a backup's name has it."""
    return f"{datetime.fromisoformat(made_at).astimezone():%Y-%m-%d %H:%M}"


def _refuse_no_room(place: Path, size: int, what: str, where: str) -> None:
    """DISK_FULL when the disk of `place` has no room for `size` bytes and a little more."""
    if shutil.disk_usage(place).free < size + SPARE:
        raise disk_full(what, where)


def _not_written(exc: OSError) -> HandlerError:
    if is_full(exc):
        return disk_full(*BACKUP_ROOM)
    return HandlerError(
        ErrorCategory.RESOURCE,
        "BACKUP_NOT_WRITTEN",
        f"the backup can't be written to its folder ({type(exc).__name__})",
        "Look at the folder backups go to (TOFT_BACKUP_DIR, or ~/.toft-backups): it must be a "
        "folder you may write to, on a drive that is there.",
    )


def _origin(root: Path) -> str:
    """Tells this level's folder from any other: no name in it, only a digest."""
    where = os.path.normcase(root)
    return hashlib.sha256(f"{platform.node()}\0{where}".encode()).hexdigest()[:16]


def _numbered(name: str) -> Iterator[str]:
    """`name`, `name-2`, `name-3`, and so on."""
    yield name
    n = 2
    while True:
        yield f"{name}-{n}"
        n += 1


def _folders(place: Path) -> list[str]:
    """The names of the folders in `place`, links left out; none when it isn't there."""
    try:
        with os.scandir(place) as found:
            return sorted(
                e.name for e in found if e.is_dir(follow_symlinks=False) and not e.is_junction()
            )
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "BACKUPS_NOT_READ",
            f"the folder backups go to can't be read ({type(exc).__name__})",
            "Look at it (TOFT_BACKUP_DIR, or ~/.toft-backups): its drive must be there, and you "
            "must be allowed to read it.",
        ) from None


def _read_manifest(folder: Path) -> Manifest:
    try:
        with open_plain(long_form(folder / MANIFEST)) as fh:
            data = fh.read(MANIFEST_MAX + 1)
    except OSError as exc:
        raise not_read(exc, MANIFEST, _unreadable()) from None
    if len(data) > MANIFEST_MAX:
        raise _unreadable()
    return Manifest.parsed(data)


def _gone(folder: Path, manifest: Manifest) -> tuple[str, ...]:
    """What `manifest` names and the backup in `folder` has no more, by path: its catalogs, its
    list of files, the folder they are in, its settings and its secrets. Two folders are listed and
    no file is opened, so it costs next to nothing; one that can't be listed is told of by none."""
    try:
        held = {entry.name for entry in os.scandir(long_form(folder))}
        named = {
            SETTINGS: True,
            SECRETS: manifest.secrets_sha256 is not None,
            LISTING: manifest.listing_sha256 is not None,
            FILES: manifest.files > 0,
            CATALOGS: bool(manifest.catalogs),
        }
        gone = [name for name, is_named in named.items() if is_named and name not in held]
        if CATALOGS in held:
            there = {entry.name for entry in os.scandir(long_form(folder / CATALOGS))}
            names = (f"{one.name}.sqlite" for one in manifest.catalogs)
            gone += [f"{CATALOGS}/{name}" for name in names if name not in there]
    except OSError:
        return ()
    return tuple(gone)


def _size(path: Path) -> int:
    with contextlib.suppress(OSError):
        return path.stat().st_size
    return 0
