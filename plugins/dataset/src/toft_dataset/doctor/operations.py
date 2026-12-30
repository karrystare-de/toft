"""The doctor's two operations: `dataset.doctor` and `dataset.inspect_tables` (light: no
driver)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.dispatch import Outcome, Request, refuse_changes
from toft_dataset import refs
from toft_dataset.doctor import wording
from toft_dataset.doctor.artifacts import in_artifacts
from toft_dataset.doctor.catalog import in_catalog
from toft_dataset.doctor.folders import in_folder
from toft_dataset.doctor.lakes import Finding, LakeReader, ReadLake, Trash, read_lake
from toft_dataset.doctor.repair import apart, held_lakes, repair, without_repair
from toft_dataset.handlers import (
    DatasetHandler,
    Locating,
    Planning,
    delta_engine,
    duckdb_engine,
)
from toft_dataset.params import DoctorParams, InspectParams

if TYPE_CHECKING:
    from toft.dispatch import Planner

# a runtime call that failed with one of these never ran its worker: no worker could start in
# the runtime (storage.env_spawn's and the runtimes executor's codes)
_NO_WORKER = frozenset({"SPAWN_FAILED", "RUNTIME_NOT_BUILT", "PATH_TOO_LONG"})


class Doctor(DatasetHandler):
    """Test the lakes: their folders, notes and contracts, and lake_table artifacts.

    It finds what in a lake's folder is not a table, notes and contracts whose table is gone,
    and lake_table artifacts a drop or an alias change left behind. It runs in main and opens
    no table; `deep=True` also opens each table with deltalake, in a runtime. The plain run
    lists what `repair=True` would do: remove orphaned notes and contracts and artifacts whose
    trash is gone, rename or archive artifacts an alias change left behind. It never changes
    a folder or a live table's contract: their findings say what to do."""

    name = "dataset.doctor"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    # no history_keys: the report names lakes and tables; history keeps the params, the
    # findings (warnings) and the counts (metrics)
    tables = {
        "lakes": {"lake": str, "scope": str, "tables": int, "opened": int, "issues": int},
        "repaired": {"code": str, "what": str, "done": str},
    }

    def on_handle(self, request: Request) -> Outcome:
        p: DoctorParams = request.params
        if p.repair:
            refuse_changes(self.context.tenant, f"{self.name} --repair")
        ask = Locating(self.context)
        rows = refs.lakes(ask)
        named = None if p.lake is None else str(refs.find_lake(rows, p.lake)["id"])
        lakes = [read_lake(ask, row) for row in sorted(rows, key=lambda row: str(row["alias"]))]
        tested = [lake for lake in lakes if named in (None, lake.lake_id)]
        tables: dict[str, int] = {}
        found: list[Finding] = []
        for lake in lakes:  # every lake's folder: a finding of two lakes waits for both
            tables[lake.lake_id], odd = in_folder(lake)
            found += odd
        opened: dict[str, int] = {}
        if p.deep:
            opened, deep = self._inspect([lake for lake in tested if tables[lake.lake_id]])
            found += deep
        items = ask("storage.trash_list")["trash"]
        trash = Trash(items)
        found += in_catalog(self.context, LakeReader(rows, lakes, items), lakes, trash)
        found += in_artifacts(self.context, ask, lakes, trash)
        held = held_lakes(lakes, found)
        found = [f for f in found if named is None or f.lakes is None or named in f.lakes]
        found, waiting = apart(found, lakes, trash)
        found = [without_repair(f, held) for f in found]
        report = _report(tested, tables, opened, found)
        away = sorted(waiting, key=lambda lake: (lake.scope, lake.trash_id))
        notes = [wording.in_trash(lake, waiting[lake]) for lake in away]
        if not p.deep and report["not_opened"]:
            notes.append(wording.not_opened(report["not_opened"]))
        if notes:
            report["notes"] = notes
        total = sum(row["tables"] for row in report["lakes"])
        metrics = {"lakes": len(tested), "tables": total, "issues": len(found)}
        warnings = [f.issue for f in found]
        if p.repair:  # the findings left are what it did not fix
            report["repaired"], warnings = repair(found)
            metrics["repaired"] = len(report["repaired"])
        return Outcome(report=report, warnings=tuple(warnings), metrics=metrics)

    def _inspect(self, lakes: Sequence[ReadLake]) -> tuple[dict[str, int], list[Finding]]:
        """Each lake's tables opened in a runtime (`dataset.inspect_tables`), and what it
        found. A call that failed in its runtime is that lake's INSPECT_FAILED, and the
        next lake is still opened. A runtime that can't start ends it: the lakes left are
        INSPECT_SKIPPED with that call's code and hint, and none tries again."""
        opened: dict[str, int] = {}
        found: list[Finding] = []
        for n, lake in enumerate(lakes):
            res = self.context.dispatch("dataset.inspect_tables", check=False, lake=lake.alias)
            if res.ok:
                opened[lake.lake_id] = int(res.report["opened"])
                found += [Finding(w, frozenset({lake.lake_id})) for w in res.warnings]
            elif _no_runtime(res):
                found.append(Finding(wording.skipped(lakes[n:], res.errors[0]), None))
                break
            else:
                failed = wording.inspect_failed(
                    lake.alias, lake.scope, res.errors[0].code, res.errors[0].hint
                )
                found.append(Finding(failed, frozenset({lake.lake_id})))
        return opened, found


def _report(
    tested: Sequence[ReadLake],
    tables: Mapping[str, int],
    opened: Mapping[str, int],
    found: Sequence[Finding],
) -> dict[str, Any]:
    """Each lake tested, with how many tables it holds and were opened, and what was found."""
    rows = [
        {
            "lake": lake.alias,
            "scope": lake.scope,
            "tables": tables[lake.lake_id],
            "opened": opened.get(lake.lake_id, 0),
            "issues": sum(1 for f in found if f.lakes is not None and lake.lake_id in f.lakes),
        }
        for lake in tested
    ]
    not_opened = sum(row["tables"] - row["opened"] for row in rows)
    return {"lakes": rows, "repaired": [], "not_opened": not_opened}


def _no_runtime(res: ExecutionResult) -> bool:
    """Whether a failed inspect never ran its worker, as every lake's would fail: the runtime
    could not be made ready (planning, creating or installing it failed, so the result
    names no runtime) or no worker could start in it."""
    return "runtime" not in res.executor_keys or res.errors[0].code in _NO_WORKER


class InspectTables(DatasetHandler):
    """Open each table of a lake with deltalake, for dataset.doctor --deep.

    A table it can't open, or that has a data file missing or of another size, is BAD_TABLE:
    what a read of the table would say. One with a day that no calendar has is
    DAY_OUT_OF_RANGE. No data file is opened."""

    name = "dataset.inspect_tables"
    params_cls = InspectParams
    runs_in = "runtime"  # every table of a lake, damaged ones too: never in main (ADR 0004)
    hidden = True
    history_keys = ("lake", "tables", "opened")

    @classmethod
    def plan(cls, params: InspectParams, planner: Planner) -> None:
        refs.visible_lake(Planning(planner), params.lake)  # its read path, from the ticket

    def on_handle(self, request: Request) -> Outcome:
        lake = refs.visible_lake(Locating(self.context), request.params.lake)
        alias, scope = lake.alias, lake.lake.scope
        try:
            names = [name for name in refs.table_names(lake.root) if refs.is_table_name(name)]
        except OSError as exc:  # this lake's folder can't be listed: its finding, by type
            return Outcome(
                report={"lake": alias, "tables": 0, "opened": 0},
                warnings=(wording.inspect_failed(alias, scope, type(exc).__name__),),
                metrics={"tables": 0, "opened": 0},
            )
        found = []
        opened = 0
        for name in names:
            table = f"{alias}.{name}"
            seen = delta_engine().looked_into(lake.table(name))
            if isinstance(seen, HandlerError):
                found.append(wording.bad_table(table, seen))
                continue
            opened += 1
            if seen:
                found.append(wording.far_days(table, seen, duckdb_engine().short))
        return Outcome(
            report={"lake": alias, "tables": len(names), "opened": opened},
            warnings=tuple(found),
            metrics={"tables": len(names), "opened": opened},
        )
