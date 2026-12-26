"""What each `![[...]]` of a text shows, asked for the page of a document: the library file, or why
there is none to show."""

from __future__ import annotations

from .conftest import ok, refused
from .library import PDF, PNG, folder, put


def shown(s, doc: str, *links: str) -> dict:
    return ok(s.dispatch("docs.library_shown", doc=doc, links=list(links)))["shown"]


def new(s, title: str, text: str = "") -> str:
    return ok(s.dispatch("docs.new", title=title, text=text))["id"]


def test_a_link_shows_the_library_file_it_names(s):
    doc = new(s, "Plan")
    photo = put(s, "photo.png", PNG)["id"]
    paper = put(s, "paper.pdf", PDF)["id"]
    said = shown(s, doc, "![[photo.png]]", "![[Paper.pdf|the paper]]", "![[nothing.png]]")
    assert said["![[photo.png]]"] == {
        "id": photo, "title": "photo.png", "is": "library_file", "name": "photo.png",
        "kind": "image", "type": "PNG image", "size": f"{len(PNG)} B", "status": "active",
        "restore_by": None,
        "missing": False,
    }  # fmt: skip
    assert (said["![[Paper.pdf|the paper]]"]["id"], said["![[nothing.png]]"]) == (paper, None)


def test_one_in_the_trash_says_until_when_and_a_missing_one_that_it_is(s):
    doc = new(s, "Plan")
    photo, paper = put(s, "photo.png", PNG)["id"], put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("docs.library_delete", file=photo))
    for path in folder().rglob("paper.pdf"):
        path.unlink()
    said = shown(s, doc, "![[photo.png]]", "![[paper.pdf]]")
    gone, missing = said["![[photo.png]]"], said["![[paper.pdf]]"]
    assert (gone["id"], gone["status"], gone["missing"]) == (photo, "trashed", False)
    assert gone["restore_by"] > "2026"
    assert (missing["id"], missing["status"], missing["missing"]) == (paper, "active", True)


def test_what_is_no_library_file_is_named_and_not_shown(s):
    doc, other = new(s, "Plan"), new(s, "Notes")
    said = shown(s, doc, "![[Notes]]")["![[Notes]]"]
    assert (said["id"], said["title"], said["is"], said["name"], said["kind"]) == (
        other, "Notes", "document", None, "note",
    )  # fmt: skip
    ok(s.dispatch("docs.new", title="Orders", kind="design"))
    assert shown(s, doc, "![[Orders]]")["![[Orders]]"]["kind"] == "design"  # it opens as one


def test_personals_text_and_personals_file_are_read_from_a_tenant(s, personal):
    photo = put(personal, "photo.png", PNG)["id"]
    mine = new(personal, "Mine")
    doc = new(s, "Plan")
    ours = put(s, "paper.pdf", PDF)["id"]
    named = (f"personal:{photo}", "photo.png", "image", False)

    def what(doc: str, link: str) -> tuple:
        said = shown(s, doc, link, "![[paper.pdf]]")[link]
        return said["id"], said["name"], said["kind"], said["missing"]

    assert what(doc, "![[personal:photo.png]]") == named
    assert what(f"personal:{mine}", "![[photo.png]]") == named
    assert what(doc, "![[paper.pdf]]") == (ours, "paper.pdf", "pdf", False)


def test_a_text_that_is_gone_shows_nothing_and_a_plain_link_is_none_of_these(s):
    assert shown(s, "01JF3ZK8Q2N4V6W8Y0A2C4E6G8", "![[photo.png]]") == {"![[photo.png]]": None}
    refused(s.dispatch("docs.library_shown", doc="x", links=["photo.png"]), "INVALID_PARAMS")
    refused(s.dispatch("docs.library_shown", doc="x", links=["![[a]]"] * 201), "INVALID_PARAMS")


def test_the_list_says_when_each_was_added(s):
    id_ = put(s, "photo.png", PNG)["id"]
    (one,) = ok(s.dispatch("docs.library_list"))["files"]
    assert one["added_at"] == ok(s.dispatch("docs.library_show", file=id_))["added_at"]
