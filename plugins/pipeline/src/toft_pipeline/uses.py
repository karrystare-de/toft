"""`pipeline.uses`: which pipelines read or write a lake table, or any table of a lake, or run a
saved query, and in which steps; and which saved queries over the lakes read it. For the page of
that one, and for the question before it is renamed or deleted.

It goes by the latest revision of each active pipeline, as a run of its name runs that one. A
pipeline that can't be read may use anything, so it is told as one that `may`: nobody deletes a
table on the word of a list that left it out.

**A table is used through a contract too.** A write to a table is refused once a table that its
contract looks at is gone, so the pipelines that write such a one use what it looks at (`through`),
and the `contracts` themselves are told, as a write by hand is refused as well.

**And through a saved query over the lakes.** The query module tells which `queries` name the table
(`query.reads`), and whether the text does that a pipeline was saved with: a pipeline runs that
one, whatever the query is by now (light: no driver)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part, personal_part, read_levels
from toft.dispatch import Handler, Outcome, Request
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.document import Step
from toft_pipeline.saved import UPGRADE, SavedPipelines
from toft_pipeline.touches import can_be_read, over_lakes, touched


@dataclass(frozen=True, kw_only=True)
class UsesParams(Params):
    table: str | None = field(
        default=None, metadata={"help": "A lake table, as alias.table: which pipelines use it."}
    )
    query: str | None = field(
        default=None, metadata={"help": "Or a saved query, by its name: which pipelines run it."}
    )
    lake: str | None = field(
        default=None, metadata={"help": "Or a lake, by its alias: which use a table of it."}
    )


_KINDS = ("table", "query", "lake")  # what is asked about, one of them


@dataclass(frozen=True, kw_only=True)
class Through:
    """A table whose contract looks at it, and the ids of the steps that write that table."""

    table: str
    steps: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class UsedBy:
    """A pipeline that uses it: the ids of the steps that read it (that run it, of a query), and of
    those that write it, or write another table `through` whose contract it is needed."""

    id: str
    name: str
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    through: tuple[Through, ...] = ()


@dataclass(frozen=True, kw_only=True)
class MayUse:
    """A pipeline of which nobody can tell."""

    id: str
    name: str


class Uses(Handler):
    """Tell which pipelines use a lake table, a table of a lake, or a saved query.

    `queries` has the saved queries over the lakes that read it, each `sure` unless nobody can
    tell of that one. It is null when nobody can tell of any, as of a table of personal's that a
    tenant asks about.

    `contracts` has the tables whose contract looks at it, each with whether that contract is
    `readable`: one that can't be read may look at any table. It is null when nobody can tell: a
    tenant asks about one of personal's, whose contracts personal alone knows, or the lakes' own
    catalog can't be read."""

    name = "pipeline.uses"
    module = "pipeline"
    params_cls = UsesParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[UsesParams]) -> Outcome:
        p = request.params
        if [p.table, p.query, p.lake].count(None) != 2:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "it takes a `table`, a `query` or a `lake`, and one of them",
                'Name one: table="sales.orders", query="orders_of_a_day" or lake="sales".',
            )
        saved = SavedPipelines(self.context)
        asked = _Asked(p, from_tenant=saved.named.from_tenant)
        contracts = self._contracts(asked)
        looking = {
            _key_of(one["table"]): one["table"] for one in contracts or () if one["readable"]
        }
        uses: list[UsedBy] = []
        may: list[MayUse] = []
        warnings: list[Issue] = []
        found: list[tuple[bool, dict[str, str], Sequence[Step] | None]] = []
        for level in read_levels(PipelineCatalog, saved.tenant, UPGRADE, "pipelines"):
            if level.personal and not asked.is_personals:
                continue  # personal's read and write in personal alone
            if why := level.left_out:
                warnings.append(Issue(why.code, why.message, why.hint))
                continue
            listed, left_out = saved.named.every(personal=level.personal)
            warnings.extend(left_out)
            latest = {} if level.catalog is None else level.catalog.every_latest()
            for one in sorted(listed, key=lambda one: one.name.name):
                row = latest.get(one.id, (None, None))[1]
                steps = None if level.catalog is None else level.catalog.steps(row)
                of = {"id": one.shown_id, "name": one.name.shown}
                found.append((level.personal, of, steps))
        queries = self._queries(asked, [step for *_, steps in found for step in steps or ()])
        for personal, of, steps in found:
            reads, writes = asked.met(steps or (), personal)
            through = _through(steps or (), looking)
            if reads or writes or through:
                uses.append(UsedBy(**of, reads=reads, writes=writes, through=through))
            elif steps is None or asked.maybe(steps, personal):
                may.append(MayUse(**of))
        return Outcome(
            report={
                "pipelines": [dataclasses.asdict(one) for one in uses],
                "may": [dataclasses.asdict(one) for one in may],
                "contracts": contracts,
                "queries": queries,
            },
            warnings=tuple(warnings),
        )

    def _queries(self, asked: _Asked, steps: Sequence[Step]) -> list[dict[str, Any]] | None:
        """The level's saved queries over the lakes that read it, and `asked` knows of each such
        query that the `steps` run whether its text does; None when nobody can tell."""
        if asked.is_personals:
            return None
        if asked.kind == "query":
            return []
        texts = [text for step in steps if (text := over_lakes(step)) is not None]
        told = self.context.read(
            "query.reads",
            check=False,
            **{asked.kind: asked.name},
            texts=tuple(dict.fromkeys(texts)),
        )
        if not told.ok:
            return None
        asked.texts = {one["sha256"]: one["reads"] for one in told.report["texts"]}
        return [dict(one) for one in told.report["queries"]]

    def _contracts(self, asked: _Asked) -> list[dict[str, Any]] | None:
        """The tables of the call's level whose contract looks at it, or can't be read; None when
        nobody can tell."""
        if asked.is_personals:
            return None
        if asked.kind == "query":
            return []
        told = self.context.read("dataset.contracts", check=False)
        if not told.ok:
            return None
        return [
            {"table": one["table"], "readable": one["readable"]}
            for one in told.report["contracts"]
            if (not one["readable"] or any(asked.is_it(o["table"]) for o in one["others"]))
            and not (asked.kind == "table" and asked.is_it(one["table"]))
        ]


def _through(steps: Sequence[Step], looking: Mapping[str, str]) -> tuple[Through, ...]:
    """The tables of `looking`, by their keys, that the steps write."""
    found: dict[str, list[str]] = {}
    for step in steps:
        name = touched(step).writes
        if name is not None and (table := looking.get(_key_of(name))) is not None:
            found.setdefault(table, []).append(step.id or "")
    return tuple(Through(table=table, steps=tuple(ids)) for table, ids in found.items())


def _key_of(table: str) -> str:
    return same_name_key(own_part(table))


class _Asked:
    """The table, the query or the lake that is asked about, by its name as the call's level has
    it."""

    def __init__(self, params: UsesParams, *, from_tenant: bool) -> None:
        self.from_tenant = from_tenant
        self.kind = next(kind for kind in _KINDS if getattr(params, kind) is not None)
        given = getattr(params, self.kind)
        self.name = given.partition("@")[0] if self.kind == "table" else given
        self.is_personals = from_tenant and personal_part(self.name) is not None
        self.key = self._key(self.name, personal=False)
        # whether the text of each query over the lakes that a step runs reads it, by its sha256
        self.texts: dict[str, bool | None] = {}

    def _key(self, name: str, personal: bool) -> str:
        """What a name in a document of the call's level, or of personal's, is of here."""
        if personal:
            name = PREFIX + own_part(name)
        elif not self.from_tenant:
            name = own_part(name)  # at personal itself the prefix names its own
        return same_name_key(name)

    def is_it(self, name: str, personal: bool = False) -> bool:
        """Whether a name in a document is the one asked about, or a table of the lake."""
        key = self._key(name, personal)
        return (key.partition(".")[0] if self.kind == "lake" else key) == self.key

    def met(self, steps: Sequence[Step], personal: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The steps that read it, and those that write it."""
        reads, writes = [], []
        for step in steps:
            found = touched(step)
            if self.texts.get(over_lakes(step) or ""):
                reads.append(step.id or "")
            read, wrote = (
                (found.query, None) if self.kind == "query" else (found.reads, found.writes)
            )
            for name, into in ((read, reads), (wrote, writes)):
                if name is not None and self.is_it(name, personal):
                    into.append(step.id or "")
        return tuple(reads), tuple(writes)

    def maybe(self, steps: Sequence[Step], personal: bool) -> bool:
        """Whether one of the steps can't be read, and says the name; or runs a query over the
        lakes of which nobody can tell what it reads."""
        said = own_part(self.name) + ("." if self.kind == "lake" else "")
        return any(
            self._may_read(text, personal)
            if (text := over_lakes(step)) is not None
            else not can_be_read(step) and step.says(said)
            for step in steps
        )

    def _may_read(self, text: str, personal: bool) -> bool:
        """Whether nobody can tell if a query's text reads it. One reads its own level's lakes
        alone, so a tenant's reads none of personal's."""
        its_own = personal is self.is_personals
        return self.kind != "query" and its_own and self.texts.get(text) is None
