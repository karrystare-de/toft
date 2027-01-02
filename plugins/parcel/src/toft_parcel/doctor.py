"""`parcel.doctor`, which `toft doctor` runs: what a process that died left of a parcel. A half file
in a folder of the owner's, which no list of toft's shows, and a take that stopped part way.

The folder is outside toft, so its two looks at it are operations of their own (`parcel.half`,
`parcel.clear`): only a param gives a handler a path outside."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial

from toft.contracts import Issue
from toft.core.ages import now
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import DoctorNote, Finding, report_of
from toft_parcel import exporting, taking
from toft_parcel.base import ParcelHandler
from toft_parcel.catalog import ExportRow, ParcelCatalog

KEPT_DAYS = 30  # how long a half file is looked for whose folder is gone
REPAIR = "toft parcel doctor --repair"
_PART = re.compile(re.escape(exporting.PART).replace(r"\{\}", "[0-9A-Z]{26}"))
THERE, GONE, NO_FOLDER = "there", "gone", "no folder"


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={
            "help": "Delete each half file that was never a parcel, and take back what a take that "
            "stopped part way brought."
        },
    )


class Doctor(ParcelHandler):
    """List what a process that died left of a parcel, each with its fix; --repair clears it.

    PARCEL_HALF_WRITTEN: an export never came to its end, and its half file, which nobody can open,
    is still in the folder. PARCEL_HALF_TAKEN: a take never came to its end; repair takes back what
    it brought, and puts into the trash what you changed of that since. The next toft parcel take
    does that too. It notes HALF_FILE_NOT_SEEN for a folder that isn't there now, on a drive that is
    not plugged in say."""

    name = "parcel.doctor"
    params_cls = DoctorParams
    safety_tier = "S0"
    full_help = True
    changes_with = ("--repair",)
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        repair = request.params.repair
        if repair:
            refuse_changes(self.context.tenant, self.name)
        self._notes: list[DoctorNote] = []
        findings = [*self._half_files(repair), *self._half_takes()]
        return report_of(findings, repair=repair, notes=self._notes)

    # -- exports -------------------------------------------------------------------------------

    def _half_files(self, repair: bool) -> Iterator[Finding]:
        tenant = self.context.tenant
        catalog = ParcelCatalog.existing(tenant)
        if catalog is None:
            return
        with catalog:
            rows = catalog.exports()
        running = set(LockFolder.of(tenant, *exporting.LOCKS).uses()) if rows else set()
        for row in rows:
            if row.run_id.lower() in running:
                continue
            said = self.context.read("parcel.half", check=False, folder=row.folder, file=row.file)
            where = said.report["is"] if said.ok else NO_FOLDER
            if where == THERE:
                yield Finding(
                    "PARCEL_HALF_WRITTEN",
                    f"a parcel was never written to its end (run {row.run_id}), and its half file "
                    "is still in the folder it was to go to",
                    f"Delete it: {REPAIR}",
                    partial(self._clear, row),
                )
            elif (
                where == NO_FOLDER
                and (now() - datetime.fromisoformat(row.began_at)).days < KEPT_DAYS
            ):
                self._notes.append(_not_seen(row))
            elif repair:
                self._forget(row)

    def _clear(self, row: ExportRow) -> None:
        self.context.dispatch("parcel.clear", folder=row.folder, file=row.file)
        self._forget(row)

    def _forget(self, row: ExportRow) -> None:
        with ParcelCatalog.for_tenant(self.context.tenant) as catalog:
            catalog.end_export(row.run_id)

    # -- takes ---------------------------------------------------------------------------------

    def _half_takes(self) -> Iterator[Finding]:
        tenant = self.context.tenant
        if not taking.begun(tenant) or LockFolder.of(tenant, *taking.LOCKS).gate_held():
            return
        for run_id in taking.begun(tenant):  # again: the one that held the gate may be done by now
            yield Finding(
                "PARCEL_HALF_TAKEN",
                f"a parcel was never taken in to its end (run {run_id}), and a part of it is here",
                f"Take it back: {REPAIR}. Then take the parcel in again",
                partial(self._take_back, run_id),
            )

    def _take_back(self, run_id: str) -> tuple[Issue, ...]:
        with taking.one_at_a_time(self.context.tenant):
            if run_id in taking.begun(self.context.tenant):
                left = taking.taken_back(self.context, run_id)
                if left is not None:
                    raise left
        return ()


def _not_seen(row: ExportRow) -> DoctorNote:
    return DoctorNote(
        code="HALF_FILE_NOT_SEEN",
        message=f"a parcel was never written to its end (run {row.run_id}), and the folder it was "
        "to go to is not there now",
        hint=f"If it is on a drive, plug that in and run {REPAIR}. Else there is nothing to do: "
        f"toft forgets it after {KEPT_DAYS} days.",
    )


# -- the folder of the owner's -----------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class HalfParams(Params):
    folder: OutsidePath = field(
        metadata={
            "help": "The folder that a parcel was to go to.",
            "unrecorded": True,
            "outside": Outside(folder=True, write=True),
        }
    )
    file: str = field(metadata={"help": "The name of its half file."})


class Half(ParcelHandler):
    """Say whether a half parcel is there still (modules only)."""

    name = "parcel.half"
    params_cls = HalfParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False

    def on_handle(self, request: Request[HalfParams]) -> Outcome:
        p = request.params
        if not p.folder.is_dir():
            return Outcome(report={"is": NO_FOLDER})
        return Outcome(report={"is": THERE if (p.folder / named(p.file)).lexists() else GONE})


class Clear(ParcelHandler):
    """Delete a half parcel (modules only)."""

    name = "parcel.clear"
    params_cls = HalfParams
    safety_tier = "S1"
    hidden = True
    child_only = True

    def on_handle(self, request: Request[HalfParams]) -> Outcome:
        p = request.params
        try:
            (p.folder / named(p.file)).unlink(missing_ok=True)
        except OSError as exc:  # its text names the folder
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "HALF_FILE_KEPT",
                f"the half file of a parcel can't be deleted ({type(exc).__name__})",
                f"Close what has it open, then run {REPAIR} again; or delete it yourself: its name "
                "ends in .toft-part.",
            ) from None
        return Outcome(report={"cleared": True})


def named(file: str) -> str:
    """The name of a half parcel. Any other is refused: nothing else of a folder is toft's."""
    if _PART.fullmatch(file) is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`file` is no half parcel's name",
            "toft parcel doctor names each one that is left.",
        )
    return file


HANDLERS = (Doctor, Half, Clear)
