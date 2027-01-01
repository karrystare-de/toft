"""`query.overview`: all that the page Queries shows of each query, in one answer, so that a walk
through the list asks for nothing: what list says of it, its SQL, its binds with what was typed for
each last, its last runs and who uses it.

It has the last five runs of each query where the level has up to `EACH_MAX`, and the newest one
where it has more: to read five of each takes longer than all the rest then. `last` says which, and
the page asks for the query that it shows alone (`names`).

What was typed is told as `query.show` tells it: to who asks for it directly, at the query's own
level."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.sql_text import bind_names
from toft.dispatch import Outcome, Request
from toft_query.catalog import Given, may_be_the_index, typed_values
from toft_query.handlers import QueryHandler, is_owner_s
from toft_query.listing import Level, Listed, levels
from toft_query.usage import DAYS, LAST_RUNS, NOT_TOLD, Usage, Used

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
        queries: list[Report] = []
        last = LAST_RUNS
        for level in levels(saved, warnings):
            if level.personal and names is not None:
                continue
            its = [q for q in level.queries if names is None or q.artifact.name.name in names]
            used: dict[str, Used] = {}
            if not level.personal:
                last = LAST_RUNS if len(its) <= EACH_MAX else 1
                used = Usage(self.context, warnings).of(
                    level.catalog, its, last=last, users=True, alone=names is not None
                )
            owner_s = not level.personal and is_owner_s(saved.tenant, request)
            queries += self.told(level, its, used, owner_s, warnings)
        report = {"queries": queries, "last": last, "days": DAYS}
        return Outcome(report=report, warnings=tuple(warnings))

    def told(
        self,
        level: Level,
        queries: list[Listed],
        used: dict[str, Used],
        owner_s: bool,
        warnings: list[Issue],
    ) -> list[Report]:
        """The `queries` of a level, by name; `owner_s`: with what was typed for them last."""
        catalog = level.catalog
        if catalog is None:
            return []
        try:
            texts = catalog.texts(SQL_MAX)
        except HandlerError as exc:
            if not may_be_the_index(exc):
                raise
            texts = {}
            warnings.append(Issue.from_error(exc))
        binds = catalog.every_bind()
        given = {} if level.personal else catalog.every_remembered()
        lines = []
        for one in queries:
            id_, sql = one.artifact.id, texts.get(one.artifact.id)
            its = binds.get(id_)
            if its is None:  # something outside toft put another text in its place
                engine = one.query.engine if one.query is not None else ""
                names, its = list(bind_names(sql, engine)) if sql else [], []
            else:
                names = [bind.name for bind in its if bind.place is not None]
            run = given.get(id_) or Given(kinds={})
            usage = used.get(id_)
            lines.append(
                {
                    **{key: one.line[key] for key in ("name", "id", "engine", "rev")},
                    **{key: one.line[key] for key in ("description", "tags")},
                    "sql": sql,
                    "binds": names,
                    "secret_binds": [b.name for b in its if b.secret and b.place is not None],
                    "values": typed_values(its) if owner_s else {},
                    "kinds": dict(run.kinds),
                    "size": run.size,
                    **(usage.told() if usage is not None else NOT_TOLD),
                }
            )
        return lines


HANDLERS = (Overview,)
