"""The pipeline plugin's MODULE, with its config, its artifact type and its operations, and the
feature a runtime installs for it. Main's other rules for a
first-party plugin (the `main` extra, FIRST_PARTY, the light part, the README) are tested for
every one of them in tests/unit/core."""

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


def test_the_module_has_its_config_its_artifact_type_no_scope_and_its_operations():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_pipeline.MODULE)
    (spec,) = d.modules()
    assert spec.name == "pipeline" and spec.config_cls is PipelineConfig
    assert spec.artifact_types == ("pipeline",) and not spec.owns_scope
    tiers = {o.name.removeprefix("pipeline."): o.safety_tier for o in d.operations()}
    reads = dict.fromkeys(
        ("load", "list", "show", "diff", "runs", "overview", "names_profile", "named", "uses",
         "dates", "new_look", "tally", "doctor", "needs_runs", "ran_queries"), "S0"
    )  # fmt: skip
    changes = dict.fromkeys(("save", "rename", "prepare", "run", "new"), "S1")
    assert tiers == {**reads, **changes, "record_run": "S0"}
    # for the calls of a run, for the console's page, for the vault's (what names a profile), for a
    # copy in another level (what a document names), for a table's and a query's page, and for what
    # stands above Run (the day of each date word); and for the global view
    assert {o.name: o.child_only for o in d.operations() if o.hidden} == {
        "pipeline.record_run": True, "pipeline.overview": False, "pipeline.names_profile": False,
        "pipeline.named": False, "pipeline.uses": False, "pipeline.dates": False,
        "pipeline.new_look": False, "pipeline.needs_runs": False, "pipeline.ran_queries": False,
        "pipeline.tally": True,
    }  # fmt: skip


def test_a_dry_run_reads_1000_rows_of_each_source_by_default():
    assert PipelineConfig().dry_run_rows == 1000
    assert PipelineConfig(dry_run_rows=5).dry_run_rows == 5


@pytest.mark.parametrize("rows", [0, -1])
def test_a_dry_run_reads_at_least_one_row(rows):
    with pytest.raises(HandlerError) as e:
        PipelineConfig(dry_run_rows=rows)
    assert (e.value.code, e.value.category) == ("INVALID_CONFIG", ErrorCategory.INVALID_INPUT)
    assert "dry_run_rows" in e.value.message and "1000" in e.value.hint


@pytest.mark.parametrize(("name", "low"), [("memory_bytes", 128 * 2**20 - 1), ("threads", 0)])
def test_a_run_s_duckdb_gets_enough_to_work_with(name, low):
    with pytest.raises(HandlerError) as e:
        PipelineConfig(**{name: low})
    assert e.value.code == "INVALID_CONFIG" and name in e.value.message


def test_the_pipeline_feature_installs_pyarrow_duckdb_and_defusedxml_by_their_names():
    """Each by its own name, at the bounds the other plugins give it (tests/unit/core checks
    that): never through another plugin's feature, whose changes would not mark a runtime
    with only this one stale."""
    text = (PLUGINS / "pipeline" / "pyproject.toml").read_text(encoding="utf-8")
    run = tomllib.loads(text)["project"]["optional-dependencies"]["run"]
    assert sorted(Requirement(r).name for r in run) == ["defusedxml", "duckdb", "pyarrow"]
