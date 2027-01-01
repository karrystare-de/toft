"""An artifact whose thing is in its module's trash, or gone: nobody but that module makes it
active again, by any of the ways there are, and each refusal says what brings it back."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from toft.core.ids import new_id
from toft.dispatch import Where, Whereabouts
from toft.session import Session

from .conftest import THINGS, as_, err, ok, reg

STATUS = ("artifacts.set_status", {"status": "active"})


def scope(s, name: str = "raw", kind: str = "folder") -> str:
    return str(ok(s.dispatch("storage.create", scope=name, kind=kind))["id"])


def get(s, aid: str) -> dict:
    return ok(s.dispatch("artifacts.get", id=aid))


def where(s, aid: str) -> dict:
    return ok(s.dispatch("artifacts.whereabouts", id=aid))


@pytest.mark.parametrize("kind", ["folder", "lake"])
@pytest.mark.parametrize("put_away_first", [False, True])
def test_a_scope_in_the_trash_is_made_active_by_its_restore_alone(s, kind, put_away_first):
    aid = scope(s, kind=kind)
    if put_away_first:  # by hand, before it went: it says `chosen`, and is in the trash as well
        ok(s.dispatch("artifacts.set_status", id=aid, status="archived"))
    trashed = ok(s.dispatch("storage.trash", scope="raw"))
    e = err(s.dispatch(STATUS[0], id=aid, **STATUS[1]), "ARTIFACT_TRASHED")
    assert trashed["restore"] == f"toft storage restore {trashed['trash_id']}"
    assert trashed["restore"] in e.hint
    err(s.dispatch("storage.show", scope="raw"), "SCOPE_NOT_FOUND")
    assert get(s, aid)["status"] == "archived"
    ok(s.dispatch("storage.restore", trash_id=trashed["trash_id"]))
    assert get(s, aid)["status"] == "active" and where(s, aid)["state"] == "there"


def test_it_says_until_when_the_trash_keeps_it_and_what_brings_it_back(s):
    aid = scope(s)
    assert where(s, aid) == {"id": aid, "state": "there", "until": None, "restore": None}
    trashed = ok(s.dispatch("storage.trash", scope="raw"))
    entry = ok(s.dispatch("storage.trash_list"))
    until = datetime.fromisoformat(entry["trash"][0]["deleted_at"])
    until += timedelta(days=entry["trash_days"])
    said = where(s, aid)
    assert datetime.fromisoformat(said["until"]) == until
    assert (said["state"], said["restore"]) == ("trash", trashed["restore"])


def test_a_scope_that_was_emptied_out_of_the_trash_is_gone_for_good(s):
    aid = scope(s)
    ok(s.dispatch("storage.trash", scope="raw"))
    ok(s.dispatch("storage.gc", older_than="0s"))
    assert where(s, aid) == {"id": aid, "state": "gone", "until": None, "restore": None}
    err(s.dispatch(STATUS[0], id=aid, **STATUS[1]), "ARTIFACT_GONE")
    assert get(s, aid)["status"] == "archived"


def test_a_newer_scope_of_its_name_is_not_taken_for_it(s):
    aid = scope(s)
    trashed = ok(s.dispatch("storage.trash", scope="raw"))
    newer = scope(s)
    e = err(s.dispatch(STATUS[0], id=aid, **STATUS[1]), "ARTIFACT_TRASHED")
    assert trashed["restore"] in e.hint
    assert (where(s, aid)["state"], where(s, newer)["state"]) == ("trash", "there")


def test_neither_a_stage_nor_a_newer_one_takes_it_from_where_it_is(s):
    raw, newer = scope(s), reg(s, "newer")
    ok(s.dispatch("storage.trash", scope="raw"))
    superseded = {"id": raw, "status": "superseded", "superseded_by": newer}
    err(s.dispatch("artifacts.set_status", **superseded), "ARTIFACT_TRASHED")
    staged = reg(s, "report", stage="building")
    ok(as_(s, "maker", "artifacts.set_status", id=staged, status="archived", because="gone"))
    err(s.dispatch("artifacts.set_stage", id=staged, stage="building"), "ARTIFACT_GONE")
    # what leaves it archived is as open as it was
    ok(s.dispatch("artifacts.set_stage", id=staged, stage="archived"))
    ok(s.dispatch("artifacts.describe", id=raw, text="The old one."))
    assert get(s, raw)["archived_because"] == "gone"
    assert get(s, staged)["status"] == "archived"


def test_undo_does_not_take_it_out_of_the_trash(s):
    aid = scope(s)
    put_away = ok(s.dispatch("artifacts.set_status", id=aid, status="archived"))["undo"]
    trashed = ok(s.dispatch("storage.trash", scope="raw"))
    e = err(s.dispatch("artifacts.undo", run_id=put_away), "ARTIFACT_TRASHED")
    assert trashed["restore"] in e.hint
    assert get(s, aid)["status"] == "archived"
    ok(s.dispatch("storage.restore", trash_id=trashed["trash_id"]))


def test_undo_does_not_make_it_superseded_in_the_trash_either(s):
    old, newer = scope(s), reg(s, "newer")
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=newer))
    put_away = ok(s.dispatch("artifacts.set_status", id=old, status="archived"))["undo"]
    ok(s.dispatch("storage.trash", scope="raw"))
    err(s.dispatch("artifacts.undo", run_id=put_away), "ARTIFACT_TRASHED")


def test_each_of_several_in_the_trash_has_its_own_restore(s):
    trashed = {}
    for name in ("raw", "bronze", "silver"):
        aid = scope(s, name)
        trashed[aid] = ok(s.dispatch("storage.trash", scope=name))["restore"]
    assert {aid: where(s, aid)["restore"] for aid in trashed} == trashed


def test_of_an_active_one_its_module_is_not_asked(s):
    """Nothing is made active, so a damaged catalog of its module's is in nobody's way."""
    old, newer = reg(s, "Plan", "document", who="writer"), reg(s, "newer")
    THINGS[old] = None
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=newer))
    err(s.dispatch(STATUS[0], id=old, **STATUS[1]), "CATALOG_CORRUPT")


def test_undo_of_what_is_there_still_works(s):
    aid = scope(s)
    put_away = ok(s.dispatch("artifacts.set_status", id=aid, status="archived"))["undo"]
    ok(s.dispatch("artifacts.undo", run_id=put_away))
    assert get(s, aid)["status"] == "active"


def test_one_that_its_module_put_away_comes_back_by_that_module_alone(s):
    """A notebook whose file is not there, say: its module has no trash and says no more."""
    aid = reg(s, "report")
    ok(as_(s, "maker", "artifacts.set_status", id=aid, status="archived", because="gone"))
    assert where(s, aid) == {"id": aid, "state": "away", "until": None, "restore": None}
    e = err(s.dispatch(STATUS[0], id=aid, **STATUS[1]), "ARTIFACT_GONE")
    assert "maker" in e.hint
    e = err(as_(s, "other", STATUS[0], id=aid, **STATUS[1]), "ARTIFACT_GONE")
    ok(as_(s, "maker", STATUS[0], id=aid, **STATUS[1]))
    assert get(s, aid)["status"] == "active"


def test_one_that_a_person_put_away_is_made_active_as_before(s):
    for aid in (reg(s, "report"), scope(s)):
        ok(s.dispatch("artifacts.set_status", id=aid, status="archived"))
        assert where(s, aid)["state"] == "there"
        ok(s.dispatch(STATUS[0], id=aid, **STATUS[1]))
        assert get(s, aid)["status"] == "active"


def test_a_tenant_hears_where_personal_s_is_and_what_brings_it_back_there(s):
    with Session("personal") as p:
        gone, kept = scope(p), scope(p, "kept")
        tid = ok(p.dispatch("storage.trash", scope="raw"))["trash_id"]
        ok(p.dispatch("artifacts.set_status", id=kept, status="archived"))
        said = where(p, gone)
        assert (said["state"], said["restore"]) == ("trash", f"toft storage restore {tid}")
    theirs = said | {
        "id": f"personal:{gone}", "restore": f"toft --tenant personal storage restore {tid}"
    }  # fmt: skip
    assert where(s, f"personal:{gone}") == theirs
    assert where(s, f"personal:{kept}")["state"] == "there"
    e = err(s.dispatch(STATUS[0], id=f"personal:{gone}", **STATUS[1]), "PERSONAL_READ_ONLY")
    assert "personal" in e.hint


def test_an_id_that_storage_does_not_know_is_gone(s):
    said = ok(s.dispatch("storage.whereabouts", ids=[id_ := new_id()], names=["work/raw"]))
    assert [said["ids"][id_]["state"], said["names"]["work/raw"]["state"]] == ["gone", "gone"]


def test_neither_a_supersedes_link_nor_its_end_takes_one_from_where_it_is(s):
    raw, newer = scope(s), reg(s, "newer")
    link = {"source": newer, "type": "supersedes"}
    ok(s.dispatch("storage.trash", scope="raw"))
    err(s.dispatch("artifacts.link", **link, target=raw), "ARTIFACT_TRASHED")
    assert get(s, raw)["status"] == "archived"
    # a document that was superseded before it went to the trash stays so in there
    old = reg(s, "Plan", "document", who="writer")
    kept = ok(s.dispatch("artifacts.link", **link, target=old))["link_id"]
    THINGS[old] = Whereabouts(Where.TRASH, "2027-01-25T10:00:00.000+00:00", "toft bring back")
    e = err(s.dispatch("artifacts.unlink", link_id=kept), "ARTIFACT_TRASHED")
    assert "toft bring back" in e.hint
    err(s.dispatch(STATUS[0], id=old, **STATUS[1]), "ARTIFACT_TRASHED")
    assert get(s, old)["superseded_by"] == newer
    THINGS[old] = Whereabouts(Where.THERE)
    ok(s.dispatch("artifacts.unlink", link_id=kept))
    assert get(s, old)["status"] == "active"


def test_the_doctor_leaves_one_in_the_trash_archived_when_what_superseded_it_went(s, home):
    ids = [reg(s, name, "document", who="writer") for name in ("Plan", "Notes")]
    newer = [reg(s, name) for name in ("one", "two")]
    for old, new in zip(ids, newer, strict=True):
        ok(s.dispatch("artifacts.link", source=new, type="supersedes", target=old))
        path = home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite"
        with closing(sqlite3.connect(path)) as con, con:
            con.execute("DELETE FROM artifacts WHERE id = ?", (new,))
    THINGS[ids[0]] = Whereabouts(Where.TRASH, "2027-01-25T10:00:00.000+00:00", "toft bring back")
    ok(s.dispatch("artifacts.doctor", repair=True))
    assert [get(s, i)["status"] for i in ids] == ["archived", "active"]
    assert get(s, ids[0])["archived_because"] == "gone"  # so its restore makes it active


def test_a_page_hears_the_rest_when_its_module_can_t_say(s):
    old = reg(s, "Plan", "document", who="writer")
    ok(as_(s, "writer", "artifacts.set_status", id=old, status="archived", because="gone"))
    THINGS[old] = None
    said = s.dispatch("artifacts.whereabouts", id=old)
    assert said.report["state"] == "away"
    (warning,) = said.warnings
    assert warning.code == "CATALOG_CORRUPT" and warning.hint.startswith("Mend it.")
    # and nobody is let in for it
    err(s.dispatch(STATUS[0], id=old, **STATUS[1]), "CATALOG_CORRUPT")


def test_of_one_that_is_restored_no_more_there_is_no_command(s):
    old = reg(s, "Plan", "document", who="writer")
    ok(as_(s, "writer", "artifacts.set_status", id=old, status="archived", because="gone"))
    THINGS[old] = Whereabouts(Where.TRASH, "2026-01-25T10:00:00.000+00:00")
    e = err(s.dispatch(STATUS[0], id=old, **STATUS[1]), "ARTIFACT_TRASHED")
    assert e.hint.startswith("No command brings it back any more.")
