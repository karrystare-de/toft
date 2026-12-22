"""toft-pipeline: saved chains of steps that read a source, reshape the data and write it, run
as one recorded action. So far its config alone: its operations come with the tickets that
build them. Its steps' expressions are `toft.core.dsl`'s."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_pipeline.configs import PipelineConfig

MODULE = ModuleSpec("pipeline", PipelineConfig, ())

__all__ = ["MODULE"]
