"""files.pack: files and folders of a scope as one zip in a scope, in main (light: the
standard library's zip).

`names` are entries of one folder (`dir`): files, folders (packed with everything in them) or
patterns. Each member keeps its path under `dir`. A link, or a Windows junction, is never
followed: it is left out and named in a LINK_SKIPPED warning, so nothing outside what was
named gets in; so is a file, or a folder on its way, swapped for a link between the walk and
its read. Whatever pack writes, unpack accepts: the members are held to unpack's listing
(`listing`) before a file is read, and exactly the bytes that were measured are packed.
Messages name the scope's files, never what is in them.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import os
import stat
import time
import unicodedata
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import IO, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.paths import path_too_long
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.core.shell import word
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.files import (
    NAMES_FOLD_CASE,
    check_folder,
    fill_dir_template,
    own_name,
    path_in_folder,
)
from toft_files import listing
from toft_files.handlers import Locating
from toft_files.listing import RATIO
from toft_files.params import PackParams
from toft_files.reading import unreadable
from toft_files.sources import (
    bracket_note,
    close_names,
    is_link,
    named,
    patterned,
    refuse_lake,
    too_long,
)
from toft_files.writing import onto_disk

CHUNK = 2**20
NAMED = 10  # links a warning names, then how many more
CHANGED_HINT = "It changed while it was packed; pack again once nothing is writing to it."


class Pack(Handler):
    """Pack files and folders of a scope into a zip in a scope; skips links, refuses lakes.

    `toft files pack raw in a.csv 2026 --to-scope work` makes in.zip in work of in/a.csv and
    the folder in/2026, each member at its path under `dir` (`.` is the scope's top folder).
    `names` are files, folders (with everything in them) or patterns (`*.csv`, leaving out
    dotfiles and `*.part`) in `dir`. `to_name` ends in .zip, and is by default the name of
    `dir`'s last folder (or the scope's) with .zip, as it is. A link, or a special file, is
    left out and named in a LINK_SKIPPED warning; a lake is refused; an archive replaced
    (if_exists="overwrite") is never packed into itself. The zip is as strict as the files'
    scope: `allow_classification` lets it into a laxer one, once. Whatever pack writes, unpack
    accepts: before a file is read, storage tests the target (the scope, its level,
    `if_exists`) and the members are held to unpack's rules (a name Windows refuses, two that
    are one file where case does not matter, at most 10,000, `max_unpack_bytes`); a file
    deflate shrinks past 100 times is stored. The zip is made in a temp scope, then moved into
    place. `dry_run=True` lists the members and their size, and writes nothing.
    """

    name = "files.pack"
    module = "files"
    params_cls = PackParams
    safety_tier = "S1"
    history_keys = (
        "scope",
        "to_scope",
        "path",
        "member_count",
        "member_bytes",
        "bytes",
        "sha256",
        "action",
        "classification",
        "dry_run",
    )

    def on_handle(self, request: Request) -> Outcome:
        p: PackParams = request.params
        validate_names(p.names)
        folder = source_dir(p.dir)
        now = datetime.now().astimezone()
        name = _zip_name(p, folder, run_id=request.run_id, now=now)
        to_dir = fill_dir_template(p.to_dir, run_id=request.run_id, now=now)
        check_folder(to_dir, "to_dir")
        path = path_in_folder(to_dir, name)
        locator = Locating(self.context)
        answer, root = locator.where(p.scope, folder)
        refuse_lake(answer)
        level = Classification(answer["level"])
        got = gather(root, p.names, scope=p.scope, folder=folder, archive=path)
        target = {
            "scope": p.to_scope,
            "path": path,
            "if_exists": p.if_exists,
            "allow_classification": p.allow_classification,
            "classification": level,
        }
        # storage's own refusals first: a pack it refuses reads no file
        tested = self.context.dispatch("storage.write_file", dry_run=True, **target).report
        there = _identity_at(locator.where(p.to_scope, path)[1])
        files = [f for f in got.files if f.key != there]  # never the archive it replaces
        if not files:
            raise _nothing_to_pack(p.scope, folder, p.names)
        cap = self.context.config.max_unpack_bytes
        listing.packable(((f.name, f.size) for f in files), path, cap)
        call = _Call(p, folder, level)
        if p.dry_run or tested["action"] == "would_skip":  # what is there stays
            done = tested if p.dry_run else {**tested, "action": "skipped"}
            return call.outcome(done, files, list(got.skipped))
        with own_temp(self.context, request) as temp:
            staged = temp.folder / name
            with onto_disk(staged) as sink:
                swapped = build(files, sink, folder=folder)
            files = [f for f in files if f.name not in swapped]
            if not files:
                raise _nothing_to_pack(p.scope, folder, p.names)
            made = str(staged.os_path_to_read())
            done = self.context.dispatch("storage.write_file", staged=made, **target).report
        left_out = [*got.skipped, *(path_in_folder(folder, name) for name in swapped)]
        outcome = call.outcome(done, files, left_out)
        return dataclasses.replace(outcome, warnings=(*outcome.warnings, *temp.left))


HANDLERS: tuple[type[Handler], ...] = (Pack,)


@dataclass(frozen=True)
class _Call:
    """One pack: its params, the folder packed, and the zip's level."""

    params: PackParams
    folder: str
    level: Classification

    def outcome(
        self, done: Mapping[str, Any], files: Sequence[Packed], left_out: Sequence[str]
    ) -> Outcome:
        """Where the files are (`scope`) and the zip went (`to_scope`, `path` in it), its
        `members` (their paths under `dir`; none when it is skipped), their size
        (`member_bytes`), the zip's (`bytes`, `sha256`: a skip's are what is there, a dry
        run's none), `action`, and the zip's level with any override."""
        p = self.params
        packed = () if done["action"] in ("skipped", "would_skip") else files
        report: dict[str, Any] = {
            "scope": p.scope,
            "to_scope": p.to_scope,
            "path": done["rel_path"],
            "members": [f.name for f in packed],
            "member_count": len(packed),
            "member_bytes": sum(f.size for f in packed),
        }
        if "size" in done:
            report |= {"bytes": done["size"], "sha256": done["sha256"]}
        report["action"] = done["action"]
        report["classification"] = self.level
        if "classification_override" in done:
            report["classification_override"] = done["classification_override"]
        if p.dry_run:
            report["dry_run"] = True
        warnings = (_links_skipped(left_out),) if left_out else ()
        return Outcome(report=report, warnings=warnings, classification=self.level)


@dataclass(frozen=True)
class Packed:
    """A file to pack: its path, its name in the zip (its path under `dir`), its size, which
    file the walk saw there (`(st_dev, st_ino)` of its lstat) and where it really was, no
    link on the way."""

    path: ScopedPath
    name: str
    size: int
    key: tuple[int, int]
    real: ReadOnlyPath


@dataclass
class Gathered:
    """What `names` take: the files to pack in order, and the links and special files left
    out, in order too (a dict's keys)."""

    files: list[Packed] = field(default_factory=list)
    skipped: dict[str, None] = field(default_factory=dict)


def _invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


# -- the params ----------------------------------------------------------------------------


def validate_names(names: Sequence[str]) -> None:
    """`names`, each an entry of `dir`: a file, a folder or a pattern, never a path."""
    if not names:
        raise _invalid(
            "`names` names nothing to pack",
            "Name the files, folders or patterns in dir to pack, e.g. names=['a.csv', '2026'] "
            "(on the CLI: toft files pack SCOPE DIR a.csv 2026 --to-scope X).",
        )
    for place, name in enumerate(names, start=1):
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise _invalid(
                f"name {place} in `names` is no name of an entry of dir",
                "Put the folder in dir and keep each name an entry of it, e.g. dir='in/2026', "
                "names=['a.csv'].",
            )


def source_dir(raw: str) -> str:
    """`dir` as a folder inside the scope; `.` (and an empty one) is its top folder."""
    check_folder(raw, "dir")
    return "/".join(part for part in raw.replace("\\", "/").split("/") if part not in ("", "."))


def _zip_name(p: PackParams, folder: str, *, run_id: str, now: datetime) -> str:
    """The archive's name: `to_name` filled in, or by default `<dir's last folder>.zip` (the
    scope's last segment's for its top folder), as it is: a folder's name is no template."""
    if p.to_name is None:
        return (folder or p.scope).rsplit("/", 1)[-1] + ".zip"
    name = own_name(p.to_name, run_id=run_id, now=now, example="orders.zip")
    if not name.lower().endswith(".zip"):
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "ARCHIVE_FORMAT_UNSUPPORTED",
            "files pack makes zip archives only, and `to_name` does not end in .zip",
            "Name the archive with .zip, e.g. to_name='orders.zip' (files unpack reads zip and "
            "tar archives).",
        )
    return name


# -- the files -----------------------------------------------------------------------------


def gather(
    root: ScopedPath, names: Sequence[str], *, scope: str, folder: str, archive: str
) -> Gathered:
    """The files `names` take in `root` (`dir`'s folder; `folder` names it in messages, and
    `archive` the zip to be), in the order named, each folder's files in name order. An entry
    that has exactly a name given is that entry, even when the name holds a pattern's
    character (`report [1].csv`)."""
    if not root.is_dir():
        raise _no_folder(root, scope, folder)
    walk = _Walk(folder, archive)
    top = root.os_path_to_read()
    entries = list(root.iterdir())  # by name, every one
    by_name = _Names(entries)
    for name in names:
        one = by_name.get(name)
        if one is not None:
            matched = [one]
        elif patterned(name):
            matched = [e for e in entries if _taken(e.name) and fnmatch.fnmatch(e.name, name)]
        else:
            matched = []
        if not matched:
            raise _not_found(scope, folder, name, [e.name for e in entries])
        for entry in matched:
            walk.add(entry, top)
    return walk.gathered


class _Names:
    """A folder's entries by name, however its accents are written; and by name in any case
    too, where the system's file names ignore it, once no entry has the very name given."""

    def __init__(self, entries: Sequence[ScopedPath]) -> None:
        # one toft can't serve first, so it never hides one it can of the same name
        entries = sorted(entries, key=lambda e: e.note is None)
        self._exact = {unicodedata.normalize("NFC", e.name): e for e in entries}
        self._folded = {same_name_key(e.name): e for e in entries} if NAMES_FOLD_CASE else {}

    def get(self, name: str) -> ScopedPath | None:
        exact = self._exact.get(unicodedata.normalize("NFC", name))
        return exact if exact is not None else self._folded.get(same_name_key(name))


def _taken(name: str) -> bool:
    """Whether a pattern takes `name`: not a dotfile, nor a download not finished."""
    return not name.startswith(".") and not name.endswith(".part")


class _Walk:
    """The files under the entries named, links and special files left out."""

    def __init__(self, folder: str, archive: str) -> None:
        self.folder, self.archive = folder, archive
        self.gathered = Gathered()
        self.seen: set[str] = set()  # the members so far: one named twice is packed once

    def add(self, entry: ScopedPath, above: ReadOnlyPath) -> None:
        """`entry` (one of `dir`, whose real path is `above`) and everything under it, depth
        first, each folder's entries in name order. Its own stack, so no tree is too deep for
        it. It stops as soon as there is more than one zip may hold."""
        got = self.gathered
        stack = [(entry, entry.name, above)]
        while stack:
            path, name, above = stack.pop()
            label = path_in_folder(self.folder, name)
            _refuse_unservable(path, label)
            real = above / path.name
            try:
                found = os.lstat(real)
            except OSError as exc:
                if isinstance(exc, FileNotFoundError) and not path_too_long(exc, real):
                    continue  # gone since its folder was listed
                raise _unlooked(label, exc, real) from None
            if stat.S_ISREG(found.st_mode) and not is_link(found):
                if name not in self.seen:
                    self.seen.add(name)
                    if found.st_nlink > 1:
                        with _naming(label):
                            path.refuse_hard_link()
                    got.files.append(Packed(path, name, found.st_size, _identity(found), real))
                    if len(got.files) > listing.MAX_MEMBERS + 1:  # one may be the archive
                        raise listing.too_many_to_pack(self.archive)
            elif stat.S_ISDIR(found.st_mode) and not is_link(found):
                inside = _entries(path, real, label)
                if inside is None:
                    self._skip(label)
                else:
                    stack.extend((c, f"{name}/{c.name}", real) for c in reversed(inside))
            else:  # a link, a junction; or a device, a FIFO or a socket: never read
                self._skip(label)

    def _skip(self, label: str) -> None:
        self.gathered.skipped[label] = None  # each once: a name may be given twice


def _entries(folder: ScopedPath, real: ReadOnlyPath, label: str) -> list[ScopedPath] | None:
    """The entries of `folder`, by name; None when a link was put in its place since it was
    looked at (`real`: where it is when no link is on the way)."""
    try:
        if folder.os_path_to_read() != real:
            return None
        return list(folder.iterdir())
    except HandlerError as exc:
        if exc.code == "PATH_OUTSIDE_SCOPE":  # a link swapped in, leading out
            return None
        raise named(exc, label) from None
    except OSError as exc:
        raise _unlooked(label, exc, real) from None


def _unlooked(label: str, exc: OSError, real: ReadOnlyPath) -> HandlerError:
    """Why the walk can't look at `label` (`real`): PATH_TOO_LONG, or FILE_UNREADABLE with the
    readers' hints."""
    if path_too_long(exc, real):
        return too_long(label)
    return unreadable("FILE_UNREADABLE", label, exc)


@contextmanager
def _naming(label: str) -> Iterator[None]:
    """A scoped path's own refusal, which names no file, with the file it refused."""
    try:
        yield
    except HandlerError as exc:
        raise named(exc, label) from None


def _refuse_unservable(path: ScopedPath, label: str) -> None:
    """ARCHIVE_UNSAFE_NAME, as unpack would say, for an entry whose name toft can't give back
    (one Windows refuses, made on POSIX), with what to do on pack's side."""
    if path.note is not None:
        what = f"{label}: its name {path.note}"
        raise _invalid(what, listing.PACK_HINT, "ARCHIVE_UNSAFE_NAME")


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


def _identity_at(path: ScopedPath) -> tuple[int, int] | None:
    """Which file is at `path` now, a link as itself; None when nothing is."""
    try:
        return _identity(os.lstat(path.os_path_itself()))
    except (FileNotFoundError, NotADirectoryError):
        return None


def _links_skipped(labels: Sequence[str]) -> Issue:
    """LINK_SKIPPED, naming the first links and special files left out."""
    shown = ", ".join(labels[:NAMED])
    more = f" and {len(labels) - NAMED} more" if len(labels) > NAMED else ""
    count = f"{len(labels)} link{'s' if len(labels) > 1 else ''}"
    return Issue(
        "LINK_SKIPPED",
        f"skipped {count} (or special files): {shown}{more}",
        "A link is never followed: copy the file or folder it points at into place to pack it.",
    )


def _list_hint(scope: str) -> str:
    return f"toft storage search --scope {word(scope)} --name '*'"


def _nothing_to_pack(scope: str, folder: str, names: Iterable[str]) -> HandlerError:
    shown = ", ".join(path_in_folder(folder, n) for n in names)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"nothing to pack: {shown} in {scope} hold no file (links, special files and the "
        "archive itself are left out)",
        f"Name files, or folders that hold files. To list them: {_list_hint(scope)}",
    )


def _no_folder(root: ScopedPath, scope: str, folder: str) -> HandlerError:
    if root.exists():
        parent, _, leaf = folder.rpartition("/")
        return _invalid(
            f"dir {folder!r} in {scope} is a file, not a folder",
            f"Give the folder first, then the names in it: toft files pack {word(scope)} "
            f"{word(parent or '.')} {word(leaf)} --to-scope X (. is the scope's top folder).",
            "NOT_A_FOLDER",
        )
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no folder {folder} in {scope}",
        f"To list its files and folders: {_list_hint(scope)}",
    )


def _not_found(scope: str, folder: str, name: str, names: list[str]) -> HandlerError:
    near = close_names(name, names)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no file or folder {path_in_folder(folder, name)} in {scope}",
        (f"Did you mean {', '.join(f'`{n}`' for n in near)}? " if near else "")
        + bracket_note(name)
        + f"To list them: {_list_hint(scope)}",
    )


# -- the zip -------------------------------------------------------------------------------


def build(files: Sequence[Packed], sink: IO[bytes], *, folder: str) -> dict[str, None]:
    """Write `files` into `sink` as a zip, deflated, or stored where deflate shrinks a file
    past unpack's ratio rule; the names of those left out, in order, since each was swapped
    for another after the walk. A file that cannot be read is FILE_UNREADABLE with the
    readers' hints (`folder` is `dir`, to name it)."""
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as archive:
        added = ((f.name, _add(archive, f, path_in_folder(folder, f.name))) for f in files)
        return {name: None for name, packed in added if not packed}


def _add(archive: zipfile.ZipFile, item: Packed, label: str) -> bool:
    """`item` added to `archive`: exactly the `size` bytes the walk measured (and held to
    unpack's rules), FILE_CHANGED when it holds more or fewer by then. False when what is
    there now is not the regular file the walk saw: a link swapped in for it or for a folder
    on its way (its scoped path refuses one that leads out), or another file. Its entry's
    time and mode come from the open file's own stat, never from its path."""
    source = _open(item, label)
    if source is None:
        return False
    with source:
        found = os.fstat(source.fileno())
        if _identity(found) != item.key:
            return False
        info = zipfile.ZipInfo(item.name, _stamp(found.st_mtime))
        info.external_attr = (found.st_mode & 0xFFFF) << 16
        info.file_size = item.size
        info.compress_type = _method(source, item.size, label)
        _rewind(source, label)
        with archive.open(info, "w", force_zip64=item.size > zipfile.ZIP64_LIMIT) as out:
            _copy(source, out, item.size, label)
    return True


def _open(item: Packed, label: str) -> IO[bytes] | None:
    """The file open to read, through its scoped path; None when a link is on its way now, or
    a pipe is in its place (opened without waiting for its writer)."""
    try:
        if item.path.os_path_to_read() != item.real:  # a link leads somewhere else
            return None
        return item.path.open("rb")
    except HandlerError as exc:
        if exc.code in ("PATH_OUTSIDE_SCOPE", "NOT_A_FILE"):
            return None
        raise named(exc, label) from None
    except OSError as exc:
        raise unreadable("FILE_UNREADABLE", label, exc) from None


def _copy(source: IO[bytes], out: IO[bytes], size: int, label: str) -> None:
    """Exactly `size` bytes of `source` into `out`: FILE_CHANGED when it ends sooner or holds
    more, since a zip of other bytes than those measured may break unpack's rules."""
    left = size
    while left:
        chunk = _read(source, label, min(CHUNK, left))
        if not chunk:
            raise _changed(label, size)
        out.write(chunk)
        left -= len(chunk)
    if _read(source, label, 1):
        raise _changed(label, size)


def _changed(label: str, size: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_CHANGED",
        f"{label} changed while it was packed: it held {size:,} bytes when it was measured",
        CHANGED_HINT,
    )


def _stamp(mtime: float) -> tuple[int, int, int, int, int, int]:
    """A zip entry's date and time, from 1980 to 2107 (all a zip holds), as
    ZipInfo.from_file(strict_timestamps=False) makes it."""
    when = time.localtime(mtime)
    if when.tm_year < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if when.tm_year > 2107:
        return (2107, 12, 31, 23, 59, 59)
    return (when.tm_year, when.tm_mon, when.tm_mday, when.tm_hour, when.tm_min, when.tm_sec)


def _method(source: IO[bytes], size: int, label: str) -> int:
    """ZIP_STORED for a file deflate shrinks by more than RATIO, whatever its size (unpack
    calls such a member, or a zip of them, a bomb), else ZIP_DEFLATED. Measured by deflating
    it as zipfile does, and stopped once the file can no longer pass RATIO: a file that
    compresses as data does is read a few per cent of the way, one that passes RATIO whole."""
    squeeze = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
    packed = read = 0
    while read < size and (chunk := _read(source, label, min(CHUNK, size - read))):
        read += len(chunk)
        packed += len(squeeze.compress(chunk))
        if packed * RATIO >= size:
            return zipfile.ZIP_DEFLATED
    packed += len(squeeze.flush())
    return zipfile.ZIP_STORED if read > RATIO * packed else zipfile.ZIP_DEFLATED


def _rewind(source: IO[bytes], label: str) -> None:
    try:
        source.seek(0)
    except OSError as exc:
        raise unreadable("FILE_UNREADABLE", label, exc) from None


def _read(source: IO[bytes], label: str, size: int = CHUNK) -> bytes:
    try:
        return source.read(size)
    except OSError as exc:
        raise unreadable("FILE_UNREADABLE", label, exc) from None
