"""The zips that toft keeps, each for seven days: `zips/` in the toolkit's own scope, one folder for
each, named by an id of its own, with the zip, its `.sha256` and `zip.json`, which says what it is
and since when.

A folder comes there whole, by one move. Only those three files are deleted, the zip first and
`zip.json` last, which so says to the end what toft put there: what somebody else put beside them
stays, with the folder. On Windows a zip that a program has open can't be deleted: it stays as it is
till the next cleaning, in nobody's way, as the next zip has a folder of its own. Elsewhere, and
where the console reads it, whoever reads it reads on."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.interrupts import interruptible, surrounds
from toft.core.locks import LockFolder, unlock, wait_for
from toft.core.sizes import human_size
from toft_toolkit.kits import MODULE
from toft_toolkit.package import Size, System

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

ZIPS = "zips"  # in the toolkit's own scope
KEEP_DAYS = 7
RECORD = "zip.json"
RECORD_VERSION = 1
# the names that toft gives what it puts there
_ZIP = re.compile(r"[\w-]+-(slim|(box|package)-(windows|linux))\.zip")
WAIT_S = 10.0  # for another call that moves one in or out


@dataclass(frozen=True, kw_only=True)
class KeptZip:
    """A zip that is there. No value of the kit's settings file is in it."""

    id: str  # its folder's name
    kit: str
    size: Size
    system: System | None  # None: it runs on both
    file: str
    bytes: int
    sha256: str
    run: str  # what to type where it is unpacked
    made_at: str
    key: str  # one hash over what it was made from: two zips with the same are the same
    dirty: bool  # whether git lacked some of the kit's files
    spoilt: bool = False  # it is no longer what its hash says

    def last_day(self, at: datetime) -> date:
        """The last day that it is there, by the computer's own calendar. One that was made later
        than `at`, as the clock was put back since, counts from today."""
        made = min(datetime.fromisoformat(self.made_at), at)
        return made.astimezone().date() + timedelta(days=KEEP_DAYS)

    def is_past(self, at: datetime) -> bool:
        return at.astimezone().date() > self.last_day(at)

    def report(self, at: datetime) -> dict[str, Any]:
        said = asdict(self)
        for own in ("key", "dirty", "spoilt", "sha256"):
            del said[own]
        weighs, last_day = human_size(self.bytes), self.last_day(at).isoformat()
        return {**said, "weighs": weighs, "last_day": last_day}

    def record(self) -> bytes:
        return json.dumps({"schema_version": RECORD_VERSION, **asdict(self)}).encode("utf-8")


@dataclass(frozen=True)
class Found:
    """A folder that toft put there. `zip`: what its record says, None when nobody can tell;
    `whole`: whether the zip that it says is there, as far as a look tells; `files`: those in it
    that toft made, in the order they are deleted."""

    id: str
    zip: KeptZip | None
    whole: bool
    files: tuple[str, ...]

    @staticmethod
    def of(zip_: KeptZip) -> Found:
        return Found(zip_.id, zip_, True, (zip_.file, f"{zip_.file}.sha256", RECORD))

    @property
    def has_zip(self) -> bool:
        return any(map(_ZIP.fullmatch, self.files))


def _said(folder: ScopedPath) -> KeptZip | None:
    """What the record in `folder` says; None when there is none that can be read."""
    try:
        said = json.loads((folder / RECORD).read_bytes())
        if said.pop("schema_version") != RECORD_VERSION:
            return None
        found = KeptZip(**said)
        known = datetime.fromisoformat(found.made_at).tzinfo is not None
    except (FileNotFoundError, AttributeError, KeyError, TypeError, ValueError):
        return None
    return found if known and found.id == folder.name and _ZIP.fullmatch(found.file) else None


def _look(folder: ScopedPath) -> Found | None:
    """What is in `folder`; None when it is none of toft's, or no longer: what toft put there is
    gone, and something else is left. OSError when it can't be read just now."""
    if not is_id(folder.name):
        return None
    try:
        names = {one.name for one in folder.iterdir()}
        said = _said(folder)
        zips = filter(_ZIP.fullmatch, names) if said is None else (said.file,)
        own = [name for zip_ in sorted(zips) for name in (zip_, f"{zip_}.sha256")]
        files = tuple(name for name in (*own, RECORD) if name in names)
        if said is None:
            return Found(folder.name, None, False, files) if files or not names else None
        whole = (folder / said.file).stat().st_size == said.bytes if said.file in names else False
    except (FileNotFoundError, NotADirectoryError):  # it is being deleted
        return None
    return Found(said.id, said, whole and not said.spoilt, files)


@dataclass
class Cleaned:
    """What a cleaning did: how many zips it deleted, the seven days of how many begin anew, how
    many a program has open, which the next one takes, and what to say of folders that stay."""

    deleted: int = 0
    anew: int = 0
    in_use: int = 0
    stays: list[Issue] = field(default_factory=list)


class KeptZips:
    """The zips in `folder` (None: none was ever made), looked at `at`."""

    def __init__(self, folder: ScopedPath | None, locks: LockFolder, at: datetime) -> None:
        self._folder = folder
        self._locks, self.at = locks, at

    def all(self) -> list[KeptZip]:
        """Those that are there, the newest first. One past its last day counts as gone."""
        found = [one.zip for one in self._each() if one.zip is not None and one.whole]
        there = [zip_ for zip_ in found if not zip_.is_past(self.at)]
        return sorted(there, key=lambda zip_: (zip_.made_at, zip_.id), reverse=True)

    def find(self, key: str) -> KeptZip | None:
        """The one that was made from what `key` is the hash of."""
        return next((zip_ for zip_ in self.all() if zip_.key == key), None)

    def file(self, zip_: KeptZip) -> ScopedPath:
        assert self._folder is not None  # it is in there
        return self._folder / zip_.id / zip_.file

    def is_whole(self, zip_: KeptZip) -> bool:
        """Whether its file is what its hash says."""
        try:
            with self.file(zip_).open("rb", shared=True) as opened:
                return hashlib.file_digest(opened, "sha256").hexdigest() == zip_.sha256
        except OSError:
            return False

    def add(self, zip_: KeptZip, staged: ScopedPath) -> KeptZip:
        """Move the folder `staged` in as `zip_`; or the one that another call put there first."""
        assert self._folder is not None
        with self._alone():
            first = self.find(zip_.key)
            if first is not None and self.is_whole(first):
                return first
            (self._folder / zip_.id).create_from(staged.os_path_to_write())
        return zip_

    def spoil(self, zip_: KeptZip) -> None:
        """It is not what was made: it is never given again, and the next cleaning takes it."""
        with suppress(OSError):  # it is in use: the next one is newer, and so found first
            self._write(replace(zip_, spoilt=True))

    def past(self) -> list[Found]:
        """Those whose last day is over, and those that nobody can use."""
        return [
            one for one in self._each()
            if one.zip is None or not one.whole or one.zip.is_past(self.at)
        ]  # fmt: skip

    def ahead(self) -> list[KeptZip]:
        """Those that were made later than now: the clock was put back since, maybe as it was wrong
        then. They would stay until it is that time again."""
        return [zip_ for zip_ in self.all() if datetime.fromisoformat(zip_.made_at) > self.at]

    def clean(self) -> Cleaned:
        """Delete those that are `past`, and let the seven days of those `ahead` begin now."""
        done = Cleaned()
        for zip_ in self.ahead():
            self._write(replace(zip_, made_at=stamp(self.at)))
            done.anew += 1
        for found in self.past():
            try:
                stays = self.remove(found)
            except HandlerError:
                done.in_use += 1
                continue
            done.deleted += found.has_zip
            done.stays += [] if stays is None else [stays]
        return done

    def remove(self, found: Found) -> Issue | None:
        """Delete what toft put there, and the folder when that is all: else what is to be said of
        the folder, which stays. ZIP_IN_USE while a program has the zip open: then all stays."""
        assert self._folder is not None
        folder = self._folder / found.id
        with self._alone():
            for name in found.files:
                try:
                    (folder / name).unlink(missing_ok=True)
                except PermissionError:
                    raise in_use(name) from None
            others = 0
            try:
                others = len([*folder.iterdir()])
                if not others:
                    folder.rmdir()
                    return None
            except FileNotFoundError:  # another call was first
                return None
            except OSError:  # a program is in it
                pass
        return _stays(found.id, others) if found.files else None

    def _write(self, zip_: KeptZip) -> None:
        assert self._folder is not None
        with self._alone(), suppress(FileNotFoundError):  # it was deleted meanwhile
            (self._folder / zip_.id / RECORD).write_bytes(zip_.record())

    def _each(self) -> Iterator[Found]:
        """Each that toft put there. One that another program keeps from being read is left out,
        until the next look."""
        try:
            folders = [] if self._folder is None else [*self._folder.iterdir()]
        except FileNotFoundError:
            return
        for folder in folders:
            with suppress(OSError):
                if folder.note is None and (found := _look(folder)) is not None:
                    yield found

    @surrounds
    def _alone(self) -> Iterator[None]:
        """No other call moves a zip in or out in the block."""
        wait = interruptible(wait_for)  # Ctrl-C stops the wait
        lock = wait(lambda: self._locks.take("kept"), wait_s=WAIT_S)
        if lock is None:
            raise in_use("the folder of the zips")
        try:
            yield
        finally:
            unlock(lock)


def in_use(what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "ZIP_IN_USE",
        f"{what} is in use, so it could not be changed",
        "Something reads it just now, such as a download: try again when that is done.",
    )


def _stays(id_: str, others: int) -> Issue:
    """The zip is gone and its folder is not: `others` lie in it, or a program is in it (0)."""
    if others:
        are = "1 file or folder is" if others == 1 else f"{others} files or folders are"
        why = f"{are} in it that toft did not make"
        hint = f"Delete it when you need it no more: toft storage show {MODULE} says where it is."
    else:
        why = "a program is in it, such as a terminal"
        hint = "A later cleaning deletes it, once that program is somewhere else."
    what = f"a zip is deleted, and its folder {MODULE}:{ZIPS}/{id_} stays: {why}"
    return Issue("ZIP_FOLDER_STAYS", what, hint)
