"""A module's doctor: its operation named `<module>.doctor`, which tests the module's setup
and which `toft doctor` runs for it (README.md, "A module's doctor"). `toft doctor` runs every
one with no params, in main and offline, in an archived tenant too, so registering refuses a
doctor that could not run that way (DOCTOR_INVALID). Each finding is a warning whose hint is
its fix; one that `--repair` mends is a `Finding` of `report_of`. A note (`report["notes"]`, a
list of `DoctorNote`) is shown and never counted."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

from toft.contracts import Issue, Status
from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import personal_catalog
from toft.dispatch.handler import Handler, OperationInfo, Outcome
from toft.dispatch.module import ModuleSpec

DOCTOR = "doctor"  # a module's doctor is its operation `<module>.doctor`
NOTES = "notes"  # the report key of what a doctor notes without counting it


class DoctorNote(TypedDict):
    """Something a doctor notes and does not count as a finding: an optional tool that is
    missing, say."""

    code: str
    message: str
    hint: str


@dataclass(frozen=True)
class Finding:
    """One thing out of step: its code, what is wrong, how to fix it, and what `--repair` does
    about it (None: only a person can). What `mend` gives back is not wrong, but is said: what
    it left as it was, and why."""

    code: str
    what: str
    fix: str
    mend: Callable[[], Iterable[Issue | HandlerError] | None] | None = None

    def issue(self) -> Issue:
        return Issue(self.code, self.what, self.fix)

    def repaired(self) -> tuple[Issue | None, tuple[Issue, ...]]:
        """Mend it; what is still wrong, or None, and what is to be said of it. A failure is its
        outcome, never the run's: one bad thing keeps no other from being mended."""
        if self.mend is None:
            return self.issue(), ()
        try:
            said = self.mend()
        except HandlerError as exc:
            return Issue.from_error(exc), ()
        return None, tuple(
            Issue.from_error(one) if isinstance(one, HandlerError) else one for one in said or ()
        )


def report_of(
    findings: Iterable[Finding], *, repair: bool, notes: Iterable[DoctorNote] = ()
) -> Outcome:
    """A doctor's outcome: each finding a warning; with `repair`, what mending each came to
    (`repaired`), PARTIAL when one is still there; what mending one left is a warning."""
    found, noted = list(findings), list(notes)
    listed = [{"code": f.code, "what": f.what, "fix": f.fix} for f in found]
    report: dict[str, Any] = {"found": len(found), "findings": listed}
    if noted:
        report[NOTES] = noted
    if not repair:
        return Outcome(report=report, warnings=tuple(f.issue() for f in found))
    done = [(f, *f.repaired()) for f in found]
    report["repaired"] = [
        {"code": f.code, "outcome": "failed" if e else "fixed", "hint": e.hint if e else None}
        for f, e, _ in done
    ]
    errors = tuple(e for _, e, _ in done if e is not None)
    said = tuple(one for _, _, its in done for one in its)
    status = Status.PARTIAL if errors else Status.SUCCESS
    return Outcome(status, report, errors=errors, warnings=said)


def of_personal(cls: type[Catalog], upgrade: str, things: str) -> Iterator[Finding]:
    """From a tenant: why personal's `things` ("documents"), which its `cls` catalog keeps,
    can't be read, such as CATALOG_OUTDATED (`upgrade` brings it up to date)."""
    try:
        catalog = personal_catalog(cls, upgrade)
    except HandlerError as exc:
        yield Finding(exc.code, f"personal's {things} are left out: {exc.message}", exc.hint or "")
        return
    if catalog is not None:
        catalog.close()


def is_doctor(op: OperationInfo | type[Handler]) -> bool:
    """Whether `op` is its module's doctor."""
    return op.name == f"{op.module}.{DOCTOR}"


def refuse_unrunnable_doctor(spec: ModuleSpec) -> None:
    """DOCTOR_INVALID for a `<module>.doctor` that `toft doctor` could not run as it runs
    every doctor: with no params, in main, as a command the CLI shows."""
    doctor = next((h for h in spec.handlers if is_doctor(h)), None)
    if doctor is None:
        return
    required = [
        f.name
        for f in dataclasses.fields(doctor.params_cls)
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
    ]
    why = [
        *([f"it is {doctor.safety_tier}, not S0"] if doctor.safety_tier != "S0" else []),
        *([f"it runs in a {doctor.runs_in}, not in main"] if doctor.runs_in != "main" else []),
        *(["it is child-only"] if doctor.child_only else []),
        *(["it is hidden"] if doctor.hidden else []),
        *([f"`{name}` has no default" for name in required]),
    ]
    if why:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "DOCTOR_INVALID",
            f"{doctor.name} can't be run by toft doctor: {'; '.join(why)}",
            "toft doctor runs every `<module>.doctor` with no params, in main and offline, in "
            "an archived tenant too: make it S0 and runs_in='main', shown on the CLI, with a "
            "default for every param. It fixes only when a param asks it to, such as "
            "`--repair`, which it refuses itself where it may not write.",
        )


def notes_of(report: Mapping[str, Any]) -> tuple[Issue, ...]:
    """The notes in a doctor's report (`DoctorNote`s under `notes`), as issues to show."""
    notes = report.get(NOTES)
    if not isinstance(notes, list | tuple):
        return ()
    return tuple(
        Issue(str(n.get("code", "NOTE")), str(n.get("message", "")), n.get("hint") or None)
        for n in notes
        if isinstance(n, Mapping)
    )
