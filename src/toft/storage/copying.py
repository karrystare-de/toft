"""storage.copy_in: a file or folder copied into a scope from outside (an `OutsidePath`) or
from another scope (`SCOPE:PATH`), or moved in from outside (`mode="move"`).

A copy streams every file into a staging folder (a temp scope of the session, made for
storage), checks it, then puts it in place through the target's `ScopedPath`: one rename for
a new file or folder, or a merge with backups, put back as it was if it fails. It never makes
a link: a link inside a copied folder that leads to a file in it is copied as that file, any
other is left out (`skipped_links`).

A move is a rename on one disk; across disks it is a copy whose SHA-256, size and change time
are checked before the original goes; an original that was saved shortly before is read once more,
as its time can't tell a second save (`toft.core.paths.seen`). Before its first byte, a copy over
`StorageConfig.copy_warn_bytes` asks in a terminal."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import re
import shutil
import stat
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal

from toft.contracts import Issue, Status
from toft.core.classification import DEFAULT_LEVEL, Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.params import Params
from toft.core.paths import (
    OTHER_CLOCK_S,
    Seen,
    held_open,
    home_hidden,
    one_wait,
    seen,
    shown_home,
    when_let_go,
)
from toft.core.scoped_paths import Outside, OutsidePath, ScopedPath, scope_path, unservable
from toft.core.sizes import Progress, human_size
from toft.core.tenant import TenantContext
from toft.core.terminal import ask, interactive
from toft.dispatch import IF_EXISTS_FIELD, HandlerContext, IfExists, Outcome, Request
from toft.dispatch.files import onto_disk
from toft.storage import temp
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.configs import StorageConfig
from toft.storage.context import is_own
from toft.storage.reading import SKIP_DIRS
from toft.storage.scopes import (
    Requester,
    busy_error,
    file_not_found,
    find_scope,
    refuse_temp,
    scoped,
    temp_managed,
    validate_scope_name,
)
from toft.storage.writing import (
    CHUNK,
    NAME_HINT,
    Target,
    above,
    check_names,
    exists_error,
    kept_by_its_mark,
    level_check,
    make_folders_for,
    moved_in,
    read_only_error,
    refuse_file_on_the_way,
    refuse_scope_folder,
    sha256_of,
    target_in,
    too_long,
    undo_folders_made,
    write_action,
    written,
)

type Guarded = OutsidePath | ScopedPath
Mode = Literal["copy", "move"]

OTHER_KIND = "another kind (a link, or a file where the source has a folder)"
MOVE_BUSY_HINT = (
    "Close the program using it, or copy instead (the default mode): toft storage copy-in "
    "SCOPE SOURCE."
)


@dataclass(frozen=True, kw_only=True)
class CopyInParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    source: OutsidePath = field(
        metadata={
            "help": "An outside file or folder, or SCOPE:PATH for one in a scope "
            "(e.g. raw:2026/a.csv).",
            "positional": True,
            "outside": Outside(folder=True, write=True, scope_paths=True),
        }
    )
    path: str | None = field(
        default=None,
        metadata={
            "help": "Where in the scope (default: the source's own name), e.g. in/a.csv. One that "
            "ends in / is the folder to put it in, under its own name: in/.",
            "complete": "scope_path",
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Copy data up to this classification into a laxer scope, once."},
    )
    if_exists: IfExists = field(
        default="fail",
        metadata={
            **IF_EXISTS_FIELD,
            "help": IF_EXISTS_FIELD["help"].rstrip(".")
            + "; a folder is merged with overwrite, and keeps its files with skip.",
        },
    )
    mode: Mode = field(
        default="copy",
        metadata={
            "help": "copy (the default; the original stays) or move (from outside only: a "
            "rename on one disk, a verified copy then a delete across disks).",
            "asks_first": {"move": "What you copy in is no longer where it was afterwards."},
        },
    )
    confirm: bool = field(
        default=False,
        metadata={"help": "Copy without asking, however large (a terminal asks above 1 GiB)."},
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Test everything a copy would (the names, the scope, the level, the size) "
            "and report the files, bytes and size; copy nothing."
        },
    )


# -- the source ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """What is copied: its root, through its guard; how it was given; its level; whether it
    is outside toft; whether it is a folder; and the name a copy takes by default."""

    root: Guarded
    label: str
    level: Classification
    outside: bool
    folder: bool
    name: str


def source_of(cat: StorageCatalog | None, tenant: TenantContext, given: OutsidePath) -> Source:
    """The source: `SCOPE:PATH` (`scope_path`, which the Dispatcher leaves unbound) read in
    any scope, at its level (SCOPE_NOT_FOUND, with the closest name, for a scope there is
    not), else the outside path the Dispatcher checked (`internal`). FILE_NOT_FOUND when
    nothing is there, NOT_A_FILE for a pipe or a device."""
    in_scope = scope_path(given.given)
    label = home_hidden(given.given)  # as it was given, with no user's name
    row = None
    if in_scope is not None:
        row = find_scope(cat, in_scope[0])
        refuse_temp(row, "copying from")
        root: Guarded = scoped(tenant, row, in_scope[1], writable=False)
        level = Classification(row.classification or DEFAULT_LEVEL)
        name = root.name or row.name.rpartition("/")[2]
    else:
        root, level, name = given, DEFAULT_LEVEL, given.name
    try:
        found = os.stat(root.os_path_to_read())
    except OSError as exc:
        if not _is_nowhere(exc):
            raise source_error(exc, label) or exc from exc
        if row is not None and root.name:
            raise file_not_found(root.parent.os_path_to_read(), root.name, row.name) from None
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FILE_NOT_FOUND",
            f"no file or folder {label}",
            _PATTERN_HINT
            if set(name) & set("*?")
            else "Give an outside file or folder, or SCOPE:PATH for one in a scope "
            "(e.g. raw:2026/a.csv).",
        ) from None
    if not (stat.S_ISDIR(found.st_mode) or stat.S_ISREG(found.st_mode)):
        raise not_a_file(label)
    return Source(root, label, level, row is None, stat.S_ISDIR(found.st_mode), name)


_PATTERN_HINT = (
    "Windows' terminals don't expand a pattern: give the folder, or one file at a time."
    if sys.platform == "win32"
    else "No file matches the pattern. Give the folder, or one file at a time."
)


def _is_nowhere(exc: OSError) -> bool:
    """Whether nothing is there, or nothing can be: a pattern, or a sign or a length that no name
    has, for which Windows has other words."""
    return exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.EINVAL, errno.ENAMETOOLONG)


def not_a_file(label: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_FILE",
        f"{label} is not a regular file or folder (a pipe or a device?)",
        "Copy a regular file or a folder.",
    )


def source_error(exc: OSError, label: str) -> HandlerError | None:
    """What an error opening or reading the source file `label` means: another program holds
    it open (RESOURCE_BUSY; Excel holds a CSV it shows), or the user may not read it
    (SOURCE_NOT_READABLE); None for anything else."""
    if held_open(exc):
        return busy_error(exc, label)
    if isinstance(exc, PermissionError):
        return HandlerError(
            ErrorCategory.PERMISSION,
            "SOURCE_NOT_READABLE",
            f"{label} can't be read: no permission to read it",
            "Make the file readable to you, then run it again.",
        )
    return None


# -- what a source holds ---------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """A file to copy: its path under the source's root (`/` between names), the file
    through the source's guard, and its size when it was listed. A source is one of two
    kinds: a folder, an entry per file under it; or a file, one entry at the root itself
    (`rel` ""). So the entry's copy is `staged / rel` and its place `dest / rel`, either way."""

    rel: str
    path: Guarded
    size: int


type Stamp = Seen | None  # what a file was when it was looked at; None once it is gone


@dataclass
class Listing:
    """What a copy takes: its files; for a move every folder under the source too (it keeps
    empty ones) and, once a move begins, each file's stamp, which its original must still
    match before it goes; and the links a copy left out."""

    files: list[Entry] = field(default_factory=list)
    folders: list[str] = field(default_factory=list)
    stamps: dict[str, Stamp] = field(default_factory=dict)
    skipped_links: list[str] = field(default_factory=list)
    repositories: list[str] = field(default_factory=list)  # the folders whose .git stays out
    theirs: bool = False  # a file another user owns: a move copies it, never renames it


def listing(src: Source, rel: str, *, move: bool) -> Listing:
    """Every file the copy takes, and for a move every folder too. A copy leaves out SKIP_DIRS
    and copies a link that leads to a file inside the source as that file; a move takes
    everything and refuses any link (MOVE_SOURCE_HAS_LINKS). Every name is tested as a write
    of it under `rel` would be, from the folder's own listing, and one toft can't spell as
    listed (`unservable`: written decomposed, or `a:b`) is INVALID_NAME too, so each entry is
    opened by the name listed."""
    out = Listing()
    if not src.folder:
        real = src.root.os_path_to_read()
        found = os.stat(real)
        out.files.append(Entry("", src.root, found.st_size))
        out.theirs = another_users(real, found)
        return out
    _walk(src, src.root, "", rel, out, move)
    return out


def _walk(src: Source, folder: Guarded, here: str, rel: str, out: Listing, move: bool) -> None:
    try:
        with os.scandir(folder.os_path_to_read()) as found:
            entries = sorted(found, key=lambda e: e.name)
    except PermissionError as exc:
        if move:
            raise _unreadable(src.label, here) from exc
        raise source_error(exc, _named(src.label, here)) or exc from exc
    for entry in entries:
        inner = f"{here}/{entry.name}" if here else entry.name
        # a name toft would spell otherwise (decomposed) would copy its twin, or nothing
        if (why := unservable(entry.name)) is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_NAME",
                f"{rel}/{inner}: a name in the source {why}",
                NAME_HINT,
            )
        if entry.is_symlink() or entry.is_junction():
            if move:
                raise _links_in(src.label)
            _link(folder / entry.name, inner, out)
        elif entry.is_dir(follow_symlinks=False):
            if not move and entry.name in SKIP_DIRS:
                out.repositories += [here] if entry.name == ".git" else []
                continue
            out.folders.append(inner)
            _walk(src, folder / entry.name, inner, rel, out, move)
        elif entry.is_file(follow_symlinks=False):
            path = folder / entry.name
            path.os_path_to_read()  # a file another name shares is HARD_LINKED_FILE now
            found = entry.stat(follow_symlinks=False)
            out.files.append(Entry(inner, path, found.st_size))
            out.theirs = out.theirs or another_users(entry.path, found)
        else:
            raise not_a_file(_named(src.label, inner))


def owner(path: os.PathLike[str] | str, found: os.stat_result) -> int:
    """The user who owns the file at `path`, as `found` says (a seam: a test can't make
    another user's file without root, so it fakes this)."""
    return found.st_uid


def another_users(path: os.PathLike[str] | str, found: os.stat_result) -> bool:
    """Whether another user owns the file at `path` (POSIX only): a rename keeps its owner,
    who could change it inside TOFT_HOME later, so a move copies it instead."""
    return hasattr(os, "getuid") and owner(path, found) != os.getuid()


def _link(path: Guarded, inner: str, out: Listing) -> None:
    """A link in a copied folder: copied as the file it leads to when that stays inside the
    source, else left out."""
    try:
        found = os.stat(path.os_path_to_read())
    except (HandlerError, OSError):  # it leads out, nowhere, or to a hard-linked file
        out.skipped_links.append(inner)
        return
    if stat.S_ISREG(found.st_mode):
        out.files.append(Entry(inner, path, found.st_size))
    else:
        out.skipped_links.append(inner)


def _named(label: str, inner: str) -> str:
    """A file of the source as messages name it: the source, or `PATH (in SOURCE)`."""
    return f"{inner} (in {label})" if inner else label


def _unreadable(label: str, inner: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "MOVE_NOT_PERMITTED",
        f"{label} can't be moved: no permission to read the folder "
        + (inner if inner else "itself"),
        f"Nothing was moved. Make the folder {_named(label, inner)} readable to you, then move "
        "it again; or move it as a user who can read it.",
    )


def _links_in(label: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "MOVE_SOURCE_HAS_LINKS",
        f"{label} is a link or a junction, or a folder holding one; a move never takes a link",
        "Copy it instead (the default mode): toft storage copy-in SCOPE SOURCE; a link is "
        "copied as the file it leads to, or left out.",
    )


# -- the target ------------------------------------------------------------------------------


def dest_of(
    cat: StorageCatalog | None,
    tenant: TenantContext,
    scope: str,
    rel: str,
    who: Requester,
    session: str,
) -> Target:
    """The gate: a temp scope takes a copy from the module it was made for, in its session
    (`planner.stage`); any other scope as `write_file` takes a write (`target_in`)."""
    row = find_scope(cat, validate_scope_name(scope), who.reserved)
    if row.kind != "temp":
        where = target_in(tenant, row, rel, who, "copying")
    else:
        held = cat.temp(row.name) if cat is not None else None
        if held is None or who.caller is None:
            raise temp_managed(row.name, "copying into")
        temp.check_use(held, who.caller, session)
        try:
            where = Target(row, *temp.scoped(tenant, held, rel, writable=True))
        except OSError as exc:
            raise too_long(exc, rel) or exc from exc
    refuse_scope_folder(where, "--path inputs/data")
    return where


def check_existing(dest: Target, src: Source, if_exists: IfExists) -> None:
    """Refuse what is at `dest` unless `if_exists` says what to do with it (`overwrite`
    replaces a file and merges a folder, `skip` keeps what is there); a link, or a file where
    a folder goes (or the other way), is always refused, and so is a file that `write_action`
    leaves alone."""
    path = dest.path
    other_kind = path.is_link() or path.is_dir() != src.folder
    if if_exists != "fail" and not other_kind:
        if not src.folder:
            write_action(path, if_exists)
        return
    into = path.is_dir() and not path.is_link()
    raise exists_error(path, OTHER_KIND if other_kind else None, into=into)


def check_merge(dest: ScopedPath, files: list[Entry]) -> None:
    """FILE_EXISTS, before anyone is asked, when merging into `dest` would put a file where a
    folder or a link is, or a folder where a file or a link is. FILE_READ_ONLY when it would
    replace files that are `kept_by_its_mark`, but for a context package's: toft marks those."""
    seen: set[str] = set()
    marked: list[ScopedPath] = []
    for entry in files:
        names = entry.rel.split("/")
        for depth in range(1, len(names)):
            up = "/".join(names[:depth])
            if up in seen:
                continue
            seen.add(up)
            folder = dest / up
            if folder.lexists() and (folder.is_link() or not folder.is_dir()):
                raise _in_the_way(up, dest, "a file or a link", "a folder")
        target = dest / entry.rel
        if not target.lexists():
            continue
        if target.is_link() or target.is_dir():
            raise _in_the_way(entry.rel, dest, "a folder or a link", "a file")
        with contextlib.suppress(FileNotFoundError):  # it goes just now
            found = os.lstat(target.os_path_itself())
            if kept_by_its_mark(found) and not is_own(target):
                marked.append(target)
    if marked:
        raise read_only_error(marked, one_of_many=True)


def _in_the_way(rel: str, dest: ScopedPath, what: str, has: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        f"{rel} is {what} in {dest.relative}, where the source has {has}",
        "Move it away, or copy to another --path.",
    )


# -- limits and the prompt -------------------------------------------------------------------


def too_large(label: str, total: int | None, max_bytes: int, *, folder: bool) -> HandlerError:
    """COPY_TOO_LARGE: `label` holds `total` bytes, or grew past `max_bytes` while it was
    copied (`total` None). Sizes are rounded (2.0 KiB) unless the two would read the same:
    then both are in bytes."""
    limit, held = human_size(max_bytes), None if total is None else human_size(total)
    if held == limit:
        limit, held = f"{max_bytes:,} B", f"{total:,} B"
    if held is None:
        message = f"{label} grew past the {limit} copy limit while it was copied"
    else:
        message = f"{label} holds {held}, over the {limit} copy limit"
    session = "toft.init(storage=StorageConfig(max_copy_bytes=N))"
    hint = (
        f"Copy a smaller folder, or raise StorageConfig.max_copy_bytes ({session})."
        if folder
        else f"Raise StorageConfig.max_copy_bytes ({limit} now) above the file's size: {session}."
    )
    return HandlerError(ErrorCategory.RESOURCE, "COPY_TOO_LARGE", message, hint)


def asks(total: int, config: StorageConfig, confirm: bool) -> bool:
    return not confirm and total > config.copy_warn_bytes and interactive()


def ask_first(question: str, child: bool) -> None:
    """Ask before a large copy, once every check has passed and before its first byte. A
    child call (a run staging its input) has no --confirm of its own to name."""
    if ask(f"{question}? [y/N] ").strip().lower() in ("y", "yes"):
        return
    raise HandlerError(
        ErrorCategory.PERMISSION,
        "COPY_NOT_CONFIRMED",
        "the copy was not confirmed",
        "Nothing was copied. "
        + (
            "Copy it in first with toft storage copy-in SCOPE PATH --confirm, then read it "
            "from the scope."
            if child
            else "Run it again with --confirm (confirm=True), or --dry-run to see the size first."
        ),
    )


# -- copying ---------------------------------------------------------------------------------


class Copier:
    """Copies files within a byte budget, counting what is read (a file may grow meanwhile);
    for a move it hashes what it reads, so the copy can be checked against it."""

    def __init__(
        self, src: Source, max_bytes: int, *, hashing: bool, progress: Progress | None
    ) -> None:
        self.src, self.max_bytes, self.left = src, max_bytes, max_bytes
        self.digests: dict[str, str] = {}
        self.hashing, self.progress = hashing, progress

    @property
    def copied(self) -> int:
        return self.max_bytes - self.left

    @contextlib.contextmanager
    def reading(self, entry: Entry) -> Iterator[None]:
        try:
            yield
        except OSError as exc:
            raise source_error(exc, _named(self.src.label, entry.rel)) or exc from exc

    def __call__(self, entry: Entry, staged: ScopedPath) -> None:
        digest = hashlib.sha256() if self.hashing else None
        with self.reading(entry):
            source = entry.path.open("rb")
        with source, onto_disk(staged, _named(self.src.label, entry.rel)) as out:
            while True:
                with self.reading(entry):
                    chunk = source.read(CHUNK)
                if not chunk:
                    break
                self.left -= len(chunk)
                if self.left < 0:
                    raise too_large(self.src.label, None, self.max_bytes, folder=self.src.folder)
                if digest is not None:
                    digest.update(chunk)
                out.write(chunk)
                if self.progress is not None:
                    self.progress.add(len(chunk))
        if digest is not None:
            self.digests[entry.rel] = digest.hexdigest()


@contextlib.contextmanager
def staging(context: HandlerContext, label: str) -> Iterator[ScopedPath]:
    """A temp scope of the session for the copy, made for storage: the sweep removes it if the
    process dies. Discarded at the end, unless a merge could not be put back: then it holds
    the originals, and the error names it."""
    session = context.dispatcher.session_id
    # Linux takes any bytes as a name: what is no text there is written out
    purpose = f"copy_in of {label}".encode("utf-8", "backslashreplace").decode()
    made = context.dispatch("storage.temp_create", purpose=purpose, session=session)
    keep = False
    try:
        yield made.value
    except HandlerError as exc:
        keep = exc.code == "COPY_ROLLBACK_INCOMPLETE"
        raise
    finally:
        if not keep:
            context.dispatch("storage.temp_discard", scope=made.report["scope"], check=False)


def stage(work: ScopedPath, taken: Listing, copier: Copier) -> ScopedPath:
    """Copy every file (and make every folder: a move keeps empty ones) under `work`, then
    test that it holds exactly what was copied. The staged copy: a file, or a folder."""
    staged = work / "s"
    for name in taken.folders:
        (staged / name).mkdir(parents=True, exist_ok=True)
    for entry in taken.files:
        (staged / entry.rel).parent.mkdir(parents=True, exist_ok=True)
        copier(entry, staged / entry.rel)
    held = sum(os.stat((staged / e.rel).os_path_to_read()).st_size for e in taken.files)
    if held != copier.copied:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "COPY_STAGING_LOST",
            "the staged copy changed during the copy; nothing was copied into the scope",
            "Run the copy again, and leave the session's temp scopes alone while a copy runs.",
        )
    return staged


def merge(
    staged: ScopedPath, backup: ScopedPath, dest: ScopedPath, files: list[Entry], skip: bool
) -> list[Entry]:
    """Merge the staged folder into the folder `dest`: each file it replaces is kept in `backup`
    first, and if a step fails every replaced file goes back and every added one goes, so the
    folder is never half-merged. At every moment it has the old file or the new one (`_over`), as
    toft may be ended at any. With `skip`, a file that is there by now stays: those are
    returned."""
    late: list[Entry] = []
    done: list[_Put] = []
    made: list[list[ScopedPath]] = []
    try:
        for entry in files:
            target, new = dest / entry.rel, staged / entry.rel
            if skip and target.lexists():  # come since the copy was planned
                late.append(entry)
                continue
            check_merge(dest, [entry])  # checked before the copy, and again: it may change
            made.append(make_folders_for(target))
            saved = backup / entry.rel if target.lexists() else None
            mode = 0 if saved is None else os.lstat(target.os_path_itself()).st_mode
            put = _Put(target, new, saved, mode)
            done.append(put)
            try:
                if saved is None:
                    _replace(target, new)
                else:
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    when_let_go(partial(_over, put, saved))
            except OSError as exc:
                raise busy_error(exc, target.relative) or exc from exc
    except BaseException:
        unbroken(_put_back)(done, backup, dest)
        for folders in reversed(made):
            undo_folders_made(folders)
        raise
    return late


@dataclass(frozen=True)
class _Put:
    """A file that a merge puts at `target`: `staged`, over one of `mode`, kept as `saved`."""

    target: ScopedPath
    staged: ScopedPath
    saved: ScopedPath | None
    mode: int

    @property
    def is_in(self) -> bool:
        """Whether it is there. The staged one goes in that same step, so this holds whatever ended
        the merge, and whenever."""
        return not self.staged.lexists()


def _replace(into: ScopedPath, source: ScopedPath) -> None:
    into.replace_from(source.os_path_to_write(), read_only_too=True)


def _over(put: _Put, saved: ScopedPath) -> None:
    """Put a staged file in the place of the old one in one step, and keep that one as `saved`: by
    a second name, or by a copy where the disk makes none. Toft reads no file that has two names.
    So this waits for nobody: it is refused before the old file gets its second name, or takes that
    away again, and whoever calls it waits between two tries."""
    old, kept = put.target.os_path_itself(), saved.os_path_itself()
    with one_wait(0):
        for name in (old, put.staged.os_path_itself()):
            os.replace(name, name)  # nothing moves: Windows says whether it could
        try:
            os.link(old, kept)
        except OSError:
            with put.target.open("rb") as file, saved.open("wb") as out:  # there whole, or not
                shutil.copyfileobj(file, out, CHUNK)
            shutil.copystat(old, kept)
        try:
            _replace(put.target, put.staged)
        except OSError:
            if not put.is_in:
                saved.unlink(missing_ok=True, read_only_too=True)
            raise


def _put_back(done: list[_Put], backup: ScopedPath, dest: ScopedPath) -> None:
    """Undo a partial merge: every replaced file back, every added one gone. It keeps going
    past failures; a file that can't go back leaves the backup, which the error names."""
    failed = []
    for put in reversed(done):
        try:
            if not put.is_in:  # the old one is where it was, maybe by a second name too
                if put.saved is not None:
                    put.saved.unlink(missing_ok=True, read_only_too=True)
            elif put.saved is None:
                put.target.unlink(missing_ok=True)
            else:  # it may have had names of its own: no reason to refuse it here
                put.target.replace_from(put.saved.os_path_itself(), read_only_too=True)
                at = put.target.os_path_itself()
                if os.lstat(at).st_mode != put.mode:  # a disk had it made writable to replace it
                    os.chmod(at, stat.S_IMODE(put.mode))
        except (OSError, HandlerError):
            failed.append(put.target.relative)
    if failed:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "COPY_ROLLBACK_INCOMPLETE",
            f"the copy failed and {len(failed)} file(s) could not be put back into "
            f"{dest.scope}:{dest.relative}",
            f"The originals are in {backup.os_path_to_read()}, at the same paths: move them "
            "back by hand before this session ends (its temp scopes go then).",
        )


# -- moving ----------------------------------------------------------------------------------


def check_move(src: Source, dest_row: ScopeRow, if_exists: IfExists) -> None:
    """A move takes only an outside source (a scope's files leave through the trash), never
    into a temp scope (discarded with its call), never a link, and a folder only to a free
    name."""
    if not src.outside:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MOVE_NEEDS_OUTSIDE_SOURCE",
            f"{src.label} is in a scope; only a file or folder from outside can be moved in",
            "Copy it, then trash the original: toft storage copy-in SCOPE SRC_SCOPE:PATH, then "
            "toft storage trash SRC_SCOPE PATH.",
        )
    if dest_row.kind == "temp":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MOVE_INTO_TEMP",
            f"{dest_row.name} is a temp scope: what is moved into it goes with its call",
            "Move into a folder, project or lake scope instead; a temp scope is discarded "
            "with its call.",
        )
    if src.root.is_link():
        raise _links_in(src.label)
    if src.folder and if_exists != "fail":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"a folder is moved only to a free name, not with if_exists={if_exists}",
            "Move into a new folder with --path, or copy (the default mode) to merge or skip.",
        )


def rename(source: Guarded, dest: ScopedPath) -> None:
    """The move's rename (a seam: tests make it fail as it does across disks)."""
    dest.replace_from(source.os_path_to_write())


def renamed(src: Source, dest: ScopedPath) -> bool:
    """Move the source to `dest` by a rename: True when done, False across disks (EXDEV),
    where only a copy moves it. A file another program holds open is RESOURCE_BUSY, a rename
    refused MOVE_NOT_PERMITTED: no copy falls back, as the delete would fail too."""
    made = make_folders_for(dest)
    try:
        rename(src.root, dest)
    except OSError as exc:
        undo_folders_made(made)
        if exc.errno == errno.EXDEV:
            return False
        if held_open(exc):
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "RESOURCE_BUSY",
                f"{src.label} is open in another program",
                MOVE_BUSY_HINT,
            ) from exc
        if isinstance(exc, PermissionError):  # a read-only folder, or another user's
            why, hint = "no permission to change it", ""
            if src.folder and sys.platform == "win32":  # which says the same of an open file in it
                why = f"a program has a file in it open, or there is {why}"
                hint = "Close any program that has a file in it open, then run it again. Else: "
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "MOVE_NOT_PERMITTED",
                f"{src.label} can't be taken out of its folder: {why}",
                f"{hint}Copy it instead (the default mode): toft storage copy-in SCOPE SOURCE; or "
                "move it as a user who may change that folder.",
            ) from exc
        raise
    return True


def same_disk(src: Source, dest: ScopedPath) -> bool:
    """Whether a rename can take the source to `dest`: `dest`'s nearest existing folder
    decides, as `dest` may not exist yet."""
    here, _ = above(dest)
    return os.stat(src.root.os_path_to_read()).st_dev == os.stat(here.os_path_to_read()).st_dev


def write_bits_cleared(dest: ScopedPath, where: str) -> tuple[Issue, ...]:
    """On POSIX, clear the group and other write bits a rename keeps, so only the owner edits
    what is now in a scope. A failure only warns: the original name is gone by now."""
    if os.name != "posix":
        return ()
    try:
        root = dest.os_path_to_write()
        for path in [root, *(root.rglob("*") if root.is_dir() else ())]:
            found = os.lstat(path)
            if not stat.S_ISLNK(found.st_mode) and found.st_mode & 0o022:
                os.chmod(path, stat.S_IMODE(found.st_mode) & ~0o022)
    except OSError:
        return (
            Issue(
                "MODE_NOT_CHANGED",
                f"{where} moved in, but its group and other write permission stayed",
                f"Clear them yourself: chmod {'-R ' if dest.is_dir() else ''}go-w "
                f"{dest.os_path_to_read()}",
                ErrorCategory.PERMISSION,
            ),
        )
    return ()


def stamp(path: Guarded) -> Stamp:
    """What a file is now; None once it is gone. It may be a server's, whose clock may be slow."""
    try:
        return seen(partial(os.stat, path.os_path_to_read()), rests_s=OTHER_CLOCK_S)
    except FileNotFoundError:
        return None


def written_to(before: Stamp, now: Stamp) -> bool:
    """Whether the size or the change time says so, or that it is gone."""
    return before is None or now is None or before.moved(now)


def changed(label: str, *, folder: bool = False) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SOURCE_CHANGED",
        f"{label} changed while it was copied, so the copy was removed",
        (
            "Something added or changed a file in the folder while it was copied; "
            if folder
            else "Something wrote to the file while it was copied; "
        )
        + "move it again when it is finished. The original is untouched.",
    )


def check_copy(copy: ScopedPath, digest: str, entry: Entry, before: Stamp, label: str) -> None:
    """Before an original goes: its copy, read again, holds the bytes read from it, and the
    original is as it was before the copy began, as far as its size and change time say."""
    if sha256_of(copy) != digest:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "MOVE_VERIFY_FAILED",
            f"the copy of {label} does not match what was read from it, so it was removed",
            "The original is untouched; try again, or copy instead (the default mode).",
        )
    if written_to(before, stamp(entry.path)):
        raise changed(label)


def as_copied(entry: Entry, before: Stamp, digest: str) -> bool:
    """Whether an original is what was copied (`digest`), so that it may go. Two saves within a
    tick of a disk's clock leave one time: a file that was saved shortly before the copy began is
    read once more."""
    now = stamp(entry.path)
    if written_to(before, now):
        return False
    if before.surely(now):
        return True
    return sha256_of(entry.path) == digest and not written_to(now, stamp(entry.path))


def delete_original(path: Guarded) -> None:
    """Delete one file of a moved original (a seam: tests make it fail)."""
    path.unlink()


def delete_moved(
    src: Source, taken: Listing, digests: Mapping[str, str], where: str
) -> tuple[Issue | None, str | None]:
    """Delete a moved original once its verified copy is in place: each file still as it was
    copied (`as_copied`, just before it goes), then the emptied folders. What changed, or can't
    go, stays as it is: ORIGINAL_KEPT, and where it is (home as `~`)."""
    files = taken.files
    left, kept_changed = 0, []
    for entry in files:
        try:
            if not as_copied(entry, taken.stamps[entry.rel], digests[entry.rel]):
                kept_changed.append(entry.rel or "it")
                continue
            delete_original(entry.path)
        except (OSError, HandlerError):
            left += 1
    for name in sorted(taken.folders, key=lambda f: f.count("/"), reverse=True):
        with contextlib.suppress(OSError, HandlerError):
            (src.root / name).rmdir()
    if src.folder:  # the moved folder itself, once it is empty
        with contextlib.suppress(OSError, HandlerError):
            src.root.rmdir()
    if not src.root.lexists():
        return None, None
    shown = shown_home(src.root.os_path_itself())
    if kept_changed:
        named = ", ".join(kept_changed[:3]) + (
            f" and {len(kept_changed) - 3} more" if kept_changed[3:] else ""
        )
        message = f"{src.label} is copied in, but {named} changed after " + (
            "it was copied, so it stays"
            if len(kept_changed) == 1
            else "they were copied, so they stay"
        )
        if left:
            message += f"; {left} other file(s) could not be deleted (in use, or read-only)"
        hint = (
            f"The original is still at {shown}, with the change; the copy in {where} is as it "
            "was before. Copy the original in again with --if-exists overwrite to bring the "
            "change in, then delete it."
        )
    else:
        what = (
            (f"{left} of its {len(files)} files" if left else "its emptied folders")
            if src.folder
            else "the original"
        )
        message = (
            f"{src.label} is copied in, but {what} could not be deleted (in use, or read-only)"
        )
        hint = (
            f"The original is still at {shown}. The copy in {where} is complete and verified; "
            "delete the original yourself once it is free."
        )
    return Issue("ORIGINAL_KEPT", message, hint, ErrorCategory.CONFLICT), shown


# -- the operation ---------------------------------------------------------------------------


@dataclass
class Copied:
    """What copy_in did: its report; ORIGINAL_KEPT when a moved original (or part of it)
    could not go, which makes the call PARTIAL; and warnings about a copy that is in place."""

    report: dict[str, Any]
    kept: Issue | None = None
    warnings: tuple[Issue, ...] = ()


def left_out(tenant: TenantContext, src: Source, found: Listing) -> tuple[Issue, ...]:
    """A warning when a copy left a git repository out, with the way that takes one over whole."""
    if not found.repositories:
        return ()
    inside = [inner for inner in found.repositories if inner]
    whole = len(inside) < len(found.repositories)  # what is copied is a repository itself
    of = src.label if whole else ", ".join(inside[:3])
    one = src.name if whole else inside[0].rpartition("/")[2]
    name = re.sub(r"[^a-z0-9_.-]+", "-", one.lower()).strip("-.") or "NAME"
    place = shown_home(tenant.files_root / name)
    start = "To go on with it as a project of toft's, clone it"
    if not whole and len(inside) > 1:
        start = f"Each becomes a project of its own. For {inside[0]}, clone it"
    return (
        Issue(
            "REPOSITORY_LEFT_OUT",
            f"the git repository of {of} was left out: a copy takes the files, and no history",
            f"{start} (or move it) to {place}, then: toft storage create {name} --kind project",
        ),
    )


class CopyIn(StorageHandler):
    """Copy a file or folder into a scope, from outside or from SCOPE:PATH; or move one in.

    A move (--mode move) takes only an outside source. A copy never makes a link, and leaves a
    git repository, a venv and caches out."""

    name = "storage.copy_in"
    params_cls = CopyInParams
    history_keys = ("files", "bytes", "classification", "mode", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: CopyInParams = request.params
        if p.path is not None:
            check_names(p.path)
        src, dest, found = self.gate(p, request)
        copied = self.copy_in(p, request, src, dest, found)
        warnings = (*copied.warnings, *left_out(self.tenant, src, found))
        if copied.kept is not None:
            return Outcome(
                status=Status.PARTIAL,
                report=copied.report,
                errors=(copied.kept,),
                warnings=warnings,
            )
        return Outcome(report=copied.report, warnings=warnings)

    def copy_in(
        self, p: CopyInParams, request: Request, src: Source, dest: Target, found: Listing
    ) -> Copied:
        """Every test first (a dry run stops after them), then the copy, or the move."""
        config: StorageConfig = self.context.config  # type: ignore[assignment]
        move = p.mode == "move"
        override = level_check(dest.row, src.level, p.allow_classification)
        taken, kept = what_goes(src, dest, found, p.if_exists, move=move)
        total = sum(e.size for e in taken.files)
        report = planned(src, dest, taken, total, p.mode)
        if kept:
            report["skipped"] = [in_scope(dest, e) for e in kept]
        if found.skipped_links:
            report["skipped_links"] = found.skipped_links
        if override:
            report["classification_override"] = override
        renames = move and bool(taken.files) and not taken.theirs and same_disk(src, dest.path)
        copies = bool(taken.files) and not renames
        if copies:
            refuse_too_large(src, total, config)
        if p.dry_run:
            would = copies and asks(total, config, p.confirm)
            return Copied({**report, "dry_run": True, "would_prompt": would})
        report["dry_run"] = False
        if not taken.files:
            return Copied(report)  # every file is there already, and stays
        if renames and renamed(src, dest.path):
            return Copied(report, warnings=write_bits_cleared(dest.path, dest.where))
        refuse_too_large(src, total, config)  # a move across disks copies after all
        if asks(total, config, p.confirm):
            ask_first(question(src, dest, total, move), child=request.caller is not None)
        return self.copied(src, dest, taken, p, report)

    def gate(self, p: CopyInParams, request: Request) -> tuple[Source, Target, Listing]:
        """The source, what it holds and where it goes, each tested: the names, a move's
        rules, who may write there."""
        who = self.requester(request)
        with read_catalog(self.tenant) as cat:
            src = source_of(cat, self.tenant, p.source)
            rel = p.path if p.path is not None else src.name
            if p.path is not None and p.path.endswith("/"):  # the folder it goes in
                rel += src.name
            check_names(rel)
            row = find_scope(cat, validate_scope_name(p.scope), who.reserved)
            if p.mode == "move":
                check_move(src, row, p.if_exists)
            found = listing(src, rel, move=p.mode == "move")
            session = self.context.dispatcher.session_id
            dest = dest_of(cat, self.tenant, p.scope, rel, who, session)
        return src, dest, found

    def copied(
        self, src: Source, dest: Target, taken: Listing, p: CopyInParams, report: dict[str, Any]
    ) -> Copied:
        """Copy (a move: copy, then delete the original), with progress past an eighth of the
        warning size; the report says what went."""
        config: StorageConfig = self.context.config  # type: ignore[assignment]
        move = p.mode == "move"
        total = report["bytes"]
        progress = Progress(total) if total > config.copy_warn_bytes / 8 else None
        copier = Copier(src, config.max_copy_bytes, hashing=move, progress=progress)
        if move:
            taken.stamps = {e.rel: stamp(e.path) for e in taken.files}
        late = self.copy(src, dest, taken, p.if_exists, copier, move=move)
        if progress is not None:
            progress.finish()
        report["bytes"] = copier.copied - sum(e.size for e in late)
        report["size"] = human_size(report["bytes"])
        if late:
            report["files"] -= len(late)
            report["skipped"] = report.get("skipped", []) + [in_scope(dest, e) for e in late]
        if not move or late:  # the original of a copy that is not in place stays
            return Copied(report)
        if not src.folder:
            report["sha256"] = copier.digests[""]
        kept_issue, shown = delete_moved(src, taken, copier.digests, dest.where)
        if shown is not None:
            report["original_kept"] = shown
        return Copied(report, kept_issue)

    def copy(
        self,
        src: Source,
        dest: Target,
        taken: Listing,
        if_exists: IfExists,
        copier: Copier,
        *,
        move: bool,
    ) -> list[Entry]:
        """Stage, test (a move: each copy's SHA-256, each original as it was, the folder
        listed again), then put in place; the files `skip` found there only at the merge."""
        with staging(self.context, src.label) as work:
            staged = stage(work, taken, copier)
            if move:
                verify(src, dest, taken, staged, copier)
            if not dest.path.lexists():
                try:
                    written(dest.path, moved_in(staged))
                    return []
                except (OSError, HandlerError):
                    if not dest.path.lexists():  # not one come meanwhile: a real failure
                        raise
            if not src.folder:
                if if_exists == "skip":
                    return taken.files  # it came meanwhile, and stays
                check_existing(dest, src, if_exists)
                written(dest.path, moved_in(staged))
                return []
            check_existing(dest, src, if_exists)  # a folder come meanwhile
            return merge(staged, work / "b", dest.path, taken.files, if_exists == "skip")


def what_goes(
    src: Source, dest: Target, found: Listing, if_exists: IfExists, *, move: bool
) -> tuple[Listing, list[Entry]]:
    """What the copy takes, and the files `skip` keeps as they are, once what is at the
    target is tested: NOT_A_FOLDER, FILE_EXISTS, or a merge that would put a file where a
    folder is. A copy makes no folder of its own; a move keeps empty ones."""
    refuse_file_on_the_way(dest.path)
    files, kept = found.files, []
    if dest.path.lexists():
        check_existing(dest, src, if_exists)
        if if_exists == "skip":
            kept = [e for e in files if (dest.path / e.rel).lexists()]
            files = [e for e in files if e not in kept]
        if src.folder:
            check_merge(dest.path, files)
    return Listing(files, found.folders if move else [], theirs=found.theirs), kept


def planned(src: Source, dest: Target, taken: Listing, total: int, mode: Mode) -> dict[str, Any]:
    """The report of what the copy takes, before it runs."""
    return {
        "scope": dest.row.name,
        "path": dest.rel,
        "to": dest.shown,
        "files": len(taken.files),
        "bytes": total,
        "size": human_size(total),
        "classification": str(src.level),
        "mode": mode,
    }


def refuse_too_large(src: Source, total: int, config: StorageConfig) -> None:
    if total > config.max_copy_bytes:
        raise too_large(src.label, total, config.max_copy_bytes, folder=src.folder)


def question(src: Source, dest: Target, total: int, move: bool) -> str:
    """What a terminal is asked before a large copy."""
    if dest.row.kind == "temp":  # planner.stage's copy, for a run to read
        return f"Copy {src.label} ({human_size(total)}) into this call's temp scope, to read it"
    verb = "Move" if move else "Copy"
    return f"{verb} {human_size(total)} from {src.label} into {dest.where}"


def verify(src: Source, dest: Target, taken: Listing, staged: ScopedPath, copier: Copier) -> None:
    """Before a moved original goes: each staged copy holds what was read (SHA-256), each
    original is as it was, and a folder lists as it did (SOURCE_CHANGED otherwise)."""
    for entry in taken.files:
        label = _named(src.label, entry.rel)
        check_copy(staged / entry.rel, copier.digests[entry.rel], entry, taken.stamps[entry.rel],
                   label)  # fmt: skip
    if src.folder:
        again = listing(src, dest.rel, move=True)
        if [e.rel for e in again.files] != [e.rel for e in taken.files] or (
            again.folders != taken.folders
        ):
            raise changed(src.label, folder=True)


def in_scope(dest: Target, entry: Entry) -> str:
    """A source file's path in the scope."""
    return (dest.path / entry.rel).relative


@dataclass(frozen=True, kw_only=True)
class CopyLimitsParams(Params):
    bytes: int = field(default=0, metadata={"help": "Refuse a file of this size, if it is over."})


class CopyLimits(StorageHandler):
    """Say how much a copy may hold, and above what a person is asked first (modules only): for a
    file that comes some other way than from a path, and is written by the module that takes it."""

    name = "storage.copy_limits"
    params_cls = CopyLimitsParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        config: StorageConfig = self.context.config  # type: ignore[assignment]
        most, asked = config.max_copy_bytes, config.copy_warn_bytes
        if request.params.bytes > most:
            raise too_large("the file", request.params.bytes, most, folder=False)
        return Outcome(report={"most": most, "asks_above": asked})


HANDLERS = (CopyIn, CopyLimits)
