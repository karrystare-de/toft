"""What a call is told of the document or the library file it names, in each kind's own words, to
the letter: the core puts most of the sentences together (`toft.core.titled`)."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from toft.contracts import ExecutionResult

from .conftest import catalog_file, new, ok, refused
from .library import PDF, put


def words(result: ExecutionResult, code: str) -> tuple[str, str | None]:
    error = refused(result, code)
    return error.message, error.hint


@pytest.mark.parametrize("kind", ["document", "library file"])
def test_one_that_is_not_found_whole_is_told_in_its_own_words(s, kind):
    if kind == "document":
        lost, other = new(s, "Lost"), put(s, "other.pdf", PDF)["id"]
        operation, param, every, other_type = "docs.show", "doc", "toft docs list", "library_file"
    else:
        lost, other = put(s, "lost.pdf", PDF, title="Lost")["id"], new(s, "Other")
        operation, param, every = "docs.library_show", "file", "toft docs library-list"
        other_type = "document"
    code = kind.upper().replace(" ", "_")

    def shown(given: str) -> ExecutionResult:
        return s.dispatch(operation, **{param: given})

    assert words(shown("Lots"), f"{code}_NOT_FOUND") == (
        f"no {kind} has that title or id",
        f"Did you mean `Lost`? List them: {every} (--status archived, or trashed, for the others).",
    )
    assert words(shown(other), f"NOT_A_{code}") == (
        f"that id is a {other_type}'s, not a {kind}'s", f"Find the {kind}: {every}",
    )  # fmt: skip
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (lost,))
    assert words(shown(lost), f"{code}_UNREGISTERED") == (
        f"that {kind} is kept, but toft's artifacts lost it",
        "Bring it back into the lists: toft docs doctor --repair",
    )


@pytest.mark.parametrize("kind", ["document", "library file"])
def test_what_the_trash_has_is_told_in_its_own_words(s, kind):
    if kind == "document":
        id_, before = new(s, "Old"), "toft docs "
        operations, param = ("docs.show", "docs.restore", "docs.delete"), "doc"
        unarchive = "toft docs unarchive DOC"
    else:
        id_, before = put(s, "old.pdf", PDF, title="Old")["id"], "toft docs library-"
        operations = ("docs.library_show", "docs.library_restore", "docs.library_delete")
        param, unarchive = "file", "toft artifacts set-status ID active"
    show, restore, delete = operations
    code = kind.upper().replace(" ", "_")
    assert words(s.dispatch(restore, **{param: "Old"}), f"{code}_NOT_TRASHED") == (
        f"that {kind} is not in the trash",
        f"List what is: {before}list --status trashed. An archived one comes back with: "
        f"{unarchive}",
    )
    ok(s.dispatch(delete, **{param: "Old"}))
    assert words(s.dispatch(show, **{param: "Old"}), f"{code}_TRASHED") == (
        f"that {kind} is in the trash", f"Bring it back first: {before}restore {id_}",
    )  # fmt: skip
