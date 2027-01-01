"""toft-dataset: lake tables. Delta tables in lake scopes, written, read, listed, dropped,
summarized, checked against quality rules and compared, each with a note and a contract its
writes keep; and the lakes' doctor."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.dispatch.fetch import LAKE_TABLE
from toft_dataset import (
    contracts,
    doctor,
    downloading,
    facts,
    handlers,
    manage,
    quality,
    query_writing,
)
from toft_dataset.catalog import DatasetCatalog
from toft_dataset.configs import DatasetConfig
from toft_dataset.facade import DatasetFacade
from toft_dataset.runs_needed import NeedsRunsOfTables
from toft_dataset.tally import TALLIED, TallyTables
from toft_dataset.whereabouts import WhereIs

# owns_scope=False: lakes are storage scopes of kind `lake`, which storage gives the dataset
# module to write (its LAKE_OWNER); the module has no scope of its own
MODULE = ModuleSpec(
    "dataset",
    DatasetConfig,
    (
        *handlers.HANDLERS,
        *query_writing.HANDLERS,
        *downloading.HANDLERS,
        *manage.HANDLERS,
        *facts.HANDLERS,
        *quality.HANDLERS,
        *contracts.HANDLERS,
        TallyTables,
        NeedsRunsOfTables,
        WhereIs,
        *doctor.HANDLERS,
    ),
    artifact_types=(LAKE_TABLE,),
    whereabouts={LAKE_TABLE: WhereIs.name},
    catalog=DatasetCatalog,
    loads=(
        "toft_dataset.types.delta.tables",
        "toft_dataset.types.delta.sizes",
        "toft_dataset.types.delta.columns",
        "toft_dataset.types.duckdb.engine",
    ),
    tally=TALLIED,
    names={
        # a table field: the active lake_table artifacts, named alias.table (@last too)
        LAKE_TABLE: NameSource(
            "artifacts.find", key="artifacts", params={"type": LAKE_TABLE, "limit": 1000}
        ),
        # a lake field: the lakes' aliases (no @last: an alias is no artifact's name)
        "lake": NameSource("storage.list", key="scopes", field="alias", params={"kind": "lake"}),
        # restore's trash id: the dropped tables only
        "dropped_table": NameSource(
            "storage.trash_list", key="trash", field="trash_id", where={"lake_table": True}
        ),
    },
    facade=DatasetFacade,  # s.dataset["alias.table"]
)

__all__ = ["MODULE"]
