"""A document or a library file in the trash: its artifact says so, and until when, and only its
restore takes it from there (`artifacts.whereabouts`)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from toft.core.ids import new_id

from .conftest import MONDAY, catalog_file, new, ok, refused
from .library import PDF, put

DOCUMENT = ("docs.delete", "docs.restore", "doc", "toft docs restore")
FILE = ("docs.library_delete", "docs.library_restore", "file", "toft docs library-restore")


def made(s, how) -> str:
    return new(s) if how is DOCUMENT else str(put(s, "paper.pdf", PDF)["id"])


def where(s, id_: str) -> dict:
    return ok(s.dispatch("artifacts.whereabouts", id=id_))


def make_active(s, id_: str):
    return s.dispatch("artifacts.set_status", id=id_, status="active")


@pytest.mark.parametrize("how", [DOCUMENT, FILE], ids=["document", "library file"])
@pytest.mark.parametrize("before", ["active", "archived"])
def test_only_its_restore_takes_it_out_of_the_trash(s, on, how, before):
    delete, restore, of, command = how
    id_ = made(s, how)
    ok(s.dispatch("artifacts.set_status", id=id_, status=before))
    assert where(s, id_)["state"] == "there"
    until = ok(s.dispatch(delete, **{of: id_}))["restore_by"]
    said = {"id": id_, "state": "trash", "until": until, "restore": f"{command} {id_}"}
    assert where(s, id_) == said
    e = refused(make_active(s, id_), "ARTIFACT_TRASHED")
    assert f"{command} {id_}" in e.hint
    ok(s.dispatch(restore, **{of: id_}))
    about = ok(s.dispatch("artifacts.get", id=id_))
    assert (about["status"], where(s, id_)["state"]) == (before, "there")
    ok(make_active(s, id_))


@pytest.mark.parametrize("how", [DOCUMENT, FILE], ids=["document", "library file"])
def test_once_its_days_are_over_no_command_brings_it_back(s, on, how):
    id_ = made(s, how)
    ok(s.dispatch(how[0], **{how[2]: id_}))
    on(MONDAY + timedelta(days=31))
    refused(s.dispatch(how[1], **{how[2]: id_}), "RESTORE_TOO_LATE")
    said = where(s, id_)
    assert (said["state"], said["restore"]) == ("trash", None)
    e = refused(make_active(s, id_), "ARTIFACT_TRASHED")
    assert e.hint.startswith("No command brings it back any more")


def test_a_design_in_the_trash_gets_no_stage_from_its_artifact(s):
    id_ = new(s, "Reload", None, kind="design")
    ok(s.dispatch("docs.delete", doc=id_))
    e = refused(s.dispatch("artifacts.set_stage", id=id_, stage="building"), "ARTIFACT_TRASHED")
    assert f"toft docs restore {id_}" in e.hint


def test_a_superseded_document_stays_so_in_the_trash(s):
    old, newer = new(s, "Old"), new(s, "New")
    link = {"source": newer, "type": "supersedes", "target": old}
    link_id = ok(s.dispatch("artifacts.link", **link))["link_id"]
    ok(s.dispatch("docs.delete", doc=old))
    refused(make_active(s, old), "ARTIFACT_TRASHED")
    refused(s.dispatch("artifacts.unlink", link_id=link_id), "ARTIFACT_TRASHED")
    ok(s.dispatch("docs.restore", doc=old))
    ok(make_active(s, old))


def test_one_that_docs_does_not_know_is_gone(s):
    unknown = new_id()
    assert ok(s.dispatch("docs.whereabouts", ids=[unknown]))["ids"][unknown]["state"] == "gone"
    new(s)
    assert ok(s.dispatch("docs.whereabouts", ids=[unknown]))["ids"][unknown]["state"] == "gone"


def test_a_template_that_is_built_in_is_there_by_its_kind(s):
    said = ok(s.dispatch("docs.whereabouts", names=["decision", "hunter2"]))["names"]
    assert [said[kind]["state"] for kind in ("decision", "hunter2")] == ["there", "gone"]


# -- a template of the level's own: it has no trash ------------------------------------------------


def template(s, text: str = "## Why\n") -> str:
    """The artifact of the level's own `decision` template, saved with `text`."""
    return str(ok(s.dispatch("docs.template_save", template="decision", text=text))["id"])


def begins_with(s) -> str:
    return str(ok(s.dispatch("docs.template_show", template="decision"))["text"])


def test_a_template_that_was_put_back_is_there_and_active_means_used_again(s):
    id_ = template(s)
    assert where(s, id_)["state"] == "there"
    ok(s.dispatch("docs.template_reset", template="decision"))
    assert begins_with(s) != "## Why\n"
    # its versions are all kept, so it is in no trash and nothing of it runs out
    assert where(s, id_) == {"id": id_, "state": "there", "until": None, "restore": None}
    ok(make_active(s, id_))
    assert begins_with(s) == "## Why\n"


def test_a_template_whose_first_save_stopped_halfway_is_gone_and_is_not_made_active(s):
    id_ = template(s)
    ok(s.dispatch("docs.template_reset", template="decision"))
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DELETE FROM template_versions")
    assert where(s, id_)["state"] == "gone"
    refused(make_active(s, id_), "ARTIFACT_GONE")
    assert ok(s.dispatch("artifacts.get", id=id_))["status"] == "archived"
    assert template(s, "## Again\n") and begins_with(s) == "## Again\n"
