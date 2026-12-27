"""The files a kit reads, found through storage or as the outside paths its params name.

A plan and a run find them with the same functions, so both ask storage the same questions: a
job's are answered from its ticket. Each file is one regular file: a pattern, a folder, a
lake's files and a file with other names (a hard link) are refused, before the kit runs. The
kit gets a path it can only read, which its own code can get around (`str(path)`), so each file
is looked at before the kit runs and after it (`kept`): one it changed fails the call. Messages
name a file as the call did, never what is in it.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from toft.core.classification import DEFAULT_LEVEL, Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.paths import at_rest, held_open
from toft.core.scoped_paths import OutsidePath, ScopedPath, scope_path
from toft.core.shell import word
from toft.dispatch.files import (
    FileSource,
    path_in_folder,
    split_dir_name,
    staged_file,
    staged_name,
    validate_outside,
)
from toft_toolkit.params import Shape

if TYPE_CHECKING:
    from toft.dispatch import HandlerContext, Planner, Request

# storage.path's answer for a path in a scope, and the path it gave
type Where = Callable[[str, str], tuple[Mapping[str, Any], ScopedPath]]


@dataclass(frozen=True)
class Given:
    """One file as the call names it: the kit's field it is for, `param` as a message says it
    (`layout`, `inputs 2`), and a path in a scope or one outside toft."""

    field: str
    param: str
    scope: str = ""
    relative: str = ""
    outside: OutsidePath | None = None


@dataclass(frozen=True)
class File:
    """A file the kit reads: `path` is what it opens (in a dry run's job, only its name),
    `label` what a report and a message call it, `name` its own name, and its level."""

    given: Given
    path: PurePath
    label: str
    name: str
    level: Classification


def given_of(shape: Shape, params: Params) -> list[Given]:
    """The files `params` name, in the order of the kit's fields. INVALID_PARAMS for a source
    that names no file, or two."""
    found: list[Given] = []
    for item in shape.inputs:
        if item.own is None:
            found += _source(item.field, params, item.required)
            continue
        value = getattr(params, item.own)
        paths = value if isinstance(value, tuple) else (value,) if value is not None else ()
        if item.required and not paths:
            raise invalid(
                f"`{item.own}` names no file",
                f"Give {item.own} a file: SCOPE:DIR/NAME, or a path outside toft.",
            )
        for at, path in enumerate(paths, start=1):
            param = f"{item.own} {at}" if item.many else item.own
            held = scope_path(path.given)
            if held is None:
                found.append(Given(item.field, param, outside=path))
            else:
                found.append(Given(item.field, param, *held))
    return found


def _source(field: str, params: Any, required: bool) -> Iterator[Given]:
    """The file `scope`, `dir` and `name` (or `outside`) name, by the rules of every read's
    source. None when the kit can do without and nothing names one."""
    source = FileSource(
        scope=params.scope, dir=params.dir, name=params.name, outside=params.outside
    )
    if not required and source == FileSource():
        return
    source.check()
    if source.outside is not None:
        yield Given(field, "outside", outside=source.outside)
    else:
        assert source.scope is not None and source.name is not None  # check() saw to it
        folder = source.dir.strip("/")
        yield Given(field, "name", source.scope, path_in_folder(folder, source.name))


def find(files: Sequence[Given], where: Where, request: Request | None = None) -> list[File]:
    """Each of `files`, there and readable now. With `request`, a job's: an outside file is the
    copy main staged for it. LAKE_FILES_REFUSED, FILE_NOT_FOUND, NOT_A_FILE or HARD_LINKED_FILE
    otherwise."""
    return [_in_scope(g, where) if g.outside is None else _outside(g, request) for g in files]


def _in_scope(given: Given, where: Where) -> File:
    folder, name = split_dir_name(given.relative)
    if any(c in name for c in "*?"):
        raise invalid(
            f"`{given.param}` is a pattern, and a kit reads the files it is given",
            "Name one file; for several, a call for each.",
        )
    answer, path = where(given.scope, given.relative)
    label = f"{given.scope}:{path.relative}"
    if answer["kind"] == "lake":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "LAKE_FILES_REFUSED",
            f"{answer['scope']} is a lake: its files are the versions of its tables",
            "Read a table with dataset, or write its rows to a file first: toft dataset "
            "fetch-all, then toft files write.",
        )
    if not path.is_file():
        raise _missing(given, where, folder, name, path, label)
    try:
        real = path.os_path_to_read()
    except HandlerError as exc:  # it names no file
        raise HandlerError(exc.category, exc.code, f"{label}: {exc.message}", exc.hint) from None
    return File(given, real, label, path.name, Classification(answer["level"]))


def _missing(
    given: Given, where: Where, folder: str, name: str, path: ScopedPath, label: str
) -> HandlerError:
    if path.exists():
        return invalid(f"{label} is no regular file", "Name one file in it.", "NOT_A_FILE")
    try:
        there = [p.name for p in path.parent.iterdir()]
    except (OSError, HandlerError):
        there = []
    listing = f"toft storage search --scope {word(given.scope)} --name '*'"
    near = did_you_mean(name, there)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no file {label}",
        f"{near} To list the files: {listing}".strip(),
    )


def _outside(given: Given, request: Request | None) -> File:
    path = given.outside
    assert path is not None
    if request is not None and request.planned is not None:  # main looked at it, and staged it
        name = staged_name(path)
        dry = getattr(request.params, "dry_run", False)
        real = PurePath(name) if dry else staged_file(request, path).os_path_to_read()
        return File(given, real, name, name, DEFAULT_LEVEL)
    try:
        validate_outside(path)
    except HandlerError as exc:
        if given.param != "outside":
            exc.message = exc.message.replace("`outside`", f"`{given.param}`")
            if exc.code == "FILE_NOT_FOUND":  # as likely a file in a scope, its scope left out
                exc.hint = f"For a file in a scope, give SCOPE:DIR/NAME. {exc.hint}"
        raise
    return File(given, path.os_path_to_read(), path.name, path.name, DEFAULT_LEVEL)


def stage(files: Sequence[File], planner: Planner) -> None:
    """Copy each outside file into the job's temp scope, once. INVALID_PARAMS for two that would
    be one file there."""
    copied: dict[str, str] = {}  # the name each has there -> the text the call gave
    for file in files:
        path = file.given.outside
        if path is None:
            continue
        name = staged_name(path)
        key = same_name_key(name)
        if key not in copied:
            copied[key] = path.given
            planner.stage(path)
        elif copied[key] != path.given:
            raise invalid(
                f"two files outside toft are both called {name}",
                "The kit works on copies in one folder: copy one of them into a scope (toft "
                "storage copy-in SCOPE FILE --path NAME) and name it SCOPE:NAME.",
            )


# -- what the kit left of them ----------------------------------------------------------------

SMALL = 1 << 20  # bytes: a file up to this size is compared by its content too


@dataclass(frozen=True)
class _Seen:
    """A file as it was: which file it is, its size and the time it was changed, and the hash
    of a small one's content (a change can keep the other three)."""

    stat: tuple[int, int, int, int]
    digest: bytes | None


@contextmanager
def kept(files: Sequence[File], kit: str) -> Iterator[None]:
    """The kit runs in here. RESOURCE_BUSY or SOURCE_NOT_READABLE before it does, for a file
    it could not read; KIT_CHANGED_INPUT after it, however it ended, when one is not as it
    was."""
    before = [_seen(file) for file in files]
    try:
        yield
    except Exception:  # what it did to a file matters more than why it stopped
        _refuse_changed(files, before, kit)
        raise
    _refuse_changed(files, before, kit)


def _seen(file: File) -> _Seen:
    try:
        with file.path.open("rb") as raw:
            look = partial(os.fstat, raw.fileno())
            found, digest = look(), None
            if found.st_size <= SMALL:
                digest = hashlib.sha256(raw.read()).digest()
            else:  # its size and time alone will tell, so not before a change shows in them
                at_rest(look)
                found = look()
    except OSError as exc:
        raise unreadable(exc, file.label) or exc from None
    return _Seen(_stat(found), digest)


def _stat(found: os.stat_result) -> tuple[int, int, int, int]:
    return found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns


def _refuse_changed(files: Sequence[File], before: Sequence[_Seen], kit: str) -> None:
    changed = [f.label for f, was in zip(files, before, strict=True) if _differs(f, was)]
    if changed:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "KIT_CHANGED_INPUT",
            f"{', '.join(dict.fromkeys(changed))} changed while kit {kit} read it, so none of "
            "the kit's files was kept",
            "toft has no copy of it as it was: look at it, and get it again from where it "
            "came. If another program wrote it meanwhile, run the call again; else the kit's "
            "script did, and needs fixing.",
        )


def _differs(file: File, was: _Seen) -> bool:
    try:
        if _stat(os.stat(file.path)) != was.stat:
            return True
        return was.digest is not None and _seen(file) != was
    except HandlerError:  # held open just now, and nothing says it changed
        return False
    except OSError:  # it is gone
        return True


def busy(exc: BaseException, files: Sequence[File]) -> HandlerError | None:
    """RESOURCE_BUSY when `exc` is a file another program holds open, named when it is one of
    `files`; None for anything else. Any other file's name may come from the data."""
    if not held_open(exc):
        return None
    name = getattr(exc, "filename", None)
    label = next((f.label for f in files if str(f.path) == str(name)), "a file the kit uses")
    return unreadable(exc, label)


def unreadable(exc: BaseException, label: str) -> HandlerError | None:
    """RESOURCE_BUSY or SOURCE_NOT_READABLE when `exc` is why the file `label` can't be read;
    None for anything else."""
    if held_open(exc):
        return HandlerError(
            ErrorCategory.RESOURCE,
            "RESOURCE_BUSY",
            f"{label} is open in another program",
            "Close the program that has it open (Excel holds a file it shows), then run it again.",
        )
    if isinstance(exc, PermissionError):
        return HandlerError(
            ErrorCategory.PERMISSION,
            "SOURCE_NOT_READABLE",
            f"{label} can't be read: no permission to read it",
            "Make the file readable to you, then run it again.",
        )
    return None


# -- finding and handing them on --------------------------------------------------------------


def values(shape: Shape, files: Sequence[File]) -> dict[str, Any]:
    """The kit's own fields for the files it reads: a path, a tuple of them, or nothing."""
    out: dict[str, Any] = {}
    for item in shape.inputs:
        paths = tuple(f.path for f in files if f.given.field == item.field)
        if item.many:
            out[item.field] = paths
        elif paths:
            out[item.field] = paths[0]
    return out


def asked_by(context: HandlerContext) -> Where:
    """`storage.path` where the kit runs: a child call, which a job's ticket answers."""

    def where(scope: str, relative: str) -> tuple[Mapping[str, Any], ScopedPath]:
        found = context.dispatch("storage.path", scope=scope, relative=relative)
        return found.report, found.value

    return where


def planned_by(planner: Planner) -> Where:
    """`storage.path` while planning, its answers kept for the job."""

    def where(scope: str, relative: str) -> tuple[Mapping[str, Any], ScopedPath]:
        answer = planner.ask("storage.path", scope=scope, relative=relative)
        return answer, planner.path(scope, relative)

    return where


def invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)
