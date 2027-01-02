"""A zip that comes from outside toft, given to zipfile through a bound: what files.unpack and the
parcels share (light: the standard library). What a zip may hold is `archive_listing`'s to say.

zipfile reads a directory whole and makes an object of each of its entries, however many its end
record says there are. So the directory is read up to `LISTING_BYTES` (`TooMuch`), and its entries
are counted in its own bytes first (`TooMany`); and each name is the one that the zip gives, not the
one that zipfile makes of it."""

from __future__ import annotations

import stat
import struct
import sys
import tarfile
import zipfile
import zlib
from collections.abc import Iterator
from typing import IO

from toft.dispatch.archive_listing import Entry

LISTING_BYTES = 16 * 2**20  # a zip's directory: 10,000 members take about 1 MiB
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)
ZIP_ENTRY, ZIP_ENTRY_SIZE = b"PK\x01\x02", 46  # an entry of a zip's directory, names after it
UNICODE_PATH = 0x7075  # the extra field that gives a zip entry's name again, in UTF-8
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


class TooMuch(Exception):
    """The library asked for more of the archive at once than any real one needs."""


class TooMany(Exception):
    """The zip's directory lists more members than the caller takes."""


class Bounded:
    """An open file (or the stream it decompresses to) that gives the library at most `most`
    bytes at a time. zipfile reads a directory, and tarfile a long name or a pax header,
    whole, however large its header says it is; one that says more than there is reads short,
    which each library names itself."""

    def __init__(self, raw: IO[bytes], most: int) -> None:
        self._raw, self._most = raw, most

    def read(self, size: int = -1, /) -> bytes:
        data = self._raw.read(size if 0 <= size <= self._most else self._most + 1)
        if len(data) > self._most:
            raise TooMuch
        return data

    def seek(self, offset: int, whence: int = 0, /) -> int:
        return self._raw.seek(offset, whence)

    def tell(self) -> int:
        return self._raw.tell()

    def seekable(self) -> bool:
        return True


class ZipBytes(Bounded):
    """A zip's file. zipfile makes an object of every entry of the directory it reads,
    whatever number of them its end record says: they are counted in the directory's own
    bytes first, and more than `members` is `TooMany`. `listing`: bytes of its directory, at
    most."""

    def __init__(self, raw: IO[bytes], members: int, listing: int = LISTING_BYTES) -> None:
        super().__init__(raw, listing)
        self.members: int | None = members  # None once zipfile has listed them

    def read(self, size: int = -1, /) -> bytes:
        data = super().read(size)
        if self.members is not None and _entries_in(data) > self.members:
            raise TooMany
        return data


def _entries_in(directory: bytes) -> int:
    """How many entries `directory` starts with, each as long as it says."""
    count = at = 0
    while directory.startswith(ZIP_ENTRY, at) and at + ZIP_ENTRY_SIZE <= len(directory):
        name, extra, comment = struct.unpack_from("<HHH", directory, at + 28)
        at += ZIP_ENTRY_SIZE + name + extra + comment
        count += 1
    return count


def entries_of(opened: zipfile.ZipFile) -> Iterator[Entry]:
    """Every entry of a zip, in the order of its directory, as the listing takes one."""
    for info in opened.infolist():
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
