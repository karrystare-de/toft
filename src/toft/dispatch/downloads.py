"""Where a `download` operation puts its files: into a scope, or, in a shortcut, nowhere but
the call's own temp scope.

Every module that connects to something has a `download` with a `FileTarget`. Main plans it
with `Planner.download_targets`, and its job writes through one `Delivery`: `staging()` gives
the next file's place in the call's temp scope, and `put()` asks main to move it into the
target scope (one deferred `storage.write_file`, with the exact rules the plan granted).

A shortcut (`toft.dispatch.shortcuts`) runs the same operation as a child whose `to_scope` is
the call's own temp scope (`Planner.call_scope`), and reads the file there with a child
`files.fetch_*`. Then nothing is granted or moved: the file stays where it was staged, under
the plain name the shortcut chose, until the call ends and storage drops the temp scope. One
file only: `Delivery.refuse_many` is MULTIPLE_FILES for more, before any is downloaded.

`DownloadInto` is the params' part all of them share. What a remote source calls its file may be
known only in the job, so `fixed_name` says whether the plan can refuse one already there,
`source_name` makes the source's own name safe, and `would_write` is a dry run's answer. Which
files there are may be too (a remote folder's, for a pattern): `Delivery.already_there` then
does in the job what the plan could not, before the first is read.

`kept_file` is the reading side: the file a shortcut's download kept, for a reader whose
`scope` is the call's own temp scope and for no other scope.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import FORBIDDEN, same_name_key
from toft.dispatch import files
from toft.dispatch.values import temp_scope

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath
    from toft.dispatch.handler import HandlerContext, Request

WRITE_FILE = "storage.write_file"
# the call's temp scope in a plan that has none (explain): never a scope's name
NO_CALL_SCOPE = "(the call's temp scope)"
_FROM_SOURCE = re.compile(r"\{(?:name|stem|ext)\}")
SHOWN_FILES = 20  # how many names a refusal lists before "N more"


@dataclass(frozen=True, kw_only=True)
class DownloadInto(files.FileTarget):
    """Where a `download` writes: a `FileTarget`, and the level the call lets its scope take
    (`Planner.download_targets` reads both)."""

    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Write into a scope below the files' level, up to this one, for this call."
        },
    )


def fixed_name(params: files.DownloadTarget) -> bool:
    """Whether `to_name` alone names the file, whatever its source calls it: a file already
    there can then be refused while planning (`download_targets(sources=...)`), though the
    source's name is known only in the job."""
    return params.to_name is not None and _FROM_SOURCE.search(params.to_name) is None


def source_name(params: files.DownloadTarget, raw: str) -> str:
    """What the source calls its file, made safe (`files.safe_name`). One that can't be a
    file's name is INVALID_NAME, or `file` where the call names the file itself: the source's
    is then only told."""
    try:
        return files.safe_name(raw)
    except HandlerError as exc:
        if fixed_name(params):
            return "file"
        exc.hint = f"Name the file yourself: to_name='orders.csv'. {exc.hint}"
        raise


def would_write(request: Request, sources: Sequence[str | None]) -> list[dict[str, Any]]:
    """A dry run's `would_write`: where each of `sources` (what the source calls its files)
    would go. None is a name only the job learns: its `to_name` is None too, unless the call
    fixes it."""
    p = request.params
    folder = files.planned_dir(p, request)

    def name(source: str | None) -> str | None:
        if source is None and not fixed_name(p):
            return None
        return files.planned_name(p, request, "file" if source is None else source)

    return [
        {"source": s, "to_scope": p.to_scope, "to_dir": folder, "to_name": name(s)} for s in sources
    ]


def refuse_shared_names(names: Sequence[str], sources: Sequence[str] | None = None) -> None:
    """INVALID_PARAMS for two of a call's files written to one name (`files.NAMES_FOLD_CASE`:
    in any case, where the file system folds it): one would replace the other, or be taken for
    it. They are named as the source names them (`sources`, one for each name, made safe), or
    by their places when the call gave them itself."""
    seen: dict[str, int] = {}
    for at, name in enumerate(names):
        composed = unicodedata.normalize("NFC", name)  # storage composes every name
        key = same_name_key(name) if files.NAMES_FOLD_CASE else composed
        first = seen.setdefault(key, at)
        if first == at:
            continue
        both = (
            f"files {first + 1} and {at + 1} of this call"
            if sources is None
            else f"`{sources[first]}` and `{sources[at]}`"
        )
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{both} would both be written as {name}",
            "Give each its own name: a to_name with the source's {name} or {stem} in it, "
            "or a call for each.",
        )


def refuse_existing(scope: str, there: Sequence[str]) -> None:
    """FILE_EXISTS listing `there`, the paths of a call's files already in `scope` (the first
    SHOWN_FILES of them, and how many more)."""
    if not there:
        return
    rest = len(there) - SHOWN_FILES
    listed = ", ".join(there[:SHOWN_FILES]) + (f" and {rest} more" if rest > 0 else "")
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        f"{len(there)} file(s) of this call already exist in scope {scope!r}: {listed}",
        "Pass --if-exists overwrite (if_exists='overwrite') to replace them, --if-exists "
        "skip to keep them, or give to_dir or to_name another name.",
    )


def call_scope(temp: str | None) -> str:
    """The name of the call's own temp scope, from its folder; a stand-in without one."""
    return NO_CALL_SCOPE if temp is None else temp_scope(temp, writable=False).scope


def _in_call_scope(scope: str | None, request: Request) -> bool:
    planned = request.planned
    if planned is None or planned.temp is None or scope is None:
        return False
    return scope == call_scope(planned.temp)


def kept_file(request: Request, scope: str | None, name: str | None) -> ScopedPath | None:
    """The file `name` a shortcut's download kept, read-only, when `scope` is the call's own
    temp scope; None for any other scope, which is storage's to answer for."""
    if name is None or not _in_call_scope(scope, request):
        return None
    assert request.planned is not None and request.planned.temp is not None
    return temp_scope(request.planned.temp, writable=False) / name


class Delivery:
    """Where the files of one `download` call go. `request` is the call's (its params a
    `DownloadTarget`, planned with `Planner.download_targets`); `classification` is the
    files' level, as the plan gave it."""

    def __init__(
        self, context: HandlerContext, request: Request, *, classification: Classification
    ) -> None:
        self._context = context
        self._request = request
        self._level = classification
        self._staged = 0
        self._shortcut = _in_call_scope(request.params.to_scope, request)

    def refuse_many(self, names: Sequence[str]) -> None:
        """MULTIPLE_FILES, listing them, when the call would download more than one file
        (`names`: the source's names of all of them) for a shortcut, which reads one table.
        A plain download takes any number. Call it before the first byte is read."""
        if self._shortcut and len(names) > 1:
            raise self._many(names)

    def already_there(self, sources: Sequence[str]) -> frozenset[str]:
        """What the plan could not know when only the job learns which files there are. Call it
        with what the source calls them (each a `source_name`) before the first byte is read.
        Two written to one name are INVALID_PARAMS, whatever `if_exists` says; under `fail`
        the ones already in the scope are FILE_EXISTS, listed together. Returns the ones
        `skip` keeps as they are, which the job need not download at all. (A file that comes
        meanwhile is storage's to refuse or keep, when main moves each into place.)"""
        if self._shortcut:
            return frozenset()
        p = self._request.params
        names = [files.planned_name(p, self._request, source) for source in sources]
        refuse_shared_names(names, sources)
        if p.if_exists == "overwrite":
            return frozenset()
        folder = files.planned_dir(p, self._request)
        # the plan asked it of the folder, so the ticket answers it here
        place = self._context.dispatch("storage.path", scope=p.to_scope, relative=folder).value
        there = [at for at, name in enumerate(names) if (place / name).lexists()]
        if p.if_exists == "fail":
            refuse_existing(p.to_scope, [files.path_in_folder(folder, names[at]) for at in there])
        return frozenset(sources[at] for at in there)

    def staging(self) -> ScopedPath:
        """Where the call writes its next file: a writable path in its temp scope, under a
        name that owes nothing to the source's."""
        self._staged += 1
        if not self._shortcut:
            return files.staging_file(self._request, f"download-{self._staged}.part")
        if self._staged > 1:
            raise self._many(())
        return files.staging_file(self._request, str(self._request.params.to_name))

    def put(self, staged: ScopedPath, source_name: str, *, source: str | None = None) -> None:
        """The staged file is whole: ask main to move it into place, named after the
        source's `source_name` made safe or by the call's `to_name` (`files.planned_path`).
        `source` is what the call's report says it came from (default: `source_name`). In a
        shortcut it stays where it is."""
        if self._shortcut:
            return
        p = self._request.params
        self._context.dispatch(
            WRITE_FILE,
            scope=p.to_scope,
            path=files.planned_path(p, self._request, source_name),
            staged=str(staged.os_path_to_read()),
            if_exists=p.if_exists,
            classification=self._level,
            allow_classification=p.allow_classification,
            source_name=source_name if source is None else source,
        )

    def _many(self, names: Sequence[str]) -> HandlerError:
        operation = self._request.operation
        shown = ", ".join(FORBIDDEN.sub("_", n) for n in names[:SHOWN_FILES])
        rest = len(names) - SHOWN_FILES
        listed = f"{len(names)} files: {shown}" + (f" and {rest} more" if rest > 0 else "")
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MULTIPLE_FILES",
            f"a fetch reads one file, and this one matches {listed if names else 'more'}",
            f"Name one of them; or download them all into a scope ({operation} with "
            "to_scope=SCOPE), then read them together: files.fetch_all with that scope and a "
            "name pattern (name='orders_*.csv').",
        )
