"""Whether what a pipeline reads is newer than what its last good run read, for the lists of
pipelines (`pipeline.list` and `pipeline.overview`). It looks, and starts nothing.

**A run keeps which version it read** of each lake table (`report.read_from`), so an input is newer
when the version there now is another one. No clock can hide that, nor a table that was put back or
made anew. The versions that the run wrote itself are not newer than it. A run of an older toft
kept no version: then an input is newer when it was committed after that run began.

**What can't be known is said, and never taken for "nothing is newer".** toft knows no version of a
database, an address, a file or a lookup, nor of a table whose log can't be read. A pipeline that
reads one of them has `not_known`, whatever its other inputs say.

The run it goes by is the newest real one that ended well: one that failed may have written a part.
The steps are the latest revision's, as a run of the pipeline's name runs those (light: no
driver)."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from toft.core.names import same_name_key
from toft.core.personal import own_part
from toft.dispatch import HandlerContext
from toft_pipeline.catalog import PipelineCatalog, RunRow
from toft_pipeline.document import Step
from toft_pipeline.touches import Source, SourceKind, sources, touched

if TYPE_CHECKING:
    from toft_pipeline.saved import PipelineLine

SHOWN = 3  # inputs that a line of text names


class InputState(StrEnum):
    """What is said first of a pipeline's inputs; the first that holds, in this order."""

    IN_PERSONAL = "in_personal"  # one of personal's, whose tables a tenant can't look at
    NEVER_RAN = "never_ran"
    NO_GOOD_RUN = "no_good_run"  # it ran, and no run ended well
    NEWER = "newer"
    NOT_RUN = "not_run"  # its latest revision has not run to its end since it was saved
    AFTER = "after"  # a pipeline that writes one of its inputs has to run first
    NOT_KNOWN = "not_known"
    NONE_NEWER = "none_newer"


@dataclass(frozen=True, kw_only=True)
class NewerTable:
    """A lake table with a newer version than the run read, and when that was committed (None: its
    commit gives no time)."""

    table: str
    at: str | None


@dataclass(frozen=True, kw_only=True)
class Inputs:
    """What is known of a pipeline's inputs: its `state`, the tables that are `newer` than its last
    good run, what is `not_known` of the rest, the pipelines it should run `after` as they write
    what it reads, and when that good run began (`last_good_at`; None: there was none)."""

    state: InputState
    last_good_at: str | None = None
    newer: tuple[NewerTable, ...] = ()
    not_known: tuple[Source, ...] = ()
    after: tuple[str, ...] = ()


# of a pipeline whose steps can't be read
UNREAD = Inputs(state=InputState.NOT_KNOWN, not_known=(Source(SourceKind.STEPS, ""),))


# of one of personal's in a tenant's list: a tenant can't look at personal's tables
IN_PERSONAL = Inputs(state=InputState.IN_PERSONAL)


def inputs_of(
    context: HandlerContext,
    catalog: PipelineCatalog,
    pipelines: Iterable[tuple[PipelineLine, Sequence[Step] | None]],
) -> dict[str, Inputs]:
    """What is known of the inputs of a level's `pipelines`, each with its latest revision's steps
    (None: they can't be read), by the pipelines' ids."""
    good, found = catalog.every_last_good_run(), {}
    compared: list[_Ran] = []
    for line, steps in pipelines:
        if steps is None:
            found[line.id] = UNREAD
        elif (run := good.get(line.id)) is None:
            ran = line.last_run is not None
            found[line.id] = Inputs(state=InputState.NO_GOOD_RUN if ran else InputState.NEVER_RAN)
        else:
            compared.append(_Ran(line, steps, run))
    versions = _Versions(context)
    for one in _judged(compared, versions):
        found[one.line.id] = one.inputs
    _told_after(compared, found)
    return found


class _Versions:
    """The versions that lake tables are at, each asked for once."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        self.known: dict[str, Mapping[str, Any]] = {}
        self.missing: dict[str, None] = {}

    def at(self, table: str, version: int | None = None) -> Mapping[str, Any] | None:
        """What `dataset.newest` says of the table, or of one version of it; None when it has not
        been asked yet: `ask` does."""
        name = table if version is None else f"{table}@{version}"
        if name not in self.known:
            self.missing[name] = None
        return self.known.get(name)

    def ask(self) -> bool:
        """Ask for all that was missing, in one call; whether there was any. When that fails, all
        of them can't be told, and the list is shown all the same."""
        asked, self.missing = list(self.missing), {}
        if asked:
            told = self.context.read("dataset.newest", check=False, tables=asked)
            said = {one["table"]: one for one in told.report.get("tables", ())}
            self.known |= {name: said.get(name, {"problem": told.errors}) for name in asked}
        return bool(asked)


class _Ran:
    """A pipeline with a good run, and what its latest revision reads."""

    def __init__(self, line: PipelineLine, steps: Sequence[Step], run: RunRow) -> None:
        self.line, self.run = line, run
        self.reads = [(step.id, source) for step in steps for source in sources(step)]
        self.writes = {_key(name) for step in steps if (name := touched(step).writes) is not None}
        self.inputs = UNREAD

    def judge(self, versions: _Versions) -> None:
        newer: dict[str, NewerTable] = {}
        not_known: dict[Source, None] = {}
        for step, source in self.reads:
            found = source
            if source.kind is SourceKind.TABLE:
                found = self._newer(step, source, versions)
            if isinstance(found, NewerTable):
                newer.setdefault(_key(found.table), found)
            elif found is not None:
                not_known[found] = None
        self.inputs = Inputs(
            state=self._state(newer, not_known),
            last_good_at=self.run.started_at,
            newer=tuple(newer.values()),
            not_known=tuple(not_known),
        )

    def _state(self, newer: Collection[str], not_known: Collection[Source]) -> InputState:
        if newer:
            return InputState.NEWER
        if self.run.rev != self.line.rev:
            return InputState.NOT_RUN
        return InputState.NOT_KNOWN if not_known else InputState.NONE_NEWER

    def _newer(
        self, step: str | None, source: Source, versions: _Versions
    ) -> NewerTable | Source | None:
        """The table that a step reads, when what is there is newer than what the run read; None
        when it is not, and the source itself when nobody can tell."""
        now = versions.at(source.name, source.version)
        if now is None or now["problem"] is not None:
            return replace(source, version=None)
        reads = self._read(step, source.name)
        if reads is None:
            return _not_told(source)
        for read in reads or [None]:
            found = _newer_than(read, source, now, self.run, versions)
            if found is not None:
                return found
        return None

    def _read(self, step: str | None, table: str) -> list[Mapping[str, Any]] | None:
        """What the run kept of its reads of the table: the step's own when it ran these steps, and
        all of them when it ran another revision's. Nothing in it: it kept none, as an older toft
        didn't. None: the step read nothing, as the run was given the value it makes, or what was
        kept can't be read."""
        lines = self.run.steps
        if self.run.rev != self.line.rev:
            kept = [line["read"] for line in lines if _is_read(line.get("read"))]
            return [one for one in kept if _key(one["table"]) == _key(table)]
        line = next((one for one in lines if one.get("id") == step), None)
        if line is None or type(line.get("rows")) is not int:
            return None
        if "read" not in line:
            return []
        return [line["read"]] if _is_read(line["read"]) else None


def _newer_than(
    read: Mapping[str, Any] | None,
    source: Source,
    now: Mapping[str, Any],
    run: RunRow,
    versions: _Versions,
) -> NewerTable | Source | None:
    """The table, when what is there `now` is newer than what the run `read` of it (None: it kept
    no version); None when it is not, and the source itself when nobody can tell."""
    table, version = source.name, now["version"]
    if source.version is not None or (read is not None and version <= read["version"]):
        return _committed(source, now, run) if read is None else _another(source, now, read)
    own = _written(table, run)
    since = -1 if read is None else read["version"]
    others = next((v for v in range(version, since, -1) if v not in own), None)
    if others == version:
        newest = NewerTable(table=table, at=now["at"])
        return _committed(source, now, run) if read is None else newest
    # the run wrote the newest itself, unless another table has its number now
    at = _when(now["at"])
    if at is None or run.finished_at is None:
        return _not_told(source)
    if not _when(run.started_at) <= at <= _when(run.finished_at):
        return NewerTable(table=table, at=now["at"])
    if others is None:
        return _not_told(source) if read is None else None
    then = versions.at(table, others)
    if then is None or then["problem"] is not None:
        return _not_told(source) if read is None else NewerTable(table=table, at=None)
    return _committed(source, then, run) if read is None else NewerTable(table=table, at=then["at"])


def _written(table: str, run: RunRow) -> set[int]:
    """The versions of the table that the run wrote."""
    return {
        version
        for one in run.writes
        if _key(str(one.get("table"))) == _key(table) and type(version := one.get("version")) is int
    }


def _another(
    source: Source, now: Mapping[str, Any], read: Mapping[str, Any]
) -> NewerTable | Source | None:
    """The table when the version there is not the one that was read, which its number alone does
    not say: a table that is made anew counts from 0 again."""
    if now["version"] == read["version"]:
        if not now["version_id"] or not read.get("version_id"):
            return _not_told(source)
        if now["version_id"] == read["version_id"]:
            return None
    return NewerTable(table=source.name, at=now["at"])


def _committed(source: Source, now: Mapping[str, Any], run: RunRow) -> NewerTable | Source | None:
    """The table when its version was committed since the run began: of one that kept no version."""
    at = _when(now["at"])
    if at is None:
        return _not_told(source)
    return NewerTable(table=source.name, at=now["at"]) if at >= _when(run.started_at) else None


def _not_told(source: Source) -> Source:
    """That the run does not say what it read of the table."""
    return replace(source, kind=SourceKind.NOT_KEPT, version=None)


def _judged(compared: Sequence[_Ran], versions: _Versions) -> Sequence[_Ran]:
    """Each with its `inputs`. What it asks of the tables is known only once it is judged, and a
    second look may need a version that the first one named."""
    asked = True
    while asked:
        for one in compared:
            one.judge(versions)
        asked = versions.ask()
    return compared


# what a pipeline is in that has to run, before one that reads what it writes
_STALE = (InputState.NEWER, InputState.NOT_RUN, InputState.AFTER)


def _told_after(compared: Sequence[_Ran], found: dict[str, Inputs]) -> None:
    """Say of each pipeline which others it should run after: those that write a table it reads,
    and have to run themselves. That goes on from one to the next, and round a circle once."""
    writers: dict[str, list[_Ran]] = {}
    for one in compared:
        for table in one.writes:
            writers.setdefault(table, []).append(one)
    before = {
        one.line.id: [
            other
            for table in {
                _key(source.name)
                for _, source in one.reads
                if source.kind is SourceKind.TABLE and source.version is None
            }
            for other in writers.get(table, ())
            if other is not one
        ]
        for one in compared
    }
    went_on = True
    while went_on:
        went_on = False
        for one in compared:
            id_, inputs = one.line.id, found[one.line.id]
            first = {o.line.name for o in before[id_] if found[o.line.id].state in _STALE}
            if len(first) != len(inputs.after):
                stale = inputs.state in _STALE
                state = inputs.state if stale else InputState.AFTER
                found[id_] = replace(inputs, state=state, after=tuple(sorted(first)))
                went_on = True


def _is_read(kept: Any) -> bool:
    """Whether it is what a run keeps of a table it read; the catalog may hold anything."""
    return (
        isinstance(kept, Mapping)
        and isinstance(kept.get("table"), str)
        and type(kept.get("version")) is int
    )


def _key(table: str) -> str:
    return same_name_key(own_part(table))


def _when(at: str | None) -> datetime | None:
    return None if at is None else datetime.fromisoformat(at)


# -- in words ------------------------------------------------------------------------------------

_KINDS = {
    SourceKind.TABLE: "table {}, which can't be read",
    SourceKind.NOT_KEPT: "what the last run read of {}",
    SourceKind.DATABASE: "database {}",
    SourceKind.ADDRESS: "address {}",
    SourceKind.FILES: "files in {}",
    SourceKind.LOOKUP: "lookup {}",
    SourceKind.OTHER: "step {}",
    SourceKind.STEP: "step {}, which this toft can't read",
    SourceKind.STEPS: "its steps can't be read",
}


_STATES = {
    InputState.IN_PERSONAL: "Shown in personal",
    InputState.NEVER_RAN: "Never ran",
    InputState.NO_GOOD_RUN: "No run ended well",
    InputState.NOT_RUN: "Not run to its end since it was saved",
    InputState.NONE_NEWER: "No input is newer",
}


def in_words(inputs: Inputs, now: datetime) -> str:
    """What a list of pipelines says of one's inputs, a line, with times as this computer's clock
    shows them. What is not known is said beside what is newer."""
    said = [_STATES[inputs.state]] if inputs.state in _STATES else []
    if inputs.newer:
        newer = [f"{one.table}, {_clock(one.at, now)}" for one in inputs.newer]
        said.append(f"Inputs newer: {_few(newer)}")
    if inputs.after:
        said.append(f"Run first: {_few(inputs.after)}")
    if inputs.not_known:
        unknown = [_KINDS[one.kind].format(one.name) for one in inputs.not_known]
        said.append(f"Not known: {_few(unknown)}")
    return ". ".join(said)


def _few(named: Sequence[str]) -> str:
    more = len(named) - SHOWN
    return "; ".join([*named[:SHOWN], *([f"and {more} more"] if more > 0 else [])])


def _clock(at: str | None, now: datetime) -> str:
    """A moment as a clock shows it: the time alone for one of today."""
    if at is None:
        return "at a time not known"
    then, today = datetime.fromisoformat(at).astimezone(), now.astimezone()
    return then.strftime("%H:%M" if then.date() == today.date() else "%Y-%m-%d %H:%M")
