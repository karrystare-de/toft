"""What counts as a change, and which refusals of an undo are an end (`toft.console.changing`)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from toft import modules
from toft.console.changing import ENDS, is_change
from toft.console.levels import problem_shown
from toft.contracts import Issue

REPO = Path(__file__).parents[3]
CODE = re.compile(r'"(?:\{[a-z.]+\}_)?([A-Z][A-Z_]+)"')
# `toft_docs.titled.Words` and work's put their code before the rest
TITLED = ("DOCUMENT_", "LIBRARY_FILE_", "INITIATIVE_")


@pytest.fixture(scope="module")
def raised() -> set[str]:
    """Every word in capitals of the source, as a code is written, but for the list itself."""
    found: set[str] = set()
    for source in (REPO / "src", *REPO.glob("plugins/*/src")):
        for file in source.rglob("*.py"):
            if file.name != "changing.py":
                found.update(CODE.findall(file.read_text(encoding="utf-8")))
    return found


@pytest.mark.parametrize("code", sorted(ENDS))
def test_each_end_is_a_code_that_toft_raises(raised, code):
    """One that is misspelt, or renamed later, would be tried again and again."""
    titled = [code.removeprefix(kind) for kind in TITLED if code.startswith(kind)]
    assert code in raised or any(rest in raised for rest in titled)


@pytest.mark.parametrize(
    ("code", "over"),
    [("CHANGED_SINCE", True), ("RESTORE_TOO_LATE", True), ("CATALOG_BUSY", False),
     ("LEVEL_BUSY", False), ("RESOURCE_BUSY", False), ("LAKE_NOT_FOUND", False)],
)  # fmt: skip
def test_a_page_is_told_that_it_is_an_end_and_of_no_other(code, over):
    shown = problem_shown(Issue(code, "it", "Do."))
    assert shown == {"code": code, "message": "it", "hint": "Do."} | (
        {"over": True} if over else {}
    )


@pytest.mark.parametrize(
    ("operation", "params", "report", "changes"),
    [
        ("storage.create", {}, {}, True),
        ("storage.list", {}, {}, False),
        ("storage.trash", {"dry_run": True}, {"trash_id": "x"}, False),
        ("docs.save", {}, {"changed": True}, True),
        ("docs.save", {}, {"changed": False}, False),
        # its `changed` counts the other documents, of which none may have said its name
        ("docs.rename", {}, {"changed": 0}, True),
        ("docs.library_rename", {}, {"changed": 0}, True),
        ("tenant.archive", {}, {"already": False}, True),
        ("tenant.archive", {}, {"already": True}, False),
        ("artifacts.doctor", {"repair": False}, {}, False),
        ("artifacts.doctor", {"repair": True}, {}, True),
        ("artifacts.views", {"action": "list"}, {}, False),
        ("artifacts.views", {"action": "save"}, {}, True),
        ("storage.lint", {"args": ["--select", "I"]}, {}, False),
        ("storage.lint", {"args": ["src", "--fix"]}, {}, True),
        ("storage.lint", {}, {}, False),
        ("runs.cancel", {}, {"status": "cancelled", "stopped": False}, True),
        ("runs.cancel", {}, {"status": "success", "stopped": False}, False),  # it had ended before
        # the Notebooks screen starts it by itself, and nobody who presses Ctrl+Z means that
        ("notebook.start", {}, {"already": False}, False),
        ("db.load_names", {"profile": "erp"}, {"tables": 3}, False),
        ("db.load_columns", {"profile": "erp", "table": 1}, {"columns": 3}, False),  # at a dot
        ("db.forget_names", {"profile": "erp"}, {"forgotten": 3}, True),
        ("removed.operation", {}, {}, True),  # nobody can say any more that it only read
    ],
)
def test_what_counts_as_a_change(operation, params, report, changes):
    assert is_change(operation, params, report, modules.MODULES) is changes
