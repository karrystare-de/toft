"""The zips that toft keeps, each for seven days: `zips/` in the toolkit's own scope, one folder for
each, with the zip, its `.sha256` and `zip.json`, which says what it is and since when.

A folder comes there whole, by one move, and goes the same way, into a temp scope: so whoever
looks never finds half of one, and a killed process leaves at most a temp scope, which storage's
sweep deletes. On Windows a folder with an open file in it can't be moved: a zip that is being read
stays till the next cleaning. Elsewhere whoever reads it reads on."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder, unlock, wait_for
from toft.core.paths import when_let_go
from toft.core.sizes import human_size

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath

ZIPS = "zips"  # in the toolkit's own scope
KEEP_DAYS = 7
RECORD = "zip.json"
RECORD_VERSION = 1
_ID = re.compile(r"[0-9a-f]{16}")
WAIT_S = 10.0  # for another call that moves one in or out

type Size = Literal["slim", "box", "package"]
type System = Literal["windows", "linux"]


class Damaged(Exception):
    """A folder of `zips/` whose record can't be read, or whose zip is not what it says."""


@dataclass(frozen=True, kw_only=True)
class KeptZip:
    """A zip that is there. `source`: one hash over the kit's files that it was made from, and
    `dirty`, whether git had them. No value of the kit's settings file is in it."""

    id: str  # its folder's name
    kit: str
    size: Size
    system: System | None  # None: it runs on both
    file: str
    bytes: int
    sha256: str
    run: str  # what to type where it is unpacked
    made_at: str
    source: str
    dirty: bool

    def last_day(self, at: datetime) -> date:
        """The last day that it is there, by the computer's own calendar. One that was made later
        than `at`, as the clock was put back since, counts from today."""
        made = min(datetime.fromisoformat(self.made_at), at)
        return made.astimezone().date() + timedelta(days=KEEP_DAYS)

    def is_past(self, at: datetime) -> bool:
        return at.astimezone().date() > self.last_day(at)

    def report(self, at: datetime) -> dict[str, Any]:
        said = asdict(self)
        del said["source"], said["dirty"], said["sha256"]
        weighs, last_day = human_size(self.bytes), self.last_day(at).isoformat()
        return {**said, "weighs": weighs, "last_day": last_day}

    def record(self) -> bytes:
        return json.dumps({"schema_version": RECORD_VERSION, **asdict(self)}).encode("utf-8")


def _read(folder: ScopedPath) -> KeptZip | None:
    """The zip in `folder`; None when it is none of toft's. Damaged when it can't be used, and an
    OSError when it can't be read just now."""
    try:
        said = json.loads((folder / RECORD).read_bytes())
    except (FileNotFoundError, NotADirectoryError):
        if _ID.fullmatch(folder.name):  # a hand took its record: it is toft's all the same
            raise Damaged from None
        return None
    except ValueError:
        raise Damaged from None
    try:
        if said.pop("schema_version") != RECORD_VERSION:
            raise Damaged
        found = KeptZip(**said)
        at = datetime.fromisoformat(found.made_at)
        if at.tzinfo is None or (folder / found.file).stat().st_size != found.bytes:
            raise Damaged
    except (AttributeError, KeyError, TypeError, ValueError, FileNotFoundError, HandlerError):
        raise Damaged from None
    return found if found.id == folder.name else None


class KeptZips:
    """The zips in `folder` (None: none was ever made), looked at `at`."""

    def __init__(self, folder: ScopedPath | None, locks: LockFolder, at: datetime) -> None:
        self._folder = folder
        self._locks, self.at = locks, at

    def all(self) -> list[KeptZip]:
        """Those that are there, the newest first. One past its last day counts as gone."""
        there = (zip_ for _, zip_ in self._each() if zip_ is not None)
        found = [zip_ for zip_ in there if not zip_.is_past(self.at)]
        return sorted(found, key=lambda zip_: (zip_.made_at, zip_.id), reverse=True)

    def find(self, id_: str) -> KeptZip | None:
        return next((zip_ for zip_ in self.all() if zip_.id == id_), None)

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
            if (first := self.find(zip_.id)) is not None:
                return first
            place, source = self._folder / zip_.id, staged.os_path_to_write()
            try:
                when_let_go(lambda: place.create_from(source))
            except FileExistsError:
                raise in_use(zip_.file) from None
        return zip_

    def remove(self, id_: str, bin_: ScopedPath, *, if_past: bool = False) -> bool:
        """Move one into `bin_`, a temp scope's folder; False when a program has it open.
        `if_past`: nobody asked for it, so one that came in its place meanwhile stays, and
        nothing waits for the program."""
        assert self._folder is not None
        source = (self._folder / id_).os_path_to_write()
        with self._alone():
            gone = not (self._folder / id_).is_dir()  # another call was first
            if gone or (if_past and self.find(id_) is not None):
                return True
            try:
                if if_past:
                    (bin_ / id_).create_from(source)
                else:
                    when_let_go(lambda: (bin_ / id_).create_from(source))
            except PermissionError:
                return False
        return True

    def past(self) -> list[str]:
        """The ids of those whose last day is over, and of the damaged ones."""
        each = [*self._each()]
        return [id_ for id_, zip_ in each if zip_ is None or zip_.is_past(self.at)]

    def count_from_now(self) -> None:
        """The clock was put back since these were made, maybe as it was wrong then: they would
        stay until it is that time again. Their seven days begin now."""
        for zip_ in self.all():
            if datetime.fromisoformat(zip_.made_at) > self.at:
                assert self._folder is not None
                now = replace(zip_, made_at=stamp(self.at))
                with self._alone(), suppress(FileNotFoundError):  # it was deleted meanwhile
                    (self._folder / zip_.id / RECORD).write_bytes(now.record())

    def _each(self) -> Iterator[tuple[str, KeptZip | None]]:
        """Each that toft put there, by its id; None for a damaged one. One that another program
        keeps from being read is left out, until the next look."""
        try:
            folders = [] if self._folder is None else [*self._folder.iterdir()]
        except FileNotFoundError:
            return
        for folder in folders:
            try:
                found = None if folder.note is not None else _read(folder)
            except Damaged:
                yield folder.name, None
            except OSError:
                continue
            else:
                if found is not None:
                    yield folder.name, found

    @contextmanager
    def _alone(self) -> Iterator[None]:
        """No other call moves a zip in or out in the block."""
        lock = wait_for(lambda: self._locks.take("kept"), wait_s=WAIT_S)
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
