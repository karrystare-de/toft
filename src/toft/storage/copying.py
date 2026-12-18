"""storage.copy_in: a file or folder copied into a scope from outside (an `OutsidePath`) or
from another scope (`SCOPE:PATH`), or moved in from outside (`mode="move"`).

A copy streams every file into a staging folder (a temp scope of the session, made for
storage), checks it, then puts it in place through the target's `ScopedPath`: one rename for
a new file or folder, or a merge with backups, put back as it was if it fails. It never makes
a link: a link inside a copied folder that leads to a file in it is copied as that file, any
other is left out (`skipped_links`).

A move is a rename on one disk; across disks it is a copy whose SHA-256, size and change time
are checked before the original goes. Before its first byte, a copy over
`StorageConfig.copy_warn_bytes` asks in a terminal."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.paths import held_open
from toft.core.scoped_paths import Outside, OutsidePath, ScopedPath, scope_path, unservable
from toft.core.sizes import Progress, human_size
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext, Outcome, Request
from toft.storage import temp
from toft.storage.base import StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.configs import StorageConfig
from toft.storage.reading import SKIP_DIRS
from toft.storage.scopes import (
    Requester,
    busy_error,
    file_not_found,
    find_scope,
    free_names,
    named_folder,
    refuse_temp,
    scoped,
    temp_managed,
    validate_scope_name,
)
from toft.storage.writing import (
    _IF_EXISTS,
    _SCOPE,
    CHUNK,
    NAME_HINT,
    IfExists,
    check_names,
    level_check,
    make_folders,
    missing_folders,
    refuse_file_on_the_way,
    refuse_writing,
    too_long,
    undo_folders,
)

type Guarded = OutsidePath | ScopedPath
Mode = Literal["copy", "move"]

MOVE_BUSY_HINT = (
    "Close the program using it, or copy instead (the default mode): toft storage copy-in "
    "SCOPE SOURCE."
)


@dataclass(frozen=True, kw_only=True)
class CopyInParams(Params):
    scope: str = field(metadata=_SCOPE)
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
        metadata={"help": "Where in the scope (default: the source's own name), e.g. in/a.csv."},
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Copy data up to this level into a scope that holds less, once."},
    )
    if_exists: IfExists = field(
        default="fail",
        metadata={
            "help": _IF_EXISTS["help"].rstrip(".")
            + "; a folder is merged with overwrite, and keeps its files with skip."
        },
    )
    mode: Mode = field(
        default="copy",
        metadata={
            "help": "copy (the default; the original stays) or move (from outside only: a "
            "rename on one disk, a checked copy then a delete across disks)."
        },
    )
    confirm: bool = field(
        default=False,
        metadata={"help": "Copy without asking, however large (a terminal asks above 1 GiB)."},
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Run every check and report the files, bytes and size; copy nothing."},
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
    label = given.given
    in_scope = scope_path(label)
    row = None
    if in_scope is not None:
        row = find_scope(cat, in_scope[0])
        refuse_temp(row, "copying from")
        root: Guarded = scoped(tenant, row, in_scope[1], writable=False)
        level = Classification(row.classification or Classification.INTERNAL)
        name = root.name or row.name.rpartition("/")[2]
    else:
        root, level, name = given, Classification.INTERNAL, given.name
    try:
        found = os.stat(root.os_path_to_read())
    except (FileNotFoundError, NotADirectoryError):
        if row is not None and root.name:
            raise file_not_found(root.parent.os_path_to_read(), root.name, row.name) from None
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FILE_NOT_FOUND",
            f"no file or folder {label}",
            "Give an outside file or folder, or SCOPE:PATH for one in a scope "
            "(e.g. raw:2026/a.csv).",
        ) from None
    except OSError as exc:
        raise source_error(exc, label) or exc from exc
    if not (stat.S_ISDIR(found.st_mode) or stat.S_ISREG(found.st_mode)):
        raise not_a_file(label)
    return Source(root, label, level, row is None, stat.S_ISDIR(found.st_mode), name)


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
    """A file to copy: its path under the source (`/` between names; its own name for a file
    source), the file through the source's guard, and its size when it was listed."""

    rel: str
    path: Guarded
    size: int


@dataclass
class Listing:
    files: list[Entry] = field(default_factory=list)
    folders: list[str] = field(default_factory=list)  # a move keeps empty ones
    skipped_links: list[str] = field(default_factory=list)
    alone: bool = True  # a rename may take every file (no hard link, ours on POSIX)


def listing(src: Source, rel: str, *, move: bool) -> Listing:
    """Every file the copy takes, and for a move every folder too. A copy leaves out SKIP_DIRS
    and copies a link that leads to a file inside the source as that file; a move takes
    everything and refuses any link (MOVE_SOURCE_HAS_LINKS). Every name is tested as a write
    of it under `rel` would be, from the folder's own listing, and one toft can't spell as
    listed (`unservable`: written decomposed, or `a:b`) is INVALID_NAME too, so each entry is
    opened by the name listed."""
    out = Listing()
    if not src.folder:
        found = os.stat(src.root.os_path_to_read())
        out.files.append(Entry(src.name, src.root, found.st_size))
        out.alone = _alone(found)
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
                continue
            out.folders.append(inner)
            _walk(src, folder / entry.name, inner, rel, out, move)
        elif entry.is_file(follow_symlinks=False):
            found = entry.stat(follow_symlinks=False)
            out.files.append(Entry(inner, folder / entry.name, found.st_size))
            out.alone = out.alone and _alone(found)
        else:
            raise not_a_file(_named(src.label, inner))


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


def _alone(found: os.stat_result) -> bool:
    """Whether a rename may take this file: no other name shares its bytes (a hard link), and
    on POSIX it is ours. Only a copy separates those."""
    shared = not stat.S_ISDIR(found.st_mode) and found.st_nlink > 1
    return not shared and (not hasattr(os, "getuid") or found.st_uid == os.getuid())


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


@dataclass(frozen=True)
class Dest:
    """Where the copy goes: the scope's row and the path there."""

    row: ScopeRow
    path: ScopedPath
    folder: Path  # the scope's folder

    @property
    def where(self) -> str:
        return f"{self.row.name}:{self.path.relative}"

    @property
    def shown(self) -> str:
        """Where the copy is, for people."""
        return str(self.folder.joinpath(*self.path.relative.split("/")))


def dest_of(
    cat: StorageCatalog | None,
    tenant: TenantContext,
    scope: str,
    rel: str,
    who: Requester,
    session: str,
) -> Dest:
    """The gate: a temp scope takes a copy from the module it was made for, in its session
    (`planner.stage`); any other scope as `write_file` takes a write."""
    row = find_scope(cat, validate_scope_name(scope), who.reserved)
    try:
        if row.kind == "temp":
            held = cat.temp(row.name) if cat is not None else None
            if held is None or who.caller is None:
                raise temp_managed(row.name, "copying into")
            temp.check_use(held, who.caller, session)
            path, folder = temp.scoped(tenant, held, rel, writable=True)
        else:
            refuse_writing(row, who, "copying")
            path = scoped(tenant, row, rel, writable=True)
            folder = named_folder(tenant.files_root, row.name)
    except OSError as exc:
        raise too_long(exc, rel) or exc from exc
    if not path.relative:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the path is the scope's own folder",
            "Pass --path with a name inside the scope, e.g. inputs/data.",
        )
    return Dest(row, path, folder)


def _itself(path: ScopedPath) -> Path:
    """`path` as itself, a link not followed: its folder's real path and its name. The folder
    is checked as every use of a scoped path is (PATH_OUTSIDE_SCOPE)."""
    return Path(path.parent.os_path_to_read(), path.name)


def there(path: ScopedPath) -> bool:
    """Whether anything is at `path`, a link that leads nowhere included."""
    return os.path.lexists(_itself(path))


def is_link(path: ScopedPath) -> bool:
    """Whether `path` itself is a link or a junction."""
    found = os.lstat(_itself(path))
    return stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))


def check_existing(dest: Dest, src: Source, if_exists: IfExists) -> None:
    """Refuse what is at `dest` unless `if_exists` says what to do with it (`overwrite`
    replaces a file and merges a folder, `skip` keeps what is there); a link, or a file where
    a folder goes (or the other way), is always refused."""
    path = dest.path
    other_kind = is_link(path) or path.is_dir() != src.folder
    if if_exists != "fail" and not other_kind:
        return
    stem, dot, suffix = path.name.rpartition(".") if "." in path.name[1:] else (path.name, "", "")
    free = free_names(stem, lambda n: there(path.parent / (n + dot + suffix)), 1)
    keep = (
        ""
        if other_kind
        else "Pass --if-exists overwrite (if_exists='overwrite') to replace it, --if-exists "
        "skip to keep it, or "
    )
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        f"{path.relative} already exists in scope {dest.row.name!r}"
        + (
            " as another kind (a link, or a file where the source has a folder)"
            if other_kind
            else ""
        ),  # fmt: skip
        f"{keep}pass --path (path=) with a free name, e.g. {free[0] + dot + suffix}.",
    )


def check_merge(dest: ScopedPath, files: list[Entry]) -> None:
    """FILE_EXISTS, before anyone is asked, when merging into `dest` would put a file where a
    folder or a link is, or a folder where a file or a link is."""
    seen: set[str] = set()
    for entry in files:
        names = entry.rel.split("/")
        for depth in range(1, len(names)):
            up = "/".join(names[:depth])
            if up in seen:
                continue
            seen.add(up)
            folder = dest / up
            if there(folder) and (is_link(folder) or not folder.is_dir()):
                raise _in_the_way(up, dest, "a file or a link", "a folder")
        target = dest / entry.rel
        if there(target) and (is_link(target) or target.is_dir()):
            raise _in_the_way(entry.rel, dest, "a folder or a link", "a file")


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


def interactive() -> bool:
    """Whether a person is at a terminal to answer: stdin and stderr both are one. A script,
    CI or a notebook is never asked, so it never hangs."""
    return sys.stdin.isatty() and sys.stderr.isatty()


def ask(question: str) -> str:
    """Ask on stderr, read the answer from stdin: stdout stays the result's."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline()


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
        self, label: str, max_bytes: int, *, hashing: bool, progress: Progress | None
    ) -> None:
        self.label, self.max_bytes, self.left = label, max_bytes, max_bytes
        self.digests: dict[str, str] = {}
        self.hashing, self.progress = hashing, progress

    @property
    def copied(self) -> int:
        return self.max_bytes - self.left

    @contextlib.contextmanager
    def reading(self, entry: Entry, folder: bool) -> Iterator[None]:
        try:
            yield
        except OSError as exc:
            named = _named(self.label, entry.rel if folder else "")
            raise source_error(exc, named) or exc from exc

    def __call__(self, entry: Entry, staged: ScopedPath, *, folder: bool) -> None:
        digest = hashlib.sha256() if self.hashing else None
        with self.reading(entry, folder):
            source = entry.path.open("rb")
        with source, staged.open("wb") as out:
            while True:
                with self.reading(entry, folder):
                    chunk = source.read(CHUNK)
                if not chunk:
                    break
                self.left -= len(chunk)
                if self.left < 0:
                    raise too_large(self.label, None, self.max_bytes, folder=folder)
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
    made = context.dispatch("storage.temp_create", purpose=f"copy_in of {label}", session=session)
    keep = False
    try:
        yield made.value
    except HandlerError as exc:
        keep = exc.code == "COPY_ROLLBACK_INCOMPLETE"
        raise
    finally:
        if not keep:
            context.dispatch("storage.temp_discard", scope=made.report["scope"], check=False)


def stage(
    work: ScopedPath, src: Source, files: list[Entry], folders: list[str], copier: Copier
) -> ScopedPath:
    """Copy every file (and make every folder in `folders`: a move keeps empty ones) under
    `work`, then check it holds exactly what was copied. The staged copy: a file, or a
    folder."""
    staged = work / "s"
    if not src.folder:
        copier(files[0], staged, folder=False)
    else:
        staged.mkdir()
        for name in folders:
            (staged / name).mkdir(parents=True, exist_ok=True)
        for entry in files:
            (staged / entry.rel).parent.mkdir(parents=True, exist_ok=True)
            copier(entry, staged / entry.rel, folder=True)
    held = sum(os.stat((staged / e.rel if src.folder else staged).os_path_to_read()).st_size
               for e in files)  # fmt: skip
    if held != copier.copied:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "COPY_STAGING_LOST",
            "the staged copy changed during the copy; nothing was copied into the scope",
            "Run the copy again, and leave the tenant's temp folder alone while a copy runs.",
        )
    return staged


def place(staged: ScopedPath, dest: ScopedPath) -> None:
    """Move the staged copy into place, a file or a new folder, in one rename; the folders
    above it are made, and go again if it fails."""
    made = make_folders(missing_folders(dest))
    try:
        dest.replace_from(staged.os_path_to_write())
    except BaseException as exc:
        undo_folders(made)
        if isinstance(exc, OSError):
            if long := too_long(exc, dest.relative):
                raise long from exc
            if busy := busy_error(exc, dest.relative):
                raise busy from exc
        raise


def merge(
    staged: ScopedPath, backup: ScopedPath, dest: ScopedPath, files: list[Entry], skip: bool
) -> list[Entry]:
    """Merge the staged folder into the folder `dest`: each file it replaces is backed up
    first, and if a step fails every replaced file goes back and every added one goes, so the
    folder is never half-merged. With `skip`, a file that is there by now stays: those are
    returned."""
    late: list[Entry] = []
    done: list[tuple[ScopedPath, ScopedPath | None]] = []
    made: list[list[ScopedPath]] = []
    try:
        for entry in files:
            target = dest / entry.rel
            if skip and there(target):  # come since the copy was planned
                late.append(entry)
                continue
            check_merge(dest, [entry])  # checked before the copy, and again: it may change
            made.append(make_folders(missing_folders(target)))
            saved = None
            if there(target):
                saved = backup / entry.rel
                saved.parent.mkdir(parents=True, exist_ok=True)
                _replace(saved, target)
            done.append((target, saved))
            _replace(target, staged / entry.rel)
    except BaseException:
        _put_back(done, backup, dest)
        for folders in reversed(made):
            undo_folders(folders)
        raise
    return late


def _replace(into: ScopedPath, source: ScopedPath) -> None:
    try:
        into.replace_from(source.os_path_to_write())
    except OSError as exc:
        raise busy_error(exc, into.relative) or exc from exc


def _put_back(
    done: list[tuple[ScopedPath, ScopedPath | None]], backup: ScopedPath, dest: ScopedPath
) -> None:
    """Undo a partial merge: every replaced file back, every added one gone. It keeps going
    past failures; a file that can't go back leaves the backup, which the error names."""
    failed = []
    for target, saved in reversed(done):
        try:
            if saved is None:
                target.unlink(missing_ok=True)
            else:
                target.replace_from(saved.os_path_to_write())
        except (OSError, HandlerError):
            failed.append(target.relative)
    if failed:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "COPY_ROLLBACK_INCOMPLETE",
            f"the copy failed and {len(failed)} file(s) could not be put back into "
            f"{dest.scope}:{dest.relative}",
            f"The originals are in {backup.os_path_to_read()}, at the same paths: move them "
            "back by hand before this session ends (its temp folders go then).",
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
    given = Path(os.path.abspath(os.path.expanduser(src.label)))
    found = os.lstat(given)
    if stat.S_ISLNK(found.st_mode) or getattr(found, "st_reparse_tag", 0):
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
    made = make_folders(missing_folders(dest))
    try:
        rename(src.root, dest)
    except OSError as exc:
        undo_folders(made)
        if exc.errno == errno.EXDEV:
            return False
        if held_open(exc) or getattr(exc, "winerror", None) in (32, 33):
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "RESOURCE_BUSY",
                f"{src.label} is open in another program",
                MOVE_BUSY_HINT,
            ) from exc
        if isinstance(exc, PermissionError):  # a read-only folder, or another user's
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "MOVE_NOT_PERMITTED",
                f"{src.label} can't be taken out of its folder: no permission to change it",
                "Copy it instead (the default mode): toft storage copy-in SCOPE SOURCE; or "
                "move it as a user who may change that folder. On Windows, also close any "
                "program that has a file in it open.",
            ) from exc
        raise
    return True


def same_disk(src: Source, dest: ScopedPath) -> bool:
    """Whether a rename can take the source to `dest`: `dest`'s nearest existing folder
    decides, as `dest` may not exist yet."""
    here = dest.parent
    while here.relative and not here.exists():
        here = here.parent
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


type Stamp = tuple[int, int] | None


def stamp(path: Guarded) -> Stamp:
    """A file's size and change time; None once it is gone."""
    try:
        found = os.stat(path.os_path_to_read())
    except FileNotFoundError:
        return None
    return found.st_size, found.st_mtime_ns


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


def sha256_of(path: ScopedPath) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def check_copy(copy: ScopedPath, digest: str, entry: Entry, before: Stamp, label: str) -> None:
    """Before an original goes: its copy, read again, holds the bytes read from it, and the
    original is as it was before the copy began (size and change time)."""
    if sha256_of(copy) != digest:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "MOVE_VERIFY_FAILED",
            f"the copy of {label} does not match what was read from it, so it was removed",
            "The original is untouched; try again, or copy instead (the default mode).",
        )
    if stamp(entry.path) != before:
        raise changed(label)


def delete_original(path: Guarded) -> None:
    """Delete one file of a moved original (a seam: tests make it fail)."""
    path.unlink()


def delete_moved(
    src: Source, files: list[Entry], folders: list[str], stamps: dict[str, Stamp], where: str
) -> tuple[Issue | None, str | None]:
    """Delete a moved original once its checked copy is in place: each file still as it was
    when the copy began (looked at again just before it goes), then the emptied folders. What
    changed, or can't go, stays as it is: ORIGINAL_KEPT, and where it is (home as `~`)."""
    left, kept_changed = 0, []
    for entry in files:
        if stamp(entry.path) != stamps[entry.rel]:  # written to after its copy was checked
            kept_changed.append(entry.rel)
            continue
        try:
            delete_original(entry.path)
        except (OSError, HandlerError):
            left += 1
    if src.folder:
        for name in sorted(folders, key=lambda f: f.count("/"), reverse=True):
            with contextlib.suppress(OSError, HandlerError):
                (src.root / name).rmdir()
        with contextlib.suppress(OSError, HandlerError):
            _remove_root(src)
    if not os.path.lexists(_given(src)):
        return None, None
    shown = _shown(_given(src))
    if kept_changed:
        named = ", ".join(kept_changed[:3]) + (
            f" and {len(kept_changed) - 3} more" if kept_changed[3:] else ""
        )
        message = (
            f"{src.label} is copied in, but {named if src.folder else 'it'} changed after "
            + (
                "it was copied, so it stays"
                if len(kept_changed) == 1
                else "they were copied, so they stay"
            )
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


def _given(src: Source) -> Path:
    return Path(os.path.abspath(os.path.expanduser(src.label)))


def _remove_root(src: Source) -> None:
    """Remove the moved folder itself once it is empty, through its parent's checks: an
    OutsidePath never reaches above what was given, so it is removed by its own path."""
    real = src.root.os_path_to_write()
    if not os.listdir(real):
        os.rmdir(real)


def _shown(path: Path) -> str:
    """`path` with the home folder as `~`: where a file is, without the user's name."""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except (ValueError, RuntimeError):  # outside the home folder, or no home folder known
        return str(path)


# -- the operation ---------------------------------------------------------------------------


@dataclass
class Copied:
    """What copy_in did: its report; ORIGINAL_KEPT when a moved original (or part of it)
    could not go, which makes the call PARTIAL; and warnings about a copy that is in place."""

    report: dict[str, Any]
    kept: Issue | None = None
    warnings: tuple[Issue, ...] = ()


class CopyIn(StorageHandler):
    """Copy a file or folder into a scope, from outside or from SCOPE:PATH; or move one in.

    A move (--mode move) takes only an outside source. A copy never makes a link."""

    name = "storage.copy_in"
    params_cls = CopyInParams
    history_keys = ("files", "bytes", "classification", "mode", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: CopyInParams = request.params
        if p.path is not None:
            check_names(p.path)
        copied = self.copy_in(p, request)
        if copied.kept is not None:
            return Outcome(
                status=Status.PARTIAL,
                report=copied.report,
                errors=(copied.kept,),
                warnings=copied.warnings,
            )
        return Outcome(report=copied.report, warnings=copied.warnings)

    def copy_in(self, p: CopyInParams, request: Request) -> Copied:
        config: StorageConfig = self.context.config  # type: ignore[assignment]
        who = self.requester(request)
        move = p.mode == "move"
        with read_catalog(self.tenant) as cat:
            src = source_of(cat, self.tenant, p.source)
            rel = p.path if p.path is not None else src.name
            check_names(rel)
            row = find_scope(cat, validate_scope_name(p.scope), who.reserved)
            if move:
                check_move(src, row, p.if_exists)
            found = listing(src, rel, move=move)
            session = self.context.dispatcher.session_id
            dest = dest_of(cat, self.tenant, p.scope, rel, who, session)
        override = level_check(dest.row, src.level, p.allow_classification)
        refuse_file_on_the_way(dest.path)
        exists = there(dest.path)
        if exists:
            check_existing(dest, src, p.if_exists)
        files, kept = found.files, []
        if exists and p.if_exists == "skip":
            if src.folder:
                kept = [e for e in files if there(dest.path / e.rel)]
                files = [e for e in files if e not in kept]
            else:
                kept, files = files, []
        if exists and src.folder:
            check_merge(dest.path, files)
        total = sum(e.size for e in files)
        report: dict[str, Any] = {
            "scope": dest.row.name,
            "path": dest.path.relative,
            "to": dest.shown,
            "files": len(files),
            "bytes": total,
            "size": human_size(total),
            "classification": str(src.level),
            "mode": p.mode,
        }
        if kept:
            report["skipped"] = [self.rel_of(dest, e, src) for e in kept]
        if found.skipped_links:
            report["skipped_links"] = found.skipped_links
        if override:
            report["classification_override"] = override
        renames = move and found.alone and bool(files) and same_disk(src, dest.path)
        copies = bool(files) and not renames
        if copies and total > config.max_copy_bytes:
            raise too_large(src.label, total, config.max_copy_bytes, folder=src.folder)
        if p.dry_run:
            would = copies and asks(total, config, p.confirm)
            return Copied({**report, "dry_run": True, "would_prompt": would})
        report["dry_run"] = False
        if not files:
            return Copied(report)  # every file is there already, and stays
        if renames and renamed(src, dest.path):
            return Copied(report, warnings=write_bits_cleared(dest.path, dest.where))
        if total > config.max_copy_bytes:  # a move across disks copies after all
            raise too_large(src.label, total, config.max_copy_bytes, folder=src.folder)
        if asks(total, config, p.confirm):
            verb = "Move" if move else "Copy"
            question = f"{verb} {human_size(total)} from {src.label} into {dest.where}"
            if dest.row.kind == "temp":  # planner.stage's copy, for a run to read
                question = (
                    f"Copy {src.label} ({human_size(total)}) into this call's temp folder, "
                    "to read it"
                )
            ask_first(question, child=request.caller is not None)
        progress = Progress(total) if total > config.copy_warn_bytes / 8 else None
        copier = Copier(src.label, config.max_copy_bytes, hashing=move, progress=progress)
        stamps = {e.rel: stamp(e.path) for e in files} if move else {}
        late = self.copy(src, dest, files, found.folders if move else [], p, copier, stamps)
        if progress is not None:
            progress.finish()
        report["bytes"] = copier.copied - sum(e.size for e in late)
        report["size"] = human_size(report["bytes"])
        if late:
            report["files"] -= len(late)
            report["skipped"] = report.get("skipped", []) + [
                self.rel_of(dest, e, src) for e in late
            ]
        if not move:
            return Copied(report)
        if not src.folder:
            report["sha256"] = copier.digests[files[0].rel]
        kept_issue, shown = delete_moved(src, files, found.folders, stamps, dest.where)
        if shown is not None:
            report["original_kept"] = shown
        return Copied(report, kept_issue)

    def copy(
        self,
        src: Source,
        dest: Dest,
        files: list[Entry],
        folders: list[str],
        p: CopyInParams,
        copier: Copier,
        stamps: dict[str, Stamp],
    ) -> list[Entry]:
        """Stage, check (a move: each copy's SHA-256, each original as it was, the folder
        listed again), then put in place; the files `skip` found there only at the merge."""
        with staging(self.context, src.label) as work:
            staged = stage(work, src, files, folders, copier)
            if p.mode == "move":
                for entry in files:
                    copy = staged / entry.rel if src.folder else staged
                    label = _named(src.label, entry.rel if src.folder else "")
                    check_copy(copy, copier.digests[entry.rel], entry, stamps[entry.rel], label)
                if src.folder:
                    again = listing(src, dest.path.relative, move=True)
                    if [e.rel for e in again.files] != [e.rel for e in files] or (
                        again.folders != folders
                    ):
                        raise changed(src.label, folder=True)
            if not there(dest.path):
                try:
                    place(staged, dest.path)
                    return []
                except (OSError, HandlerError):
                    if not there(dest.path):  # not one come meanwhile: a real failure
                        raise
            if not src.folder:
                if p.if_exists == "skip":
                    return files  # it came meanwhile, and stays
                check_existing(dest, src, p.if_exists)
                place(staged, dest.path)
                return []
            check_existing(dest, src, p.if_exists)  # a folder come meanwhile
            return merge(staged, work / "b", dest.path, files, p.if_exists == "skip")

    @staticmethod
    def rel_of(dest: Dest, entry: Entry, src: Source) -> str:
        """A source file's path in the scope."""
        return f"{dest.path.relative}/{entry.rel}" if src.folder else dest.path.relative


HANDLERS = (CopyIn,)
