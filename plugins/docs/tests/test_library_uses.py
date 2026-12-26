"""Which documents show a library file or name it: for a list in one read, and where, for one."""

from __future__ import annotations

import time

import pytest

from toft_docs.library_uses import AROUND, sentence

from .conftest import new, ok
from .library import PDF, PNG, put


def uses(s, *files: str, **params) -> dict[str, list[dict]]:
    return ok(s.dispatch("docs.library_uses", files=list(files), **params))["uses"]


def test_a_list_says_which_documents_show_or_name_each_file(s):
    paper, photo = put(s, "paper.pdf", PDF)["id"], put(s, "photo.png", PNG)["id"]
    first = new(s, "First", text="![[paper.pdf]] and [[paper.pdf]]")
    second = new(s, "Second", text="see [[Paper.pdf|it]] `![[photo.png]]`")
    ok(s.dispatch("docs.delete", doc=new(s, "Gone", text="![[paper.pdf]]")))
    said = uses(s, paper, photo)
    assert said[photo] == []
    assert sorted((one["id"], one["title"], one["shows"]) for one in said[paper]) == sorted(
        [(first, "First", True), (second, "Second", False)]
    )
    drawn = new(s, "Third", kind="design", text="![[photo.png]]")
    kinds = {one["id"]: one["kind"] for rows in uses(s, paper, photo).values() for one in rows}
    assert kinds == {first: "note", second: "note", drawn: "design"}  # each opens on its own page
    assert "places" not in said[paper][0]


def test_a_document_that_has_the_title_is_not_the_file(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    new(s, "Paper.pdf")
    doc = new(s, "Plan", text="[[paper.pdf]] is about ![[paper.pdf]]")
    new(s, "Other", text="[[paper.pdf]]")
    ((one,),) = uses(s, paper, sentences=True).values()
    assert one["id"] == doc and one["times"] == 1
    assert one["places"] == [
        {"before": "[[paper.pdf]] is about ", "link": "![[paper.pdf]]", "after": "", "shows": True}
    ]


def test_personals_file_is_used_by_both_levels_also_by_the_name_it_had(s, personal):
    mine = put(personal, "mine.pdf", PDF)["id"]
    notes = new(personal, "Notes", text="Read ![[mine.pdf]]. Then rest.")
    doc = new(s, "Plan", text="![[personal:mine.pdf]]")
    ok(personal.dispatch("docs.library_rename", file=mine, to="Kafka.pdf"))
    ref = f"personal:{mine}"
    said = {one["id"]: one for one in uses(s, ref, sentences=True)[ref]}
    assert set(said) == {doc, f"personal:{notes}"}
    assert said[doc]["places"][0]["link"] == "![[personal:mine.pdf]]"
    assert said[f"personal:{notes}"]["title"] == "personal:Notes"
    assert said[f"personal:{notes}"]["places"][0]["after"] == "."
    assert [one["id"] for one in uses(personal, mine)[mine]] == [notes]


def test_a_file_that_is_shown_many_times_says_how_often(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    new(s, "Plan", text="![[paper.pdf]]\n" * 50)
    ((one,),) = uses(s, paper, sentences=True).values()
    assert (one["times"], len(one["places"])) == (50, 20)


@pytest.mark.parametrize(
    ("before", "after", "said"),
    [
        ("One. Two of ", " here! Three.", ("Two of ", " here!")),
        ("above\n- [ ] ask of ", "\nbelow", ("ask of ", "")),
        ("> ## About ", " it", ("About ", " it")),
        ("1. ", "", ("", "")),
        ("v1.2 of ", " v1.3 ok", ("v1.2 of ", " v1.3 ok")),
        ("x" * AROUND + "y", "z" * AROUND, ("..." + "x" * (AROUND - 1) + "y", "z" * AROUND)),
        ("", "z" * (AROUND + 1), ("", "z" * AROUND + "...")),
        ("- " * 40, "", ("", "")),
    ],
)
def test_a_sentence_is_what_is_around_a_link_in_its_line(before, after, said):
    text = f"{before}![[a]]{after}"
    assert sentence(text, len(before), len(before) + 6) == said


def test_a_list_of_many_files_is_read_at_once(s):
    ids = [put(s, f"{n}.txt", f"text {n}".encode())["id"] for n in range(20)]
    for n in range(10):
        new(s, f"D{n}", text=" ".join(f"![[{m}.txt]]" for m in range(20)))
    began = time.perf_counter()
    said = uses(s, *ids)
    assert time.perf_counter() - began < 5
    assert {len(rows) for rows in said.values()} == {10}
