"""Zip and tar archives: what files.unpack reads, files.show lists and files.pack must be able
to unpack again (light: the standard library, and lzma only where an xz archive is opened).

**The ratio rule** a zip's member, a compressed tar, a workbook's part and a Parquet column
are held to: a small file can declare parts that unpack to gigabytes, so anything over `SMALL`
that unpacks to more than `RATIO` times its packed size is refused before it is read. Each
caller keeps its own code (WORKBOOK_UNSAFE, PARQUET_UNSAFE, and here ARCHIVE_BOMB).

**An archive comes from outside toft**, so `Archive.members` looks at every member before
anything is written, and refuses, never repairs, on the first problem:

- formats `.zip` and `TARS` (NOT_AN_ARCHIVE). A file that is not the archive its name says, or
  is cut short, is ARCHIVE_CORRUPT, as is a tar whose last member is not followed by its end (a
  block of zeros); an encrypted zip member ARCHIVE_ENCRYPTED, and one compressed in a way
  zipfile does not read ARCHIVE_FORMAT_UNSUPPORTED;
- at most `MAX_MEMBERS` members, folders counted (ARCHIVE_TOO_MANY_MEMBERS), told from a zip's
  directory before zipfile makes an object of each entry; a link, a device or a FIFO is
  ARCHIVE_UNSAFE_MEMBER, as are two members that are one file where case, or the way an accent
  is written, does not matter (`core.names.same_name_key`), and a file another member needs as
  a folder;
- a path that is absolute, names a drive, holds `..`, a backslash or an empty name is
  ARCHIVE_UNSAFE_PATH, as is one deeper or longer than any system takes (a `.` folder is
  dropped: `tar -czf x.tgz .` lists `./a.csv`); a name Windows refuses (`name_problem`)
  ARCHIVE_UNSAFE_NAME;
- declared sizes: a zip member past the ratio rule, or an archive that unpacks to more than it
  allows for the archive's own size, is ARCHIVE_BOMB; more than `FilesConfig.max_unpack_bytes`
  in all ARCHIVE_TOO_LARGE. A tar is listed a header at a time, so its listing stops, and
  nothing more is decompressed, as soon as a limit is passed; and no header may ask for more
  than `CHUNK` bytes of its own (tarfile reads a long name or a pax header whole).

`Archive.extract` then copies each member into the call's temp scope, counting its bytes: a
member that holds more or less than its header declares is ARCHIVE_SIZE_MISMATCH, and no more
than a chunk past its declared size is read. Messages name the archive and members from its
own listing (quoted, so no control character reaches a terminal), never a member's content or
a library's message.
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
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import IO, Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE, name_problem, same_name_key
from toft.core.paths import LONG_PATHS_HINT, path_too_long
from toft.core.scoped_paths import HeldFolders, ScopedPath
from toft.core.sizes import human_size
from toft_files import reading
from toft_files.reading import unreadable
from toft_files.sources import Input
from toft_files.writing import disk_full

RATIO = 100  # how many times its packed size a part may unpack to
SMALL = 2**20  # parts up to this size are never a bomb, however well they compress
MAX_MEMBERS = 10_000  # an archive's members, folders counted: what unpack takes
MAX_COUNTED = 100_000  # the members show counts; an archive of more is not listed
MAX_DEPTH = 100  # folders one inside another in a member's path
MAX_PATH_BYTES = 4_096  # a member's whole path: Linux takes no longer one
CHUNK = 2**20  # bytes copied at a time, and the most a tar's header may ask for
LISTING_BYTES = 16 * 2**20  # a zip's directory: 10,000 members take about 1 MiB
BLOCK = 512  # a tar's block: its end is at least one block of zeros
END_READ = 2**20  # what is read of a tar past its last member, to look for its end
# every name a tar goes by (files.show's too): opened by its first bytes, whatever it says
TARS = (".tar", ".tgz", ".tar.gz", ".tbz", ".tbz2", ".tar.bz2", ".txz", ".tar.xz")
FORMATS = (".zip", *TARS)
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)
ZIP_ENTRY, ZIP_ENTRY_SIZE = b"PK\x01\x02", 46  # an entry of a zip's directory, names after it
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
SHOWN = 120  # a member's name in a message, at most (in characters)
LISTED_NAME = 1_000  # and in show's list
FROM_ELSEWHERE = (
    "unpack it with your system's tool or 7-Zip, then copy the files in with toft storage "
    "copy-in SCOPE PATH"
)


def expands_too_much(size: int, packed: int) -> bool:
    """Whether `size` bytes unpacked from `packed` is past the ratio rule."""
    return size > SMALL and size > RATIO * packed


def kind_of(name: str) -> str | None:
    """`zip` or `tar` by the name's extension (any case), else None."""
    lower = name.lower()
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith(TARS):
        return "tar"
    return None


def shown(name: str) -> str:
    """A member's name for a message: quoted, its control characters escaped (a name from an
    archive could hold a terminal's escape codes), and cut at `SHOWN` characters."""
    return repr(name if len(name) <= SHOWN else name[:SHOWN] + "...")


def listed_name(name: str) -> str:
    """A member's name for a report: what is no text (a byte of a name that is not UTF-8)
    escaped, as no output can hold it, and cut at `LISTED_NAME` characters."""
    cut = name if len(name) <= LISTED_NAME else name[:LISTED_NAME] + "..."
    return cut.encode("utf-8", "backslashreplace").decode("utf-8")


def _err(
    code: str, message: str, hint: str, category: ErrorCategory = ErrorCategory.INVALID_INPUT
) -> HandlerError:
    return HandlerError(category, code, message, hint)


def not_an_archive(label: str) -> HandlerError:
    return _err(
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
    return _err(error.code, error.message, BROKEN_HINT)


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
            raise _headers_too_large(label) from None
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
        raise _err(
            "ARCHIVE_FORMAT_UNSUPPORTED",
            f"{label} is compressed with xz, and this Python was built without lzma",
            f"{NO_LZMA_HINT}{FROM_ELSEWHERE}.",
            ErrorCategory.UNSUPPORTED,
        )


@dataclass(frozen=True)
class Member:
    """A file in an archive: its name as the archive lists it, the path it unpacks to (`/`
    between folders, `.` folders dropped), its declared size, and the library's entry."""

    name: str
    path: str
    size: int
    entry: Any  # a ZipInfo or a TarInfo; None: a file pack will add


@dataclass(frozen=True)
class _Entry:
    """What the listing reads of one entry of a zip or a tar."""

    name: str
    kind: str  # file, folder, link or special file
    size: int
    packed: int | None = None  # a zip member's compressed size; a tar's members have none
    encrypted: bool = False
    method: int | None = None  # a zip member's compression, when zipfile does not read it
    entry: Any = None


class Archive(ABC):
    """An open zip or tar: its members listed and looked at, then copied out."""

    def __init__(self, label: str, size: int, members: int) -> None:
        self.label, self.size, self._most = label, size, members

    @abstractmethod
    def _entries(self) -> Iterator[_Entry]:
        """Every entry, folders and links too, in the archive's order."""

    @abstractmethod
    def _source(self, member: Member) -> IO[bytes] | None:
        """The member's content, unpacked."""

    def members(self, cap: int) -> list[Member]:
        """The files to unpack, in the archive's order, once every entry passed the listing's
        rules; folders are left out (an empty one is never made). `cap` is
        max_unpack_bytes."""
        listing = _Listing(self.label, cap, self.size, self._most)
        for entry in self._listed():
            listing.add(entry)
        return listing.files

    def files(self) -> Iterator[tuple[str, int]]:
        """Each file's name and declared size as the archive lists them, folders left out:
        files.show's look, which holds none of them to unpack's rules."""
        for count, entry in enumerate(self._listed(), start=1):
            if count > self._most:
                raise too_many(self.label, self._most)
            if entry.kind != "folder":
                yield entry.name, entry.size

    def _listed(self) -> Iterator[_Entry]:
        """`_entries`; a broken archive is ARCHIVE_CORRUPT."""
        entries = self._entries()
        while True:
            try:
                entry = next(entries, None)
            except _TooMuch:
                raise _headers_too_large(self.label) from None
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
            return _clash(
                f"{self.label}: member {shown(member.name)} and another one are the same file "
                "on this disk"
            )
        if path_too_long(exc, exc.filename if isinstance(exc.filename, str) else None):
            return _err(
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

    def _entries(self) -> Iterator[_Entry]:
        for info in self._zip.infolist():
            method = info.compress_type
            reads = method in ZIP_METHODS and (method != zipfile.ZIP_LZMA or has_lzma())
            yield _Entry(
                info.filename,
                "folder" if info.is_dir() else _mode_kind(info.external_attr >> 16),
                info.file_size,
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

    def _entries(self) -> Iterator[_Entry]:
        """A header at a time. What the tar holds so far, the member just listed included, is
        held to the ratio rule before its data is decompressed to reach the next header. (By
        iteration, never `next()`: that goes on after a header it could not read.)"""
        after, last = -1, None
        for info in self._tar:
            self._tar.members.clear()  # it keeps every header it read; each Member has its own
            self._forward(info, after)
            after, last = info.offset, info.name
            _refuse_bomb(self._tar.offset, self.size, self.label)
            yield _Entry(info.name, _tar_kind(info), info.size, entry=info)
        self._refuse_no_end(last)

    def _forward(self, info: tarfile.TarInfo, after: int) -> None:
        """A header must say a size of zero or more and start past the one before it
        (`after`). Pythons before 3.12.12 follow a negative size back (CVE-2025-8194): the
        same member listed again, or the next read from inside this one's data; later ones
        refuse it themselves. Either way it is ARCHIVE_CORRUPT."""
        if info.size < 0 or info.offset <= after:
            raise _err(
                "ARCHIVE_CORRUPT",
                f"{self.label} could not be read at member {shown(info.name)}: its header "
                "says a negative size, which points back into the archive",
                BROKEN_HINT,
            )

    def _refuse_no_end(self, last: str | None) -> None:
        """tarfile stops without a word at a header it can't read (a bad checksum, a copy cut
        short, junk), so what follows the last member must be a tar's end: at least one block
        of zeros (GNU tar accepts one), and nothing but zeros in the first MiB."""
        stream = self._tar.fileobj
        assert stream is not None  # an open tar always has one
        stream.seek(self._tar.offset)
        rest = stream.read(END_READ)
        if len(rest) < BLOCK or rest.strip(b"\0"):
            after = f"member {shown(last)}" if last is not None else "its start"
            raise _err(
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


# -- what a listing may hold ------------------------------------------------------------------

PACK_HINT = "Rename it, or leave it out of `names`; toft could not unpack an archive holding it."


def packable(files: Iterable[tuple[str, int]], label: str, cap: int) -> None:
    """What files.pack is to write into `label` (each file's name in the zip and its size)
    held to unpack's listing: the names and their paths, two that are one file where case
    does not matter, MAX_MEMBERS and `cap` (max_unpack_bytes). Whatever pack writes, unpack
    accepts. The codes are the listing's; the hints say what to do on pack's side."""
    listing = _Listing(label, cap, None, MAX_MEMBERS)
    try:
        for name, size in files:
            listing.add(_Entry(name, "file", size))
    except HandlerError as exc:
        raise HandlerError(exc.category, exc.code, exc.message, _pack_hint(exc.code)) from None


def too_many_to_pack(label: str) -> HandlerError:
    """`packable`'s refusal, for a walk that has found more files than one zip may hold."""
    exc = too_many(label, MAX_MEMBERS)
    exc.hint = _pack_hint(exc.code)
    return exc


def _pack_hint(code: str) -> str:
    if code == "ARCHIVE_TOO_MANY_MEMBERS":
        return (
            f"Pack at most {MAX_MEMBERS:,} files in one zip: name fewer, in several zips; "
            "toft could not unpack more."
        )
    if code == "ARCHIVE_TOO_LARGE":
        return (
            "Pack fewer files, in several zips, or raise the limit: "
            "toft.session(files=FilesConfig(max_unpack_bytes=N)); toft could not unpack more."
        )
    return PACK_HINT


class _Listing:
    """An archive's entries taken one at a time, and the files the rules let through."""

    def __init__(self, label: str, cap: int, size: int | None, most: int) -> None:
        self.label, self.cap, self.most = label, cap, most
        # the archive file's size, which its declared total is held to (None: not made yet)
        self.size = size
        self.count = self.total = 0
        self.files: list[Member] = []
        self._files: dict[str, str] = {}  # each file's key (`same_name_key`): its name
        self._folders: dict[str, str] = {}  # each folder's key: a file listed inside it

    def add(self, e: _Entry) -> None:
        self.count += 1
        if self.count > self.most:
            raise too_many(self.label, self.most)
        path = self._path(e)
        if e.kind == "folder":
            return
        self._readable(e)
        self._unique(e.name, path)
        self._size(e)
        self.files.append(Member(e.name, path, e.size, e.entry))

    def _path(self, e: _Entry) -> str:
        """The relative path `e` unpacks to, every segment looked at; "" for the archive's own
        top folder (`./`)."""
        folder = e.kind == "folder"
        raw = e.name.rstrip("/") if folder else e.name
        why = _unsafe(e.name, raw)
        parts = [part for part in raw.split("/") if part != "."]
        if why is None and not parts and not folder:
            why = "names no file"
        if why is not None:
            raise _err(
                "ARCHIVE_UNSAFE_PATH",
                f"{self.label}: member {shown(e.name)} {why}",
                "Unpack archives whose members have relative paths with / between names: no "
                "`..`, drive, leading / or backslash, and no empty name. Make the archive "
                "again from the folder that holds its files.",
            )
        if any(name_problem(part) is not None for part in parts):
            raise _err(
                "ARCHIVE_UNSAFE_NAME",
                f"{self.label}: member {shown(e.name)} has a name Windows refuses",
                f"Rename it in the archive (unpack never rewrites a name): {WINDOWS_NAME_RULE}; "
                "then unpack again.",
            )
        return "/".join(parts)

    def _readable(self, e: _Entry) -> None:
        """A regular file the library can read: never a link, a device or a FIFO."""
        if e.kind != "file":
            raise _err(
                "ARCHIVE_UNSAFE_MEMBER",
                f"{self.label}: member {shown(e.name)} is a {e.kind}: links and special files "
                "are never unpacked",
                "Make the archive again from regular files and folders: copy the file a link "
                "points at in its place.",
            )
        if e.encrypted:
            raise _err(
                "ARCHIVE_ENCRYPTED",
                f"{self.label}: member {shown(e.name)} is encrypted",
                "toft does not unpack encrypted archives: unpack it with your system's tool "
                "or 7-Zip, which ask for its password, then copy the files in with toft "
                "storage copy-in SCOPE PATH.",
                ErrorCategory.UNSUPPORTED,
            )
        if e.method is not None:
            raise _err(
                "ARCHIVE_FORMAT_UNSUPPORTED",
                f"{self.label}: member {shown(e.name)} is compressed with a method Python's "
                f"zipfile does not read (method {e.method})",
                f"Make the archive again with deflate (any zip tool's default), or "
                f"{FROM_ELSEWHERE}.",
                ErrorCategory.UNSUPPORTED,
            )

    def _unique(self, name: str, path: str) -> None:
        """One member per file, where case does not matter too, and no file where another
        member needs a folder."""
        key = same_name_key(path)
        other = self._files.get(key)
        if other is not None:
            if other == name:
                said = f"lists {shown(name)} twice"
            elif other.casefold() == name.casefold():
                said = (
                    f"has {shown(other)} and {shown(name)}, one file where case does not "
                    "matter (Windows, macOS)"
                )
            else:
                said = (
                    f"has {shown(other)} and {shown(name)}, one file where an accent written "
                    "two ways is one name (macOS)"
                )
            raise _clash(f"{self.label} {said}")
        inside = self._folders.get(key)
        if inside is not None:
            raise _clash(
                f"{self.label} has {shown(name)}, and {shown(inside)} needs it as a folder"
            )
        parts = key.split("/")
        for end in range(1, len(parts)):
            folder = "/".join(parts[:end])
            if folder in self._files:
                raise _clash(
                    f"{self.label} has {shown(self._files[folder])}, and {shown(name)} needs "
                    "it as a folder"
                )
            self._folders.setdefault(folder, name)
        self._files[key] = name

    def _size(self, e: _Entry) -> None:
        if e.packed is not None:
            _refuse_bomb(e.size, e.packed, f"{self.label}: member {shown(e.name)}")
        self.total += e.size
        if self.size is not None:
            _refuse_bomb(self.total, self.size, self.label)
        if self.total > self.cap:
            raise _err(
                "ARCHIVE_TOO_LARGE",
                f"{self.label} unpacks to more than FilesConfig max_unpack_bytes allows "
                f"({human_size(self.cap)})",
                "Unpack a smaller archive, or raise the limit: "
                "toft.session(files=FilesConfig(max_unpack_bytes=N)).",
            )


def _unsafe(name: str, raw: str) -> str | None:
    """Why a member's path leads out of its folder, names no file in it, or is longer than any
    system takes; None if not. `raw` is the name without a folder's trailing /."""
    if "\\" in name:
        return "holds a backslash, which Windows reads as a folder"
    if name.startswith("/"):
        return "is an absolute path"
    if PureWindowsPath(name).drive:
        return "names a drive"
    parts = raw.split("/")
    if ".." in parts:
        return "leads out of its folder (`..`)"
    if "" in parts:
        return "has an empty name in its path"
    if len(name.encode("utf-8", "surrogatepass")) > MAX_PATH_BYTES:
        return f"is longer than {MAX_PATH_BYTES:,} bytes"
    if len(parts) > MAX_DEPTH + 1:
        return f"is more than {MAX_DEPTH} folders deep"
    return None


def too_many(label: str, most: int) -> HandlerError:
    return _err(
        "ARCHIVE_TOO_MANY_MEMBERS",
        f"{label} holds more than {most:,} members",
        f"Split it into archives of at most {MAX_MEMBERS:,} members, or {FROM_ELSEWHERE}.",
    )


def _clash(message: str) -> HandlerError:
    return _err(
        "ARCHIVE_UNSAFE_MEMBER", message, "Rename one of them in the archive, then unpack again."
    )


BOMB_HINT = (
    "It expands far more than real data does, as a zip bomb does: nothing was unpacked. "
    "Look at where the archive came from."
)


def _refuse_bomb(size: int, packed: int, what: str) -> None:
    """ARCHIVE_BOMB for `what`, which unpacks to `size` from `packed` past the ratio rule."""
    if expands_too_much(size, packed):
        raise _err(
            "ARCHIVE_BOMB",
            f"{what} unpacks to {human_size(size)} from {human_size(packed)}, more than "
            f"{RATIO} times",
            BOMB_HINT,
        )


def _headers_too_large(label: str) -> HandlerError:
    return _err(
        "ARCHIVE_BOMB",
        f"{label}: its listing alone is larger than any real archive's",
        BOMB_HINT,
    )


def _mismatch(label: str, member: Member, more: str) -> HandlerError:
    return _err(
        "ARCHIVE_SIZE_MISMATCH",
        f"{label} holds {more} than the {human_size(member.size)} its header declares",
        "The archive's listing does not match its content: it is broken or made to mislead, "
        "and nothing was written. Make it again from the original files.",
    )
