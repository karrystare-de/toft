"""A level that is put back as a backup has it, while a page or an editor still has a text of a
document from before: that text is refused as any other that came too late, never put in place of
the restored one unnoticed."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft_docs.catalog import DocsCatalog

ID = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"


def catalog(path: Path, edit: int, writer: str | None = None, number: int | None = None):
    made = DocsCatalog(path)
    made.add(ID, "a text", "2026-12-20T08:05:00.000+00:00")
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
