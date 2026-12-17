"""`toft doctor`: every module's doctor (`ModuleSpec.doctor`) in one summary, each finding
with its fix. A doctor runs with no params, in main and offline; the tenant's doctors run in
one session (which sweeps the tenant's temp scopes as every session does), the doctors that
need no tenant on a Dispatcher with none. It exits 5 when any doctor finds something and 0
when all are clean; with no tenant chosen it skips the tenant's doctors and says how to
choose one."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Mapping, Sequence

from toft import modules
from toft.cli.render import EXIT_PARTIAL, issue_lines, render
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.dispatch import ModuleSpec, OperationInfo, failed_result
from toft.session import Session, TenantCommands

DOCTOR = "doctor"  # the top-level command
SKIPPED = "SKIPPED_NO_TENANT"


def doctors(specs: Iterable[ModuleSpec], ops: Sequence[OperationInfo]) -> list[OperationInfo]:
    """The operations the modules name as their doctors, by name."""
    named = {spec.doctor for spec in specs if spec.doctor}
    return sorted((o for o in ops if o.name in named), key=lambda o: o.name)


def doctor(args: argparse.Namespace, ops: Sequence[OperationInfo]) -> int:
    """Run every module's doctor; print one line per doctor, its findings with their fixes,
    and a summary (or every doctor's result with --json). Exit 5 when any found something."""
    found = doctors(modules.MODULES, ops)
    results: list[ExecutionResult] = []
    tenantless = [o.name for o in found if not o.needs_tenant]
    in_tenant = [o.name for o in found if o.needs_tenant]
    if tenantless:
        with TenantCommands() as runner:
            results += [runner.dispatch(name, from_cli=True) for name in tenantless]
    if in_tenant:
        try:
            session = Session(args.tenant, args.environment, record=False)
        except HandlerError as exc:
            if exc.code != "TENANT_REQUIRED":
                return render(failed_result(DOCTOR, exc), as_json=args.json)
            results += [_skipped(name, exc) for name in in_tenant]
        else:
            with session:
                results += [session.dispatch(name, from_cli=True) for name in in_tenant]
    results.sort(key=lambda r: r.operation)
    if args.json:
        print(json.dumps({"doctors": [r.to_dict() for r in results]}, indent=2, default=str))
    else:
        print("\n".join(_lines(results)))
    return EXIT_PARTIAL if any(map(_found, results)) else 0


def _lines(results: Sequence[ExecutionResult]) -> list[str]:
    if not results:
        return ["no doctors yet"]
    lines = []
    for result in results:
        lines.append(f"{result.operation}: {_state(result)}")
        for kind, issues in (("error", result.errors), ("warning", result.warnings)):
            lines += ["  " + x for issue in issues for x in issue_lines(kind, issue)]
        lines += ["  " + x for note in _notes(result) for x in issue_lines("note", note)]
    found = sum(map(_found, results))
    skipped = sum(map(_was_skipped, results))
    lines.append(
        f"{len(results)} doctor{'s' * (len(results) != 1)}, {found} with findings"
        + (f", {skipped} skipped" if skipped else "")
    )
    return lines


def _state(result: ExecutionResult) -> str:
    """ok, found (it ran and found something: "success" beside its findings would read as a
    contradiction), skipped, or the status of a doctor that failed."""
    if _was_skipped(result):
        return "skipped"
    if not _found(result):
        return "ok"
    return "found" if result.status is Status.SUCCESS else result.status.value


def _found(result: ExecutionResult) -> bool:
    """The doctor found something: a warning, or it failed. A skipped one did not run."""
    if _was_skipped(result):
        return False
    return result.status is not Status.SUCCESS or bool(result.warnings)


def _was_skipped(result: ExecutionResult) -> bool:
    return any(w.code == SKIPPED for w in result.warnings)


def _skipped(operation: str, why: HandlerError) -> ExecutionResult:
    """A tenant's doctor with no tenant chosen: skipped, saying how to choose one."""
    note = Issue(SKIPPED, "skipped: no tenant chosen", why.hint)
    return ExecutionResult(
        run_id=new_id(), operation=operation, status=Status.SUCCESS, warnings=(note,)
    )


def _notes(result: ExecutionResult) -> list[Issue]:
    """What a doctor notes without counting it as a finding (`report["notes"]`: a list of
    `{code, message, hint}`)."""
    notes = result.report.get("notes") if result.ok else None
    if not isinstance(notes, list | tuple):
        return []
    return [
        Issue(str(n.get("code", "NOTE")), str(n.get("message", "")), n.get("hint"))
        for n in notes
        if isinstance(n, Mapping)
    ]
