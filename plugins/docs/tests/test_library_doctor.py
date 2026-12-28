"""What `docs.doctor` finds in the library, each mended with what it says; and the file that is
missing, which only its owner has."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.ids import new_id
from toft.testing import inline_session, tenant_command
from toft_docs import clock

from .conftest import MODULES, catalog_file, new, ok, refused, show
from .library import PDF, PNG, files, folder, put, stored


def sql(module: str, statement: str, *args: object) -> None:
    with closing(sqlite3.connect(catalog_file(module=module))) as con, con:
        con.execute(statement, args)


def found(s) -> list[str]:
    result = s.dispatch("docs.doctor")
    assert result.ok and all(w.hint for w in result.warnings), result.errors
    return [w.code for w in result.warnings]


def mended(s) -> None:
    done = s.dispatch("docs.doctor", repair=True)
    assert done.ok, done.errors
    assert found(s) == []


def left(data: bytes, name: str = "paper.pdf", ago_s: float = 3600) -> Path:
    """A stored file that no list has, put there `ago_s` seconds ago."""
    path = folder() / new_id() / name
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    at = time.time() - ago_s
    os.utime(path.parent, (at, at))
    return path


def shown(s, file) -> dict:
    return ok(s.dispatch("docs.library_show", file=file))


def titles(s) -> list[str]:
    return [one["title"] for one in ok(s.dispatch("docs.library_list"))["files"]]


def test_a_library_that_is_whole_has_nothing_out_of_step(s, personal):
    put(personal, "mine.pdf", PDF)
    put(s, "paper.pdf", PDF)
    ok(s.dispatch("docs.library_delete", file=put(s, "photo.png", PNG)["id"]))
    (folder() / "notes.txt").write_text("the owner's own")  # and nobody else's things
    (folder() / "mine").mkdir()
    (folder() / "mine" / "b.txt").write_text("b")
    assert found(s) == found(personal) == []


# -- a missing file --------------------------------------------------------------------------


@pytest.fixture
def lost(s) -> dict:
    """A library file whose stored file is gone, with its folder."""
    made = put(s, "paper.pdf", PDF, title="Kafka")
    shutil.rmtree(Path(made["path"]).parent)
    return made


def test_a_missing_file_is_found_and_the_command_gives_it_back(s, lost, tmp_path):
    (one,) = s.dispatch("docs.doctor").warnings
    assert one.code == "LIBRARY_FILE_MISSING" and lost["path"] in one.message
    assert f"toft docs library-put-back {lost['id']}" in one.hint
    # it can't be mended from what is here
    done = s.dispatch("docs.doctor", repair=True)
    assert done.status is Status.PARTIAL and done.errors[0].code == "LIBRARY_FILE_MISSING"
    copy = tmp_path / "another name.bin"
    copy.write_bytes(PDF)
    said = ok(s.dispatch("docs.library_put_back", file="Kafka", path=str(copy), dry_run=True))
    assert (said["dry_run"], said["would_prompt"], stored()) == (True, False, [])
    back = ok(s.dispatch("docs.library_put_back", file="Kafka", path=str(copy)))
    assert (back["id"], back["title"], back["path"]) == (lost["id"], "Kafka", lost["path"])
    assert Path(lost["path"]).read_bytes() == PDF == copy.read_bytes()
    assert found(s) == [] and shown(s, "Kafka")["missing"] is False


def test_a_missing_file_can_be_moved_back(s, lost, tmp_path):
    copy = tmp_path / "paper.pdf"
    copy.write_bytes(PDF)
    assert ok(s.dispatch("docs.library_put_back", file=lost["id"], path=str(copy), mode="move"))[
        "moved"
    ]
    assert not copy.exists() and stored() == [PDF]


@pytest.mark.parametrize("dry_run", [True, False])
def test_another_file_is_never_taken_for_the_missing_one(s, lost, tmp_path, dry_run):
    copy = tmp_path / "paper.pdf"
    call = {"file": "Kafka", "path": str(copy), "dry_run": dry_run}
    copy.write_bytes(PDF * 2)
    e = refused(s.dispatch("docs.library_put_back", **call), "LIBRARY_FILE_OTHER")
    assert f"{len(PDF)} B" in e.message and f"{len(PDF) * 2} B" in e.message
    assert "toft docs library-add" in e.hint and lost["id"] in e.hint
    copy.write_bytes(PDF.swapcase())
    e = refused(s.dispatch("docs.library_put_back", **call), "LIBRARY_FILE_OTHER")
    assert "not the same" in e.message
    assert stored() == [] and copy.exists()


def test_only_what_is_missing_is_put_back(s, tmp_path):
    made = put(s, "paper.pdf", PDF)
    copy = tmp_path / "paper.pdf"
    copy.write_bytes(PDF)
    call = {"file": made["id"], "path": str(copy)}
    e = refused(s.dispatch("docs.library_put_back", **call), "LIBRARY_FILE_NOT_MISSING")
    assert "toft docs library-show" in e.hint
    ok(s.dispatch("docs.library_delete", file=made["id"]))
    refused(s.dispatch("docs.library_put_back", **call), "LIBRARY_FILE_TRASHED")
    refused(
        s.dispatch("docs.library_put_back", file="none", path=str(copy)), "LIBRARY_FILE_NOT_FOUND"
    )
    e = refused(
        s.dispatch("docs.library_put_back", file=made["id"], path=str(tmp_path / "no.pdf")),
        "FILE_NOT_FOUND",
    )
    assert "`path`" in e.message


def test_a_copy_that_changes_while_it_is_put_back_is_not_kept(s, lost, tmp_path, monkeypatch):
    from toft.storage import copying

    copy, real = tmp_path / "paper.pdf", copying.CopyIn.copied
    copy.write_bytes(PDF)

    def copied(self, *args):
        copy.write_bytes(PDF.swapcase())
        return real(self, *args)

    with monkeypatch.context() as m:
        m.setattr(copying.CopyIn, "copied", copied)
        call = {"file": lost["id"], "path": str(copy)}
        refused(s.dispatch("docs.library_put_back", **call), "SOURCE_CHANGED")
    assert stored() == [] and found(s) == ["LIBRARY_FILE_MISSING"]


def test_toft_doctor_lists_a_missing_file_and_exits_5(cli, tmp_path):
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(PDF)
    cli("docs", "library-add", str(paper))
    shutil.rmtree(folder("acme"))
    code, out, err = cli("doctor")
    assert code == 5 and "LIBRARY_FILE_MISSING" in out + err
    id_ = files("id", "acme")[0][0]
    assert f"toft --tenant acme docs library-put-back {id_}" in " ".join((out + err).split())
    code, *_ = cli("docs", "library-put-back", id_, str(paper))
    assert code == 0
    found = [line for line in cli("doctor")[1].splitlines() if line.endswith(": found")]
    assert found == ["backup.doctor: found"]  # nothing backed this level up


# -- what a killed call leaves -----------------------------------------------------------------


def test_a_stored_file_that_is_in_no_list_is_listed(s):
    put(s, "photo.png", PNG)
    doc = new(s, "Plan", text="![[paper.pdf]]")
    path = left(PDF)
    result = s.dispatch("docs.doctor")
    assert [w.code for w in result.warnings] == ["LIBRARY_FILE_UNLISTED"]
    assert str(path) in result.warnings[0].message
    mended(s)
    one = shown(s, "paper.pdf")
    assert (one["path"], one["type"], one["bytes"]) == (str(path), "PDF", len(PDF))
    found_links = ok(s.dispatch("artifacts.related", id=doc))["links"]
    assert [link["id"] for link in found_links] == [one["id"]]


def test_a_second_one_of_a_file_that_is_listed_goes(s):
    kept = put(s, "paper.pdf", PDF)
    left(PDF, "paper.pdf")
    left(PDF + b"2", "paper.pdf")
    assert found(s) == ["LIBRARY_FILE_UNLISTED"] * 2
    mended(s)
    assert stored() == sorted([PDF, PDF + b"2"])
    assert sorted(titles(s)) == ["paper (2).pdf", "paper.pdf"]
    assert shown(s, "paper.pdf")["id"] == kept["id"]


@pytest.mark.parametrize("bad", ["changed", "missing"])
def test_the_only_good_one_of_a_file_is_never_taken_for_a_second_one(s, bad):
    """The bytes of the listed one tell, not what the catalog says it held."""
    listed = Path(put(s, "paper.pdf", PDF)["path"])
    if bad == "changed":
        listed.write_bytes(PDF.swapcase())  # its size is as it was
    else:
        listed.unlink()
    left(PDF)
    s.dispatch("docs.doctor", repair=True)
    assert PDF in stored()
    assert Path(shown(s, "paper (2).pdf")["path"]).read_bytes() == PDF


def test_a_link_where_a_stored_file_was_is_not_that_file(s, tmp_path):
    """What it leads to is somebody's own, inside the library or not: it is not opened, nor made
    the library's."""
    path = Path(put(s, "paper.pdf", PDF)["path"])
    other = Path(put(s, "other.pdf", PDF * 2)["path"])
    path.unlink()
    try:
        path.symlink_to(other)
    except OSError:
        pytest.skip("this user may make no link")
    assert found(s) == ["LIBRARY_FILE_MISSING"]
    assert shown(s, "paper.pdf")["missing"] is True
    listed = ok(s.dispatch("docs.library_list"))["files"]
    assert {one["title"]: one["missing"] for one in listed} == {
        "paper.pdf": True, "other.pdf": False,
    }  # fmt: skip
    refused(s.dispatch("docs.library_text", file="paper.pdf"), "LIBRARY_FILE_MISSING")


def test_a_stored_file_whose_name_got_another_case_is_the_one_that_is_listed(s):
    path = Path(put(s, "Paper.pdf", PDF)["path"])
    path.rename(path.with_name("paper.PDF"))
    if not path.exists():
        pytest.skip("this disk tells names by their case")
    os.utime(path.parent, (0, 0))
    assert found(s) == []
    ok(s.dispatch("docs.doctor", repair=True))
    assert stored() == [PDF] and shown(s, "Paper.pdf")["missing"] is False


def test_one_of_a_file_in_the_trash_is_listed_all_the_same(s):
    ok(s.dispatch("docs.library_delete", file=put(s, "paper.pdf", PDF)["id"]))
    left(PDF)
    mended(s)
    assert stored() == [PDF, PDF] and titles(s) == ["paper.pdf"]


def test_a_file_that_is_being_added_now_is_no_finding(s):
    """One in no list may be a call's that is not done, so a repair leaves it: for a minute, and
    for as long as a file of its size takes to be read."""
    put(s, "photo.png", PNG)
    left(PDF, ago_s=5)
    large = left(b"", "large.bin")
    with large.open("r+b") as file:
        file.truncate(1024**3)  # 1 GB takes over 100 s at 10 MB/s, and Windows writes it all
    os.utime(large.parent, (time.time() - 90,) * 2)
    assert found(s) == []
    ok(s.dispatch("docs.doctor", repair=True))
    assert large.exists() and titles(s) == ["photo.png"]
    os.utime(large.parent, (time.time() - 3600,) * 2)
    assert found(s) == ["LIBRARY_FILE_UNLISTED"]


def test_a_library_file_with_no_file_leaves_the_list(s, monkeypatch):
    paper = put(s, "paper.pdf", PDF)
    sql("docs", "DELETE FROM library_files")
    shutil.rmtree(folder())
    assert found(s) == []  # it may be on its way
    refused(s.dispatch("docs.library_show", file=paper["id"]), "LIBRARY_FILE_UNFINISHED")
    now = clock.now()
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(minutes=2))
    assert found(s) == ["LIBRARY_FILE_UNFINISHED"]
    mended(s)
    assert titles(s) == []


def test_a_file_whose_artifact_is_gone_is_listed_again(s):
    paper = put(s, "paper.pdf", PDF, source="the web")
    plan = new(s, "Plan")
    ok(s.dispatch("artifacts.link", source=plan, type="references", target=paper["id"]))
    sql("artifacts", "DELETE FROM artifacts WHERE id = ?", paper["id"])
    assert found(s) == ["LIBRARY_FILE_UNREGISTERED"]
    mended(s)
    one = shown(s, "paper.pdf")
    assert ok(s.dispatch("artifacts.related", id=plan))["links"][0]["id"] == one["id"]
    assert one["id"] != paper["id"] and (one["source"], one["missing"]) == ("the web", False)
    # and one in the trash stays there
    ok(s.dispatch("docs.library_delete", file=one["id"]))
    sql("artifacts", "DELETE FROM artifacts WHERE id = ?", one["id"])
    mended(s)
    assert titles(s) == [] and shown(s, files("id")[0][0])["status"] == "trashed"


def test_a_file_in_the_trash_leaves_the_list(s):
    doc = new(s, "Plan", text="![[paper.pdf]]")
    paper = put(s, "paper.pdf", PDF)
    at = "2100-01-01T00:00:00.000000+00:00"
    sql("docs", "UPDATE library_files SET trashed_at = ?", at)
    assert found(s) == ["LIBRARY_FILE_TRASH_STALE"]
    mended(s)
    about = ok(s.dispatch("artifacts.get", id=paper["id"]))
    assert about["status"] == "archived" and show(s, doc)["text"] == "![[paper.pdf]]"


def test_a_file_that_somebody_changed_is_noted_as_it_is(s):
    paper = put(s, "paper.pdf", PDF)
    Path(paper["path"]).write_bytes(PNG)
    assert found(s) == ["LIBRARY_FILE_CHANGED"]
    mended(s)
    one = shown(s, paper["id"])
    assert (one["type"], one["kind"], one["bytes"]) == ("PNG image", "image", len(PNG))
    assert ok(s.dispatch("artifacts.get", id=paper["id"]))["kind"] == "image"
    same = s.dispatch("docs.library_put", value=PNG, name="again.png")
    assert same.report["id"] == paper["id"] and same.warnings[0].code == "LIBRARY_FILE_THERE"


def test_an_archived_tenants_library_is_told_and_not_changed(s, lost):
    tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as archived:
        assert found(archived) == ["LIBRARY_FILE_MISSING"]
        refused(archived.dispatch("docs.doctor", repair=True), "TENANT_ARCHIVED")
