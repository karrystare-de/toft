"""A level that is put back as a backup has it, while a page or an editor still has a text of a
document from before: that text is refused as any other that came too late, never put in place of
the restored one unnoticed."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft.testing import inline_session
from toft_docs.catalog import DocsCatalog, Renaming, names_in
from toft_docs.writing import Text, write

from .conftest import (
    FRIDAY,
    MODULES,
    MONDAY,
    catalog_file,
    daily,
    days,
    new,
    ok,
    refused,
    rows,
    show,
)  # fmt: skip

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


def test_no_change_of_a_template_nor_a_tick_from_before_the_restore_can_be_undone(tmp_path):
    with inline_session(modules=MODULES) as s:
        saved = ok(s.dispatch("docs.template_save", template="note", text="## Why\n"))["undo"]
        id_ = new(s, "A", "## Open questions\n\n- [ ] Who?\n")
        right = ok(s.dispatch("docs.still_right", thing=id_))["undo"]
        ticked = ok(s.dispatch("docs.tick_question", doc=id_, line=3))["undo"]
        assert len(ok(s.dispatch("docs.undoable"))["changes"]) == 3
    with DocsCatalog(catalog_file()) as restored:
        restored.carry_over(None)
    with inline_session(modules=MODULES) as s:
        assert ok(s.dispatch("docs.undoable"))["changes"] == []
        for run in (saved, right, ticked):
            refused(s.dispatch("docs.undo", run_id=run), "CHANGE_NOT_FOUND")
        assert show(s, id_)["text"].endswith("- [x] Who?\n")


def test_a_restored_level_has_the_logs_of_the_backup_and_nothing_to_undo(on, tmp_path):
    """Its days and what they offer are the backup's; a carry-over from before is over, and a text
    from then follows none."""
    catalogs = catalog_file().parent
    with inline_session(modules=MODULES) as s:
        on(FRIDAY)
        friday = daily(s)["id"]
        ok(s.dispatch("docs.save", doc=friday, text="## Plan\n\n- [ ] Ask Ana\n- [ ] Read\n"))
        on(MONDAY)
        monday = daily(s)["id"]
        carried = ok(s.dispatch("docs.daily_carry", lines=[3]))
        text = show(s, monday)["text"]
    shutil.copytree(catalogs, tmp_path / "backup")
    with inline_session(modules=MODULES) as s:
        ok(s.dispatch("docs.undo", run_id=carried["undo"]))
        since = ok(s.dispatch("docs.daily_carry"))
        late = show(s, monday)["edit"]
        new(s, "Made since")
    with (
        DocsCatalog(tmp_path / "backup" / "docs.sqlite") as restored,
        DocsCatalog(catalog_file()) as today,
    ):
        restored.carry_over(today)
    shutil.rmtree(catalogs)
    shutil.copytree(tmp_path / "backup", catalogs)
    with inline_session(modules=MODULES) as s:
        assert daily(s)["id"] == monday and show(s, monday)["text"] == text
        assert days(s)["days"][-4]["id"] == friday
        offer = days(s)["offer"]
        assert (offer["answered"], [line["text"] for line in offer["lines"]]) == (True, ["Read"])
        assert rows("SELECT * FROM carried") == []
        for run in (carried["undo"], since["undo"]):
            refused(s.dispatch("docs.undo", run_id=run), "CHANGE_NOT_FOUND")
        for base in (1, 2, late):
            refused(s.dispatch("docs.draft", id=monday, text="late", base=base), "DRAFT_STALE")
        again = ok(s.dispatch("docs.daily_carry"))
        assert ok(s.dispatch("docs.undo", run_id=again["undo"]))["removed"] == 1
        assert show(s, monday)["text"] == text
