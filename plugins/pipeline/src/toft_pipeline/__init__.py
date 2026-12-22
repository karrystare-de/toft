"""toft-pipeline: saved chains of steps that read a source, reshape the data and write it, run
as one recorded action. `document` holds a saved pipeline, `validation` says whether it may be
saved or run, and `ops` is the table of what its steps may do. It has no operation yet. Its
steps' expressions are `toft.core.dsl`'s."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_pipeline.configs import PipelineConfig

MODULE = ModuleSpec("pipeline", PipelineConfig, ())

__all__ = ["MODULE"]
