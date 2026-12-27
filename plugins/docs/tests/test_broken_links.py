"""The links of a document that lead nowhere, and what each may have been meant to be
(`docs.broken_links`)."""

from __future__ import annotations

import pytest

from toft.core.mentions import LONGEST
from toft.testing import inline_session
from toft_docs import broken as broken_links
from toft_docs.broken import MOST
from toft_docs.catalog import DocsCatalog

from .conftest import new, ok, refused


def broken(s, doc: str) -> list[dict]:
    return ok(s.dispatch("docs.broken_links", doc=doc))["places"]


def told(s, text: str, title: str = "Here") -> list[tuple]:
    """Of each: what stands there, why it leads nowhere, and what each fix puts there."""
    return [
        (one["link"], one["why"], [fix["link"] for fix in one["fixes"]])
        for one in broken(s, new(s, title, text))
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


def test_a_fix_that_is_too_long_for_a_link_is_not_offered(s):
    new(s, "Orders extract")
    words = "x" * (LONGEST - len("Orders extrac|"))
    ((link, why, fixes),) = told(s, f"[[Orders extrac|{words}]]")
    assert (len(link), why, fixes) == (LONGEST + 4, "nobody", [])
    assert told(s, f"[[Orders extrac|{words[1:]}]]", "Shorter")[0][2]


def test_nothing_is_said_of_a_section_in_a_text_that_is_too_long(s, monkeypatch):
    new(s, "Plan", "## Set up\n")
    monkeypatch.setattr(broken_links, "LONG", len("## Set up\n"))
    assert len(told(s, "[[Plan#Gone]]")) == 1
    monkeypatch.setattr(broken_links, "LONG", len("## Set up\n") - 1)
    assert told(s, "[[Plan#Gone]]", "There") == []


def test_a_section_that_is_no_more_is_one_with_the_nearest_ones_and_the_document_itself(s):
    new(s, "Plan", "## Set up\n\n## Setting it up\n\n## Then | after\n")
    said = told(s, "[[Plan#Setup|it]] [[Plan#set UP]] [[Plan#Zebra]] [[Plan#Then after]]")
    assert said == [
        ("[[Plan#Setup|it]]", "section", ["[[Plan#Set up|it]]", "[[Plan|it]]"]),
        ("[[Plan#Zebra]]", "section", ["[[Plan]]"]),
    ]


def test_the_words_of_a_heading_with_a_bar_or_a_hash_lead_there(s):
    new(s, "Plan", "## A|B side\n\n## C# notes\n\n## [x] y\n")
    said = told(s, "[[Plan#A B side]] [[Plan#C# note]] [[Plan#x yy]]")
    assert [fixes[0] for _, _, fixes in said] == [
        "[[Plan#AB side]]", "[[Plan#C notes]]", r"[[Plan#\[x\] y]]",
    ]  # fmt: skip
    assert told(s, " ".join(fixes[0] for _, _, fixes in said), "There") == []


def test_a_section_that_the_page_goes_to_is_there(s):
    new(
        s,
        "Plan",
        "<details>\n<summary>x</summary>\n## Set up\n</details>\n\n- a\n\n  ## Under it\n",
    )
    assert told(s, "[[Plan#Set up]] [[Plan#Under it]]") == []
    new(s, "Two", "First line\nSecond line\n---\n")
    ((_, _, fixes),) = told(s, "[[Two#First line Second line]]", "There")
    assert "[[Two#First line Second line]]" not in fixes


def test_a_fix_of_a_section_that_is_shown_keeps_its_sign_and_the_section(s):
    new(s, "Orders", "## First part\n\n## First parts\n")
    said = told(s, "![[Orders#Frist part]] ![[Orders#Zebra|300]] ![[Ordrs#First part]]")
    assert said == [
        ("![[Orders#Frist part]]", "section",
         ["![[Orders#First part]]", "![[Orders#First parts]]", "![[Orders]]"]),
        ("![[Orders#Zebra|300]]", "section", ["![[Orders|300]]"]),
        ("![[Ordrs#First part]]", "nobody", []),  # only files are shown, and none is near
    ]  # fmt: skip


def test_a_fix_in_a_row_of_a_table_ends_no_cell(s):
    new(s, "Weekly sales | north")
    new(s, "Plan", "## Set up\n")
    row = r"| [[Weekly sal]] | [[Plan#Setup\|it]] |"
    (one, other) = told(s, f"{row}\n| --- | --- |\n")
    assert one[2] == [r"[[Weekly sales \| north]]"]
    assert other[2] == [r"[[Plan#Set up\|it]]", r"[[Plan\|it]]"]
    # a line that has no `|` but those of links is none
    (one, other) = told(s, "See [[Weekly sal]] and [[Plan#Setup|it]].", "There")
    assert (one[2], other[2][0]) == (["[[Weekly sales | north]]"], "[[Plan#Set up|it]]")


def test_a_fix_that_would_make_code_of_what_is_around_it_is_not_offered(s):
    new(s, "Or`ders")
    fix = "[[Or`ders]]"
    assert told(s, "See [[Ordders]].\n") == [("[[Ordders]]", "nobody", [fix])]
    assert told(s, "See [[Ordders]] and [[Or`ders]].\n", "Other") == [
        ("[[Ordders]]", "nobody", [])  # the two marks would make code of what is between them
    ]
    assert told(s, "Run ` and see [[Ordders]].\n", "Third") == [("[[Ordders]]", "nobody", [])]


def test_a_picture_s_sign_is_no_letter_before_it(s):
    (first, second) = broken(s, new(s, "Here", "![[gone.png]] and ![[left.png]]"))
    assert [(one["line"], one["letter"], one["link"]) for one in (first, second)] == [
        (1, 0, "![[gone.png]]"), (1, 18, "![[left.png]]"),
    ]  # fmt: skip


def test_each_text_that_is_linked_to_is_read_once_and_no_more_than_so_much(s, monkeypatch):
    for n in range(3):
        new(s, f"Plan {n}", f"## Set up {n}\n")
    read = []
    current = DocsCatalog.current
    monkeypatch.setattr(
        DocsCatalog, "current", lambda self, id_: read.append(id_) or current(self, id_)
    )
    here = new(s, "Here", "".join(f"[[Plan {n % 3}#Gone {n}]]\n" for n in range(30)))
    read.clear()
    assert len(broken(s, here)) == 30
    assert len(read) == 4 and len(set(read)) == 4  # and its own
    monkeypatch.setattr(broken_links, "MOST_READ", 20)
    assert len(broken(s, here)) == 20  # nothing is said of what was not looked in


def test_a_text_that_was_read_for_the_link_is_not_read_again_for_its_fixes(s, monkeypatch):
    orders = new(s, "Orders", "## First part\n")
    here = new(s, "Here", "[[Orders#Frist part]] and [[Ordrs#First part]]")
    read, current = [], DocsCatalog.current
    monkeypatch.setattr(
        DocsCatalog, "current", lambda self, id_: read.append(id_) or current(self, id_)
    )
    said = broken(s, here)
    assert [one["fixes"][0]["link"] for one in said] == ["[[Orders#First part]]"] * 2
    assert read.count(orders) == 1


def test_so_many_headings_are_compared_and_the_document_itself_is_offered_all_the_same(
    s, monkeypatch
):
    new(s, "Plan", "## Set up\n\n## Then\n")
    monkeypatch.setattr(broken_links, "MOST_COMPARED", 3)
    said = told(s, "[[Plan#Setup]] [[Plan#Thenn]]")
    assert [fixes for _, _, fixes in said] == [["[[Plan#Set up]]", "[[Plan]]"], ["[[Plan]]"]]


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
    # what is behind a `#` may be a section, and a note of the name before it has none
    said = [one["new"] for one in broken(s, new(s, "There", "[[C# notes]] [[#Heading]] [[Ora#x]]"))]
    assert said == [None, None, None]


def test_the_note_that_is_offered_is_what_the_link_leads_to(s):
    here = new(s, "Here", "[[Ora plan|it]] [[a\\]b]] [[Q3 \\[draft\\]]]")
    for one in broken(s, here):
        new(s, one["new"], "")
    assert broken(s, here) == []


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
