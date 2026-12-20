"""toft-dataset: lake tables. Delta tables in lake scopes, written, read, listed and dropped."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft_dataset import handlers, manage
from toft_dataset.configs import DatasetConfig
from toft_dataset.facade import DatasetFacade
from toft_dataset.params import LAKE_TABLE
from toft_dataset.refs import ARTIFACT_TYPE

# owns_scope=False: lakes are storage scopes of kind `lake`, which storage gives the dataset
# module to write (its LAKE_OWNER); the module has no scope of its own
MODULE = ModuleSpec(
    "dataset",
    DatasetConfig,
    (*handlers.HANDLERS, *manage.HANDLERS),
    artifact_types=(ARTIFACT_TYPE,),
    names={
        # a table field: the active lake_table artifacts, named alias.table (@last too)
        LAKE_TABLE: NameSource(
            "artifacts.find", key="artifacts", params={"type": ARTIFACT_TYPE, "limit": 1000}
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
