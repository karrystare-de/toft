"""Writing into a scope: `storage.write_file` (bytes, or a staged file moved into place) and
`storage.mkdir`, and the parts `copy_in` shares with them.

Every write takes the same steps, in this order, dry runs too:
1. every name of the target path is tested (`check_names`: INVALID_NAME);
2. the gate: the scope, who may write in it (`refuse_writing`), and a `ScopedPath` to write
   (`target`), which refuses a link or junction that leads out (PATH_OUTSIDE_SCOPE);
3. the level of the data against the scope's (`toft.core.classification`);
4. what is there (`write_action`: NOT_A_FOLDER, FILE_EXISTS, or what `if_exists` does);
5. the write: staged beside the target and moved into place, through the `ScopedPath`, so a
   reader never sees half a file. Unless `if_exists` is `overwrite`, a file that came since
   step 4 is never replaced (FILE_EXISTS). The folders made for it go again if it fails."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from toft.core.classification import DEFAULT_LEVEL, Classification, check_classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE, name_problem
from toft.core.params import Params
from toft.core.paths import (
    is_within,
    plain_spelling,
    real_path,
    same_path,
)
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import IF_EXISTS_FIELD, IfExists, Outcome, Request, files
from toft.storage import temp
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.scopes import (
    Requester,
    busy_error,
    find_scope,
    folder_missing,
    free_names,
    named_folder,
    refuse_temp,
    refuse_write,
    scoped,
    validate_scope_name,
)
from toft.storage.temp_folders import SCOPES
from toft.storage.temp_moves import Moves

type Action = Literal["written", "overwritten", "skipped"]
# what each rule but `fail` does with a file that is there
ON_EXISTING: dict[str, Action] = {"skip": "skipped", "overwrite": "overwritten"}
NAMED = 10  # of many files that stay as they are, the first
# what a dry run says a write would do
WOULD: dict[str, str] = {
    "written": "would_write",
    "overwritten": "would_overwrite",
    "skipped": "would_skip",
}
NAME_HINT = f"Rename it: {WINDOWS_NAME_RULE}."
CHUNK = 1 << 20


# -- names ---------------------------------------------------------------------------------


def check_names(relative: str, *, shown: str = "") -> None:
    """INVALID_NAME for a name in `relative`, a path inside a scope with `/` between names,
    that Windows refuses or would write under another name (`name_problem`): a character it
    forbids (`:` makes a stream), a backslash, a trailing dot or space, a device name, more
    than 255 bytes. Every write tests this first, on every platform, so such a name never
    reaches the file system. A path that leaves the scope (`..`, a root, a drive) is the
    gate's to refuse (PATH_OUTSIDE_SCOPE). `shown` names where the path is, for a copied
    folder's entries."""
    if not isinstance(relative, str) or relative.startswith(("/", "\\")):
        return
    if PureWindowsPath(relative).drive:
        return
    for name in relative.split("/"):
        if name in ("", ".", ".."):
            continue
        why = name_problem(name)
        if why is not None:
            where = f"{shown}: " if shown else ""
            raise HandlerError(
                ErrorCategory.INVALID_INPUT, "INVALID_NAME", f"{where}a name in the path {why}",
                NAME_HINT,
            )  # fmt: skip


# -- the gate ------------------------------------------------------------------------------


def refuse_writing(row: ScopeRow, who: Requester, action: str) -> None:
    """`refuse_write` for a write through write_file, mkdir or copy_in into scope `row`. In
    the user's own scope every caller writes for the user (a module writes into the user's
    scopes only this way), so what refuses is a runtime or the store (RUNTIME_MANAGED, every
    caller), a lake (LAKE_READ_ONLY: its tables are the dataset module's, written in place),
    a temp scope (TEMP_MANAGED) and a module's own scope (SCOPE_OWNED, to anyone but it)."""
    refuse_temp(row, f"{action} into")
    if row.owner is None:
        who = Requester(None, who.reserved, who.operations)
    refuse_write(row, who, action)
    if row.is_lake:
        refuse_write(row, Requester(None, who.reserved, who.operations), action)


@dataclass(frozen=True)
class Target:
    """Where a write (or a copy) goes: its scope's row, the path to write there, and the
    scope's folder (a temp scope's is in the temp folder), which people are shown."""

    row: ScopeRow
    path: ScopedPath
    folder: Path

    @property
    def rel(self) -> str:
        return self.path.relative

    @property
    def where(self) -> str:
        """`SCOPE:PATH`, as toft names it."""
        return f"{self.row.name}:{self.rel}"

    @property
    def shown(self) -> str:
        """Where it is on disk, for people (a report's `path` or `to`)."""
        return str(self.folder.joinpath(*self.rel.split("/")) if self.rel else self.folder)


def target(
    cat: StorageCatalog | None,
    tenant: TenantContext,
    scope: str,
    relative: str,
    who: Requester,
    action: str,
) -> Target:
    """The gate of a write of `relative` into `scope`: the scope's row (SCOPE_NOT_FOUND; the
    runtimes folder is no scope), then `target_in`."""
    row = find_scope(cat, validate_scope_name(scope), who.reserved)
    return target_in(tenant, row, relative, who, action)


def target_in(
    tenant: TenantContext, row: ScopeRow, relative: str, who: Requester, action: str
) -> Target:
    """Who may write into scope `row` (`refuse_writing`), and a `ScopedPath` to write
    `relative` there, which refuses a path that leaves the scope (PATH_OUTSIDE_SCOPE). A scope
    whose folder is gone is SCOPE_FOLDER_MISSING: making it again would hide where it went."""
    refuse_writing(row, who, action)
    try:
        path = scoped(tenant, row, relative, writable=True)
    except OSError as exc:
        raise too_long(exc, relative) or exc from exc
    folder = named_folder(tenant.files_root, row.name)
    if not folder.is_dir():
        raise folder_missing(row.name)
    return Target(row, path, folder)


def refuse_scope_folder(where: Target, example: str) -> None:
    """INVALID_PARAMS when `where` is its scope's own folder: a write names a path in it."""
    if not where.rel:
        raise invalid_params(
            "the path is the scope's own folder", f"Give a path inside the scope, e.g. {example}."
        )


def level_check(
    row: ScopeRow, value: Classification | str | None, allow: Classification | None
) -> dict[str, str] | None:
    """The level of the data (`DEFAULT_LEVEL` when its producer gave none) against the
    scope's: CLASSIFICATION_BLOCKED, or the override to record, or None."""
    data = value or DEFAULT_LEVEL
    return check_classification(data, row.classification, allow, scope=row.name)


# -- what is there -------------------------------------------------------------------------


def above(path: ScopedPath) -> tuple[ScopedPath, list[ScopedPath]]:
    """The nearest part above `path` that exists (the scope's folder at most), and the
    folders between it and `path` that don't, outermost first."""
    missing: list[ScopedPath] = []
    here = path.parent
    while here.relative and not here.exists():
        missing.insert(0, here)
        here = here.parent
    return here, missing


def refuse_file_on_the_way(path: ScopedPath) -> None:
    """NOT_A_FOLDER when the nearest existing part above `path` is a file (`a.txt` for
    `a.txt/deeper/b.txt`): nothing can be made inside it. The message names the rest of the
    path from that file on."""
    here, _ = above(path)
    if not here.relative or here.is_dir():
        return
    inside = path.relative[len(here.relative) + 1 :]
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_A_FOLDER",
        f"{here.name} is a file, not a folder: {inside} can't go inside it",
        f"Pick another folder for it, or move the file {here.relative} out of the way first.",
    )


def in_the_way(path: ScopedPath) -> str | None:
    """What is at `path` that no `if_exists` can take: a folder, or a link that leads nowhere,
    which there is nothing to keep of and which a move would drop. None for a file, or
    nothing."""
    if path.is_dir():
        return "a folder"
    return "a link that leads nowhere" if path.is_link() and not path.exists() else None


def write_action(path: ScopedPath, if_exists: IfExists, *, one_of_many: bool = False) -> Action:
    """What a write to `path` does with `if_exists`, as the write and its dry run decide it:
    NOT_A_FOLDER when a folder of the path is a file; FILE_EXISTS for what is `in_the_way`,
    and for a file with `fail` (on a volume that ignores case, a name differing only in case
    exists, as the volume says); a file that is there is `on_existing`'s."""
    refuse_file_on_the_way(path)
    kind = in_the_way(path)
    if kind is None and not path.exists():
        return "written"
    if kind is not None or if_exists == "fail":
        raise exists_error(path, kind, one_of_many=one_of_many)
    try:
        found = os.lstat(path.os_path_itself())
    except FileNotFoundError:  # it went a moment ago
        return "written"
    return on_existing(path, found, if_exists, one_of_many=one_of_many)


def on_existing(
    path: ScopedPath, found: os.stat_result, if_exists: IfExists, *, one_of_many: bool = False
) -> Action:
    """What a write does with a file that is `found` at `path`: `skipped` with `skip`, and
    `overwritten` with `overwrite`; FILE_READ_ONLY for one that is `kept_by_its_mark`."""
    if if_exists == "overwrite" and kept_by_its_mark(found):
        raise read_only_error([path], one_of_many=one_of_many)
    return ON_EXISTING[if_exists]


def kept_by_its_mark(found: os.stat_result) -> bool:
    """Whether the file is marked read-only on Windows, which replaces none, and says of it what it
    says of one that a program holds. The mark is all a person has there to say "not this one", and
    what is replaced goes to no trash. Elsewhere it is about what the file holds, and a rename puts
    another file there."""
    return os.name == "nt" and not found.st_mode & stat.S_IWRITE


def is_kept_by_its_mark(path: ScopedPath) -> bool:
    """Whether a file is at `path` that is `kept_by_its_mark`."""
    try:
        return kept_by_its_mark(os.lstat(path.os_path_itself()))
    except FileNotFoundError:
        return False


def read_only_error(paths: Sequence[ScopedPath], *, one_of_many: bool = False) -> HandlerError:
    """FILE_READ_ONLY for the files of a scope that are `kept_by_its_mark`: it names the first ten,
    with one command that takes the mark from them all."""
    path = paths[0]
    if len(paths) > 1:
        folder = os.path.commonpath([p.os_path_itself() for p in paths])
        what = f"{len(paths)} files in scope {path.scope!r} are read-only, and stay as they are: "
        what += ", ".join(p.relative for p in paths[:NAMED])
        what += f" and {len(paths) - NAMED} more" if len(paths) > NAMED else ""
        hint = (
            f'Take that mark away, if they may be replaced: attrib -r "{folder}\\*" /s takes it '
            "from every file in that folder and below it. Or pass --if-exists skip "
            "(if_exists='skip') to keep each file that is there."
        )
    else:
        names = [] if one_of_many else free_beside(path)
        rename = f", or give it a free name: {', '.join(names)}" if names else ""
        what = f"{path.relative} in scope {path.scope!r} is read-only, and stays as it is"
        hint = (
            "Take that mark away, if it may be replaced: attrib -r "
            f'"{path.os_path_itself()}"{rename}.'
        )
    return HandlerError(ErrorCategory.PERMISSION, "FILE_READ_ONLY", what, hint)


def free_beside(path: ScopedPath, n: int = 3) -> list[str]:
    """Up to `n` free names beside `path`, its stem numbered before its extensions
    (`a-2.csv`, `archive-2.tar.gz`, `.env-2`): never one a link or anything else holds, and
    never one that starts with `-`, which a command line reads as a flag."""
    name = path.name
    cut = name.find(".", 1)
    stem, suffix = (name, "") if cut == -1 else (name[:cut], name[cut:])
    if stem.startswith("-"):
        return []

    def taken(candidate: str) -> bool:
        return (path.parent / (candidate + suffix)).lexists()

    return [c + suffix for c in free_names(stem, taken, n)]


def exists_error(
    path: ScopedPath, kind: str | None = None, *, one_of_many: bool = False, into: bool = False
) -> HandlerError:
    """FILE_EXISTS for `path`, naming it, with free names beside it: what a write, a copy
    and a restore say. `kind` says what is there when no `--if-exists` can take it (`a
    folder` where a file goes); None offers overwrite and skip. A file that is `one_of_many`
    keeps its own path, so no free name helps it: an empty folder does. `into`: it is a folder
    that what is copied can be put in."""
    names = [] if one_of_many else free_beside(path)
    if one_of_many:
        rename = "write into an empty folder"
    else:
        rename = f"give it a free name: {', '.join(names)}" if names else "give it another name"
    if kind is None:
        hint = (
            "Pass --if-exists overwrite (if_exists='overwrite') to replace it, --if-exists "
            f"skip to keep it, or {rename}."
        )
    else:
        hint = f"{rename[0].upper()}{rename[1:]}, or move what is there out of the way first."
    if into:
        hint = f"To put it in that folder, end the path with /: --path {path.relative}/. {hint}"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        f"{path.relative} already exists in scope {path.scope!r}" + (f" as {kind}" if kind else ""),
        hint,
    )


# -- writing -------------------------------------------------------------------------------


def make_folders_for(path: ScopedPath, *, itself: bool = False) -> list[ScopedPath]:
    """Make the folders above `path` that are missing (and `path`, with `itself`), outermost
    first, each checked as it is made; give back what was made, for `undo_folders_made`. One
    that can't be made leaves none of them behind (PATH_TOO_LONG for a path too long,
    RESOURCE_BUSY where another program holds the folder). Scopes' own folders, outside any
    scope, are `scopes.make_folders`'."""
    _, folders = above(path)
    if itself:
        folders.append(path)
    made: list[ScopedPath] = []
    try:
        for folder in folders:
            folder.mkdir()
            made.append(folder)
    except BaseException as exc:
        undo_folders_made(made)
        if isinstance(exc, OSError):
            what = folders[-1].relative
            if mapped := too_long(exc, what) or busy_error(exc, what):
                raise mapped from exc
        raise
    return made


def undo_folders_made(made: list[ScopedPath]) -> None:
    """Remove folders `make_folders_for` made, innermost first; one that gained content
    stays."""
    for folder in reversed(made):
        try:
            folder.rmdir()
        except (OSError, HandlerError):
            break


def too_long(exc: OSError, relative: str) -> HandlerError | None:
    """PATH_TOO_LONG when `exc` failed because a path is longer than the system allows."""
    return files.too_long(exc, f"{relative} can't be written")


def written(
    path: ScopedPath, write: Callable[[ScopedPath], None], *, folders_made: bool = False
) -> None:
    """Run `write(path)` once the folders above `path` are made (not looked for again with
    `folders_made`: an earlier file of the same call went there); on failure they go again,
    and a path too long is PATH_TOO_LONG, a file another program holds RESOURCE_BUSY, and
    what is at `path` where the write takes only a free name FILE_EXISTS."""
    made = [] if folders_made else make_folders_for(path)
    try:
        write(path)
    except BaseException as exc:
        undo_folders_made(made)
        if isinstance(exc, OSError):
            if isinstance(exc, FileExistsError):
                raise exists_error(path, in_the_way(path)) from exc
            if long := too_long(exc, path.relative):
                raise long from exc
            if busy := busy_error(exc, path.relative):
                raise busy from exc
        raise


def moved_in(staged: ScopedPath, *, new: bool = False) -> Callable[[ScopedPath], None]:
    """A write for `written` that moves `staged`, a file or folder in a temp scope, into
    place in one rename; `new` only where nothing is (FileExistsError)."""

    def move(path: ScopedPath) -> None:
        (path.create_from if new else path.replace_from)(staged.os_path_to_write())

    return move


def write_bytes(path: ScopedPath, data: bytes | bytearray | memoryview, *, new: bool) -> None:
    with path.open("xb" if new else "wb") as fh:
        fh.write(data)


def chunks(path: ScopedPath | OutsidePath) -> Iterator[bytes]:
    """The file at `path`, a chunk at a time: a large file is never held whole."""
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            yield chunk


def sha256_of(path: ScopedPath | OutsidePath) -> str:
    digest = hashlib.sha256()
    for chunk in chunks(path):
        digest.update(chunk)
    return digest.hexdigest()


def on_disk(path: ScopedPath) -> dict[str, Any]:
    """The size and SHA-256 of the file at `path`: a staged one, or the one a skipped write
    left there."""
    return {"size": path.stat().st_size, "sha256": sha256_of(path)}


def mkdir(target: Target) -> bool:
    """Make the folder `target` and those above it: True when it made one. A file at its
    place is FILE_EXISTS, a file above it NOT_A_FOLDER."""
    path = target.path
    refuse_file_on_the_way(path)
    if path.exists() and not path.is_dir():
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "FILE_EXISTS",
            f"{path.relative} is a file in scope {path.scope!r}, not a folder",
            "Pick another folder name, or move the file out of the way first.",
        )
    if path.is_dir():
        return False
    make_folders_for(path, itself=True)
    return True


def staged_error(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_STAGED",
        message,
        "A call stages a file in a temp scope of its session (storage.temp_create gives "
        "one) and passes its path; bring a file from outside in with: toft storage copy-in "
        "SCOPE SOURCE",
    )


def in_temp(
    cat: StorageCatalog | None, tenant: TenantContext, staged: object, session: str, what: str
) -> ScopedPath:
    """`staged`, an OS path, as a path inside a temp scope of `session`, judged on its real
    path (links followed, `..` and short names resolved); NOT_STAGED for any other, which is
    not `what` (`a file`, `a folder`)."""
    if not isinstance(staged, str) or not staged:
        raise staged_error("`staged` is not a path")
    root, real = real_path(tenant.temp / SCOPES), real_path(staged)
    inside = is_within(real, root) and not same_path(real, root)
    parts = Path(plain_spelling(real)).relative_to(plain_spelling(root)).parts if inside else ()
    row = cat.temp(parts[0]) if cat is not None and parts else None
    if row is None or row.session_id != session:
        raise staged_error(f"`staged` is not {what} inside a temp scope of this session")
    path, _ = temp.scoped(tenant, row, "/".join(parts[1:]), writable=True)
    return path


def is_regular_file(path: Path) -> bool:
    """Whether `path` is a regular file as itself: never a link, a junction or a folder."""
    try:
        found = os.lstat(path)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return False
        raise
    return regular_file(found)


def regular_file(found: os.stat_result) -> bool:
    """Whether what `lstat` found is a regular file: no link, junction or folder."""
    return stat.S_ISREG(found.st_mode) and not getattr(found, "st_reparse_tag", 0)


def staged_file(
    cat: StorageCatalog | None, tenant: TenantContext, staged: object, session: str
) -> ScopedPath:
    """`staged`, an OS path, as a regular file inside a temp scope of `session`, judged on
    its real path (links followed, `..` and short names resolved): NOT_STAGED for any other
    path, FILE_NOT_FOUND when it is missing. The path given back reads it and moves it."""
    path = in_temp(cat, tenant, staged, session, "a file")
    refuse_unstaged(path)
    return path


def refuse_unstaged(path: ScopedPath) -> None:
    """Refuse `path`, in a temp scope, when it is no regular file (`staged_file`)."""
    if not path.relative:
        raise staged_error("`staged` is a temp scope's own folder, not a file in it")
    if not is_regular_file(path.os_path_itself()):
        raise not_regular(path)


def staged_folder(
    cat: StorageCatalog | None, tenant: TenantContext, staged: object, session: str
) -> ScopedPath:
    """`staged`, an OS path, as a folder in a temp scope of `session` (the temp scope's own
    folder too), judged as `staged_file` judges a file: NOT_STAGED for anything else."""
    path = in_temp(cat, tenant, staged, session, "a folder")
    if not path.is_dir():
        raise staged_error("`staged` is not a folder")
    return path


def not_regular(path: ScopedPath) -> HandlerError:
    """Why `path`, a staged file that is no regular one, is refused: NOT_STAGED for a folder
    or a link, FILE_NOT_FOUND when it is missing."""
    if path.exists() and not path.is_file():
        return staged_error("`staged` is not a regular file (a folder, or a link)")
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        "the staged file does not exist",
        "Stage the file in the call's temp scope before writing it.",
    )


# -- the operations ------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class WriteFileParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    path: str = field(
        metadata={
            "help": "Where in the scope, e.g. raw/2026/a.csv.",
            "positional": True,
            "complete": "scope_path",
        }
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write data up to this classification into a laxer scope, once."},
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "The data's level (from its producer).", "internal": True}
    )
    staged: str | None = field(
        default=None,
        metadata={
            "help": "A file in a temp scope of the session, moved into place.",
            "internal": True,
        },
    )
    source_name: str | None = field(
        default=None,
        metadata={
            "help": "Where the file came from (a remote file's name), which the calling "
            "call's `files` rows show; storage does nothing else with it.",
            "internal": True,
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Only test where it would go (the scope, the level, --if-exists) and the "
            "source given; write nothing."
        },
    )


@dataclass(frozen=True, kw_only=True)
class MkdirParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    path: str = field(
        metadata={
            "help": "The folder in the scope, e.g. raw/2026.",
            "positional": True,
            "complete": "scope_path",
        }
    )


class WriteFile(StorageHandler):
    """Write a file into a scope whole: bytes from Python, or a staged file moved into place.
    It refuses a lake, a module's scope and a runtime, and data stricter than the scope."""

    name = "storage.write_file"
    params_cls = WriteFileParams
    history_keys = ("action", "dry_run")  # a dry run's child run reads apart from the write

    def on_handle(self, request: Request) -> Outcome:
        p: WriteFileParams = request.params
        check_names(p.path)
        self.source(p, request)
        staged = moves = None
        with read_catalog(self.tenant) as cat:
            if p.staged is not None:
                session = self.context.dispatcher.session_id
                staged = in_temp(cat, self.tenant, p.staged, session, "a file")
                moves = Moves(cat, self.tenant, staged, f"{p.scope}:{p.path}")
                if not moves.kept:
                    refuse_unstaged(staged)
            where = target(cat, self.tenant, p.scope, p.path, self.requester(request), "writing")
        if staged and moves and moves.kept:
            if moves.made("", staged, where.path):
                return Outcome(report=moves.kept[""])
            refuse_unstaged(staged)
        refuse_scope_folder(where, "raw/data.csv")
        override = level_check(where.row, p.classification, p.allow_classification)
        action = write_action(where.path, p.if_exists)
        report: dict[str, Any] = {
            "path": where.shown,
            "scope": where.row.name,
            "rel_path": where.rel,
        }
        if override:
            report["classification_override"] = override
        if action == "skipped":  # what is there, never what was refused
            report.update(on_disk(where.path))
        if p.dry_run:
            return Outcome(report={**report, "action": WOULD[action], "dry_run": True})
        if action != "skipped":
            # nothing was there: one that came since is replaced only if `overwrite` said so
            new = action == "written" and p.if_exists != "overwrite"
            if staged and moves:
                report.update(on_disk(staged))
                moves.keep({"": {**report, "action": action, "dry_run": False}})
                written(where.path, moved_in(staged, new=new))
            else:
                report.update(self.write(where.path, request.value, new=new))
        return Outcome(report={**report, "action": action, "dry_run": False})

    def source(self, p: WriteFileParams, request: Request) -> None:
        """Check the source given: bytes, or a staged file (resolved later), never both. A
        dry run with neither checks the target alone."""
        data = request.value
        if p.staged is not None:
            if data is not None:
                raise invalid_params(
                    "`staged` and a value were both given",
                    "Give one source: staged=PATH, or the bytes as the value.",
                )
            return
        if data is None and p.dry_run:
            return
        if isinstance(data, str):
            raise invalid_params("the value is text, not bytes", "Pass value=text.encode('utf-8').")
        if not isinstance(data, bytes | bytearray | memoryview):
            raise invalid_params(
                "write_file needs bytes",
                "Pass value=b'...' from Python; from the command line, copy a file in with: "
                "toft storage copy-in SCOPE SOURCE --path PATH",
            )

    def write(self, path: ScopedPath, data: Any, *, new: bool) -> dict[str, Any]:
        """Write the bytes (`new`: only where nothing is); their size and SHA-256."""
        written(path, lambda p: write_bytes(p, data, new=new))
        return {"size": path.stat().st_size, "sha256": hashlib.sha256(data).hexdigest()}


class Mkdir(StorageHandler):
    """Make a folder in a scope, with the folders above it."""

    name = "storage.mkdir"
    params_cls = MkdirParams

    def on_handle(self, request: Request) -> Outcome:
        p: MkdirParams = request.params
        check_names(p.path)
        with read_catalog(self.tenant) as cat:
            where = target(cat, self.tenant, p.scope, p.path, self.requester(request), "writing")
        refuse_scope_folder(where, "raw/2026")
        made = mkdir(where)
        report = {"scope": where.row.name, "rel_path": where.rel, "path": where.shown,
                  "created": made}  # fmt: skip
        return Outcome(report=report)


def invalid_params(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


HANDLERS = (WriteFile, Mkdir)
