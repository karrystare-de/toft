"""Zip and tar archives, opened and read: for files.unpack and files.show (light: the standard
library, and lzma only where an xz archive is opened). What an archive may hold is `listing`'s
to say.

**An archive comes from outside toft**, so each library is given it through a bound, and
`Archive.members` holds every entry to the listing's rules before anything is written:

- formats `.zip` and `TARS` (NOT_AN_ARCHIVE). A file that is not the archive its name says, or
  is cut short, is ARCHIVE_CORRUPT, as is a tar whose last member is not followed by its end (a
  block of zeros);
- a zip's members are counted from its directory before zipfile makes an object of each entry,
  and each name is the one the archive gives, not the one zipfile makes of it;
- a tar is listed a header at a time, so its listing stops, and nothing more is decompressed,
  as soon as a limit is passed; and no header may ask for more than `CHUNK` bytes of its own
  (tarfile reads a long name or a pax header whole).

`Archive.extract` then copies each member into the call's temp scope, counting its bytes: a
member that holds more or less than its header declares is ARCHIVE_SIZE_MISMATCH, and no more
than a chunk past its declared size is read. Messages name the archive and its members, never
a member's content or a library's message.
"""

from __future__ import annotations

import bz2
import copy
import errno
import gzip
import os
import stat
import struct
import sys
import tarfile
import zipfile
import zlib
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from typing import IO

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import LONG_PATHS_HINT, path_too_long
from toft.core.scoped_paths import HeldFolders, ScopedPath
from toft.core.sizes import human_size
from toft.dispatch.files import disk_full
from toft_files import reading
from toft_files.listing import (
    FROM_ELSEWHERE,
    Entry,
    Listing,
    Member,
    clash,
    headers_too_large,
    refusal,
    refuse_bomb,
    shown,
    too_many,
)
from toft_files.reading import unreadable
from toft_files.sources import Input

MAX_COUNTED = 100_000  # the members show counts; an archive of more is not listed
CHUNK = 2**20  # bytes copied at a time, and the most a tar's header may ask for
LISTING_BYTES = 16 * 2**20  # a zip's directory: 10,000 members take about 1 MiB
BLOCK = 512  # a tar's block: its end is at least one block of zeros
END_READ = 2**20  # what is read of a tar past its last member, to look for its end
# every name a tar goes by (files.show's too): opened by its first bytes, whatever it says
TARS = (".tar", ".tgz", ".tar.gz", ".tbz", ".tbz2", ".tar.bz2", ".txz", ".tar.xz")
FORMATS = (".zip", *TARS)
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)
ZIP_ENTRY, ZIP_ENTRY_SIZE = b"PK\x01\x02", 46  # an entry of a zip's directory, names after it
UNICODE_PATH = 0x7075  # the extra field that gives a zip entry's name again, in UTF-8
GZIP = b"\x1f\x8b"
BZIP2 = b"1AY&SY"  # from the fifth byte: `BZh9` alone could start a plain tar's first name
XZ = (b"\xfd7zXZ\x00", b"\x5d\x00\x00\x80")  # an xz stream, and lzma's own (as tarfile)
# what a broken archive raises (lzma's error too, once lzma is loaded: `broken_errors`): a bad
# header or end, a stream cut short, bad compression; and what the libraries let through from
# a header made up: a number, a name or a date that is none, a size no memory holds, headers
# nested past Python's stack
BROKEN = (
    OSError,
    EOFError,
    zipfile.BadZipFile,
    tarfile.TarError,
    zlib.error,
    struct.error,
    ValueError,
    ArithmeticError,
    LookupError,
    MemoryError,
    RuntimeError,
)
NO_LZMA_HINT = "Run toft on a Python built with lzma (python.org's and uv's are), or "
BROKEN_HINT = (
    "Look whether the archive is complete (a copy or a download can stop part way) and is what "
    "its name says; then copy it, or make it, again."
)


def kind_of(name: str) -> str | None:
    """`zip` or `tar` by the name's extension (any case), else None."""
    lower = name.lower()
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith(TARS):
        return "tar"
    return None


def not_an_archive(label: str) -> HandlerError:
    return refusal(
        "NOT_AN_ARCHIVE",
        f"{label} is not an archive files.unpack reads",
        f"Unpack a {', '.join(FORMATS[:-1])} or {FORMATS[-1]} file (by its extension); read a "
        "data file with toft files fetch-all SCOPE PATH.",
    )


def broken_errors() -> tuple[type[BaseException], ...]:
    """What a broken archive raises: `BROKEN`, and lzma's error once lzma is loaded (it is
    never imported here at load, so a Python built without it still loads the plugin;
    zipfile loads it when it can, `_need_lzma` for an xz tar)."""
    lzma = sys.modules.get("lzma")
    return (*BROKEN, lzma.LZMAError) if lzma is not None else BROKEN


def has_lzma() -> bool:
    """Whether this Python reads lzma (xz): a build without its `_lzma` module does not."""
    try:
        import lzma  # noqa: F401 - imported only to know it loads
    except ImportError:
        return False
    return True


def _broken(label: str, exc: BaseException) -> HandlerError:
    """ARCHIVE_CORRUPT naming the error's type only; a file held open or not readable is the
    readers' ARCHIVE_UNREADABLE, with their hints."""
    if isinstance(exc, PermissionError):
        return unreadable("ARCHIVE_UNREADABLE", label, exc)
    error = unreadable("ARCHIVE_CORRUPT", label, exc)
    return refusal(error.code, error.message, BROKEN_HINT)


# -- an archive opened ------------------------------------------------------------------------


class _TooMuch(Exception):
    """The library asked for more of the archive at once than any real one needs."""


class _TooMany(Exception):
    """The zip's directory lists more members than the caller takes."""


class _Bounded:
    """An open file (or the stream it decompresses to) that gives the library at most `most`
    bytes at a time. zipfile reads a directory, and tarfile a long name or a pax header,
    whole, however large its header says it is; one that says more than there is reads short,
    which each library names itself."""

    def __init__(self, raw: IO[bytes], most: int) -> None:
        self._raw, self._most = raw, most

    def read(self, size: int = -1, /) -> bytes:
        data = self._raw.read(size if 0 <= size <= self._most else self._most + 1)
        if len(data) > self._most:
            raise _TooMuch
        return data

    def seek(self, offset: int, whence: int = 0, /) -> int:
        return self._raw.seek(offset, whence)

    def tell(self) -> int:
        return self._raw.tell()

    def seekable(self) -> bool:
        return True


class _ZipBytes(_Bounded):
    """A zip's file. zipfile makes an object of every entry of the directory it reads,
    whatever number of them its end record says: they are counted in the directory's own
    bytes first, and more than `members` is `_TooMany`."""

    def __init__(self, raw: IO[bytes], members: int) -> None:
        super().__init__(raw, LISTING_BYTES)
        self.members: int | None = members  # None once zipfile has listed them

    def read(self, size: int = -1, /) -> bytes:
        data = super().read(size)
        if self.members is not None and _entries_in(data) > self.members:
            raise _TooMany
        return data


def _entries_in(directory: bytes) -> int:
    """How many entries `directory` starts with, each as long as it says."""
    count = at = 0
    while directory.startswith(ZIP_ENTRY, at) and at + ZIP_ENTRY_SIZE <= len(directory):
        name, extra, comment = struct.unpack_from("<HHH", directory, at + 28)
        at += ZIP_ENTRY_SIZE + name + extra + comment
        count += 1
    return count


def lists_more(raw: IO[bytes], members: int) -> bool:
    """Whether the zip `raw` (a workbook's package too) lists more than `members`, before
    anything makes an object of each. One that is no zip is left to its reader to name;
    `raw` is left at its start."""
    try:
        source: IO[bytes] = _ZipBytes(raw, members)  # type: ignore[assignment]
        zipfile.ZipFile(source).close()
    except (_TooMany, _TooMuch):
        return True
    except broken_errors():
        return False
    finally:
        raw.seek(0)
    return False


@contextmanager
def opened(item: Input, members: int) -> Iterator[Archive]:
    """The archive `item`, by its extension; one that lists more than `members` is
    ARCHIVE_TOO_MANY_MEMBERS. One another program holds open, or that the user may not read,
    is ARCHIVE_UNREADABLE with the readers' hints; one that is not the archive its name says
    ARCHIVE_CORRUPT."""
    label = item.label
    item = replace(item, may_change=True)
    with reading.opened(item, "ARCHIVE_UNREADABLE") as raw, ExitStack() as stack:
        size = os.fstat(raw.fileno()).st_size
        try:
            archive: Archive
            if kind_of(label) == "zip":
                counted = _ZipBytes(raw, members)
                source: IO[bytes] = counted  # type: ignore[assignment]
                archive = _Zip(stack.enter_context(zipfile.ZipFile(source)), label, size, members)
                counted.members = None
            else:  # any compression tarfile reads, whatever the extension says
                plain = stack.enter_context(_decompressed(raw, label))
                stream: IO[bytes] = _Bounded(plain, CHUNK)  # type: ignore[assignment]
                tar = stack.enter_context(tarfile.open(fileobj=stream, mode="r:"))
                archive = _Tar(tar, label, size, members)
        except _TooMany:
            raise too_many(label, members) from None
        except _TooMuch:
            raise headers_too_large(label) from None
        except broken_errors() as exc:
            raise _broken(label, exc) from None
        yield archive


def _decompressed(raw: IO[bytes], label: str) -> IO[bytes]:
    """The tar in `raw`, by its first bytes: gzip, bzip2, xz, or as it is. toft opens the
    compression itself, so that what tarfile reads of it is bounded."""
    head = raw.read(10)
    raw.seek(0)
    if head.startswith(GZIP):
        return gzip.GzipFile(fileobj=raw)  # type: ignore[return-value]
    if head.startswith(b"BZh") and head[4:] == BZIP2:
        return bz2.BZ2File(raw)  # type: ignore[return-value]
    if head.startswith(XZ):
        _need_lzma(label)
        import lzma

        return lzma.LZMAFile(raw)  # type: ignore[return-value]
    return raw


def _need_lzma(label: str) -> None:
    """lzma, loaded for an xz archive: one this Python can't read (built without lzma) is
    ARCHIVE_FORMAT_UNSUPPORTED, saying what to do."""
    if not has_lzma():
        raise refusal(
            "ARCHIVE_FORMAT_UNSUPPORTED",
            f"{label} is compressed with xz, and this Python was built without lzma",
            f"{NO_LZMA_HINT}{FROM_ELSEWHERE}.",
            ErrorCategory.UNSUPPORTED,
        )


class Archive(ABC):
    """An open zip or tar: its members listed and looked at, then copied out."""

    def __init__(self, label: str, size: int, members: int) -> None:
        self.label, self.size, self._most = label, size, members

    @abstractmethod
    def _entries(self) -> Iterator[Entry]:
        """Every entry, folders and links too, in the archive's order."""

    @abstractmethod
    def _source(self, member: Member) -> IO[bytes] | None:
        """The member's content, unpacked."""

    def members(self, cap: int) -> list[Member]:
        """The files to unpack, in the archive's order, once every entry passed the listing's
        rules; folders are left out (an empty one is never made). `cap` is
        max_unpack_bytes."""
        listing = Listing(self.label, cap, self.size, self._most)
        for entry in self._listed():
            listing.add(entry)
        return listing.files

    def files(self) -> Iterator[tuple[str, int]]:
        """Each file's name and declared size as the archive lists them, folders left out
        (but one that holds bytes): files.show's look, which holds none to unpack's rules."""
        for count, entry in enumerate(self._listed(), start=1):
            if count > self._most:
                raise too_many(self.label, self._most)
            if entry.kind != "folder" or entry.size:
                yield entry.name, entry.size

    def _listed(self) -> Iterator[Entry]:
        """`_entries`; a broken archive is ARCHIVE_CORRUPT."""
        entries = self._entries()
        while True:
            try:
                entry = next(entries, None)
            except _TooMuch:
                raise headers_too_large(self.label) from None
            except broken_errors() as exc:
                raise _broken(self.label, exc) from None
            if entry is None:
                return
            yield entry

    def extract(self, files: Iterable[Member], folder: ScopedPath) -> None:
        """Copy each of `files` into `folder` (the call's temp scope) at its path, which the
        listing looked at (and storage.write_files looks at again where it lands)."""
        made = {""}
        with HeldFolders() as folders:
            for member in files:
                path = folder / member.path
                try:
                    if path.parent.relative not in made:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        made.add(path.parent.relative)
                    # never over what is there: two names may be one file here in a way the
                    # listing does not know (Windows' short names, `ORDERS~1.CSV`)
                    with folders.of(path).create(path.name) as out:
                        self._copy(member, out)
                except OSError as exc:  # the copy's own side: reading the archive has its own
                    raise self._unwritable(member, exc) from None

    def _copy(self, member: Member, out: IO[bytes]) -> None:
        """Copy `member` to `out`, counting its bytes against its declared size."""
        copied = 0
        label = f"{self.label}: member {shown(member.name)}"
        source = self._opened(member, label)
        with source:
            while chunk := _read(source, label):
                copied += len(chunk)
                if copied > member.size:
                    raise _mismatch(label, member, "more")
                out.write(chunk)
        if copied < member.size:
            raise _mismatch(label, member, "less")

    def _opened(self, member: Member, label: str) -> IO[bytes]:
        try:
            source = self._source(member)
        except broken_errors() as exc:
            raise _broken(label, exc) from None
        if source is None:  # a file when it was listed: the archive changed since
            raise _broken(label, tarfile.ReadError())
        return source

    def _unwritable(self, member: Member, exc: OSError) -> BaseException:
        """Why `member` could not be copied out: the disk is full (DISK_FULL), its path is
        longer than the system allows (PATH_TOO_LONG: Windows' long paths off), or this disk
        holds it and another member as one file; else `exc` as it is."""
        if exc.errno == errno.ENOSPC:
            return disk_full(member.path)
        if isinstance(exc, FileExistsError | NotADirectoryError):
            return clash(
                f"{self.label}: member {shown(member.name)} and another one are the same file "
                "on this disk"
            )
        if path_too_long(exc, exc.filename if isinstance(exc.filename, str) else None):
            return refusal(
                "PATH_TOO_LONG",
                f"{self.label}: member {shown(member.name)} can't be copied out: its path is "
                "longer than the system allows",
                LONG_PATHS_HINT,
                ErrorCategory.RESOURCE,
            )
        return exc


def _read(source: IO[bytes], label: str) -> bytes:
    try:
        return source.read(CHUNK)
    except broken_errors() as exc:
        raise _broken(label, exc) from None


class _Zip(Archive):
    def __init__(self, handle: zipfile.ZipFile, label: str, size: int, members: int) -> None:
        super().__init__(label, size, members)
        self._zip = handle

    def _entries(self) -> Iterator[Entry]:
        for info in self._zip.infolist():
            method = info.compress_type
            reads = method in ZIP_METHODS and (method != zipfile.ZIP_LZMA or has_lzma())
            name = _given_name(info)
            folder = name.endswith("/")
            size = info.file_size
            if folder and method == zipfile.ZIP_STORED:  # a size of 0 may hide what it holds
                size = max(size, info.compress_size)
            yield Entry(
                name,
                "folder" if folder else _mode_kind(info.external_attr >> 16),
                size,
                info.compress_size,
                bool(info.flag_bits & 0x1),
                None if reads else method,
                info,
            )

    def _source(self, member: Member) -> IO[bytes]:
        """zipfile stops at the declared size without a word, so a member that holds more
        would only look broken: it is told there is no such limit, and `_copy` counts."""
        info = copy.copy(member.entry)
        info.file_size = sys.maxsize
        return self._zip.open(info)


def _given_name(info: zipfile.ZipInfo) -> str:
    """The entry's name as the archive gives it: in its directory, or again as UTF-8 in an
    extra field (Info-ZIP's Unicode path), which zipfile takes in its place. zipfile ends a
    name at a NUL, and on Windows reads a backslash as /, before anyone sees it: a name it
    changed so is given as it was, for the listing to refuse."""
    for name in (info.orig_filename, *_unicode_names(info.extra)):
        if name != info.filename and zipfile.ZipInfo(name).filename == info.filename:
            return name
    return info.filename


def _unicode_names(extra: bytes) -> Iterator[str]:
    """The names in an entry's Unicode path fields (0x7075: a version, a checksum of the
    directory's name, the name), whose lengths zipfile looked at."""
    at = 0
    while at + 4 <= len(extra):
        kind, size = struct.unpack_from("<HH", extra, at)
        if kind == UNICODE_PATH:
            yield extra[at + 9 : at + 4 + size].decode("utf-8", "replace")
        at += 4 + size


def _mode_kind(mode: int) -> str:
    """The kind a Unix mode in a zip says; none (0) is a file, as Windows' zips store it."""
    kind = stat.S_IFMT(mode)
    if kind in (0, stat.S_IFREG):
        return "file"
    if kind == stat.S_IFDIR:
        return "folder"
    return "link" if kind == stat.S_IFLNK else "special file"


class _Tar(Archive):
    def __init__(self, handle: tarfile.TarFile, label: str, size: int, members: int) -> None:
        super().__init__(label, size, members)
        self._tar = handle

    def _entries(self) -> Iterator[Entry]:
        """A header at a time. What the tar holds so far, the member just listed included, is
        held to the ratio rule before its data is decompressed to reach the next header. (By
        iteration, never `next()`: that goes on after a header it could not read.)"""
        after, last, end = -1, None, 0
        for info in self._tar:
            self._tar.members.clear()  # it keeps every header it read; each Member has its own
            self._forward(info, after)
            after, last, end = info.offset, info.name, self._tar.offset
            refuse_bomb(end, self.size, self.label)
            kind = _tar_kind(info)  # a folder's size says nothing: no bytes follow it
            yield Entry(info.name, kind, 0 if kind == "folder" else info.size, entry=info)
        self._refuse_no_end(last, end)

    def _forward(self, info: tarfile.TarInfo, after: int) -> None:
        """A header must say a size of zero or more and start past the one before it
        (`after`). Pythons before 3.12.12 follow a negative size back (CVE-2025-8194): the
        same member listed again, or the next read from inside this one's data; later ones
        refuse it themselves. Either way it is ARCHIVE_CORRUPT."""
        if info.size < 0 or info.offset <= after:
            raise refusal(
                "ARCHIVE_CORRUPT",
                f"{self.label} could not be read at member {shown(info.name)}: its header "
                "says a negative size, which points back into the archive",
                BROKEN_HINT,
            )

    def _refuse_no_end(self, last: str | None, end: int) -> None:
        """tarfile stops without a word at a header it can't read (a bad checksum, a size
        below zero, a copy cut short, junk), so what follows the last member it gave, from
        `end`, must be a tar's end: at least one block of zeros (GNU tar accepts one), and
        nothing but zeros in the first MiB. (`end`, never where tarfile stands: it may have
        gone past the member it dropped.)"""
        stream = self._tar.fileobj
        assert stream is not None  # an open tar always has one
        stream.seek(end)
        rest = stream.read(END_READ)
        if len(rest) < BLOCK or rest.strip(b"\0"):
            after = f"member {shown(last)}" if last is not None else "its start"
            raise refusal(
                "ARCHIVE_CORRUPT",
                f"{self.label} could not be read past {after}: a tar ends in blocks of zeros, "
                "and this one stops or holds something else there",
                BROKEN_HINT,
            )

    def _source(self, member: Member) -> IO[bytes] | None:
        return self._tar.extractfile(member.entry)


def _tar_kind(info: tarfile.TarInfo) -> str:
    if info.isreg():
        return "file"
    if info.isdir():
        return "folder"
    return "link" if info.issym() or info.islnk() else "special file"


def _mismatch(label: str, member: Member, more: str) -> HandlerError:
    return refusal(
        "ARCHIVE_SIZE_MISMATCH",
        f"{label} holds {more} than the {human_size(member.size)} its header declares",
        "The archive's listing does not match its content: it is broken or made to mislead, "
        "and nothing was written. Make it again from the original files.",
    )
