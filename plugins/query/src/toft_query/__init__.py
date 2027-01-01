"""toft-query: saved queries. SQL under a name, every version of it, kept and found in main,
and run on a profile's database through db, or over the lake tables through dataset, whose rules
it never changes."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft_query.catalog import QueryCatalog
from toft_query.configs import QueriesConfig
from toft_query.doctor import Doctor
from toft_query.handlers import HANDLERS
from toft_query.over_lakes import HANDLERS as OVER_LAKES
from toft_query.params import QUERY
from toft_query.runs_needed import NeedsRunsOfQueries
from toft_query.saved import ARTIFACT_TYPE
from toft_query.tally import TALLIED, TallyQueries
from toft_query.typed import HANDLERS as OF_WHAT_IS_TYPED

MODULE = ModuleSpec(
    "query",
    QueriesConfig,
    (*HANDLERS, *OF_WHAT_IS_TYPED, *OVER_LAKES, TallyQueries, NeedsRunsOfQueries, Doctor),
    owns_scope=True,  # each revision's SQL file: only this module writes them
    artifact_types=(ARTIFACT_TYPE,),
    catalog=QueryCatalog,
    tally=TALLIED,
    # a query field completes the names `list` gives: the tenant's, then personal:NAME
    names={QUERY: NameSource("query.list", key="queries")},
)

__all__ = ["MODULE"]
