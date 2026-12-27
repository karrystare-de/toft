"""Where the texts of other documents link to one: each link with the sentence around it."""

from __future__ import annotations

import pytest

from toft_docs.sentences import AROUND, MOST_PLACES, sentence

from .conftest import new, ok, refused


def places(s, of: str, *sources: str) -> dict[str, list[tuple[str, str, str]]]:
    said = ok(s.dispatch("docs.backlinks", of=of, sources=list(sources)))["sources"]
    return {
        id_: [(one["before"], one["link"], one["after"]) for one in its["places"]]
        for id_, its in said.items()
    }


def test_each_link_to_a_document_is_said_with_the_sentence_around_it(s):
    orders = new(s, "Orders")
    text = "First. It reads [[Orders]] at night. Then rests.\n\n- [ ] ask of [[orders#Set up|it]]\n"
    plan = new(s, "Plan", text=text)
    other = new(s, "Other", text="[[Plan]] and `[[Orders]]`")
    assert places(s, orders, plan, other) == {
        plan: [("It reads ", "[[Orders]]", " at night."), ("ask of ", "[[orders#Set up|it]]", "")]
    }


def test_only_the_sources_that_are_asked_for_are_read_and_none_in_the_trash(s):
    orders = new(s, "Orders")
    one, two, gone = (new(s, title, text="[[Orders]]") for title in ("One", "Two", "Gone"))
    ok(s.dispatch("docs.delete", doc=gone))
    assert set(places(s, orders, one, gone, "01MAENN4PR486KWMXGZ5NGHNR0")) == {one}
    assert set(places(s, orders, one, two)) == {one, two}
    many = ["01MAENN4PR486KWMXGZ5NGHNR0"] * 201
    refused(s.dispatch("docs.backlinks", of=orders, sources=many), "INVALID_PARAMS")


def test_it_is_the_text_of_the_last_version_and_no_draft(s):
    orders = new(s, "Orders")
    plan = new(s, "Plan", text="Old [[Orders]]")
    edit = ok(s.dispatch("docs.show", doc=plan))["edit"]
    ok(s.dispatch("docs.draft", id=plan, text="New [[Orders]] and [[Orders]]", base=edit))
    assert places(s, orders, plan) == {plan: [("Old ", "[[Orders]]", "")]}
    ok(s.dispatch("docs.save", doc=plan))
    assert len(places(s, orders, plan)[plan]) == 2


def test_a_name_that_leads_elsewhere_is_no_link_to_it(s):
    paper, plan = new(s, "Paper"), new(s, "Plan")
    text = "[[Paper]] [[document:paper]] [[Plan]] ![[Paper]] [[Papers]]"
    doc = new(s, "Doc", text=text)
    assert [link for _, link, _ in places(s, paper, doc)[doc]] == [
        "[[Paper]]", "[[document:paper]]", "![[Paper]]",
    ]  # fmt: skip
    assert [link for _, link, _ in places(s, plan, doc)[doc]] == ["[[Plan]]"]


def test_personals_document_is_linked_from_both_levels_and_a_tenants_from_its_own(s, personal):
    mine = new(personal, "Mine")
    theirs = new(personal, "Notes", text="Read [[Mine]].")
    ours = new(s, "Plan", text="See [[personal:Mine]].")
    assert places(s, f"personal:{mine}", ours, f"personal:{theirs}") == {
        ours: [("See ", "[[personal:Mine]]", ".")],
        f"personal:{theirs}": [("Read ", "[[Mine]]", ".")],
    }
    assert places(personal, mine, theirs, ours) == {theirs: [("Read ", "[[Mine]]", ".")]}


def test_a_text_with_very_many_links_says_the_first_and_how_many_there_are(s):
    orders = new(s, "Orders")
    plan = new(s, "Plan", text="[[Orders]]\n" * (MOST_PLACES + 5))
    said = ok(s.dispatch("docs.backlinks", of=orders, sources=[plan]))["sources"][plan]
    assert (len(said["places"]), said["times"]) == (MOST_PLACES, MOST_PLACES + 5)


@pytest.mark.parametrize(
    ("before", "after", "said"),
    [
        ("One. Two of ", " here! Three.", ("Two of ", " here!")),
        ("above\n- [ ] ask of ", "\nbelow", ("ask of ", "")),
        ("above\r\nask of ", "\r\nbelow", ("ask of ", "")),
        ("> ## About ", " it", ("About ", " it")),
        ("1. ", "", ("", "")),
        ("v1.2 of ", " v1.3 ok", ("v1.2 of ", " v1.3 ok")),
        ("x" * AROUND + "y", "z" * AROUND, ("..." + "x" * (AROUND - 1) + "y", "z" * AROUND)),
        ("", "z" * (AROUND + 1), ("", "z" * AROUND + "...")),
        ("- " * 40, "", ("", "")),
        ("“Vậy à?” Xem ", ", nhé… Rồi thôi.", ("Xem ", ", nhé…")),  # a sentence ends in its quotes
        ("We wait. Nobody knows why. ", " starts.", ("", " starts.")),  # it begins its sentence
        ("- [ ] Ask Bo. ", " is late.", ("", " is late.")),
        (f"{'x' * AROUND}. ", " is late.", ("", " is late.")),
        ("(It is.) *So.* See ", ' "now." Then.', ("See ", ' "now."')),
        ("| Orders | ", " | nightly |", ("Orders | ", " | nightly")),  # a row of a table
        ("|", "|", ("", "")),
    ],
)
def test_a_sentence_is_what_is_around_a_link_in_its_line(before, after, said):
    text = f"{before}![[a]]{after}"
    assert sentence(text, len(before), len(before) + 6) == said
