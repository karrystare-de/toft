"""The files a kit reads, found through storage or as the outside paths its params name.

A plan and a run find them with the same functions, so both ask storage the same questions: a
job's are answered from its ticket. Each file is one regular file: a pattern, a folder, a
lake's files and a file with other names (a hard link) are refused, before the kit runs. The
kit gets a path it can only read. Messages name a file as the call did, never what is in it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from toft.core.classification import DEFAULT_LEVEL, Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import same_name_key
from toft.core.params import Params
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
            raise _invalid(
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
        raise _invalid(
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
        return _invalid(f"{label} is no regular file", "Name one file in it.", "NOT_A_FILE")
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
            raise _invalid(
                f"two files outside toft are both called {name}",
                "The kit works on copies in one folder: copy one of them into a scope (toft "
                "storage copy-in SCOPE FILE --path NAME) and name it SCOPE:NAME.",
            )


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


def _invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)
