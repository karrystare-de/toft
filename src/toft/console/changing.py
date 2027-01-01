"""What counts as a change: what Ctrl+Z goes back through, and names first when nothing takes it
back. One rule for the answer that a page gets of what it did and for what run history tells."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from toft.dispatch import Handler, ModuleSpec

# what a report says, under these, of whether the call changed anything
FLAGS = ("changed", "new", "made", "added", "moved")
# their `changed` counts the other documents whose text a rename changed too
OF_OTHERS = frozenset({"docs.rename", "docs.library_rename"})
# What a page starts by itself changes nothing that anyone would take back: JupyterLab, for the
# Notebooks screen, and the columns of a table, at a dot in a SQL box. Nor do the names of a
# profile's tables: a server has them still, and the next load reads them again.
STARTS = frozenset({"notebook.start", "db.load_columns", "db.load_names"})
# The refusals that no further try gets past: the thing was changed since, was put away, is gone, or
# something else is in its place. An undo that meets one is over, and the next press goes past it.
# After any other (a catalog that is busy, a server that is away) the next press is about it again.
ENDS = frozenset({
    "CHANGED_SINCE", "CHANGE_NOT_FOUND", "RUN_NOT_FOUND",
    "NOTE_CHANGED", "CONTRACT_REPLACED", "QUERY_CHANGED",
    "TRASH_NOT_FOUND", "RESTORE_TOO_LATE", "DOCUMENT_TRASHED", "LIBRARY_FILE_TRASHED",
    "DOCUMENT_NOT_TRASHED", "LIBRARY_FILE_NOT_TRASHED", "LIBRARY_FILE_TITLE_SHOWN",
    "TASK_ARCHIVED", "INITIATIVE_ARCHIVED",
    "ARTIFACT_NOT_FOUND", "BACKUP_NOT_FOUND", "DOCUMENT_NOT_FOUND", "FILE_NOT_FOUND",
    "INITIATIVE_NOT_FOUND", "LIBRARY_FILE_NOT_FOUND", "PRESET_NOT_FOUND", "QUERY_NOT_FOUND",
    "SCOPE_NOT_FOUND", "TABLE_NOT_FOUND", "TENANT_NOT_FOUND", "VIEW_NOT_FOUND",
    "ARTIFACT_EXISTS", "DOCUMENT_EXISTS", "FILE_EXISTS", "INITIATIVE_EXISTS",
    "LIBRARY_FILE_EXISTS", "PRESET_EXISTS", "QUERY_EXISTS", "SCOPE_EXISTS",
    "RESTORE_CONFLICT",
})  # fmt: skip


def handler_of(operation: str, specs: Iterable[ModuleSpec]) -> type[Handler] | None:
    """Its handler among the modules `specs`; None of a module that is not installed any more."""
    named = (h for m in specs for h in m.handlers if h.name == operation)
    return next(named, None)


def is_change(
    operation: str,
    params: Mapping[str, Any],
    report: Mapping[str, Any],
    specs: Iterable[ModuleSpec],
) -> bool:
    """Whether a call that ended well changed something: by what its operation does, as every page
    says it (`screens/commands.py`, `does`), and by its own report, that nothing changed."""
    handler = handler_of(operation, specs)
    if handler is None:
        return True
    if operation in STARTS:
        return False
    if not handler.recorded or params.get("dry_run") or _nothing(operation, report):
        return False
    if handler.changes_with:  # it only reads when none of these asks for more
        return any(_asked_for(one, params) for one in handler.changes_with)
    return handler.safety_tier != "S0" or handler.asks_first is not None


def _nothing(operation: str, report: Mapping[str, Any]) -> bool:
    if report.get("already"):
        return True
    if operation == "runs.cancel":  # `status` is how that run ended: maybe before the cancel came
        return report.get("status", "cancelled") != "cancelled"
    said = [report[key] for key in FLAGS if key in report and operation not in OF_OTHERS]
    return bool(said) and not any(said)


def _asked_for(what: str, params: Mapping[str, Any]) -> bool:
    """Whether the params ask for the part of a read that changes: `--repair`, `ACTION other
    than list`, or `ARGS with --fix`."""
    name, _, but = what.partition(" other than ")
    name, _, word = name.partition(" with ")
    value = params.get(name.strip().lstrip("-").lower().replace("-", "_"))
    if word:
        return word in (value or ())
    return value not in (None, False, "", "false", but or None)
