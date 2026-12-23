"""The least a pipeline operation does with `SavedPipelines` and the runner, so their tests go
through the Dispatcher, with run history, levels and child dispatch as they really are. The
operations themselves are ticket 85's; these keep their names and what run history may keep of
each."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import toft_pipeline
from toft import modules
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft_pipeline.document import PipelineDocument
from toft_pipeline.report import TABLES
from toft_pipeline.runner import run_pipeline
from toft_pipeline.saved import SHOWN_REVISIONS, SavedPipelines


@dataclass(frozen=True, kw_only=True)
class SaveParams(Params):
    document: Mapping[str, Any] = field(metadata={"unrecorded": True})


@dataclass(frozen=True, kw_only=True)
class LoadParams(Params):
    name: str
    rev: int | None = None


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    name: str
    limit: int = SHOWN_REVISIONS


@dataclass(frozen=True, kw_only=True)
class DiffParams(Params):
    name: str
    a: int
    b: int


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    name: str
    to: str


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    """`document` runs without `dry_run` too, for the runner's tests; ticket 85's refuses it."""

    name: str | None = None
    rev: int | None = None
    vars: Mapping[str, Any] = field(default_factory=dict, metadata={"names_only": True})
    dry_run: bool = False
    document: Mapping[str, Any] | None = field(default=None, metadata={"unrecorded": True})
    rows: int | None = None


class PipelineHandler(Handler):
    """Runs `run` with the level's pipelines."""

    module = "pipeline"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return self.run(SavedPipelines(self.context), request.params)

    def run(self, saved: SavedPipelines, p: Any) -> Outcome:
        raise NotImplementedError


class Save(PipelineHandler):
    name = "pipeline.save"
    params_cls = SaveParams
    safety_tier = "S1"
    history_keys = ("name", "rev", "sha256", "new")

    def run(self, saved: SavedPipelines, p: SaveParams) -> Outcome:
        kept = saved.save(p.document)
        return Outcome(report=vars(kept), artifacts=(kept.id,))


class Rename(PipelineHandler):
    name = "pipeline.rename"
    params_cls = RenameParams
    safety_tier = "S1"

    def run(self, saved: SavedPipelines, p: RenameParams) -> Outcome:
        return Outcome(report={"id": saved.rename(p.name, p.to)})


class Load(PipelineHandler):
    name = "pipeline.load"
    params_cls = LoadParams
    history_keys = ("name", "rev", "sha256")

    def run(self, saved: SavedPipelines, p: LoadParams) -> Outcome:
        loaded = saved.load(p.name, p.rev)
        report = {**vars(loaded), "document": loaded.document.to_dict()}
        del report["warnings"]
        return Outcome(report=report, warnings=loaded.warnings)


class List(PipelineHandler):
    name = "pipeline.list"

    def run(self, saved: SavedPipelines, p: Any) -> Outcome:
        found = saved.listing()
        lines = [dataclasses.asdict(line) for line in found.pipelines]
        return Outcome(report={"pipelines": lines}, warnings=found.warnings)


class Show(PipelineHandler):
    name = "pipeline.show"
    params_cls = ShowParams
    history_keys = ("name", "latest", "count")

    def run(self, saved: SavedPipelines, p: ShowParams) -> Outcome:
        return Outcome(report=dataclasses.asdict(saved.show(p.name, p.limit)))


class Diff(PipelineHandler):
    """History keeps which revisions were compared and how many changes there are: the
    changes hold what the document's args do."""

    name = "pipeline.diff"
    params_cls = DiffParams
    history_keys = ("name", "a", "b", "changed")

    def run(self, saved: SavedPipelines, p: DiffParams) -> Outcome:
        found = dataclasses.asdict(saved.diff(p.name, p.a, p.b))
        return Outcome(report={**found, "changed": len(found["changes"])})


class Run(Handler):
    """Runs a saved revision or a document in main, as `pipeline.run` will when every step can."""

    name = "pipeline.run"
    module = "pipeline"
    params_cls = RunParams
    safety_tier = "S1"
    history_keys = ("name", "dry_run", "failed")
    tables = TABLES

    def on_handle(self, request: Request) -> Outcome:
        p: RunParams = request.params
        if p.name is not None:
            assert p.document is None
            document = SavedPipelines(self.context).load(p.name, p.rev).document
        else:
            document = PipelineDocument.from_dict(p.document)
        document = dataclasses.replace(document, vars={**document.vars, **p.vars})
        return run_pipeline(self.context, request, document, dry_run=p.dry_run, rows=p.rows)


HANDLERS = (Save, Rename, Load, List, Show, Diff, Run)


def document(name: str = "orders", expr: str = "amount > 1", **fields: Any) -> dict[str, Any]:
    """A pipeline as a caller gives it to be saved: read a table, keep some rows."""
    steps = [
        {"id": "read", "op": "fake_read", "args": {"table": "raw.orders"}},
        {"id": "big", "op": "fake_keep", "inputs": ["read"], "args": {"expr": expr}},
    ]
    return {"schema_version": 1, "name": name, "steps": steps, **fields}


def specs() -> tuple[ModuleSpec, ...]:
    """Every module main registers, the pipeline plugin's with these operations."""
    ours = dataclasses.replace(toft_pipeline.MODULE, handlers=HANDLERS)
    return tuple(ours if spec is toft_pipeline.MODULE else spec for spec in modules.MODULES)
