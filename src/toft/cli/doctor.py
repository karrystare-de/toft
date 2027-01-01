"""`toft doctor`: every module's doctor (its operation `<module>.doctor`) in one summary,
each finding with its fix. A doctor runs with no params, in main and offline; the tenant's
doctors run in one session (which sweeps the tenant's temp scopes as every session does), the
doctors that need no tenant on a Dispatcher with none. It exits 5 when any doctor finds
something and 0 when all are clean; with no tenant chosen it skips the tenant's doctors and
says how to choose one.

`examine` runs them and `state`, `found` and `issues` say what one found: the console's Doctor
is these too, so the two never differ."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from toft.cli.on_level import OnLevel
from toft.cli.render import EXIT_PARTIAL, issue_lines, json_text, render, say
from toft.cli.runners import runner_for
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import HandlerError
from toft.core.personal import MISSING
from toft.dispatch import ModuleSpec, OperationInfo, failed_result, is_doctor, notes_of
from toft.session import operations

DOCTOR = "doctor"  # the command


@dataclass(frozen=True)
class Skipped:
    """A tenant's doctor that did not run, as no tenant was chosen: no run, so no result."""

    operation: str
    hint: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "status": "skipped", "message": "no tenant chosen",
                "hint": self.hint}  # fmt: skip


_NO_TENANT = "no tenant is chosen"
type Examined = ExecutionResult | Skipped  # what became of one doctor


class Runs[R](Protocol):
    """What runs doctors for `examine`: a session or the tenant commands, whose answer is the
    result, or the console, which waits for none that hangs and gives nothing back."""

    def dispatch(self, operation: str, /, **params: Any) -> R: ...

    def close(self) -> None: ...


def doctors(ops: Sequence[OperationInfo]) -> list[OperationInfo]:
    """Every module's doctor, by name."""
    return sorted((o for o in ops if is_doctor(o)), key=lambda o: o.name)


def examine[R](
    every: Sequence[OperationInfo], open_runner: Callable[[bool], Runs[R]]
) -> Iterator[R | Skipped]:
    """Run `every` doctor, one after another, and give what became of each as it ends.
    `open_runner(needs_tenant)` gives what runs those of a tenant, and those of none."""
    for needs_tenant in (False, True):
        names = [o.name for o in every if o.needs_tenant is needs_tenant]
        if not names:
            continue
        try:
            runner = open_runner(needs_tenant)
        except HandlerError as exc:
            if exc.code != "TENANT_REQUIRED":
                raise
            yield from (Skipped(name, exc.hint) for name in names)
            continue
        try:
            for name in names:
                yield runner.dispatch(name, from_cli=True)
        finally:
            runner.close()


def doctor(args: argparse.Namespace, specs: Sequence[ModuleSpec]) -> int:
    """Run every module's doctor; print one line per doctor, its findings with their fixes,
    and a summary (or every doctor's result with --json). Exit 5 when any found something."""
    ops = operations(specs)
    try:
        results = list(
            examine(doctors(ops), lambda needs_tenant: runner_for(needs_tenant, args, specs))
        )
    except HandlerError as exc:
        return render(failed_result(DOCTOR, exc), as_json=args.json)
    on_level = OnLevel(args.tenant, ops)
    results = [r if isinstance(r, Skipped) else on_level(r) for r in results]
    results.sort(key=lambda r: r.operation)
    if args.json:
        say(json_text({"doctors": [r.to_dict() for r in results]}))
    else:
        say("\n".join(_lines(results)))
    return EXIT_PARTIAL if any(map(found, results)) else 0


def _lines(results: Sequence[Examined]) -> list[str]:
    if not results:
        return ["no doctors yet"]
    lines, told = [], False
    skipped = [r for r in results if isinstance(r, Skipped)]
    for result in results:
        if isinstance(result, Skipped):
            continue
        lines.append(f"{result.operation}: {state(result)}")
        for kind, issue in issues(result):
            if kind == "error" and issue.code == MISSING:  # each doctor of the level says it
                if told:
                    continue
                told = True
            lines += ["  " + x for x in issue_lines(kind, issue)]
    if skipped:  # one reason and one thing to do about it, for them all
        names = ", ".join(r.operation.partition(".")[0] for r in skipped)
        lines += [f"skipped, as {_NO_TENANT}: {names}", f"  hint: {skipped[0].hint}"]
    with_findings = sum(map(found, results))
    lines.append(
        f"{len(results)} doctor{'s' * (len(results) != 1)}, {with_findings} with findings"
        + (f", {len(skipped)} skipped" if skipped else "")
    )
    return lines


def state(result: ExecutionResult) -> str:
    """ok, found (it ran and found something: "success" beside its findings would read as a
    contradiction), or the status of a doctor that failed."""
    if not found(result):
        return "ok"
    return "found" if result.status is Status.SUCCESS else result.status.value


def found(result: Examined) -> bool:
    """The doctor found something: a warning, or it failed. A skipped one did not run."""
    if isinstance(result, Skipped):
        return False
    return result.status is not Status.SUCCESS or bool(result.warnings)


def issues(result: ExecutionResult) -> list[tuple[str, Issue]]:
    """What to show under a doctor's line: its errors and warnings, then what it notes
    without counting it as a finding (`DoctorNote`s in `report["notes"]`)."""
    shown = [("error", i) for i in result.errors] + [("warning", i) for i in result.warnings]
    return shown + [("note", n) for n in (notes_of(result.report) if result.ok else ())]
