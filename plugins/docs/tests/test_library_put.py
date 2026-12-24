"""Files that a page sends to the library: read as they come, refused before they do, and nothing
left of one that stops; and what is said of each before it is sent."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from toft.core.tenant import toft_home
from toft.session import Session
from toft.storage import StorageConfig
from toft.testing import inline_session
from toft_docs import clock

from .conftest import MODULES, new, ok, refused, rows
from .library import PDF, PNG, SLIDES, add, files, folder, put, stored


def temp_files() -> list[Path]:
    """What is in the temp scopes, and in the library's own folder."""
    tenant = toft_home() / "tenants" / "t"
    found = [*(tenant / "temp").rglob("*"), *(tenant / "files" / "library").rglob("*")]
    return [path for path in found if path.is_file() and path.suffix != ".lock"]


def temp_scopes() -> list[tuple]:
    return rows("SELECT name FROM scopes WHERE kind = 'temp'", module="storage")


class Coming(io.RawIOBase):
    """A file that comes in parts, and may stop before its end."""

    def __init__(self, parts: list[bytes], stops: Exception | None = None) -> None:
        self.parts, self.stops, self.asked = [*parts], stops, 0

    def read(self, size: int = -1) -> bytes:
        self.asked += 1
        if not self.parts:
            if self.stops is not None:
                raise self.stops
            return b""
        part, rest = self.parts[0][:size], self.parts[0][size:]
        self.parts[:1] = [rest] if rest else []
        return part


def send(s, name: str, data: bytes, parts: int = 3, **params):
    step = len(data) // parts + 1
    coming = Coming([data[at : at + step] for at in range(0, len(data), step)])
    return s.dispatch(
        "docs.library_put", value=coming, name=name, bytes=params.pop("bytes", len(data)), **params
    )


# -- as it comes -----------------------------------------------------------------------------


def test_a_file_is_read_as_it_comes_and_stored_once_it_is_whole(s):
    made = ok(send(s, "paper.pdf", PDF, tags=["lake"], source="the web", title="Paper"))
    assert (made["title"], made["type"], made["bytes"]) == ("Paper", "PDF", len(PDF))
    assert stored() == [PDF] and temp_scopes() == []
    assert files("source, sha256") == [("the web", hashlib.sha256(PDF).hexdigest())]
    assert ok(send(s, "empty.txt", b""))["bytes"] == 0


def test_a_file_that_stops_on_its_way_leaves_nothing(s):
    gone = Coming([PDF[:20]], stops=ConnectionResetError("the page of /secret-place is gone"))
    failed = s.dispatch("docs.library_put", value=gone, name="paper.pdf", bytes=len(PDF))
    assert not failed.ok and "secret-place" not in str(failed.errors[0])
    assert files() == [] and temp_files() == [] and temp_scopes() == []
    assert ok(s.dispatch("artifacts.find", type="library_file"))["artifacts"] == []


@pytest.mark.parametrize("said", [len(PDF) - 1, len(PDF) + 1])
def test_a_file_of_another_size_than_was_said_is_refused(s, said):
    e = refused(send(s, "paper.pdf", PDF, bytes=said), "FILE_NOT_WHOLE")
    assert "Nothing was added" in e.hint
    assert files() == [] and temp_files() == []


def test_a_size_and_something_to_read_from_are_needed(s):
    for value, size in ((Coming([PDF]), None), (Coming([PDF]), -1), (object(), 3)):
        call = s.dispatch("docs.library_put", value=value, name="a.pdf", bytes=size)
        assert "read(size)" in refused(call, "INVALID_PARAMS").hint


# -- refused before it comes -------------------------------------------------------------------


@pytest.fixture
def small() -> Iterator[Session]:
    """A session where 100 bytes are asked about, and 200 are the most."""
    limits = StorageConfig(copy_warn_bytes=100, max_copy_bytes=200)
    with inline_session(modules=MODULES, storage=limits) as session:
        yield session


def test_a_large_file_is_refused_before_a_byte_of_it_is_read(small):
    for size, confirm, code in (
        (201, True, "COPY_TOO_LARGE"),
        (201, False, "COPY_TOO_LARGE"),
        (101, False, "COPY_NOT_CONFIRMED"),
    ):
        coming = Coming([b"x" * size])
        call = {"name": "a.txt", "bytes": size, "confirm": confirm}
        refused(small.dispatch("docs.library_put", value=coming, **call), code)
        assert coming.asked == 0
    assert ok(send(small, "a.txt", b"x" * 101, confirm=True))["added"]
    assert ok(send(small, "b.txt", b"x" * 100))["added"]


def test_a_title_that_is_taken_is_refused_before_the_file_comes(s):
    put(s, "paper.pdf", PDF)
    coming = Coming([PNG])
    call = {"name": "a.png", "bytes": len(PNG), "title": "PAPER.pdf"}
    refused(s.dispatch("docs.library_put", value=coming, **call), "LIBRARY_FILE_EXISTS")
    assert coming.asked == 0


# -- the same file -----------------------------------------------------------------------------


def test_the_same_file_as_one_in_the_trash_is_not_added_again(s):
    old = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("docs.library_delete", file=old))
    again = send(s, "Other.pdf", PDF)
    assert (again.report["id"], again.report["added"]) == (old, False)
    assert again.report["status"] == "trashed"
    (said,) = again.warnings
    assert said.code == "LIBRARY_FILE_THERE" and "trash" in said.message
    assert "archived" not in said.message  # which nobody did
    assert said.hint == f"Bring it back: toft docs library-restore {old}"
    assert len(files()) == 1 and stored() == [PDF] and temp_files() == [*folder().rglob("*.pdf")]
    ok(s.dispatch("docs.library_restore", file=old))
    assert ok(s.dispatch("docs.library_show", file=old))["missing"] is False


def test_one_in_the_trash_that_cant_come_back_is_no_reason_to_add_nothing(s, monkeypatch):
    old = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("docs.library_delete", file=old))
    with monkeypatch.context() as later:
        day = clock.now() + timedelta(days=31)
        later.setattr(clock, "now", lambda: day)
        assert put(s, "paper.pdf", PDF)["added"]
    gone = put(s, "photo.png", PNG)["id"]
    ok(s.dispatch("docs.library_delete", file=gone))
    for path in folder().rglob("photo.png"):
        path.unlink()
    assert put(s, "photo.png", PNG)["added"]


def test_one_in_use_is_the_same_file_before_one_in_the_trash(s, tmp_path):
    old = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("docs.library_delete", file=old))
    (stored_one,) = folder().rglob("paper.pdf")
    aside = stored_one.rename(tmp_path / "aside.pdf")
    used = put(s, "paper.pdf", PDF)["id"]
    aside.rename(stored_one)
    assert send(s, "paper.pdf", PDF).report["id"] == used


# -- one that is missing -------------------------------------------------------------------------


def test_a_page_gives_a_missing_file_back(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    refused(send(s, "x.pdf", PDF, file=paper), "LIBRARY_FILE_NOT_MISSING")
    for path in folder().rglob("paper.pdf"):
        path.unlink()
    e = refused(send(s, "x.pdf", PNG, file=paper), "LIBRARY_FILE_OTHER")
    assert e.message.count(f"{len(PDF)} B") == e.message.count(f"{len(PNG)} B") == 1
    assert temp_files() == []
    back = ok(send(s, "x.pdf", PDF, file=paper))
    assert (back["id"], back["title"]) == (paper, "paper.pdf")
    assert stored() == [PDF] and len(files()) == 1 and len(temp_files()) == 1


# -- what a form is told before ------------------------------------------------------------------


def plan(s, *names: tuple, **more) -> list[dict]:
    asked = [
        dict(zip(("name", "bytes", "sha256", "title"), one, strict=False)) | more for one in names
    ]
    return ok(s.dispatch("docs.library_plan", files=asked))["files"]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_form_is_told_which_title_is_taken_and_which_is_free(s):
    put(s, "paper.pdf", PDF)
    said = plan(s, ("paper.pdf", 1), ("Plan.pdf", 2), ("b.pdf", 3), ("c.pdf", 4, None, "B.pdf"))
    assert [one["title"] for one in said] == ["paper.pdf", "Plan.pdf", "b.pdf", "B.pdf"]
    assert [one["free"] for one in said] == ["paper (2).pdf", None, None, "B (2).pdf"]
    codes = [one["title_refused"] and one["title_refused"]["code"] for one in said]
    assert codes == ["LIBRARY_FILE_EXISTS", None, None, "LIBRARY_FILE_EXISTS"]
    two = plan(s, ("paper.pdf", 1, None, "paper (2).pdf"), ("paper.pdf", 2))
    assert (two[0]["title_refused"], two[1]["free"]) == (None, "paper (3).pdf")
    (taken,) = plan(s, ("x.pdf", 1, None, "PAPER.pdf"))
    assert taken["title_refused"]["code"] == "LIBRARY_FILE_EXISTS"
    assert (taken["title"], taken["free"]) == ("PAPER.pdf", "PAPER (2).pdf")
    (empty,) = plan(s, ("x.pdf", 1, None, " "))
    assert empty["title_refused"]["code"] and empty["free"] is None
    assert files("id") and len(files()) == 1


def test_a_form_is_told_nothing_is_here_when_somebody_changed_the_one_that_was(s):
    Path(put(s, "paper.pdf", PDF)["path"]).write_bytes(PNG)
    (said,) = plan(s, ("a.pdf", len(PDF), sha(PDF)))
    assert (said["there"], said["same_size"]) == (None, True)
    assert put(s, "a.pdf", PDF)["added"]


def test_a_form_is_told_which_file_is_here_already(s):
    paper, photo = put(s, "paper.pdf", PDF)["id"], put(s, "photo.png", PNG)["id"]
    slides = put(s, "slides.pptx", SLIDES)["id"]
    ok(s.dispatch("docs.library_delete", file=photo))
    for path in folder().rglob("slides.pptx"):
        path.unlink()
    asked = [(f"{at}.x", len(data), sha(data)) for at, data in enumerate((PDF, PNG, SLIDES))]
    said = [one["there"] for one in plan(s, *asked)]
    assert said == [
        {
            "id": paper,
            "title": "paper.pdf",
            "status": "active",
            "missing": False,
            "embed": "![[paper.pdf]]",
        },
        {
            "id": photo,
            "title": "photo.png",
            "status": "trashed",
            "missing": False,
            "embed": "![[photo.png]]",
        },
        {
            "id": slides,
            "title": "slides.pptx",
            "status": "active",
            "missing": True,
            "embed": "![[slides.pptx]]",
        },
    ]
    (unread, other, none) = plan(
        s, ("a", len(PDF)), ("b", len(PDF), sha(b"")), ("c", len(PDF) + 1, sha(PDF))
    )
    assert (unread["same_size"], unread["there"]) == (True, None)
    assert (other["same_size"], other["there"]) == (True, None)
    assert (none["same_size"], none["there"]) == (False, None)


def test_a_form_is_told_what_is_too_large_and_what_asks(small):
    said = ok(
        small.dispatch(
            "docs.library_plan",
            files=[{"name": "a", "bytes": n} for n in (100, 101, 200, 201)],
        )
    )
    assert (said["most"], said["asks_above"]) == (200, 100)
    assert [one["asks"] for one in said["files"]] == [False, True, True, True]
    too_large = [one["refused"] and one["refused"]["code"] for one in said["files"]]
    assert too_large == [None, None, None, "COPY_TOO_LARGE"]


@pytest.mark.parametrize(
    "one",
    [
        {"name": "a"},
        {"bytes": 1},
        {"name": "a", "bytes": -1},
        {"name": "a", "bytes": True},
        {"name": "a", "bytes": 1, "secret-place": 1},
        {"name": "a", "bytes": 1, "sha256": 3},
        {"name": "a", "bytes": 1, "title": 3},
    ],
)
def test_a_plan_of_something_else_is_refused(s, one):
    e = refused(s.dispatch("docs.library_plan", files=[one]), "INVALID_PARAMS")
    assert "secret-place" not in str(e)
    refused(
        s.dispatch("docs.library_plan", files=[{"name": "a", "bytes": 1}] * 201), "INVALID_PARAMS"
    )


def test_a_path_is_looked_at_before_it_is_added(s, tmp_path):
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(PDF)
    said = ok(s.dispatch("docs.library_look", path=str(paper)))
    assert (said["name"], said["bytes"], said["sha256"]) == ("paper.pdf", len(PDF), None)
    assert Path(said["path"]) == paper
    add(s, paper)
    assert ok(s.dispatch("docs.library_look", path=str(paper)))["sha256"] == sha(PDF)
    (tmp_path / "folder").mkdir()
    refused(s.dispatch("docs.library_look", path=str(tmp_path / "folder")), "NOT_A_FILE")
    refused(s.dispatch("docs.library_look", path=str(tmp_path / "none.pdf")), "FILE_NOT_FOUND")


def test_looking_and_planning_leave_nothing(s, tmp_path):
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(PDF)
    ok(s.dispatch("docs.library_look", path=str(paper)))
    plan(s, ("paper.pdf", len(PDF)))
    assert files() == [] and not folder().exists()
    new(s, "paper.pdf")
    assert plan(s, ("paper.pdf", 1))[0]["title"] == "paper.pdf"  # a document may have it too
