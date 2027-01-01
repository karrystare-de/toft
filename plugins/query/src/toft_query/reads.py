"""`query.reads`: which saved queries over the lakes name a lake table, or any table of a lake. For
who asks what uses it, before it is dropped or renamed (`pipeline.uses`).

It goes by the text of each query's latest revision, as a run of its name runs that one, and starts
nothing. A pipeline runs the revision it was saved with, so its caller gives the sha256 of those
texts (`texts`) and is told of each.

A text that can't be read may name any table, and so may one that gives a function of DuckDB a name
as a value (`query_table($t)`): of these nobody can tell, and that is said, with which it is
(`Unsure`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import same_name_key
from toft.core.params import Params
from toft.core.personal import own_part, personal_part
from toft.core.sql_text import LAKES, lake_tables
from toft.dispatch import Handler, Outcome, Request
from toft_query.catalog import RevisionRow
from toft_query.files import SqlFiles
from toft_query.handlers import QueryHandler


@dataclass(frozen=True, kw_only=True)
class ReadsParams(Params):
    table: str | None = field(
        default=None, metadata={"help": "A lake table, as alias.table: which queries read it."}
    )
    lake: str | None = field(
        default=None, metadata={"help": "Or a lake, by its alias: which read a table of it."}
    )
    texts: tuple[str, ...] = field(
        default=(),
        metadata={"help": "Saved texts besides, each by its sha256: whether each reads it."},
    )


class Unsure(StrEnum):
    """Why nobody can tell whether a text reads a table."""

    BY_VALUE = "by_value"  # a function in it is given a text or a bind, which may name any table
    NO_TEXT = "no_text"  # its file is missing or was changed, or no query has it


class Reads(QueryHandler):
    """Tell which saved queries over the lakes read a lake table, or a table of a lake.

    `queries` has each of them, and of one that only may read it why nobody can tell (`unsure`:
    "by_value" or "no_text"). `texts` says of each text that was asked about whether it `reads` it:
    null when nobody can tell, as of one that no query has."""

    name = "query.reads"
    params_cls = ReadsParams
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[ReadsParams]) -> Outcome:
        p = request.params
        if (p.table is None) == (p.lake is None):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "it takes a `table` or a `lake`, and one of them",
                'Name one: table="sales.orders", or lake="sales".',
            )
        saved = self.saved
        catalog = saved.catalog(personal=False)
        if catalog is None:
            return _told([], dict.fromkeys(p.texts, Unsure.NO_TEXT))
        with catalog:
            every = {id_: row for id_, (row, *_) in catalog.every().items() if row.engine == LAKES}
            latest = {id_: catalog.revision(id_, row.latest) for id_, row in every.items()}
            kept = {sha256: catalog.any_with(sha256) for sha256 in dict.fromkeys(p.texts)}
        look = _look(p, saved.files(personal=False), from_tenant=saved.named.from_tenant)
        queries = [
            {
                "id": one.id,
                "name": one.name.shown,
                "unsure": reads if isinstance(reads, Unsure) else None,
            }
            for one in sorted(saved.named.every(personal=False)[0], key=lambda one: one.name.name)
            if one.id in every and (reads := look(latest[one.id])) is not False
        ]
        return _told(queries, {sha256: look(row) for sha256, row in kept.items()})


def _told(queries: list[dict[str, object]], texts: dict[str, bool | Unsure]) -> Outcome:
    of_each = [
        {"sha256": sha256, "reads": None if isinstance(reads, Unsure) else reads}
        for sha256, reads in texts.items()
    ]
    return Outcome(report={"queries": queries, "texts": of_each})


def _look(
    p: ReadsParams, files: SqlFiles | None, *, from_tenant: bool
) -> Callable[[RevisionRow | None], bool | Unsure]:
    """Whether the text of a revision reads what was asked about, or why nobody can tell."""
    asked = p.lake if p.table is None else p.table.partition("@")[0]
    assert asked is not None
    key = same_name_key(own_part(asked))
    # a query reads its own level's lakes alone
    elsewhere = from_tenant and personal_part(asked) is not None

    def look(row: RevisionRow | None) -> bool | Unsure:
        if elsewhere:
            return False
        sql = None if row is None or files is None else files.read(row)
        if sql is None:
            return Unsure.NO_TEXT
        named = lake_tables(sql)
        keys = {same_name_key(lake if p.table is None else f"{lake}.{t}") for lake, t in named.ones}
        if key in keys:
            return True
        return Unsure.BY_VALUE if named.others else False

    return look


HANDLERS: tuple[type[Handler], ...] = (Reads,)
