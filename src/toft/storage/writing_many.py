"""`storage.write_files`: many staged files into a scope in one call, for a module that
unpacks or gathers many at once (hidden: no CLI command, no facade method).

A `write_file` child per file is two runs per file, the test and the write: 4,002 for an
archive of 2,000 members. Here the steps are `write_file`'s, in its order and with its code
(`toft.storage.writing`), but each is taken for every file before the next: every name, the
gate and the level, every target (`write_action`), two names for one place, every staged
file. Only then is the first one moved into place, so a refusal writes nothing. A failure
once a file is written is PARTIAL: what was written stays, listed in `written`, for the
person to keep or trash."""

from __future__ import annotations

import errno
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import IF_EXISTS_FIELD, IfExists, Outcome, Request, files
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import read_catalog
from toft.storage.scopes import CLOSE_HINT
from toft.storage.writing import (
    WOULD,
    Action,
    check_names,
    invalid_params,
    level_check,
    not_regular,
    refuse_file_on_the_way,
    regular_file,
    staged_error,
    staged_folder,
    target,
    write_action,
    written,
)


@dataclass(frozen=True, kw_only=True)
class WriteFilesParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    names: tuple[str, ...] = field(
        metadata={
            "help": "Each file's path under `dir` (run history keeps how many, not the names).",
            "unrecorded": True,
        }
    )
    dir: str = field(default="", metadata={"help": "The folder in the scope the names are under."})
    staged: str | None = field(
        default=None,
        metadata={
            "help": "A folder in a temp scope of the session holding each file at its name "
            "(needed unless dry_run).",
            "internal": True,
        },
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write data up to this level into a scope that holds less, once."},
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "The files' level (from their producer).", "internal": True}
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only test every target and say what each write would do."},
    )


@dataclass
class Placed:
    """One file of the call: its place among the names (from 1), where it goes, and what the
    write does there."""

    place: int
    path: ScopedPath
    action: Action = "written"

    @property
    def rel(self) -> str:
        return self.path.relative


class WriteFiles(StorageHandler):
    """Write many staged files into a scope in one call (for modules: files.unpack). Every
    target is tested before the first write, as storage.write_file tests one."""

    name = "storage.write_files"
    params_cls = WriteFilesParams
    hidden = True
    history_keys = ("written_count", "skipped_count", "bytes", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: WriteFilesParams = request.params
        self._names(p)
        if p.staged is None and not p.dry_run:
            raise invalid_params(
                "`staged` is needed to write: the folder holding the files",
                "Stage the files in the call's temp scope at their names and pass "
                "staged=FOLDER, or pass dry_run=True to only test the targets.",
            )
        with read_catalog(self.tenant) as cat:
            who = self.requester(request)
            folder = target(cat, self.tenant, p.scope, p.dir, who, "writing")
            staged = None
            if p.staged is not None:
                session = self.context.dispatcher.session_id
                staged = staged_folder(cat, self.tenant, p.staged, session)
        override = level_check(folder.row, p.classification, p.allow_classification)
        targets = self._targets(folder.path, p)
        sources = {} if staged is None else _sources(staged, p, targets)
        extra = {"classification_override": override} if override else {}
        kept = [t.rel for t in targets if t.action == "skipped"]
        to_write = [t for t in targets if t.action != "skipped"]
        if p.dry_run:
            extra["actions"] = {t.rel: WOULD[t.action] for t in targets}
            return Outcome(report=_report(p, [t.rel for t in to_write], kept, extra))
        return self._write(p, to_write, sources, kept, extra)

    @staticmethod
    def _names(p: WriteFilesParams) -> None:
        """Every name first, before the scope is looked for: a bad one never reaches the
        file system, and is named by its place among the names."""
        check_names(p.dir)
        for place, name in enumerate(p.names, start=1):
            check_names(name, shown=f"file {place}")

    def _targets(self, folder: ScopedPath, p: WriteFilesParams) -> list[Placed]:
        """Where each file goes and what its write does there, each target tested."""
        targets: list[Placed] = []
        for place, name in enumerate(p.names, start=1):
            try:
                path = folder / name
            except HandlerError as exc:
                raise _about(f"file {place}", exc) from None
            if path == folder:
                raise invalid_params(
                    f"file {place} names the folder itself, not a file in it",
                    "Give each file's path under `dir`, e.g. data/a.csv.",
                )
            targets.append(Placed(place, path))
        folders = _Folders(p.if_exists)
        for t in targets:
            t.action = folders.action(t.path)
        _refuse_one_place(targets, folders)
        return targets

    def _write(
        self,
        p: WriteFilesParams,
        targets: Sequence[Placed],
        sources: dict[str, Source],
        kept: list[str],
        extra: dict[str, Any],
    ) -> Outcome:
        """Move each staged file into place, as write_file moves one."""
        done: list[str] = []
        made: set[str] = set()  # the folders files of this call went to: there already
        size = 0
        problem: Issue | None = None
        for t in targets:
            source, folder = sources[t.rel], t.path.parent.relative
            try:
                written(t.path, source.move, folders_made=folder in made)
            except (HandlerError, OSError) as exc:
                error = _write_error(exc, t.rel)
                if not done:
                    raise error from None
                problem = _partly(error, p.scope, len(done))
                break
            done.append(t.rel)
            made.add(folder)
            size += source.size
        report = _report(p, done, kept, {**extra, "bytes": size})
        if problem is None:
            return Outcome(report=report)
        return Outcome(status=Status.PARTIAL, report=report, errors=(problem,))


@dataclass(frozen=True)
class Source:
    """A staged file: its path, and its size when it was looked at."""

    path: str
    size: int

    def move(self, path: ScopedPath) -> None:
        path.replace_from(self.path)


class _Folders:
    """The files of a call by their folders, each tested once. Most files of a call go where
    nothing is, many to one folder, and finding a path's real place is what takes the time
    (0.4 ms on Windows, up to 12 times for a file tested and moved on its own): so a name in
    a folder already tested takes one look, and only a name that holds a folder or a link
    takes the whole of `write_action`."""

    def __init__(self, if_exists: IfExists = "fail") -> None:
        self.if_exists = if_exists
        self.real: dict[str, str] = {}  # a folder's path in the scope: its real path

    def look(self, path: ScopedPath) -> os.stat_result | None:
        """What `path` is, a link as itself; None when nothing is there."""
        try:
            return os.lstat(os.path.join(self.at(path), path.name))
        except (FileNotFoundError, NotADirectoryError):
            return None

    def action(self, path: ScopedPath) -> Action:
        try:
            found = self.look(path)
            if found is None:
                return "written"
            if not regular_file(found) or self.if_exists == "fail":
                return write_action(path, self.if_exists)
            return "skipped" if self.if_exists == "skip" else "overwritten"
        except HandlerError as exc:
            if exc.code == "FILE_EXISTS":
                exc = _exists(path)
            raise _about(path.relative, exc) from None

    def at(self, path: ScopedPath) -> str:
        """The real path of the folder holding `path`, once it passed the gate and nothing on
        the way to it is a file."""
        folder = path.parent
        if folder.relative not in self.real:
            if not folder.is_dir():
                refuse_file_on_the_way(path)
            self.real[folder.relative] = str(folder.os_path_to_read())
        return self.real[folder.relative]

    def key(self, path: ScopedPath) -> str:
        """The one place `path` is, however it is spelled: through a link that stays in the
        scope, in Windows' short form, or in another case where the file system folds it."""
        real = os.path.join(self.at(path), path.name).replace(os.sep, "/")
        return same_name_key(real) if files.NAMES_FOLD_CASE else real


def _refuse_one_place(targets: Sequence[Placed], folders: _Folders) -> None:
    """INVALID_PARAMS for two names of one file, or a file another name needs as a folder."""
    seen: dict[str, Placed] = {}
    needed: dict[str, Placed] = {}
    for t in targets:
        key = folders.key(t.path)
        if key in seen:
            raise invalid_params(
                f"files {seen[key].place} and {t.place} are one file: {seen[key].rel}",
                "Give each file once; where case does not matter, a.csv and A.CSV are one.",
            )
        seen[key] = t
        above = key.rpartition("/")[0]
        while above and above not in needed:
            needed[above] = t
            above = above.rpartition("/")[0]
    for key, t in seen.items():
        if key in needed:
            raise invalid_params(
                f"file {t.place} is {t.rel}, which file {needed[key].place} needs as a folder",
                "Give each path once, either as a file or as a folder of others.",
            )


def _sources(
    staged: ScopedPath, p: WriteFilesParams, targets: Sequence[Placed]
) -> dict[str, Source]:
    """The staged file of each target to write, a regular file; a skipped one needs none."""
    sources: dict[str, Source] = {}
    folders = _Folders()
    for t in targets:
        if t.action == "skipped":
            continue
        path = staged / p.names[t.place - 1]
        try:
            found = folders.look(path)
            if found is None or not regular_file(found):
                raise not_regular(path)
        except HandlerError as exc:
            if exc.code in ("PATH_OUTSIDE_SCOPE", "NOT_A_FOLDER"):
                exc = staged_error("the staged file lies behind a link, or a file, on its way")
            raise _about(t.rel, exc) from None
        sources[t.rel] = Source(os.path.join(folders.at(path), path.name), found.st_size)
    return sources


def _report(
    p: WriteFilesParams, done: list[str], kept: list[str], extra: dict[str, Any]
) -> dict[str, Any]:
    return {
        "scope": p.scope,
        "written": done,
        "skipped": kept,
        "written_count": len(done),
        "skipped_count": len(kept),
        **extra,
        "dry_run": p.dry_run,
    }


def _about(which: str, exc: HandlerError) -> HandlerError:
    """`exc` about one file of many, its message starting with which."""
    if exc.message.startswith(which):
        return exc
    return HandlerError(exc.category, exc.code, f"{which}: {exc.message}", exc.hint)


def _exists(path: ScopedPath) -> HandlerError:
    """FILE_EXISTS for one file of many: it keeps its own path, so no free name helps."""
    message = f"{path.relative} already exists in scope {path.scope!r}"
    if path.is_dir():
        return HandlerError(
            ErrorCategory.CONFLICT,
            "FILE_EXISTS",
            f"{message} as a folder",
            "Move the folder out of the way first, or write into an empty folder.",
        )
    return HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        message,
        "Pass --if-exists overwrite (if_exists='overwrite') to replace it, --if-exists skip to "
        "keep it, or write into an empty folder.",
    )


def _write_error(exc: HandlerError | OSError, rel: str) -> HandlerError:
    """Why `rel` could not be moved into place, never in the system's words."""
    if isinstance(exc, HandlerError):
        return _about(rel, exc)
    if exc.errno == errno.ENOSPC:
        code, hint = "DISK_FULL", "Free space on the disk that holds TOFT_HOME, then try again."
    else:
        code = "WRITE_FAILED"
        hint = "Check that the scope's folder can be written to and its disk is there."
    return HandlerError(
        ErrorCategory.RESOURCE, code, f"{rel} could not be written ({type(exc).__name__})", hint
    )


def _partly(exc: HandlerError, scope: str, done: int) -> Issue:
    """The error that stopped the call once files were written, and what to do about them."""
    were = "1 file before it was" if done == 1 else f"{done} files before it were"
    cause = CLOSE_HINT if exc.code == "RESOURCE_BUSY" else exc.hint
    return Issue(
        exc.code,
        f"{exc.message}; {were} written",
        f"Trash them with toft storage trash {scope} PATH (each path in `written`), or keep "
        "them and run the call again with --if-exists skip (if_exists='skip') once the cause "
        f"is fixed. {cause or ''}".rstrip(),
        exc.category,
    )


HANDLERS = (WriteFiles,)
