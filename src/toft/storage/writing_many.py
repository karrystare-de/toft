"""`storage.write_files`: many staged files into a scope in one call, for a module that
unpacks or gathers many at once (hidden: no CLI command, no facade method).

A `write_file` child per file is two runs per file, the test and the write: 4,002 for an
archive of 2,000 members. Here the steps are `write_file`'s, in its order and with its code
(`toft.storage.writing`), but each is taken for every file before the next: every name, the
gate and the level, every target (`write_action`), two names for one place, every staged
file. Only then is the first one moved into place, so a refusal writes nothing. Moving
thousands takes seconds: unless `if_exists` is `overwrite`, a file that came meanwhile is
never replaced (FILE_EXISTS). A failure once a file is written is PARTIAL: what was written
stays, listed in `written`, for the person to keep or trash.

`storage.write_staged` is for the files a job staged, each of which its plan granted by itself: a
part of them in one call, each tested and written in turn as `write_file` does, so that what the
call says of each is what a call for it alone would say."""

from __future__ import annotations

import errno
import functools
import os
from collections.abc import Callable, Iterator, Sequence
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
from toft.storage.temp_moves import Moves, Notes
from toft.storage.writing import (
    WOULD,
    Action,
    Target,
    check_names,
    exists_error,
    in_temp,
    in_the_way,
    invalid_params,
    level_check,
    not_regular,
    on_disk,
    on_existing,
    read_only_error,
    refuse_file_on_the_way,
    refuse_scope_folder,
    refuse_unstaged,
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
        metadata={"help": "Write data up to this classification into a laxer scope, once."},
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
        marked: list[ScopedPath] = []
        for t in targets:
            try:
                t.action = folders.action(t.path)
            except HandlerError as exc:
                if exc.code != "FILE_READ_ONLY":
                    raise
                marked.append(t.path)
        if marked:  # all at once: a person takes the mark from them, or from none
            raise read_only_error(marked, one_of_many=True)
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
                return on_existing(path, found, self.if_exists, one_of_many=True)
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


# -- the files of a job --------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class WriteStagedParams(Params):
    scope: str = field(metadata=SCOPE_FIELD)
    paths: tuple[str, ...] = field(metadata={"help": "Where in the scope each file goes."})
    staged: tuple[str, ...] = field(
        metadata={
            "help": "Each file, in a temp scope of the session, in the order of `paths`.",
            "internal": True,
        }
    )
    source_names: tuple[str | None, ...] = field(
        default=(),
        metadata={
            "help": "Where each came from (a remote file's name), for run history; storage does "
            "nothing else with it.",
            "internal": True,
        },
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write data up to this classification into a laxer scope, once."},
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "The files' level (from their producer).", "internal": True}
    )


@dataclass(frozen=True)
class Ready:
    """A file that passed every test: where it goes, what `write_file` says of it once it is
    there, and the OS path of the staged file to move (None: it is skipped, or was moved by a
    session that died)."""

    where: ScopedPath
    report: dict[str, Any]
    source: str | None = None


class WriteStaged(StorageHandler):
    """Write the files a job staged into a scope, one after another, each as storage.write_file
    writes one (for main, which writes a call's many files in parts). The first that can't be
    written ends the call: PARTIAL once one before it is there."""

    name = "storage.write_staged"
    params_cls = WriteStagedParams
    hidden = True
    child_only = True
    history_keys = ("written_count", "skipped_count", "bytes")

    def on_handle(self, request: Request) -> Outcome:
        p: WriteStagedParams = request.params
        if not p.paths or len(p.paths) != len(p.staged):
            raise invalid_params(
                f"{len(p.paths)} path(s) for {len(p.staged)} staged file(s)",
                "Give each staged file its path, in the same order.",
            )
        check_names(p.paths[0])  # as write_file: before the scope is looked for
        done: list[dict[str, Any]] = []
        problem: HandlerError | None = None
        with read_catalog(self.tenant) as cat, HeldFolders() as held:
            folder = target(cat, self.tenant, p.scope, "", self.requester(request), "writing")
            override = level_check(folder.row, p.classification, p.allow_classification)
            extra = {"classification_override": override} if override else {}
            session, notes = self.context.dispatcher.session_id, Notes(cat, self.tenant)
            find = functools.partial(in_temp, cat, self.tenant, session=session, what="a file")
            files = _Staged(p, folder, extra, find, notes)
            while problem is None and files.left:
                ready, refused = files.ready()
                if not ready:
                    problem = refused
                    break  # else it is tested again at its turn: somebody may take it away
                if any(file.source is not None for file in ready):
                    notes.keep()
                before = len(done)
                problem = self._write(p, ready, files, held, done)
                files.again(len(ready) - (len(done) - before))
        if problem is not None and not done:
            raise problem
        skipped = sum(said["action"] == "skipped" for said in done)
        report = {
            "scope": folder.row.name,
            "files": done,
            "written_count": len(done) - skipped,
            "skipped_count": skipped,
            "bytes": sum(said["size"] for said in done if said["action"] != "skipped"),
        }
        if problem is None:
            return Outcome(report=report)
        return Outcome(Status.PARTIAL, report=report, errors=(Issue.from_error(problem),))

    @staticmethod
    def _write(
        p: WriteStagedParams,
        ready: Sequence[Ready],
        files: _Staged,
        held: HeldFolders,
        done: list[dict[str, Any]],
    ) -> HandlerError | None:
        """Move each file into place, what is said of it into `done`; why one could not be. Ends
        before one of whose place another program made something else since it was tested."""
        for file in ready:
            if files.changed(file):
                return None
            if file.source is not None:
                move = _move(file.source, held, new=p.if_exists != "overwrite")
                try:
                    written(file.where, move)
                except HandlerError as exc:
                    return exc
                except OSError as exc:
                    return _write_error(exc, file.where)
            done.append(file.report)
        return None


class _Staged:
    """The files of a call that are still to be written, in order."""

    def __init__(
        self,
        p: WriteStagedParams,
        folder: Target,
        extra: dict[str, Any],
        find: Callable[[str], ScopedPath],
        notes: Notes,
    ) -> None:
        self._p, self._folder, self._extra, self._notes = p, folder, extra, notes
        self._folders = _Folders(p.if_exists)
        self._find = find  # a folder of staged files, by its OS path: looked for once
        self._temps: dict[str, tuple[ScopedPath, str]] = {}
        self._place = 0

    @property
    def left(self) -> bool:
        return self._place < len(self._p.paths)

    def ready(self) -> tuple[list[Ready], HandlerError | None]:
        """The next ones that pass every test, and why the one after them does not. They end
        before one whose place an earlier one of them changes (the same file, or a folder of its
        path): what is there is seen only once that one is written."""
        found: list[Ready] = []
        taken: set[str] = set()  # the places of `found`
        needed: set[str] = set()  # the folders above them
        try:
            for at in range(self._place, len(self._p.paths)):
                where = self._where(self._p.paths[at])
                key = self._folders.key(where.path)
                above = set(_above(key))
                if key in taken or key in needed or not above.isdisjoint(taken):
                    return found, None
                found.append(self._tested(where, at))
                self._place += 1
                taken.add(key)
                needed |= above
        except HandlerError as exc:
            return found, exc
        return found, None

    def again(self, many: int) -> None:
        """The last `many` that were `ready` are still to be written: they are tested again."""
        self._place -= many

    def changed(self, file: Ready) -> bool:
        """Whether a write would now do something else there than when `file` was tested."""
        action = file.report["action"]
        if file.source is None and action != "skipped":  # it is there: a session moved it
            return False
        try:
            return bool(self._action(file.where) != action)
        except HandlerError:
            return True

    def _action(self, path: ScopedPath) -> Action:
        found, rule = self._folders.look(path), self._p.if_exists
        if found is None:
            return "written"
        if regular_file(found) and rule != "fail":
            return on_existing(path, found, rule)
        return write_action(path, rule)

    def _where(self, path: str) -> Target:
        check_names(path)
        where = Target(self._folder.row, self._folder.path / path, self._folder.folder)
        refuse_scope_folder(where, "raw/data.csv")
        refuse_file_on_the_way(where.path)
        return where

    def _tested(self, where: Target, at: int) -> Ready:
        os_folder, name = os.path.split(self._p.staged[at])
        if os_folder not in self._temps:
            found = self._find(os_folder)
            self._temps[os_folder] = (found, str(found.os_path_to_read()))
        folder, real = self._temps[os_folder]
        source, to = folder / name, f"{self._p.scope}:{self._p.paths[at]}"
        moved = self._notes.moved(source, where.path, to)
        if moved is not None:
            return Ready(where.path, moved)
        try:
            refuse_unstaged(source)
        except HandlerError as exc:
            if exc.code == "PATH_OUTSIDE_SCOPE":
                exc = staged_error("`staged` is a link that leads out of its temp scope")
            raise exc from None
        action = self._action(where.path)
        skipped = action == "skipped"
        report = {
            "path": where.shown,
            "scope": where.row.name,
            "rel_path": where.rel,
            **self._extra,
            **on_disk(where.path if skipped else source),
            "action": action,
            "dry_run": False,
        }
        if skipped:
            return Ready(where.path, report)
        self._notes.add(source, to, report)
        return Ready(where.path, report, os.path.join(real, source.name))


def _above(key: str) -> Iterator[str]:
    """Each folder above `key`, a real path with `/` between names."""
    while "/" in key:
        key = key.rpartition("/")[0]
        yield key


HANDLERS = (WriteFiles, WriteStaged)
