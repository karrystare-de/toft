"""The pipeline plugin as this ticket leaves it: its MODULE with its config and no operations
yet, and the feature a runtime installs for it. Main's other rules for a first-party plugin
(the `main` extra, FIRST_PARTY, the light part, the README) are tested for every one of them
in tests/unit/core."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

import toft_pipeline
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Dispatcher, NullRunStore
from toft_pipeline.configs import PipelineConfig

PLUGINS = Path(__file__).parents[2]  # plugins/


def test_the_module_is_its_config_and_no_operations_yet():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_pipeline.MODULE)
    (spec,) = d.modules()
    assert spec.name == "pipeline" and spec.config_cls is PipelineConfig
    assert spec.handlers == () and d.operations() == []


def test_a_dry_run_reads_1000_rows_of_each_source_by_default():
    assert PipelineConfig().dry_run_rows == 1000
    assert PipelineConfig(dry_run_rows=5).dry_run_rows == 5


@pytest.mark.parametrize("rows", [0, -1])
def test_a_dry_run_reads_at_least_one_row(rows):
    with pytest.raises(HandlerError) as e:
        PipelineConfig(dry_run_rows=rows)
    assert (e.value.code, e.value.category) == ("INVALID_CONFIG", ErrorCategory.INVALID_INPUT)
    assert "dry_run_rows" in e.value.message and "1000" in e.value.hint


def _extra(plugin: str, extra: str) -> list[Requirement]:
    text = (PLUGINS / plugin / "pyproject.toml").read_text(encoding="utf-8")
    return [Requirement(r) for r in tomllib.loads(text)["project"]["optional-dependencies"][extra]]


def _installs(plugin: str, extra: str) -> set[str]:
    """What the plugin's `extra` installs, through the workspace plugins it names."""
    names: set[str] = set()
    for req in _extra(plugin, extra):
        if req.name.startswith("toft-"):
            for other in req.extras:
                names |= _installs(req.name.removeprefix("toft-"), other)
        else:
            names.add(req.name)
    return names


def test_the_pipeline_feature_installs_pyarrow_duckdb_and_defusedxml():
    assert {"pyarrow", "duckdb", "defusedxml"} <= _installs("pipeline", "run")


def test_duckdb_and_pyarrow_come_at_dataset_s_bounds_never_a_second_copy():
    """A driver's bounds live in one place: the pipeline feature names dataset's."""
    named = {r.name: r for r in _extra("pipeline", "run")}
    assert "duckdb" not in named and "pyarrow" not in named
    assert named["toft-dataset"].extras == {"run"}
