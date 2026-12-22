"""`storage.write_files`: many staged files into a scope in one call, for a module that
unpacks or gathers many at once (hidden: no CLI command, no facade method).

A `write_file` child per file is two runs per file, the test and the write: 4,002 for an
archive of 2,000 members. Here the steps are `write_file`'s, in its order and with its code
(`toft.storage.writing`), but each is taken for every file before the next: every name, the
gate and the level, every target (`write_action`), two names for one place, every staged
file. Only then is the first one moved into place, so a refusal writes nothing. Moving
thousands takes seconds: unless `if_exists` is `overwrite`, a file that came meanwhile is
never replaced (FILE_EXISTS). A failure once a file is written is PARTIAL: what was written
stays, listed in `written`, for the person to keep or trash."""

from __future__ import annotations

import errno
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.scoped_paths import HeldFolders, ScopedPath
from toft.dispatch import IF_EXISTS_FIELD, IfExists, Outcome, Request, files
from toft.storage.base import SCOPE_FIELD, StorageHandler
from toft.storage.catalog import read_catalog
from toft.storage.scopes import CLOSE_HINT
from toft.storage.temp_moves import Moves
from toft.storage.writing import (
    ON_EXISTING,
    WOULD,
    Action,
    check_names,
    exists_error,
    in_the_way,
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
            staged = moves = None
            if p.staged is not None:
                session = self.context.dispatcher.session_id
                staged = staged_folder(cat, self.tenant, p.staged, session)
                moves = Moves(cat, self.tenant, staged, folder.where)
        override = level_check(folder.row, p.classification, p.allow_classification)
        extra = {"classification_override": override} if override else {}
        before = moves.made_of(p.names, staged, folder.path) if staged and moves else {}
        written_before = [(folder.path / name).relative for name in before]
        p = replace(p, names=tuple(n for n in p.names if n not in before))
        try:
            targets = self._targets(folder.path, p)
            sources = {} if staged is None else _sources(staged, p, targets)
        except HandlerError as exc:
            if not before:
                raise
            report = _report(p, written_before, [], {**extra, "bytes": sum(before.values())})
            return Outcome(status=Status.PARTIAL, report=report, errors=(Issue.from_error(exc),))
        kept = [t.rel for t in targets if t.action == "skipped"]
        to_write = [t for t in targets if t.action != "skipped"]
        if p.dry_run:
            extra["actions"] = {t.rel: WOULD[t.action] for t in targets}
            return Outcome(report=_report(p, [t.rel for t in to_write], kept, extra))
        if moves:
            sizes = {p.names[t.place - 1]: sources[t.rel].size for t in to_write}
            moves.keep({**before, **sizes})
        extra["bytes"] = sum(before.values())
        return self._write(p, to_write, sources, kept, extra, written_before)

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
        done: list[str],
    ) -> Outcome:
        """Move each staged file into place, as write_file moves one, after those `done`."""
        made: set[str] = set()  # the folders files of this call went to: there already
        size = extra["bytes"]
        problem: Issue | None = None
        with HeldFolders() as folders:
            for t in targets:
                source, folder = sources[t.rel], t.path.parent.relative
                move = _move(source.path, folders, new=p.if_exists != "overwrite")
                try:
                    written(t.path, move, folders_made=folder in made)
                except (HandlerError, OSError) as exc:
                    error = _write_error(exc, t.path)
                    if not done:
                        raise error from None
                    problem = _partly(error, t.path, p, len(done))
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


def _move(source: str, folders: HeldFolders, *, new: bool) -> Callable[[ScopedPath], None]:
    """A write for `written` that moves the staged file `source` into place, its folder held
    for the next file too; `new` only where nothing is (FileExistsError)."""

    def move(path: ScopedPath) -> None:
        try:
            folders.of(path).move_in(source, path.name, new=new)
        except BaseException:
            folders.close()  # a folder made for this file goes again, once nothing holds it
            raise

    return move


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
            if regular_file(found) and self.if_exists != "fail":
                return ON_EXISTING[self.if_exists]
            return write_action(path, self.if_exists, one_of_many=True)
        except HandlerError as exc:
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


def _write_error(exc: HandlerError | OSError, path: ScopedPath) -> HandlerError:
    """Why the file for `path` could not be moved there, never in the system's words."""
    rel = path.relative
    if isinstance(exc, HandlerError):
        if exc.code == "FILE_EXISTS":  # it came since the targets were tested
            return exists_error(path, in_the_way(path), one_of_many=True)
        return _about(rel, exc)
    if exc.errno == errno.ENOSPC:
        code, hint = "DISK_FULL", "Free space on the disk that holds TOFT_HOME, then try again."
    else:
        code = "WRITE_FAILED"
        hint = "Make sure that the scope's folder can be written to and its disk is there."
    return HandlerError(
        ErrorCategory.RESOURCE, code, f"{rel} could not be written ({type(exc).__name__})", hint
    )


def _partly(exc: HandlerError, path: ScopedPath, p: WriteFilesParams, done: int) -> Issue:
    """The error that stopped the call at `path` once files were written, and what to do.
    The rule that finishes the call is its own: after `overwrite`, `skip` would keep the old
    files and say success. A call with `fail` finds its own files there, and skips them."""
    were = "1 file before it was" if done == 1 else f"{done} files before it were"
    rule = "overwrite" if p.if_exists == "overwrite" else "skip"
    if exc.code == "FILE_EXISTS" and in_the_way(path) is None:
        then = ", which keeps that file as it is"
    else:
        cause = CLOSE_HINT if exc.code == "RESOURCE_BUSY" else exc.hint
        then = f" once the cause is fixed. {cause or ''}".rstrip()
    return Issue(
        exc.code,
        f"{exc.message}; {were} written",
        f"Trash them with toft storage trash {p.scope} PATH (each path in `written`), or keep "
        f"them and run the call again with --if-exists {rule} (if_exists='{rule}'){then}",
        exc.category,
    )


HANDLERS = (WriteFiles,)
