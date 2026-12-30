"""toft-pipeline: saved chains of steps that read a source, reshape the data and write it, run
as one recorded action. `document` holds a saved pipeline, `validation` says whether it may be
saved or run, `ops` is the table of what its steps may do, and `saved` keeps the pipelines of a
level in its catalog. `steps` holds the ops there are (importing this package registers them).
`handlers` holds the operations: `plan` works out what a run reaches, `runner` runs its steps, and
`report` holds what a run says of itself. `facade` is `toft.pipeline`: `builder` makes a document
in Python, and `direct` runs one op on an Arrow table. Its steps' expressions are
`toft.core.dsl`'s."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft_pipeline import steps as _steps  # noqa: F401 (registers the ops)
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.doctor import Doctor
from toft_pipeline.facade import PipelineFacade
from toft_pipeline.handlers import HANDLERS
from toft_pipeline.params import PIPELINE, REVISION, VARIABLE
from toft_pipeline.saved import ARTIFACT_TYPE
from toft_pipeline.tally import TALLIED, TallyPipelines

MODULE = ModuleSpec(
    "pipeline",
    PipelineConfig,
    (*HANDLERS, Doctor, TallyPipelines),
    artifact_types=(ARTIFACT_TYPE,),
    catalog=PipelineCatalog,
    loads=(
        "toft_pipeline.types.duckdb.engine",
        "toft_pipeline.types.duckdb.batches",
        "toft_pipeline.types.duckdb.tables",
        "toft_pipeline.types.xml.reader",
    ),
    tally=TALLIED,
    names={
        # the names `list` gives: the tenant's, then personal:NAME
        PIPELINE: NameSource("pipeline.list", key="pipelines", params={"inputs": False}),
        # of the pipeline named on the line
        REVISION: NameSource("pipeline.show", key="revisions", field="rev", given=("name",)),
        VARIABLE: NameSource("pipeline.show", key="variables", given=("name",), suffix="="),
    },
    facade=PipelineFacade,
)

__all__ = ["MODULE"]
