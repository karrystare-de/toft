"""`pipeline.uses`: which pipelines read or write a lake table, or run a saved query, and in which
steps. For the page of that table or query, and for the question before one is renamed or deleted.

It goes by the latest revision of each active pipeline, as a run of its name runs that one. A
pipeline that can't be read may use anything, so it is told as one that `may`: nobody deletes a
table on the word of a list that left it out (light: no driver)."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass, field

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part, personal_part, read_levels
from toft.dispatch import Handler, Outcome, Request
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.document import Step
from toft_pipeline.saved import UPGRADE, SavedPipelines
from toft_pipeline.touches import can_be_read, touched


@dataclass(frozen=True, kw_only=True)
class UsesParams(Params):
    table: str | None = field(
        default=None, metadata={"help": "A lake table, as alias.table: which pipelines use it."}
    )
    query: str | None = field(
        default=None, metadata={"help": "Or a saved query, by its name: which pipelines run it."}
    )


@dataclass(frozen=True, kw_only=True)
class UsedBy:
    """A pipeline that uses it: the ids of the steps that read it (that run it, of a query), and of
    those that write it."""

    id: str
    name: str
    reads: tuple[str, ...]
    writes: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class MayUse:
    """A pipeline of which nobody can tell."""

    id: str
    name: str


class Uses(Handler):
    """Tell which pipelines read or write a lake table, or run a saved query."""

    name = "pipeline.uses"
    module = "pipeline"
    params_cls = UsesParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[UsesParams]) -> Outcome:
        p = request.params
        if (p.table is None) == (p.query is None):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "it takes a `table` or a `query`, and one of them",
                'Name one: table="sales.orders", or query="orders_of_a_day".',
            )
        saved = SavedPipelines(self.context)
        asked = _Asked(p.table, p.query, from_tenant=saved.named.from_tenant)
        uses: list[UsedBy] = []
        may: list[MayUse] = []
        warnings: list[Issue] = []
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
                reads, writes = asked.met(steps or (), level.personal)
                if reads or writes:
                    uses.append(UsedBy(**of, reads=reads, writes=writes))
                elif steps is None or asked.maybe(steps):
                    may.append(MayUse(**of))
        return Outcome(
            report={
                "pipelines": [dataclasses.asdict(one) for one in uses],
                "may": [dataclasses.asdict(one) for one in may],
            },
            warnings=tuple(warnings),
        )


class _Asked:
    """The table, or the query, that is asked about, by its name as the call's level has it."""

    def __init__(self, table: str | None, query: str | None, *, from_tenant: bool) -> None:
        self.is_table, self.from_tenant = table is not None, from_tenant
        self.name = (table or "").partition("@")[0] or query or ""
        self.is_personals = from_tenant and personal_part(self.name) is not None
        self.key = self._key(self.name, personal=False)

    def _key(self, name: str, personal: bool) -> str:
        """What a name in a document of the call's level, or of personal's, is of here."""
        if personal:
            name = PREFIX + own_part(name)
        elif not self.from_tenant:
            name = own_part(name)  # at personal itself the prefix names its own
        return same_name_key(name)

    def met(self, steps: Sequence[Step], personal: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The steps that read it, and those that write it."""
        reads, writes = [], []
        for step in steps:
            found = touched(step)
            read = found.reads if self.is_table else found.query
            wrote = found.writes if self.is_table else None
            for name, into in ((read, reads), (wrote, writes)):
                if name is not None and self._key(name, personal) == self.key:
                    into.append(step.id or "")
        return tuple(reads), tuple(writes)

    def maybe(self, steps: Sequence[Step]) -> bool:
        """Whether one of the steps can't be read, and says the name."""
        said = own_part(self.name)
        return any(not can_be_read(step) and step.says(said) for step in steps)
