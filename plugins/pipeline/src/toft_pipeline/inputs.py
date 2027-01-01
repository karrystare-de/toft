"""Whether what a pipeline reads is newer than what its last good run read, for the lists of
pipelines (`pipeline.list` and `pipeline.overview`). It looks, and starts nothing.

**A run keeps which version it read** of each lake table (`report.read_from`), so an input is newer
when the version there now is another one. No clock can hide that, nor a table that was put back or
made anew. The versions that the run wrote itself are not newer than it. A run of an older toft
kept no version: then an input that was committed after that run began is newer, and of any other
nobody can tell, as a clock may have been wrong, or an older table of the name put back. Which
tables a saved query over the lakes reads, its run kept too (`report.query_read`), and each of them
is an input like any other.

**What can't be known is said, and never taken for "nothing is newer".** toft knows no version of a
database, an address, a file or a lookup, nor of a table whose log can't be read. A pipeline that
reads one of them has `not_known`, whatever its other inputs say, and so has one that writes a
table whose contract can't be tested, as its next run is refused.

The run it goes by is the last real one that ended well: one that failed may have written a part.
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
from toft_pipeline.catalog import ENDED_WELL, RUNNING, PipelineCatalog, RunRow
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
    OTHER_REVISION = "other_revision"  # its last good run was not of its latest revision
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
    what it reads, and when that good run began (`last_good_at`; None: there was none) and of which
    revision it was (`last_good_rev`)."""

    state: InputState
    last_good_at: str | None = None
    last_good_rev: int | None = None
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
    ran: list[_Ran] = []
    for line, steps in pipelines:
        if steps is None:
            found[line.id] = UNREAD
        elif line.last_run is None:
            found[line.id] = Inputs(state=InputState.NEVER_RAN)
        else:
            ran.append(_Ran(line, steps, good.get(line.id)))
    compared = [one for one in ran if one.run is not None]
    _judged(compared, _Versions(context), _untested(context, compared))
    found |= {one.line.id: one.inputs for one in ran}
    _told_after(ran, found)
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


def _untested(context: HandlerContext, ran: Iterable[_Ran]) -> Mapping[str, Source]:
    """The tables that no pipeline can write now, as their contract can't be tested: it can't be
    read, or a table that it looks at is gone. By each one's key."""
    written = {key: name for one in ran for key, name in one.writes.items()}
    if not written:
        return {}
    told = context.read("dataset.contracts", check=False)
    if not told.ok:
        return {key: Source(SourceKind.CONTRACT, name) for key, name in written.items()}
    return {
        _key(one["table"]): Source(SourceKind.CONTRACT, one["table"])
        for one in told.report["contracts"]
        if not one["readable"] or any(o["must"] and not o["there"] for o in one["others"])
    }


class _Ran:
    """A pipeline that ran, with its last good `run` if it has one, and what its latest revision
    reads and writes."""

    def __init__(self, line: PipelineLine, steps: Sequence[Step], run: RunRow | None) -> None:
        self.line, self.run = line, run
        self.reads = [(s.id, one) for s in steps for one in self._sources(s)]
        written = [name for step in steps if (name := touched(step).writes) is not None]
        self.writes = {_key(name): name for name in written}
        self.inputs = Inputs(state=InputState.NO_GOOD_RUN)

    def _sources(self, step: Step) -> list[Source]:
        """What a step reads, as its own run tells it of a query over the lakes: each table that
        the query read; or the query itself, when the run does not tell, or was of a revision whose
        query may have been another."""
        if self.run is None:
            return []
        found = []
        for source in sources(step):
            read = None
            if source.kind is SourceKind.QUERY and self.run.rev == self.line.rev:
                read = self._query_read(step.id)
            found += [source] if read is None else read
        return found

    def _query_read(self, step: str | None) -> list[Source] | None:
        line = next((one for one in self.run.steps if one.get("id") == step), {})
        kept = line.get("query_read")
        if not isinstance(kept, list) or not all(map(_is_read, kept)):
            return None
        return [
            Source(SourceKind.TABLE, one["table"], one["version"] if one.get("names") else None)
            for one in kept
        ]

    @property
    def goes_first(self) -> bool:
        """Whether its own last run left it to run again, whatever its inputs are."""
        return self.run is None or self.line.last_status not in (ENDED_WELL, RUNNING)

    def judge(self, versions: _Versions, untested: Mapping[str, Source]) -> None:
        newer: dict[str, NewerTable] = {}
        not_known: dict[Source, None] = {
            untested[key]: None for key in self.writes if key in untested
        }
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
            last_good_rev=self.run.rev,
            newer=tuple(newer.values()),
            not_known=tuple(not_known),
        )

    def _state(self, newer: Collection[str], not_known: Collection[Source]) -> InputState:
        if newer:
            return InputState.NEWER
        if self.run.rev != self.line.rev:
            return InputState.OTHER_REVISION
        return InputState.NOT_KNOWN if not_known else InputState.NONE_NEWER

    def _newer(
        self, step: str | None, source: Source, versions: _Versions
    ) -> NewerTable | Source | None:
        """The table that a step reads, when what is there is newer than what the run read; None
        when it is not, and the source itself when nobody can tell."""
        now = versions.at(source.name, source.version)
        if now is None or now["problem"] is not None:
            return replace(source, version=None)
        reads = self._read(step, source)
        if reads is None:
            return _not_told(source)
        for read in reads:
            found = _newer_than(read, source, now, self.run, versions)
            if found is not None:
                return found
        if reads:
            return None
        told = _committed(source, now, self.run)  # another revision's run, which did not read it
        return told if isinstance(told, NewerTable) else None

    def _read(self, step: str | None, source: Source) -> list[Mapping[str, Any] | None] | None:
        """What the run kept of its reads of the table: the step's own when it ran these steps, and
        all of them when it ran another revision's. A None in it: the run kept no version, as an
        older toft didn't. None for it all: the step read nothing, as the run was given the value
        it makes, or what was kept can't be read."""
        lines = self.run.steps
        if self.run.rev != self.line.rev:
            if not any("read" in line for line in lines):
                return [None]
            kept = [one for line in lines for one in _reads_of(line)]
            return [one for one in kept if _key(one["table"]) == _key(source.name)]
        line = next((one for one in lines if one.get("id") == step), None)
        if line is None or type(line.get("rows")) is not int:
            return None
        if "read" not in line:
            return [None]
        return [one for one in _reads_of(line) if _is_of(source, one)] or None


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


def _committed(source: Source, now: Mapping[str, Any], run: RunRow) -> NewerTable | Source:
    """The table when its version was committed since the run began, for a run that kept none; else
    nobody can tell: the clock that wrote either time may have been wrong, and an older table may
    have been put back."""
    at = _when(now["at"])
    if at is None or at < _when(run.started_at):
        return _not_told(source)
    return NewerTable(table=source.name, at=now["at"])


def _not_told(source: Source) -> Source:
    """That the run does not say what it read of the table."""
    return replace(source, kind=SourceKind.NOT_KEPT, version=None)


def _judged(compared: Sequence[_Ran], versions: _Versions, untested: Mapping[str, Source]) -> None:
    """Give each its `inputs`. What it asks of the tables is known only once it is judged, and a
    second look may need a version that the first one named."""
    asked = True
    while asked:
        for one in compared:
            one.judge(versions, untested)
        asked = versions.ask()


# what a pipeline is in that has to run, before one that reads what it writes
_STALE = (InputState.NEWER, InputState.OTHER_REVISION, InputState.AFTER)


def _told_after(ran: Sequence[_Ran], found: dict[str, Inputs]) -> None:
    """Say of each pipeline which others it should run after: those that write a table it reads,
    and have to run themselves, as their inputs are newer or their last run did not end well. That
    goes on from one to the next, and round a circle once. One that nobody ever ran is a draft, and
    no other waits for it."""
    writers: dict[str, list[_Ran]] = {}
    for one in ran:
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
        for one in ran
    }
    stale = {one.line.id for one in ran if one.goes_first or one.inputs.state in _STALE}
    went_on = True
    while went_on:
        went_on = False
        for one in ran:
            id_, inputs = one.line.id, found[one.line.id]
            first = {other.line.name for other in before[id_] if other.line.id in stale}
            if len(first) != len(inputs.after):
                state = inputs.state if inputs.state in _STALE else InputState.AFTER
                found[id_] = replace(inputs, state=state, after=tuple(sorted(first)))
                stale.add(id_)
                went_on = True


def _reads_of(line: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """What a step's line keeps of the tables it read: one, or those of its query."""
    of_query = line.get("query_read")
    kept = [line.get("read"), *(of_query if isinstance(of_query, list) else ())]
    return [one for one in kept if _is_read(one)]


def _is_of(source: Source, read: Mapping[str, Any]) -> bool:
    """Whether a step read this of `source`. A query may read a table as it is now and an older
    version of it that it names, and each is an input of its own."""
    if "names" in read and source.version != (read["version"] if read["names"] else None):
        return False
    return _key(read["table"]) == _key(source.name)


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
    SourceKind.QUERY: "the tables that query {} reads",
    SourceKind.LOOKUP: "lookup {}",
    SourceKind.CONTRACT: "the contract of {}, which can't be tested",
    SourceKind.OTHER: "step {}",
    SourceKind.STEP: "step {}, which this toft can't read",
    SourceKind.STEPS: "its steps can't be read",
}


_STATES = {
    InputState.IN_PERSONAL: "Shown in Personal",
    InputState.NEVER_RAN: "Never ran",
    InputState.NO_GOOD_RUN: "No run ended well",
    InputState.OTHER_REVISION: "Its last good run was of revision {}",
    InputState.NONE_NEWER: "No input is newer",
}


def in_words(inputs: Inputs, now: datetime) -> str:
    """What a list of pipelines says of one's inputs, a line, with times as this computer's clock
    shows them. What is not known is said beside what is newer. The console says it in the same
    words (`inputsOf`, console/src/screens/pipelines/words.ts), by the cases both are held to."""
    said = [_STATES[inputs.state].format(inputs.last_good_rev)] if inputs.state in _STATES else []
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


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_HALF_A_YEAR = 183  # days: nearer than that, no day of a month is twice


def _clock(at: str | None, now: datetime) -> str:
    """A moment as the console shows it (`when`, console/src/time.ts): `today 09:02`, `yesterday
    17:52`, `4 Mar 09:02`, and `4 Mar 2025` when it is of another year and half a year away or
    more."""
    if at is None:
        return "at a time not known"
    then, today = datetime.fromisoformat(at).astimezone(), now.astimezone()
    away = (then.date() - today.date()).days
    near = {0: "today", -1: "yesterday", 1: "tomorrow"}.get(away)
    if near:
        return f"{near} {then:%H:%M}"
    day = f"{then.day} {_MONTHS[then.month - 1]}"
    if then.year != today.year and abs(away) >= _HALF_A_YEAR:
        return f"{day} {then.year}"
    return f"{day} {then:%H:%M}"
