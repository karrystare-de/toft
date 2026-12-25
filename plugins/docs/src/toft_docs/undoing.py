"""`docs.undo`: take back one of the owner's last changes that a page offers to undo: the lines
carried over into a daily log (`toft_docs.carrying`), a change of a design's baseline or review
checklist (`toft_docs.designs`), or a project started from one (`toft_docs.starts`). Each can be
taken back once, for an hour, and only while what it changed is still as it left it. A document's
text needs none: every version of it is kept."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.carrying import Carry, take_back
from toft_docs.designs import take_back_change
from toft_docs.starts import undo


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (`undo` in its report, or toft "
            "runs list).",
            "positional": True,
            "complete": "run",
        }
    )


class Undo(DocsChange):
    """Undo one of your last changes to a design or a daily log, or the start of a project.

    A design's tick, line or baseline; a log's carried lines; or a project started from a design,
    which goes to the trash: its tasks go, and the design has its stage back.

    Once, for an hour, and only while what it changed is still as it left it. A start that stopped
    halfway can be taken back at any time."""

    name = "docs.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id", "id", "line", "removed", "stay", "version", "project")

    def change(self, request: Request[UndoParams]) -> Outcome:
        documents, run_id = self.documents, request.params.run_id.strip().upper()
        after = stamp(clock.now() - clock.UNDO_FOR)
        with documents.to_write() as catalog:
            start = catalog.start(run_id)
        if start is not None and (start.state != "made" or start.held_at > after):
            report = undo(documents, start, request.run_id)
            return Outcome(report=report, artifacts=(start.document_id,))
        with documents.to_write() as catalog:
            changed = catalog.design_change(run_id, after)
            if changed is not None:
                take_back_change(catalog, changed)
                report = {
                    "undone": changed.operation,
                    "run_id": run_id,
                    "id": changed.document_id,
                    "line": changed.line,
                }
                return Outcome(report=report, artifacts=(changed.document_id,))
            row = catalog.carried_by(run_id)
            if row is None or row.made_at <= after:
                raise no_change()
            removed, stay, version, edit = take_back(catalog, row, request.run_id)
        report = {
            "undone": Carry.name,
            "run_id": run_id,
            "id": row.document_id,
            "removed": removed,
            "stay": stay,
            "version": version.version,
            "edit": edit,
        }
        if stay:
            many = "1 of the lines stays" if stay == 1 else f"{stay} of the lines stay"
            report["note"] = f"{many}: changed since, or beside one that says the same"
        warnings = documents.tell(row.document_id)
        return Outcome(report=report, warnings=warnings, artifacts=(row.document_id,))


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to take back by that run here",
        "What docs daily-carry, start-project and the design operations did can be undone once, "
        "for an hour. An earlier text of a document comes back with toft docs save DOC "
        "--from-version N.",
    )
