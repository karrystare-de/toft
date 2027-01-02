"""`query.overview`: all that the page Queries shows of each query, in one answer, so that a walk
through the list asks for nothing but the values that were typed last (`query.values`): what list
says of it, its SQL, its binds, its last runs and who uses it.

It has the last five runs of each query where the level has up to `EACH_MAX`, and the newest one
where it has more: to read five of each takes longer than all the rest then. `last` says which, and
the page asks for the query that it shows alone (`names`).

Of which binds a value is kept is told as `query.show` tells it, by their names and at the query's
own level."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core import ages
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.sql_text import bind_names
from toft.dispatch import Outcome, Request
from toft_query.catalog import Given, may_be_the_index
from toft_query.handlers import QueryHandler, is_own_level, kept_binds
from toft_query.listing import Level, Listed, levels
from toft_query.usage import LAST_RUNS, Usage, Used

EACH_MAX = 500  # queries, of each of which the last runs are told and not the newest alone
SQL_MAX = 20_000  # characters of a text that is told; of a longer one `query.show` has it

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class OverviewParams(Params):
    names: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only these of the level's own queries, by their names (default: all, and "
            "from a tenant personal's too)."
        },
    )


LINE = ("name", "id", "engine", "rev", "description", "tags")  # of a query's own, as list has it


class Overview(QueryHandler):
    """Tell all that a page shows of each query, and of a walk through them (console only).

    `sql` is null of a text that is too long for a list, or that can't be read: query.show says
    which. Of one of personal's that a tenant reads, what a run would tell is null."""

    name = "query.overview"
    params_cls = OverviewParams
    reads_only = True
    hidden = True
    recorded = False

    def on_handle(self, request: Request[OverviewParams]) -> Outcome:
        names, saved = request.params.names, self.saved
        warnings: list[Issue] = []
        usage = Usage(self.context, warnings)
        queries: list[Report] = []
        last = LAST_RUNS
        for level in levels(saved, warnings):
            if level.personal and names is not None:
                continue
            its = [q for q in level.queries if names is None or q.artifact.name.name in names]
            if not level.personal:
                last = LAST_RUNS if len(its) <= EACH_MAX else 1
            used = usage.whole(level.catalog, its, last=last, alone=names is not None)
            own = not level.personal and is_own_level(saved.tenant)
            queries += self.told(level, its, used, own, warnings)
        report = {"queries": queries, "last": last, "days": ages.LATELY}
        return Outcome(report=report, warnings=tuple(warnings))

    def told(
        self,
        level: Level,
        queries: list[Listed],
        used: dict[str, Used],
        own: bool,
        warnings: list[Issue],
    ) -> list[Report]:
        """The `queries` of a level, by name; `own`: with the binds of which a value is kept."""
        catalog = level.catalog
        if catalog is None:
            return []
        alone = queries[0].artifact.id if len(queries) == 1 else None
        try:
            texts = catalog.texts(SQL_MAX, alone)
        except HandlerError as exc:
            if not may_be_the_index(exc):
                raise
            texts = {}
            warnings.append(Issue.from_error(exc))
        binds = catalog.every_bind(alone)
        given = {} if level.personal else catalog.every_remembered(alone)
        lines = []
        for one in queries:
            id_, sql = one.artifact.id, texts.get(one.artifact.id)
            its = binds.get(id_)
            if its is None:  # something outside toft put another text in its place
                engine = one.query.engine if one.query is not None else ""
                names, its = list(bind_names(sql, engine)) if sql else [], []
            else:
                names = [bind.name for bind in its if bind.place is not None]
            run, line = given.get(id_) or Given(kinds={}), one.line
            lines.append(
                {
                    **{key: line[key] for key in LINE},
                    "sql": sql,
                    "binds": names,
                    "secret_binds": [b.name for b in its if b.secret and b.place is not None],
                    "kept_binds": kept_binds(its) if own else [],
                    "kinds": dict(run.kinds),
                    "size": run.size,
                    **used[id_].told(),
                }
            )
        return lines


HANDLERS = (Overview,)
