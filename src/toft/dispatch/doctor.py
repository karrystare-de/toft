"""A module's doctor: its operation named `<module>.doctor`, which tests the module's setup
and which `toft doctor` runs for it (README.md, "A module's doctor"). `toft doctor` runs every
one with no params, in main and offline, in an archived tenant too, so registering refuses a
doctor that could not run that way (DOCTOR_INVALID). Each finding is a warning whose hint is
its fix; a note (`report["notes"]`, a list of `DoctorNote`) is shown and never counted."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any, TypedDict

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.handler import Handler, OperationInfo
from toft.dispatch.module import ModuleSpec

DOCTOR = "doctor"  # a module's doctor is its operation `<module>.doctor`
NOTES = "notes"  # the report key of what a doctor notes without counting it


class DoctorNote(TypedDict):
    """Something a doctor notes and does not count as a finding: an optional tool that is
    missing, say."""

    code: str
    message: str
    hint: str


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
