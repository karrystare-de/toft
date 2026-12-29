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
`Delivery.named` makes the source's own name safe, and `would_download` is a dry run's answer.
Which files there are may be known only in the job too (a remote folder's, for a pattern): then
`Delivery.already_there` does there what the plan could not, before the first is read, and
`Downloading` brings them one after another, held to the call's limits. What a source calls a
file is never trusted: `shown` is how a report or a message says it. A source that may give two
files one name (two messages that each hold an `invoice.pdf`) says what each is part of: a label,
which goes into the name, so that `skip` takes neither for the other.

`kept_file` is the reading side: the file a shortcut's download kept, for a reader whose
`scope` is the call's own temp scope and for no other scope.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING, Any, Protocol

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.ids import new_id
from toft.core.names import same_name_key
from toft.core.sizes import human_size
from toft.dispatch import files
from toft.dispatch.handler import Outcome
from toft.dispatch.values import temp_scope

if TYPE_CHECKING:
    from toft.core.scoped_paths import ScopedPath
    from toft.dispatch.handler import HandlerContext, Request

WRITE_FILE = "storage.write_file"
# the call's temp scope in a plan that has none (explain): never a scope's name
NO_CALL_SCOPE = "(the call's temp scope)"
_FROM_SOURCE = re.compile(r"\{(?:name|stem|ext)\}")
SHOWN_FILES = 20  # how many names a refusal lists before "N more", and a call's failures
SHOWN_ROWS = 1_000  # how many of the files `skip` kept a report shows: they count to no limit


@dataclass(frozen=True, kw_only=True)
class DownloadInto(files.FileTarget):
    """Where a `download` writes: a `FileTarget`, and the level the call lets its scope take
    (`Planner.download_targets` reads both)."""

    allow_classification: Classification | None = field(
        default=None,
        metadata={
            "help": "Write files up to this classification into a laxer scope, for this call."
        },
    )


def fixed_name(params: files.DownloadTarget) -> bool:
    """Whether `to_name` alone names the file, whatever its source calls it: a file already
    there can then be refused while planning (`download_targets(sources=...)`), though the
    source's name is known only in the job."""
    return params.to_name is not None and _FROM_SOURCE.search(params.to_name) is None


def part_name(job: str, delivery: str, number: int) -> str:
    """What the `Delivery` with the id `delivery` calls its file `number` until it is moved into
    place, in the temp scope of the ticket whose run is `job`. A job may have several, in one
    handler too, and each file waits there until the job ends, so the id is in it. No source knows
    `job`, so no name of a source's is ever one of these."""
    return f"download-{job}-{delivery}-{number}.part"


def is_part_name(name: str, job: str) -> bool:
    """Whether `name` is one `part_name` gives in the ticket whose run is `job`."""
    own = rf"download-{re.escape(job)}-[0-9A-Za-z]{{26}}-[1-9]\d{{0,8}}\.part"
    return re.fullmatch(own, name) is not None


def shown(name: str) -> str:
    """What a source calls a file, as a report or a message shows it. A byte that is no UTF-8
    is written out (`caf\\xe9.csv`), so two such names are told apart; `?` stands for a character
    that would move a terminal's cursor or change how the rest reads."""
    name = files.bytes_written_out(name, "\\x")
    return "".join(c if c.isprintable() else "?" for c in name)


def listed(names: Sequence[str]) -> str:
    """The first SHOWN_FILES of a source's `names`, as `shown`, and how many more."""
    rest = len(names) - SHOWN_FILES
    return ", ".join(map(shown, names[:SHOWN_FILES])) + (f" and {rest} more" if rest > 0 else "")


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


def labelled(name: str, label: str) -> str:
    """The safe `name` with `label` before its extension: `invoice_m1.pdf`."""
    dot = name.rfind(".")
    stem, ext = (name[:dot], name[dot:]) if dot > 0 else (name, "")
    return f"{stem}_{label}{ext}"


def would_write(request: Request, sources: Sequence[str | None]) -> list[dict[str, Any]]:
    """A dry run's `would_write`: where each of `sources` (what the source calls its files)
    would go. None is a name only the job learns: its `to_name` is None too, unless the call
    fixes it."""
    p = request.params
    folder = files.planned_dir(p, request)

    def name(source: str | None) -> str | None:
        if source is None and not fixed_name(p):
            return None
        safe = "file" if source is None else source_name(p, source)
        return files.planned_name(p, request, safe)

    return [
        {
            "source": None if s is None else shown(s),
            "to_scope": p.to_scope,
            "to_dir": folder,
            "to_name": name(s),
        }
        for s in sources
    ]


def would_download(request: Request, sources: Sequence[str | None], asked: str) -> Outcome:
    """A dry run of a download from a profile: `would_write`, and that nothing was asked of
    `asked` (`the server`), so what is not there is not known."""
    report = {
        "profile": request.params.profile,
        "dry_run": True,
        "would_write": would_write(request, sources),
        "note": f"{asked} was asked nothing: a file that is not there fails when the call runs",
    }
    return Outcome(report=report)


def refuse_shared_names(
    names: Sequence[str], sources: Sequence[str] = (), safe: Sequence[str] = ()
) -> None:
    """INVALID_PARAMS for two of a call's files written to one name (`files.NAMES_FOLD_CASE`:
    in any case, where the file system folds it): one would replace the other, or be taken for
    it. `sources` are what the source calls them, one for each name, and `safe` what those are
    made safe (`source_name`); without them the call gave the files itself, and they are told by
    their places."""
    first = _shared(names)
    if first is None:
        return
    one, other = first
    if not sources:
        both = f"files {one + 1} and {other + 1} of this call"
    else:
        both = f"`{shown(sources[one])}` and `{shown(sources[other])}`"
    fix = (
        "Give each its own name: a to_name with the source's {name} or {stem} in it, or a call "
        "for each."
    )
    if safe and _shared([safe[one], safe[other]]):
        # {name} is the same for both too: no to_name of one call can part them
        fix = (
            "Give one of them a call of its own: its name, and a to_name no other file has. Then "
            "the others: a pattern that leaves it out ([!x] is any character but x), or their "
            "names one by one."
        )
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        f"{both} would both be written as {names[other]}",
        fix,
    )


def _shared(names: Sequence[str]) -> tuple[int, int] | None:
    """The places of the first two of `names` that are one file here."""
    seen: dict[str, int] = {}
    for at, name in enumerate(names):
        composed = unicodedata.normalize("NFC", name)  # storage composes every name
        key = same_name_key(name) if files.NAMES_FOLD_CASE else composed
        first = seen.setdefault(key, at)
        if first != at:
            return first, at
    return None


def refuse_existing(scope: str, there: Sequence[str]) -> None:
    """FILE_EXISTS listing `there`, the paths of a call's files already in `scope` (the first
    SHOWN_FILES of them, and how many more)."""
    if not there:
        return
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        f"{len(there)} file(s) of this call already exist in scope {scope!r}: {listed(there)}",
        "Pass --if-exists overwrite (if_exists='overwrite') to replace them, --if-exists "
        "skip to keep them, or give to_dir or to_name another name.",
    )


def too_many_files(module: str, profile: str, count: int, most: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TOO_MANY_FILES",
        f"with profile {profile!r}, {count:_} files are to come, and one download brings {most:_} "
        "at most",
        f"{_NARROWER} raise the {module} config's `max_files`.",
    )


def too_much_data(module: str, profile: str, size: int, most: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TOO_MUCH_DATA",
        f"with profile {profile!r}, the files come to {human_size(size)}, and one download brings "
        f"{human_size(most)} at most",
        f"{_NARROWER} raise the {module} config's `max_download_bytes`.",
    )


_NARROWER = (
    "Give a narrower pattern (with --if-exists skip, the files already there don't count), or"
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
        self.request = request
        self._level = classification
        self._id = new_id()
        self._staged = 0
        self._shortcut = _in_call_scope(request.params.to_scope, request)
        self._skipped: list[dict[str, Any]] = []

    def named(self, raw: str, label: str = "") -> str:
        """What the source calls its file (`raw`), made safe (`source_name`), once the name the
        file would get from it was tested too: INVALID_NAME before the file is read. `label`
        (plain letters and digits) says what the file is part of, where the source may call two
        of them the same: it goes before the extension, whatever else the call matches, so a
        file has the same name in every call."""
        name = source_name(self.request.params, raw)
        if label:
            name = labelled(name, label)
        files.planned_name(self.request.params, self.request, name)
        return name

    def refuse_many(self, names: Sequence[str], one: str = "") -> None:
        """MULTIPLE_FILES, listing them, when the call would download more than one file
        (`names`: the source's names of all of them) for a shortcut, which reads one table.
        `one` is what names the first alone, in the operation's own options. A plain download
        takes any number. Call it before the first byte is read."""
        if self._shortcut and len(names) > 1:
            raise self._many(names, one)

    def already_there(
        self, names: Sequence[str], sources: Sequence[str] | None = None
    ) -> frozenset[str]:
        """What the plan could not know when only the job learns which files there are. Call it
        with their `names` (each a `named`) before the first byte is read; `sources` are what
        the source calls them, where a message or a row says it (default: `names`). Two written
        to one name are INVALID_PARAMS, whatever `if_exists` says; under `fail` the ones already
        in the scope are FILE_EXISTS, listed together. Returns the ones `skip` keeps as they
        are, which the job need not download at all: the report shows them (`kept`). (A file
        that comes meanwhile is storage's to refuse or keep, when main moves each into place.)"""
        if self._shortcut:
            return frozenset()
        p, sources = self.request.params, names if sources is None else sources
        to_names = [files.planned_name(p, self.request, name) for name in names]
        refuse_shared_names(to_names, sources, names)
        if p.if_exists == "overwrite":
            return frozenset()
        folder = files.planned_dir(p, self.request)
        # the plan asked it of the folder, so the ticket answers it here
        place = self._context.dispatch("storage.path", scope=p.to_scope, relative=folder).value
        paths = [files.path_in_folder(folder, name) for name in to_names]
        if p.if_exists == "fail":
            there = zip(paths, to_names, strict=True)
            refuse_existing(p.to_scope, [path for path, n in there if (place / n).lexists()])
            return frozenset()
        kept = [at for at, name in enumerate(to_names) if (place / name).is_file()]
        for at in kept[:SHOWN_ROWS]:
            source, size = shown(sources[at]), (place / to_names[at]).stat().st_size
            row = files.download_row(
                source, p.to_scope, paths[at], size=size, sha256=None, action="skipped"
            )
            self._skipped.append(row)
        return frozenset(names[at] for at in kept)

    def kept(self) -> dict[str, Any]:
        """What the call's report says of the files `skip` kept: `files`, a row each (the first
        SHOWN_ROWS; main adds those it moved into place), like the one storage gives for a file
        it skips, but `sha256` is None: the file was not read. Nothing when it kept none."""
        return {"files": self._skipped} if self._skipped else {}

    def staging(self) -> ScopedPath:
        """Where the call writes its next file: a writable path in its temp scope, under a
        name that owes nothing to the source's."""
        self._staged += 1
        if not self._shortcut:
            planned = self.request.planned
            job = "" if planned is None else planned.run_id  # with none, refused just below
            return files.staging_file(self.request, part_name(job, self._id, self._staged))
        if self._staged > 1:
            raise self._many(())
        return files.staging_file(self.request, str(self.request.params.to_name))

    def put(self, staged: ScopedPath, source_name: str, *, source: str | None = None) -> None:
        """The staged file is whole: ask main to move it into place, named after the
        source's `source_name` made safe or by the call's `to_name` (`files.planned_path`).
        `source` is what the call's report says it came from (default: `source_name`). In a
        shortcut it stays where it is."""
        if self._shortcut:
            return
        p = self.request.params
        self._context.dispatch(
            WRITE_FILE,
            scope=p.to_scope,
            path=files.planned_path(p, self.request, source_name),
            staged=str(staged.os_path_to_read()),
            if_exists=p.if_exists,
            classification=self._level,
            allow_classification=p.allow_classification,
            source_name=source_name if source is None else source,
        )

    def _many(self, names: Sequence[str], one: str = "") -> HandlerError:
        operation = self.request.operation
        many = f"{len(names)} files: {listed(names)}" if names else "more"
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MULTIPLE_FILES",
            f"a fetch reads one file, and this one matches {many}",
            f"Name one of them{one and f' ({one})'}; or download them all into a scope "
            f"({operation} with to_scope=SCOPE), then read them together: files.fetch_all with "
            "that scope and a name pattern (name='orders_*.csv').",
        )


class SourceFile(Protocol):
    """A file as its source says it, before it is read: what the source calls it, and how
    large it says it is (None: it does not say)."""

    @property
    def name(self) -> str: ...

    @property
    def size(self) -> int | None: ...


_OWN_CALL = "Bring it in a call of its own, which gives it another name: to_name='orders.csv'."


def _name(file: SourceFile) -> str:
    return file.name


class Downloading:
    """The files of one download, one after another, when the source has them all known in the
    job. One that fails does not stop the others, unless it is the only one, or its code is in
    `last`: after such a failure no other file can come (the connection is gone). `max_files` and
    `max_bytes` are the module config's `max_files` and `max_download_bytes`."""

    def __init__(
        self,
        delivery: Delivery,
        *,
        profile: str,
        max_files: int,
        max_bytes: int,
        last: Collection[str] = (),
    ) -> None:
        self._delivery, self._profile = delivery, profile
        self._max_files, self._max_bytes = max_files, max_bytes
        self._last = {"DISK_FULL", "TOO_MUCH_DATA", *last}
        self._module = delivery.request.operation.partition(".")[0]
        self._failed: list[HandlerError] = []
        self._matched = self._kept = self._came = self._bytes = 0
        self._one_only = False

    def take[F: SourceFile](
        self,
        sources: Sequence[F],
        read: Callable[[F, IO[bytes], int], int],
        *,
        label: Callable[[F], str] | None = None,
        told: Callable[[F], str] | None = None,
        own_call: Callable[[F], str] | None = None,
        lost: Sequence[HandlerError] = (),
    ) -> None:
        """Download `sources`: `read(file, sink, room)` writes one into `sink`, `room` bytes at
        most, and gives its size. What can be known of them all is refused before the first
        byte: two of one name, the ones already in the scope, and too many or too much of the
        rest. `label` says what a file is part of, where names alone don't tell files apart
        (`Delivery.named`), and `told` how a person knows it (default: its name). `own_call` is
        the hint for one whose name no file can have, and which the call's others keep from a
        `to_name` of its own: the call that brings it alone, under another name. `lost` is why
        the source could not say what else there is: each fails the call as a file does."""
        self._matched, self._one_only = len(sources), len(sources) + len(lost) == 1
        said = told or _name
        for exc in lost:
            self._keep(exc)
        named: list[tuple[F, str]] = []
        for file in sources:
            try:
                named.append((file, self._name(file, said(file), label(file) if label else "")))
            except HandlerError as exc:
                if not self._one_only:
                    exc.hint = own_call(file) if own_call else _OWN_CALL
                self._keep(exc)
        there = self._delivery.already_there([n for _, n in named], [said(f) for f, _ in named])
        self._kept = len(there)
        wanted = [(file, name) for file, name in named if name not in there]
        if len(wanted) > self._max_files:
            raise too_many_files(self._module, self._profile, len(wanted), self._max_files)
        size = sum(file.size or 0 for file, _ in wanted)
        if size > self._max_bytes:
            raise too_much_data(self._module, self._profile, size, self._max_bytes)
        for file, name in wanted:
            try:
                self._one(file, name, shown(said(file)), read)
            except HandlerError as exc:
                if exc.code in self._last and len(wanted) > 1:
                    left = len(wanted) - self._came
                    add_hint(
                        exc,
                        f"{self._came} file(s) came and {left} did not: with --if-exists skip "
                        "(if_exists='skip') the same call brings only the rest.",
                    )
                self._keep(exc)
                if exc.code in self._last:
                    break

    def outcome(
        self, report: Mapping[str, Any], level: Classification, warnings: Sequence[Issue] = ()
    ) -> Outcome:
        """The call's: `report`, and in it how many files matched, how many bytes came, and a
        row for each file `skip` kept (main adds one for each it moved into place: only then is
        a file written)."""
        done = self._came or self._kept
        if self._kept > SHOWN_ROWS:
            shortened = Issue(
                "LIST_SHORTENED",
                f"{self._kept:_} file(s) were already there and are kept: the report shows the "
                f"first {SHOWN_ROWS:_} of them",
            )
            warnings = (*warnings, shortened)
        return Outcome(
            Status.SUCCESS if not self._failed else Status.PARTIAL if done else Status.FAILED,
            {
                **report,
                "matched": self._matched,
                "bytes": self._bytes,
                **self._delivery.kept(),
                "dry_run": False,
            },
            warnings=tuple(warnings),
            errors=self._issues(),
            metrics={"bytes": self._bytes, "files": self._came},
            classification=level,
        )

    def _name(self, file: SourceFile, said: str, label: str) -> str:
        try:
            return self._delivery.named(file.name, label)
        except HandlerError as exc:
            exc.message = f"`{shown(said)}`, as its source calls it: {exc.message}"
            raise

    def _one[F: SourceFile](
        self, file: F, name: str, said: str, read: Callable[[F, IO[bytes], int], int]
    ) -> None:
        staged = self._delivery.staging()
        with files.onto_disk(staged, said) as sink:  # nothing is kept of a file that fails
            size = read(file, sink, self._max_bytes - self._bytes)
        self._delivery.put(staged, name, source=said)
        self._came, self._bytes = self._came + 1, self._bytes + size

    def _keep(self, exc: HandlerError) -> None:
        """The call goes on without the file, unless it is the only one."""
        if self._one_only:
            raise exc
        self._failed.append(exc)

    def _issues(self) -> tuple[Issue, ...]:
        told = [Issue.from_error(exc) for exc in self._failed[:SHOWN_FILES]]
        if (rest := len(self._failed) - len(told)) > 0:
            told[-1] = Issue.from_error(self._failed[-1])  # what stopped the call, if anything
            told.append(
                Issue("MORE_FILES_FAILED", f"{rest} more file(s) failed", "Fix these first.")
            )
        return tuple(told)
