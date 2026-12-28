"""Where a read's files are, and at what level (light: no reader).

Main plans a read with these functions, and the runtime finds the files again with the same
ones: the questions they ask (`storage.path`) are answered from the ticket there, so the plan
and the run see the same scope, level and files. Every file is a `ScopedPath` storage gave:
the file's own, or one inside the folder storage gave for a pattern. A pattern
(`orders_*.csv`) is one folder's regular files whose names match, in name order; a name
holding `*`, `?` or `[` that a file has exactly is that file. Messages name files and
columns, never what is in them.
"""

from __future__ import annotations

import difflib
import fnmatch
import os
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Protocol, get_args

from toft.contracts import Issue
from toft.core.classification import Classification, strictest
from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import name_problem
from toft.core.paths import LONG_PATHS_HINT, Seen, path_too_long
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.dispatch import Request
from toft.dispatch.fetch import Ask
from toft.dispatch.files import FileFormat, format_of, path_in_folder, staged_file, staged_name
from toft_files.params import SourceParams

# the plugin's feature a format needs in the runtime, beyond pyarrow (`files[excel]`)
FEATURES = {"xlsx": "excel", "xml": "xml"}
# a file name's kind, for FORMAT_MIXED: how many extensions are named before "N more"
SHOWN_KINDS = 5


class Locator(Ask, Protocol):
    """What a read asks main: a read's report (`ask`), and `storage.path`'s report with the
    `ScopedPath` it gave (`where`). While planning both are main's answers; in the runtime
    they come from the ticket, as the plan asked them."""

    def where(self, scope: str, relative: str) -> tuple[Mapping[str, Any], ScopedPath]: ...


@dataclass(frozen=True)
class Input:
    """One file to read: its path, what messages and the file column call it (its path in
    the scope, or the outside file's name), and its size."""

    path: ScopedPath
    label: str
    bytes: int
    outside: bool = False  # a copy of a file from outside toft, in the call's temp scope
    # a look at it (files.show) needs no whole file; an archive's own end tells a part of one
    may_change: bool = False
    # as a read first opened it (`reading.refuse_changed`)
    read_as: list[Seen] = field(default_factory=list, compare=False, repr=False)

    @classmethod
    def of(cls, path: ScopedPath, label: str, *, outside: bool = False) -> Input:
        """The file at `path`, a hard-linked one refused (HARD_LINKED_FILE, naming it): its
        other names may be in another tenant's folder."""
        try:
            path.refuse_hard_link()
            size = path.stat().st_size
        except HandlerError as exc:
            raise named(exc, label) from None
        return cls(path, label, size, outside)

    @classmethod
    def listed(cls, path: ScopedPath, label: str, found: os.stat_result) -> Input:
        """A regular file its folder's listing found (`found`: its lstat, taken then): one
        with other names is refused as `of` refuses it, naming it."""
        if found.st_nlink > 1:
            return cls.of(path, label)
        return cls(path, label, found.st_size)

    def report(self) -> dict[str, str | int]:
        """How the call's report names it: its path in the scope, or the outside name."""
        return {"outside" if self.outside else "path": self.label, "bytes": self.bytes}

    def os_path(self) -> ReadOnlyPath:
        """The file's read form, checked now, for a library that opens it itself (pyarrow,
        openpyxl's zip): a link swapped in since, or a hard link, is refused naming it."""
        try:
            return self.path.os_path_to_read()
        except HandlerError as exc:
            raise named(exc, self.label) from None

    def open(self) -> Any:
        """The file opened to read its bytes, checked as `os_path` is."""
        try:
            return self.path.open("rb")
        except HandlerError as exc:
            raise named(exc, self.label) from None


def named(exc: HandlerError, label: str) -> HandlerError:
    """`exc` (a scoped path's refusal, which names no file) with the file it refused."""
    return HandlerError(exc.category, exc.code, f"{label}: {exc.message}", exc.hint)


@dataclass(frozen=True)
class Found:
    """The files a read takes, in order, their format, the level of their rows, and whether
    a pattern found them."""

    inputs: tuple[Input, ...]
    format: str
    level: Classification
    warnings: tuple[Issue, ...] = ()
    pattern: bool = False


def _invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def validate(params: SourceParams) -> None:
    """`FileSource.check` and what this plugin adds: `columns` and `add_file_column` that name
    something, and no Excel 97-2003 workbook (`.xls`) read by its extension."""
    params.check()
    named_as = params.name if params.name is not None else _outside_name(params)
    if params.format is None and named_as is not None:
        last = PurePosixPath(named_as.replace("\\", "/")).name
        if last.lower().endswith(".xls"):
            raise xls_refused(last)
    if params.add_file_column is not None and not params.add_file_column.strip():
        raise _invalid(
            "`add_file_column` is empty",
            "Name the column that records each row's file, e.g. add_file_column='_file', or "
            "leave it out.",
        )
    if params.columns is None:
        return
    if not params.columns or not all(c.strip() for c in params.columns):
        raise _invalid(
            "`columns` names no column" if not params.columns else "`columns` has an empty name",
            "List the columns to read, e.g. columns=['id', 'amount'], or leave it out to read "
            "them all.",
        )
    twice = sorted({c for c in params.columns if params.columns.count(c) > 1})
    if twice:
        raise _invalid(f"`columns` names `{twice[0]}` twice", "Name each column once.")


def _outside_name(params: SourceParams) -> str | None:
    return None if params.outside is None else params.outside.given


def xls_refused(label: str) -> HandlerError:
    """XLS_NOT_SUPPORTED: an Excel 97-2003 workbook, which openpyxl cannot read."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "XLS_NOT_SUPPORTED",
        f"{label}: files does not read Excel 97-2003 workbooks (.xls)",
        "Open it in Excel or LibreOffice and save it as .xlsx, then read that file.",
    )


def options(params: SourceParams, fmt: str) -> Config | None:
    """The options of format `fmt`, checked (main does it while planning, so a mistake is
    refused before a runtime starts): an XML read must name its records."""
    if fmt == "xml" and isinstance(params.xml, Mapping) and "records" not in params.xml:
        raise _invalid(
            "an XML file is read one record per row, and xml `records` names none",
            "Name the element that repeats: xml={'records': 'orders/order'} from the root, "
            "or xml={'records': '//order'} at any depth.",
        )
    return params.options(fmt)


PATTERN = "*?["  # what makes a name a pattern, unless a file has exactly that name
# what a name holding `[` that found nothing is told
BRACKET_HINT = "`[` starts a pattern (`[ab]` is a or b); `[[]` matches a literal `[`."


def patterned(name: str | None) -> bool:
    """Whether `name` holds a pattern's character (`*`, `?` or `[`)."""
    return name is not None and any(c in name for c in PATTERN)


@dataclass(frozen=True)
class Place:
    """storage.path's answer for a read in a scope (`answer`), and the path it gave: the
    file's, or for a name holding a pattern's character its folder's."""

    answer: Mapping[str, Any]
    path: ScopedPath


def place(params: SourceParams, locator: Locator) -> Place:
    """The one question a read in a scope asks: `storage.path` of the file, or of the
    folder of a name holding a pattern's character (a pattern, or the file that has exactly
    that name). Its answer has the scope holding it, that scope's kind and level, and the
    level of everything under the path. Main and the runtime ask the same."""
    answer, path = locator.where(str(params.scope), _where(params))
    return Place(answer, path)


def _where(params: SourceParams) -> str:
    return params.dir.strip("/") if patterned(params.name) else relative(params)


def _file(params: SourceParams, found: Place) -> ScopedPath:
    """The file `params` names: storage's path of it, or for a name holding a pattern's
    character (and none Windows refuses: `is_pattern` asks first) the entry of that name in
    the folder storage gave."""
    if not patterned(params.name):
        return found.path
    return found.path / str(params.name)


def is_pattern(params: SourceParams, found: Place) -> bool:
    """Whether `name` is a pattern over the files of its folder: it holds `*`, `?` or `[`,
    and no file there has exactly that name. A file that has it is that file (`Invoice
    [2026-01].csv`), when it is a regular file, as a pattern reads: storage gated its folder
    only, so a link there is never followed. No file name holds `*` or `?` (Windows refuses
    both, and toft serves no name Windows refuses), so such a name is always a pattern."""
    if not patterned(params.name):
        return False
    if name_problem(str(params.name)) is not None:
        return True
    exact = _file(params, found)
    return exact.is_link() or not exact.is_file()


def close_names(name: str, names: Iterable[str]) -> list[str]:
    """Up to three of `names` close to `name`, never `name` itself."""
    return difflib.get_close_matches(name, [n for n in names if n != name], n=3, cutoff=0.6)


def bracket_note(name: str) -> str:
    """BRACKET_HINT, and a space, for a name holding `[` that found nothing; else nothing."""
    return f"{BRACKET_HINT} " if "[" in name else ""


def relative(params: SourceParams) -> str:
    """The file (or pattern) joined to its folder with `/`, as messages name it."""
    return path_in_folder(params.dir.strip("/"), str(params.name))


def refuse_level_from(params: SourceParams) -> None:
    """INVALID_PARAMS: a file in a scope other than the call's own temp scope is read with
    `level_from`, which stands in for the scope's level (`level`) and would hide it."""
    if params.level_from is not None:
        raise _invalid(
            "`level_from` is for a file the call itself downloaded, and this one is in a scope, "
            "which sets its level",
            "Leave `level_from` out. `classification` alone makes the rows' level stricter than "
            "their scope's.",
        )


def level(params: SourceParams, ask: Ask) -> Classification:
    """The level of the rows: the file's place, or `internal` for a file from outside
    toft; never laxer than the level the calling operation passed (`classification`). A
    shortcut's file has its caller's level alone (`level_from` says what set it): the call's
    own temp scope, where it is, has none to ask for (`refuse_level_from`: no other scope)."""
    if params.outside is not None:
        return strictest(Classification.INTERNAL, params.classification)
    if params.level_from is not None:
        return strictest(params.classification)
    answer = ask("storage.path", scope=params.scope, relative=_where(params))
    return strictest(answer["level"], params.classification)


def origin(params: SourceParams, ask: Ask) -> str:
    """What set the level: `scope:<the scope>`, `outside`, or a shortcut's caller's words."""
    if params.outside is not None:
        return "outside"
    if params.level_from is not None:
        return params.level_from
    return f"scope:{ask('storage.path', scope=params.scope, relative=_where(params))['scope']}"


def in_scope(params: SourceParams, locator: Locator) -> Found:
    """The files a read in a scope takes: one, or a pattern's. A lake's files are refused
    (LAKE_FILES_REFUSED: a table's rows are read through the dataset plugin); a missing file,
    or a pattern that matches none, is FILE_NOT_FOUND with the close names in its folder."""
    found = place(params, locator)
    refuse_lake(found.answer)
    if is_pattern(params, found):
        return _pattern(params, found)
    item, level_ = _one(params, found)
    return Found((item,), params.source_format(), level_)


def one_file(params: SourceParams, locator: Locator, reads: str) -> tuple[Input, Classification]:
    """The one file `params` names in a scope, and its level, refused as `in_scope` refuses
    it, whatever its format (files.show looks at any file). A pattern is INVALID_PARAMS:
    `reads` says what the operation does with its one file ("show looks at")."""
    params.check()  # a name that is empty, or holds a folder
    found = place(params, locator)
    refuse_lake(found.answer)
    if is_pattern(params, found):
        name = str(params.name)
        exact = ""
        if name_problem(name) is None and _file(params, found).is_link():
            exact = f"{name!r} is a link, never followed for a name holding `*`, `?` or `[`. "
        elif "[" in name:
            exact = f"No file is named exactly {name!r}, and `[` starts a pattern. "
        raise _invalid(
            f"`name` {name!r} is a pattern, and {reads} one file",
            f"{exact}Name one file; to list the files it matches: toft storage search "
            f"--scope {params.scope} --name '{name}'",
        )
    return _one(params, found)


READ_LAKE = (
    "its files are the versions of its tables, deleted rows included until they are vacuumed",
    "Read the table instead: toft dataset fetch-all ALIAS.TABLE (toft dataset tables lists them).",
)


def refuse_lake(answer: Mapping[str, Any], why: tuple[str, str] = READ_LAKE) -> None:
    """LAKE_FILES_REFUSED when `storage.path`'s `answer` is in a lake: its files are its
    tables' versions. `why` is the message's reason and the hint: a read's by default
    (files.pack's too); files.unpack's target gives its own."""
    if answer["kind"] == "lake":
        reason, hint = why
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "LAKE_FILES_REFUSED",
            f"{answer['scope']} is a lake: {reason}",
            hint,
        )


def _one(params: SourceParams, found: Place) -> tuple[Input, Classification]:
    path, label = _file(params, found), relative(params)
    if not path.is_file():
        raise _missing(params, path, label)
    level_ = strictest(found.answer["level"], params.classification)
    return Input.of(path, label), level_


def _pattern(params: SourceParams, found: Place) -> Found:
    folder, wanted = found.path, relative(params)
    if not folder.is_dir():
        raise not_found(params, wanted, [], no_folder(folder))
    entries, links = _matching(folder, str(params.name))
    if not entries:
        raise not_found(params, wanted, file_names(folder))
    fmt = _pattern_format(params, [e.name for e, _ in entries])
    inputs = tuple(
        Input.listed(e, path_in_folder(params.dir.strip("/"), e.name), found)
        for e, found in entries
    )
    level_ = strictest(found.answer["level"], params.classification)
    if not links:
        return Found(inputs, fmt, level_, pattern=True)
    skipped = Issue(
        "LINKS_SKIPPED",
        f"skipped {links} link{'s' if links > 1 else ''} matching {wanted}",
        "A pattern reads regular files only; copy the file a link points at into the folder "
        "to read it.",
    )
    return Found(inputs, fmt, level_, (skipped,), pattern=True)


def too_long(label: str) -> HandlerError:
    """PATH_TOO_LONG for a file in a scope toft can't open: Windows, with long paths off, says
    of one past its limit that it is not there, so it is never left out as deleted."""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "PATH_TOO_LONG",
        f"{label}: its path is longer than the system allows",
        LONG_PATHS_HINT,
    )


def is_link(found: os.stat_result) -> bool:
    """Whether an lstat is a link's, a junction's or another reparse point's, as a scoped
    path's own `is_link` tells."""
    return stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))


def _matching(
    folder: ScopedPath, pattern: str
) -> tuple[list[tuple[ScopedPath, os.stat_result]], int]:
    """The regular files in `folder` whose names match `pattern` (`fnmatch`: without case on
    Windows, as its file system), sorted by name, each with its lstat; and how many links
    matched. Dotfiles and `*.part` (a download not finished) are left out, as are folders. A
    name toft can't serve (`a:b.csv` made on POSIX) is its INVALID_NAME, naming the file.
    The folder is checked once, and each entry looked at in it without following a link
    (an entry's own checks cost the folder's again): every file is checked again as it is
    opened."""
    real = folder.os_path_to_read()
    entries, links = [], 0
    for entry in folder.iterdir():  # sorted by name, every entry
        name = entry.name
        if name.startswith(".") or name.endswith(".part"):
            continue
        if not fnmatch.fnmatch(name, pattern):
            continue
        if entry.note is not None:  # its name can't be served: the path's own refusal
            try:
                entry.is_file()
            except HandlerError as exc:
                raise named(exc, name) from None
        try:
            found = os.lstat(real / name)
        except FileNotFoundError as exc:
            if path_too_long(exc, real / name):  # Windows says it is not there
                raise too_long(name) from None
            continue  # gone since the folder was listed
        if is_link(found):
            links += 1
        elif stat.S_ISREG(found.st_mode):
            entries.append((entry, found))
    return entries, links


def _kinds(names: list[str]) -> str:
    """The kinds of file in `names`, by extension: `.csv and .xlsx files`, and `files with
    no extension` (five extensions at most, then how many more)."""
    suffixes = sorted({PurePosixPath(n).suffix.lower() for n in names})
    named_ = [s for s in suffixes if s]
    shown = named_[:SHOWN_KINDS]
    if len(named_) > SHOWN_KINDS:
        shown.append(f"{len(named_) - SHOWN_KINDS} more")
    text = ""
    if shown:
        text = " and ".join([", ".join(shown[:-1]), shown[-1]]) if len(shown) > 1 else shown[0]
        text += " files"
    if "" in suffixes:
        text += f"{', and ' if text else ''}files with no extension"
    return text


def _pattern_format(params: SourceParams, names: list[str]) -> str:
    """A pattern's format: `format`, the pattern's extension, or its files' if they agree."""
    given = params.format or format_of(str(params.name))
    if given is not None:
        return given
    found = {format_of(n) for n in names}
    if len(found) > 1:
        raise _invalid(
            f"the pattern {relative(params)} matches {_kinds(names)}",
            "Narrow the pattern to one kind of file (e.g. orders_*.csv), or pass format=.",
            "FORMAT_MIXED",
        )
    (fmt,) = found
    if fmt is None:
        raise _invalid(
            f"cannot tell the format of the files {relative(params)} matches",
            f"Pass format= one of: {', '.join(get_args(FileFormat))} (e.g. format='csv').",
            "FORMAT_REQUIRED",
        )
    return fmt


def staged(params: SourceParams, request: Request) -> Found:
    """The runtime's copy of an outside file, which main put in the call's temp scope while
    planning (`planner.stage`), found from the call's own params (`files.staged_file`). Its
    rows are internal, or the stricter level the calling operation passed; a
    READ_FROM_OUTSIDE warning says how to read it more than once."""
    assert params.outside is not None  # the caller read an outside file
    name = staged_name(params.outside)
    path = staged_file(request, params.outside)
    if not path.is_file():
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "STAGED_FILE_MISSING",
            f"the copy of {name} is not in the call's temp scope",
            "Main copies an outside file in before the runtime reads it; run the call again, "
            "and report it with the run id if this repeats.",
        )
    level_ = strictest(Classification.INTERNAL, params.classification)
    copied = Issue(
        "READ_FROM_OUTSIDE",
        f"read a copy of the outside file {name}, classified {level_}",
        "To read it more than once, copy it in once: toft storage copy-in SCOPE PATH",
    )
    item = Input.of(path, name, outside=True)
    return Found((item,), params.source_format(), level_, (copied,))


def downloaded(params: SourceParams, path: ScopedPath) -> Found:
    """The file a shortcut's download kept in the call's own temp scope (`path`,
    `toft.dispatch.downloads.kept_file`), at the level the calling operation passed. Nothing
    was asked of storage: main planned the read before the file was there."""
    label = str(params.name)
    if not path.is_file():
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "DOWNLOADED_FILE_MISSING",
            f"the download kept no file {label} in the call's temp scope",
            "The calling plugin's download must keep the file it fetched "
            "(toft.dispatch.downloads.Delivery); report it with the run id.",
        )
    return Found((Input.of(path, label),), params.source_format(), strictest(params.classification))


def _missing(params: SourceParams, path: ScopedPath, label: str) -> HandlerError:
    """NOT_A_FILE for a folder or a device, else FILE_NOT_FOUND with the close names."""
    if path.exists():
        if path.is_dir():
            return _invalid(
                f"{params.scope}:{label} is a folder, not a file",
                f"Name a file in it (dir={label!r}, name='a.csv'), or every file a pattern "
                "matches (name='*.csv').",
                "NOT_A_FILE",
            )
        return _invalid(
            f"{params.scope}:{label} is not a regular file", "Name a regular file.", "NOT_A_FILE"
        )
    return not_found(params, label, file_names(path.parent), no_folder(path.parent))


def no_folder(folder: ScopedPath) -> str:
    """Which folder on the way to `folder` is not there, with a close name beside it; "" when
    each is there."""
    if folder.exists():
        return ""
    while not folder.parent.exists():
        folder = folder.parent
    try:
        beside = [e.name for e in folder.parent.iterdir() if e.note is None and e.is_dir()]
    except (OSError, HandlerError):  # the search that is named next says why
        beside = []
    near = did_you_mean(folder.name, beside)
    return f"It has no folder `{folder.name}`. " + (f"{near} " if near else "")


def file_names(folder: ScopedPath) -> list[str]:
    """The names of the regular files in `folder` (dotfiles left out), for close names;
    nothing when it cannot be listed."""
    try:
        return [
            e.name
            for e in folder.iterdir()
            if not e.name.startswith(".") and e.note is None and e.is_file()
        ]
    except (OSError, HandlerError):
        return []


def not_found(
    params: SourceParams, wanted: str, names: list[str], folder: str = ""
) -> HandlerError:
    """FILE_NOT_FOUND for `wanted` (the file or pattern, with its folder) in the scope, with
    what `no_folder` says of its folder, up to three close names from the folder's files, what
    `[` does in a name, and the search that lists the folder."""
    near = close_names(str(params.name), names)
    listing = f"toft storage search --scope {params.scope} --name '*'"
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "FILE_NOT_FOUND",
        f"no file {wanted} in {params.scope}",
        folder
        + (f"Did you mean {', '.join(f'`{n}`' for n in near)}? " if near else "")
        + bracket_note(str(params.name))
        + f"To list the files: {listing}",
    )
