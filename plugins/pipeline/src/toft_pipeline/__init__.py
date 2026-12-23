"""toft-pipeline: saved chains of steps that read a source, reshape the data and write it, run
as one recorded action. `document` holds a saved pipeline, `validation` says whether it may be
saved or run, `ops` is the table of what its steps may do, and `saved` keeps the pipelines of a
level in its catalog. `steps` holds the ops there are (importing this package registers them),
`runner` runs a document's steps, and `report` holds what a run says of itself. `facade` is
`toft.pipeline`: `builder` makes a document in Python, and `direct` runs one op on an Arrow
table. It has no operation yet. Its steps' expressions are `toft.core.dsl`'s."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_pipeline import steps as _steps  # noqa: F401 (registers the ops)
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.facade import PipelineFacade
from toft_pipeline.saved import ARTIFACT_TYPE

MODULE = ModuleSpec(
    "pipeline",
    PipelineConfig,
    (),
    artifact_types=(ARTIFACT_TYPE,),
    catalog=PipelineCatalog,
    facade=PipelineFacade,
)

__all__ = ["MODULE"]
