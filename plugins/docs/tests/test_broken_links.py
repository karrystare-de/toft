"""The links of a document that lead nowhere, and what each may have been meant to be
(`docs.broken_links`)."""

from __future__ import annotations

import pytest

from toft.testing import inline_session
from toft_docs.broken import MOST

from .conftest import new, ok, refused


def broken(s, doc: str) -> list[dict]:
    return ok(s.dispatch("docs.broken_links", doc=doc))["places"]


def told(s, text: str) -> list[tuple]:
    """Of each: what stands there, why it leads nowhere, and what each fix puts there."""
    return [
        (one["link"], one["why"], [fix["link"] for fix in one["fixes"]])
        for one in broken(s, new(s, "Here", text))
    ]


def test_a_name_that_nothing_has_is_one_with_the_names_nearest_to_it(s):
    new(s, "Orders extract")
    said = told(s, "See [[Ordrs extract]], [[Orders extract]] and [[orders EXTRACT]].")
    assert said == [("[[Ordrs extract]]", "nobody", ["[[Orders extract]]"])]


def test_each_place_is_one_with_the_sentence_around_it_where_the_editor_counts_it(s):
    text = "One.\r\n\r\n\U0001f642 it is [[Gone]]. More [[Gone]].\r"
    first, second = broken(s, new(s, "Here", text))
    assert (first["line"], first["letter"], first["before"], first["after"]) == (
        3, 9, "\U0001f642 it is ", ".",
    )  # fmt: skip
    assert (second["line"], second["letter"], second["before"]) == (3, 24, "More ")


def test_a_fix_keeps_the_section_and_the_words_that_stand_there(s):
    new(s, "Orders extract", "## Set up\n")
    said = told(s, "[[Ordrs extract#Set up|the *setup*]]\n\n| [[Ordrs extract\\|it]] |\n| --- |\n")
    assert [fixes for _, _, fixes in said] == [
        ["[[Orders extract#Set up|the *setup*]]"],
        ["[[Orders extract\\|it]]"],
    ]


def test_a_fix_that_would_lead_to_another_one_is_not_offered(s):
    new(s, "Orders", "## Two\n")
    other = new(s, "Orders#Two")  # which `Orders#Two` leads to, before a section of Orders
    (one,) = broken(s, new(s, "Here", "[[Ordrs#Two]]"))
    assert [(fix["link"], fix["id"]) for fix in one["fixes"]] == [("[[Orders#Two]]", other)]


def test_a_fix_names_no_section_that_its_document_has_not(s):
    new(s, "Orders", "## Two\n")
    assert [fixes for _, _, fixes in told(s, "[[Ordrs#Two|a]] [[Ordrs#Three|b]]")] == [
        ["[[Orders#Two|a]]"],
        ["[[Orders|b]]"],
    ]


def test_a_section_that_is_no_more_is_one_with_the_nearest_ones_and_the_document_itself(s):
    new(s, "Plan", "## Set up\n\n## Setting it up\n\n## Then | after\n")
    said = told(s, "[[Plan#Setup|it]] [[Plan#set UP]] [[Plan#Zebra]] [[Plan#Then after]]")
    assert said == [
        ("[[Plan#Setup|it]]", "section", ["[[Plan#Set up|it]]", "[[Plan|it]]"]),
        ("[[Plan#Zebra]]", "section", ["[[Plan]]"]),
    ]


def test_a_section_of_this_document_itself_is_looked_for_in_its_text_as_it_is_now(s):
    here = new(s, "Here", "[[Here#One]]\n\n## One\n")
    assert broken(s, here) == []
    ok(s.dispatch("docs.draft", id=here, text="[[Here#One]]\n\n## Two\n", base=1))
    (one,) = broken(s, here)
    assert one["why"] == "section"
    (own,) = broken(s, new(s, "Other", "[[#One]]\n\n## One\n"))
    assert [fix["link"] for fix in own["fixes"]] == ["[[Other#One]]"]


def test_one_in_the_trash_is_one_and_says_what_to_restore_and_an_archived_one_is_none(s):
    old, gone = new(s, "Old plan"), new(s, "Gone plan")
    new(s, "Gone plans")
    ok(s.dispatch("docs.archive", doc=old))
    ok(s.dispatch("docs.delete", doc=gone))
    (one,) = broken(s, new(s, "Here", "[[Old plan]] [[Gone plan]]"))
    assert (one["why"], one["of"]["id"], one["of"]["kind"]) == ("trash", gone, "note")
    assert "[[Gone plans]]" in [fix["link"] for fix in one["fixes"]]


def test_a_file_that_is_shown_and_gone_is_one_and_a_preset_is_not_spoken_of(s, tmp_path):
    (tmp_path / "plan.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    ok(s.dispatch("docs.library_add", file=str(tmp_path / "plan.png")))
    said = told(s, "![[plan.png]] ![[plam.png]] ![[preset:short]] ![[ Preset: x ]] [[preset:gone]]")
    assert said == [
        ("![[plam.png]]", "nobody", ["![[plan.png]]"]),
        ("[[preset:gone]]", "nobody", []),
    ]


def test_what_is_code_or_may_be_is_none(s):
    assert told(s, "`[[Gone]]` \\[[Gone]]\n\n```\n[[Gone]]\n```\n") == []


def test_a_new_document_is_offered_for_a_name_that_can_be_a_title(s):
    text = "[[Ora plan|it]] [[Ora plan]] [[personal:Ora]] [[query:ora]] ![[ora.png]] [[a\\]b]]"
    said = [one["new"] for one in broken(s, new(s, "Here", text))]
    assert said == ["Ora plan", "Ora plan", None, None, None, "a]b"]


def test_a_fix_leads_where_it_says_also_when_two_have_the_name(s, personal):
    new(personal, "Ledger", "## x\n")
    asked = new(s, "Here", "[[Ledger]] [[Ledger#x]]")
    (one, other) = broken(s, asked)
    assert [(fix["link"], fix["name"], fix["level"]) for fix in one["fixes"]] == [
        ("[[personal:Ledger]]", "personal:Ledger", "personal")
    ]
    assert [fix["link"] for fix in other["fixes"]] == ["[[personal:Ledger#x]]"]


def test_personals_document_is_told_in_a_tenant_with_no_fix(s, personal):
    mine = new(personal, "Mine", "[[Gone]] [[Mine too]]")
    new(personal, "Mine too")
    new(s, "Gone")
    new(s, "Gones")
    (one,) = broken(s, f"personal:{mine}")
    assert (one["link"], one["why"], one["fixes"], one["new"]) == ("[[Gone]]", "nobody", [], None)


def test_when_personal_cannot_be_read_nothing_is_said_of_its_names(s, personal, monkeypatch):
    here = new(s, "Here", "[[personal:Gone]] [[Gone]]")
    assert len(broken(s, here)) == 2
    from toft.artifacts import levels
    from toft.core.errors import ErrorCategory, HandlerError

    def refuse(*_):
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_OUTDATED", "it is old", "Upgrade it.")

    monkeypatch.setattr(levels, "personal_catalog", refuse)
    result = s.dispatch("docs.broken_links", doc=here)
    assert [one["link"] for one in result.report["places"]] == ["[[Gone]]"]
    assert [one.code for one in result.warnings] == ["CATALOG_OUTDATED"]


def test_no_other_tenant_is_ever_looked_in(s):
    with inline_session("other") as other:
        new(other, "Their orders")
    assert told(s, "[[Their orders]]") == [("[[Their orders]]", "nobody", [])]


def test_the_first_are_told_and_how_many_more_there_are(s):
    here = new(s, "Here", "".join(f"[[Gone {n}]]\n" for n in range(MOST + 5)))
    said = ok(s.dispatch("docs.broken_links", doc=here))
    assert (len(said["places"]), said["more"], said["edit"]) == (MOST, 5, 1)


def test_it_is_refused_for_what_is_none(s):
    refused(s.dispatch("docs.broken_links", doc="Nobody"), "DOCUMENT_NOT_FOUND")


@pytest.mark.parametrize("name", ["Old", "Old|two", "Old#two"])
def test_an_earlier_name_still_leads_there(s, name):
    ok(s.dispatch("docs.rename", doc=new(s, name), to="New name"))
    assert told(s, f"[[{name}]]") == []
