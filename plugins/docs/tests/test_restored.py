"""A level that is put back as a backup has it, while a page or an editor still has a text of a
document from before: that text is refused as any other that came too late, never put in place of
the restored one unnoticed."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft_docs.catalog import DocsCatalog, Renaming, names_in
from toft_docs.writing import Text, write

ID = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
AT = "2026-12-20T08:05:00.000+00:00"


def catalog(path: Path, edit: int, writer: str | None = None, number: int | None = None):
    made = DocsCatalog(path)
    made.add(ID, "a text", AT, names_in("a text"))
    made.written(ID, edit, writer, number)
    return made


@pytest.mark.parametrize(("then", "now"), [(3, 7), (3, 3), (9, 2)])
def test_no_text_from_before_the_restore_follows_the_restored_one(tmp_path, then, now):
    """`edit` counts on from the higher one, so no `base` a page has names the restored text."""
    with (
        catalog(tmp_path / "then.sqlite", then, "page", 4) as restored,
        catalog(tmp_path / "now.sqlite", now, "page", 9) as today,
    ):
        restored.carry_over(today)
        row = restored.document(ID)
        assert row.edit == max(then, now) + 1
        assert (row.writer, row.number) == (None, None)
        assert today.document(ID).edit == now


def test_a_catalog_with_none_before_it_only_forgets_who_wrote(tmp_path):
    with catalog(tmp_path / "then.sqlite", 3, "page", 4) as restored:
        restored.carry_over(None)
        row = restored.document(ID)
        assert (row.edit, row.writer, row.number) == (3, None, None)


def test_a_document_that_only_the_backup_has_is_as_it_was(tmp_path):
    with (
        catalog(tmp_path / "then.sqlite", 3) as restored,
        DocsCatalog(tmp_path / "now.sqlite") as today,
    ):
        restored.carry_over(today)
        assert restored.document(ID).edit == 3


def renaming(change: str, was_edit: int) -> Renaming:
    return Renaming(
        document_id=ID, change=change, renamed=ID, title="Sales", targets={"Orders": "Sales"},
        was_edit=was_edit, begun_at=AT, stopped=False, edit=None,
    )  # fmt: skip


@pytest.mark.parametrize("now", [2, 9])
def test_a_rename_the_backup_caught_halfway_is_left_to_be_finished_at_once(tmp_path, now):
    """`was_edit` says which text was looked at, so it follows that text's new number; one that was
    looked at in an earlier text still was. And no call is at it any more."""
    with (
        catalog(tmp_path / "then.sqlite", 5) as restored,
        catalog(tmp_path / "now.sqlite", now) as today,
    ):
        for change, was_edit in (("same", 5), ("since", 4)):
            restored.begin_renaming(renaming(change, was_edit))
        restored.carry_over(today)
        edit = restored.document(ID).edit
        left = {one.change: one for one in restored.renamings("edit IS NULL")}
        assert (left["same"].was_edit, left["since"].was_edit) == (edit, 4)
        assert all(one.stopped for one in left.values())


def test_a_page_s_text_from_before_a_rename_and_the_restore_is_no_edit_of_the_restored_one(
    tmp_path,
):
    """A rename lets a page go on with the text it had: not over a restore."""
    with (
        catalog(tmp_path / "then.sqlite", 4, "page", 4) as restored,
        catalog(tmp_path / "now.sqlite", 3, "page", 3) as today,
    ):
        restored.begin_renaming(renaming("done", 3))
        (one,) = restored.renamings("edit IS NULL")
        restored.renaming_is_done(one, 4)
        restored.carry_over(today)
        late = Text(text="typed since", base=3, writer="page", number=5)
        with pytest.raises(HandlerError) as refused, restored.transaction():
            write(restored, ID, late)
        assert refused.value.code == "DRAFT_STALE"
        assert restored.current(ID).text == "a text"
