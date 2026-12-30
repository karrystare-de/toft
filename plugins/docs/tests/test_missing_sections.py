"""`docs.add_sections`: a document gets the sections that the template of its kind has and it has
not, and nothing else of it changes."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from datetime import date

import pytest

import toft_docs
import toft_work
from toft.core.markdown import outline_of
from toft.testing import inline_session
from toft_docs import missing
from toft_docs.missing import Now, gaps_in, parts_of, were_there, with_sections

from .conftest import new, ok, refused, rows, show

DECISION = "## Context\n\n## Options\n\nTwo at least.\n\n## Decision\n\n## Consequences\n"


MODULES = (toft_docs.MODULE, toft_work.MODULE)


@pytest.fixture
def s():
    with inline_session(modules=MODULES) as session:
        yield session


def template(s, text=DECISION, name="decision"):
    assert s.dispatch("docs.template_save", template=name, text=text).ok


def add(s, doc, **params):
    return ok(s.dispatch("docs.add_sections", doc=doc, **params))


def text_of(s, doc):
    return show(s, doc)["text"]


def made(s, text, title="Keep it", **params):
    return new(s, title, text=text, **{"kind": "decision", **params})


def listed(report):
    return [(one["section"], one["where"], one["was_there"]) for one in report["missing"]]


# -- which are missing, and where they go ----------------------------------------------------------


def test_a_missing_section_goes_where_the_template_has_it(s):
    template(s)
    id_ = made(s, "## Context\n\nIt is slow.\n\n## Decision\n\nWe wait.\n")
    done = add(s, id_)
    assert text_of(s, id_) == (
        "## Context\n\nIt is slow.\n\n## Options\n\nTwo at least.\n\n## Decision\n\nWe wait.\n"
        "\n## Consequences\n"
    )
    assert listed(done) == [
        ("Options", "after “Context”", False),
        ("Consequences", "after “Decision”", False),
    ]
    assert (done["added"], done["changed"], done["template"]) == (2, True, "decision")


def test_the_dry_run_lists_them_and_changes_nothing(s):
    template(s)
    id_ = made(s, "## Context\n")
    was = show(s, id_)
    would = add(s, id_, dry_run=True)
    assert [one["section"] for one in would["missing"]] == ["Options", "Decision", "Consequences"]
    assert (would["dry_run"], would["changed"], would["added"]) == (True, True, 3)
    assert show(s, id_) == was
    done = add(s, id_)
    assert done["missing"] == would["missing"] and done["dry_run"] is False


def test_one_that_has_them_all_is_told_so_and_gets_no_version(s):
    id_ = new(s, "Whole", text=None, kind="decision")
    was = show(s, id_)
    done = add(s, id_)
    assert (done["missing"], done["added"], done["changed"]) == ([], 0, False)
    assert "nothing" in done["note"]
    assert show(s, id_) == was


def test_the_first_ones_go_before_the_one_that_follows_them(s):
    template(s, "Ask first.\n\n## One\n\n## Two\n\n## Three\n")
    id_ = made(s, "It begins so.\n\n## Three\n\nx\n")
    done = add(s, id_)
    assert text_of(s, id_) == "It begins so.\n\n## One\n\n## Two\n\n## Three\n\nx\n"
    assert [where for _, where, _ in listed(done)] == ["before “Three”"] * 2


def test_a_document_with_none_of_them_gets_them_at_its_end(s):
    template(s, "## One\n\n## Two\n")
    id_ = made(s, "Only this.")
    done = add(s, id_)
    assert text_of(s, id_) == "Only this.\n\n## One\n\n## Two\n"
    assert [where for _, where, _ in listed(done)] == ["at the end"] * 2
    empty = made(s, "", title="Nothing")
    add(s, empty)
    assert text_of(s, empty) == "## One\n\n## Two\n"


def test_the_owners_own_sections_stay_where_they_are(s):
    template(s, "## One\n\n## Two\n")
    id_ = made(s, "## One\n\n### Of one\n\n## My own\n\nx\n")
    add(s, id_)
    assert text_of(s, id_) == "## One\n\n### Of one\n\n## Two\n\n## My own\n\nx\n"


def test_a_section_brings_all_that_the_template_has_in_it(s):
    template(s, "## One\n\n## Two\n\nSay **why**.\n\n### Part\n\n- [ ] ask\n\n```\n## no\n```\n")
    id_ = made(s, "## One\n")
    add(s, id_)
    assert text_of(s, id_) == (
        "## One\n\n## Two\n\nSay **why**.\n\n### Part\n\n- [ ] ask\n\n```\n## no\n```\n"
    )


@pytest.mark.parametrize(
    "heading",
    [
        "## options",
        "## OPTIONS:",
        "### Options",
        "# Options",
        "Options\n-------",
        "## 2. Options",
        "## 1.2 Options",
        "## 2) Options",
        "## **Options**",
        "## *Options*",
        "## `Options`",
        "## Options ##",
        "## ⚖️ Options",
        "##   Options",
        "## Óptions",
        "## 1 Options",
        "## 1 - Options",
        "## (1) Options",
        "## 1.2.3: Options",
        "## [Options](#options)",
        "## 3. [**Options**](https://example.org/a_(b))",
    ],
)
def test_a_heading_is_the_same_however_it_is_typed(s, heading):
    template(s, "## Options\n")
    id_ = made(s, f"{heading}\n\nx\n")
    assert add(s, id_)["missing"] == []


@pytest.mark.parametrize(
    "text",
    [
        "## Options for later\n",
        "Options\n",
        "```\n## Options\n```\n",
        "- ## Options\n",
        "> ## Options\n",
        "#Options\n",
    ],
)
def test_what_is_no_heading_of_that_name_does_not_count_as_one(s, text):
    template(s, "## Options\n")
    id_ = made(s, text)
    assert [one["section"] for one in add(s, id_)["missing"]] == ["Options"]
    assert text_of(s, id_) == text + "\n## Options\n"


def test_names_that_differ_by_a_sign_are_not_the_same(s):
    template(s, "## C#\n\n## C++\n")
    id_ = made(s, "## C++\n")
    add(s, id_)
    assert text_of(s, id_) == "## C#\n\n## C++\n"


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Step 1. Stop", "Step 2. Stop"),
        ("Python 3.11 setup", "Python 3.12 setup"),
        ("Phase 1", "Phase 2"),
        ("Day 1 - Load", "Day 2 - Load"),
        ("30 days", "60 days"),  # told apart by nothing but their numbers
        ("1. Load", "2. Load"),
    ],
)
def test_names_that_differ_by_a_number_are_not_the_same(s, one, other):
    template(s, f"## {one}\n\n## {other}\n")
    id_ = made(s, f"## {one}\n")
    assert [each["section"] for each in add(s, id_)["missing"]] == [other]
    assert text_of(s, id_) == f"## {one}\n\n## {other}\n"


def test_a_number_alone_is_the_name(s):
    template(s, "## 2025\n\n## 2026\n")
    id_ = made(s, "## 2025\n")
    assert [each["section"] for each in add(s, id_)["missing"]] == ["2026"]


def test_of_two_sections_with_one_name_each_can_be_asked_for(s):
    template(s, "## Notes\n\nof Ana\n\n## Talk\n\n## Notes\n\nof Bo\n")
    id_ = made(s, "## Talk\n")
    listed_ = [one["section"] for one in add(s, id_, dry_run=True)["missing"]]
    assert listed_ == ["Notes", "Notes (2)"]
    done = add(s, id_, sections=["Notes (2)"])
    assert [one["adds"] for one in done["missing"]] == [False, True]
    assert text_of(s, id_) == "## Talk\n\n## Notes\n\nof Bo\n"  # called as the template has it


def test_so_can_each_of_two_that_differ_by_their_number_alone(s):
    template(s, "## 1. Stop\n\nthe load\n\n## 2. Stop\n\nthe database\n")
    id_ = made(s, "Nothing yet.\n")
    done = add(s, id_, sections=["2. Stop"])
    assert [(one["section"], one["adds"]) for one in done["missing"]] == [
        ("1. Stop", False), ("2. Stop", True),
    ]  # fmt: skip
    assert text_of(s, id_) == "Nothing yet.\n\n## 2. Stop\n\nthe database\n"


# -- a section of the template that has headings of its own ----------------------------------------

DRAWN = """# My system

## Diagrams

### Context

my picture

### Component

other

## Risks

none
"""
OF_A_DESIGN = "## Context\n\n## Goals\n\n## Diagrams\n\n### Context\n\n### Component\n\n## Risks\n"


def test_a_heading_that_a_section_of_the_template_has_in_it_is_no_section_there(s):
    template(s, OF_A_DESIGN)
    id_ = made(s, DRAWN)
    done = add(s, id_)
    assert listed(done) == [
        ("Context", "before “Diagrams”", False),
        ("Goals", "before “Diagrams”", False),
    ]
    new_ = "## Context\n\n## Goals\n\n"
    assert text_of(s, id_) == DRAWN.replace("## Diagrams", f"{new_}## Diagrams")


def test_a_section_that_stands_under_another_is_there_and_nothing_goes_between(s):
    template(s, "## Before\n\n## Steps\n\n## Then\n\n## After\n")
    text = "## Before\n\n### Steps\n\nx\n\n### Mine\n\n## After\n"
    id_ = made(s, text)
    done = add(s, id_)
    assert listed(done) == [("Then", "after “Before”", False)]
    assert text_of(s, id_) == text.replace("## After", "## Then\n\n## After")


def test_none_goes_inside_the_one_that_it_comes_before(s):
    template(s, "## First\n\n## Steps\n\n## Last\n")
    text = "## Last\n\n### Steps\n\nx\n"
    id_ = made(s, text)
    assert listed(add(s, id_)) == [("First", "before “Last”", False)]
    assert text_of(s, id_) == f"## First\n\n{text}"


def test_one_that_was_there_only_inside_another_was_never_there(s):
    template(s, OF_A_DESIGN)
    id_ = made(s, DRAWN)
    ok(s.dispatch("docs.save", doc=id_, text=DRAWN + "\nMore.\n"))
    assert [one["was_there"] for one in add(s, id_, dry_run=True)["missing"]] == [False, False]


def test_a_document_with_other_levels_gets_the_level_that_it_has(s):
    template(s, "## One\n\n## Two\n\n### Of two\n\nPart\n---\n\n## Three\n")
    higher = made(s, "# One\n\nx\n", title="Higher")
    add(s, higher)
    assert text_of(s, higher) == "# One\n\nx\n\n# Two\n\n## Of two\n\n# Part\n\n# Three\n"
    lower = made(s, "# All\n\n### One\n\n# Rest\n", title="Lower")
    add(s, lower)
    assert text_of(s, lower) == (
        "# All\n\n### One\n\n### Two\n\n#### Of two\n\n### Part\n\n### Three\n\n# Rest\n"
    )


def test_the_title_at_the_head_of_a_template_is_no_section(s):
    template(s, "# {{title}}\n\n## Why\n\n## What\n\n# Later\n\n## Then\n")
    id_ = made(s, "# Keep it\n\nIn a line.\n\n## What\n\n# Later\n\nx\n")
    done = add(s, id_)
    assert [one["section"] for one in done["missing"]] == ["Why", "Then"]
    assert text_of(s, id_) == (
        "# Keep it\n\nIn a line.\n\n## Why\n\n## What\n\n# Later\n\nx\n\n## Then\n"
    )


def test_a_template_with_no_section_has_none_to_add(s):
    template(s, "Just write.\n")
    id_ = made(s, "x\n")
    done = add(s, id_)
    assert (done["missing"], done["changed"]) == ([], False)
    assert "no section" in done["note"]


# -- one that the owner renamed or took out --------------------------------------------------------


def test_one_that_was_there_before_is_told_and_not_added_again(s):
    template(s)
    id_ = ok(s.dispatch("docs.new", title="X", kind="decision"))["id"]
    text = text_of(s, id_).replace("## Options", "## What else there is")
    text = text.replace("\n## Consequences\n", "")
    ok(s.dispatch("docs.save", doc=id_, text=text))
    done = add(s, id_)
    assert listed(done) == [
        ("Options", "after “Context”", True),
        ("Consequences", "after “Decision”", True),
    ]
    assert (done["added"], done["changed"]) == (0, False)
    assert "--sections" in done["note"]
    assert text_of(s, id_) == text


def test_one_that_was_added_and_renamed_since_is_not_added_twice(s):
    template(s)
    id_ = made(s, "## Context\n\n## Options\n\n## Decision\n")
    add(s, id_)
    text = text_of(s, id_).replace("## Consequences", "## What follows")
    ok(s.dispatch("docs.save", doc=id_, text=text))
    done = add(s, id_)
    assert listed(done) == [("Consequences", "after “Decision”", True)]
    assert done["changed"] is False


def test_those_that_are_named_are_added_whether_they_were_there_or_not(s):
    template(s)
    id_ = ok(s.dispatch("docs.new", title="X", kind="decision"))["id"]
    ok(s.dispatch("docs.save", doc=id_, text="## Context\n"))
    done = add(s, id_, sections=["consequences:", "Options"])
    assert text_of(s, id_) == "## Context\n\n## Options\n\nTwo at least.\n\n## Consequences\n"
    assert [(one["section"], one["adds"]) for one in done["missing"]] == [
        ("Options", True), ("Decision", False), ("Consequences", True),
    ]  # fmt: skip


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize(
    "heading", ["## 2. Options ##", "Options\n---", "  Our\nOptions\n===  ", "## [Options](#x)"]
)
def test_one_that_was_there_is_known_however_it_was_typed(s, heading, end):
    template(s, "## Options\n\n## Our options\n")
    id_ = made(s, f"x\n\n{heading}\n\ny\n".replace("\n", end))
    ok(s.dispatch("docs.save", doc=id_, text="x\n"))
    was_there = {one["section"]: one["was_there"] for one in add(s, id_, dry_run=True)["missing"]}
    ours = heading.startswith("  Our")
    assert was_there == {"Options": not ours, "Our options": ours}


def test_none_named_adds_none_and_says_that(s):
    template(s)
    id_ = made(s, "## Context\n")
    done = add(s, id_, sections=[])
    assert (done["added"], done["changed"]) == (0, False)
    assert "none was named" in done["note"] and "before" not in done["note"]
    assert text_of(s, id_) == "## Context\n"


@pytest.mark.parametrize("given", ["Context", "Optoins", ""])
def test_a_name_of_no_missing_section_is_refused_and_nothing_is_added(s, given):
    template(s)
    id_ = made(s, "## Context\n")
    result = s.dispatch("docs.add_sections", doc=id_, sections=["Options", given])
    e = refused(result, "SECTION_NOT_MISSING")
    assert "--dry-run" in e.hint
    assert not given or given not in e.message
    assert text_of(s, id_) == "## Context\n"


# -- which template, and what is filled in ---------------------------------------------------------


def test_it_is_the_template_of_its_kind_as_it_is_today(s):
    id_ = new(s, "X", text=None, kind="idea")
    template(s, "## One\n\n## Two\n", name="idea")
    done = add(s, id_)
    assert [one["section"] for one in done["missing"]] == ["One", "Two"]
    assert done["template_version"] == 1


def test_a_design_has_the_one_of_the_five_that_it_was_made_of(s):
    id_ = ok(s.dispatch("docs.new", title="Orders API", template="api"))["id"]
    template(s, "## Context\n\n## Who calls it\n", name="api")
    done = add(s, id_)
    assert (done["template"], [one["section"] for one in done["missing"]]) == (
        "api", ["Who calls it"],
    )  # fmt: skip
    assert "## Context\n\n## Who calls it\n\n" in text_of(s, id_)


def test_fill_ins_are_of_the_day_it_was_made_and_the_title_it_has(s, on):
    ok(s.dispatch("work.initiative_create", name="Billing", goal="x"))
    id_ = made(s, "## Why\n", initiative="Billing")
    on(date(2026, 12, 21))
    ok(s.dispatch("docs.rename", doc=id_, to="Keep all"))
    template(s, "## Why\n\n## Of {{title}}\n\n{{date}}, {{initiative}}, \\{{user}}\n")
    done = add(s, id_)
    assert text_of(s, id_) == ("## Why\n\n## Of Keep all\n\nMon 14 Dec 2026, Billing, {{user}}\n")
    assert [one["section"] for one in done["missing"]] == ["Of Keep all"]


def test_a_heading_with_a_fill_in_is_there_whatever_it_said_then(s, on):
    template(s, "## Week of {{date}}\n\n## About {{title}}\n\n## {{title}}\n")
    id_ = ok(s.dispatch("docs.new", title="X", kind="decision"))["id"]
    ok(s.dispatch("docs.save", doc=id_, text="## Week of 3 Jan\n\n## About all\n\n## X\n"))
    assert add(s, id_)["missing"] == []


def test_personals_initiative_is_not_said_in_a_tenants_text(s):
    template(s, "## For\n\n{{initiative}}\n")
    id_ = made(s, "x\n")
    with inline_session("personal", modules=MODULES) as personal:
        mine = ok(personal.dispatch("work.initiative_create", name="Learn Rust", goal="x"))["id"]
    values = "('01ARZ3NDEKTSV4RRFFQ69G5FAV', ?, 'part_of', ?, '2026', 'owner')"
    into = "links (id, source_id, type, target, created_at, written_by)"
    rows(f"INSERT INTO {into} VALUES {values}", id_, f"personal:{mine}", module="artifacts")
    add(s, id_)
    assert text_of(s, id_) == "x\n\n## For\n\nno initiative\n"


def test_a_document_in_no_initiative_says_so(s):
    template(s, "## For\n\n{{initiative}}\n")
    id_ = made(s, "x\n")
    add(s, id_)
    assert text_of(s, id_) == "x\n\n## For\n\nno initiative\n"


# -- the text that is there ------------------------------------------------------------------------


@pytest.mark.parametrize("end", ["\r\n", "\r", "\n"])
def test_it_is_written_with_the_line_ends_that_the_document_has(s, end):
    template(s, "## One\n\nSay it.\n\n## Two\n")
    id_ = made(s, end.join(("## One", "x  ", "\t", "y")))
    add(s, id_)
    assert text_of(s, id_) == end.join(("## One", "x  ", "\t", "y", "", "## Two", ""))


BITS = [
    "## One", "## Two", "# Three", "### Four", "Five\n====", "## My own", "x", "  y  ", "", "", "",
    "- a\n  - b", "> q", "```\n## Two\n```", "| a | b |\n|---|---|\n| 1 | 2 |", "    code", "\ttab",
    "<div>\nx\n</div>", "1. n", "é\u0301🎉", "***",
]  # fmt: skip


def test_the_text_that_was_there_stays_letter_for_letter(s):
    parts = [f"## {name}\n\n{name} says.\n" for name in ("One", "Two", "Three", "Four", "Five")]
    template(s, "\n".join(parts))
    rng, added = random.Random(139), 0
    for n in range(60):
        end = rng.choice(["\n", "\r\n", "\r"])
        lines = [rng.choice(BITS).replace("\n", end) for _ in range(rng.randint(0, 9))]
        was = end.join(lines) + rng.choice(["", end, end * 3])
        id_ = made(s, was, title=f"Doc {n}")
        report = add(s, id_)
        now = text_of(s, id_)
        added += report["added"]
        for one in report["missing"]:
            assert now.count(f"{one['section']} says.{end if end in was else '\n'}") == 1
        assert is_within(was, now), (was, now)
        headings = [h.title for h in outline_of(now).headings]
        kept = [h.title for h in outline_of(was).headings]
        assert sorted(headings) == sorted([*kept, *(m["section"] for m in report["missing"])])
        assert add(s, id_)["missing"] == []
    assert added > 60


def is_within(was: str, now: str) -> bool:
    """Whether `now` is `was` with whole lines put between its lines, and maybe a line end after its
    last one."""
    here, lines = 0, was.splitlines(keepends=True)
    for line in now.splitlines(keepends=True):
        if here < len(lines) and line.rstrip("\r\n") == lines[here].rstrip("\r\n"):
            if line != lines[here] and here != len(lines) - 1:
                return False
            here += 1
    return here == len(lines)


def test_a_text_that_ends_in_code_is_refused_and_not_changed(s):
    template(s, "## One\n\n## Two\n")
    text = "## One\n\n```sql\nSELECT 1\n"
    id_ = made(s, text)
    e = refused(s.dispatch("docs.add_sections", doc=id_), "SECTIONS_NOT_ADDED")
    assert "line 3" in e.message and "```" in e.hint
    assert text_of(s, id_) == text


@pytest.mark.parametrize(
    ("template_text", "text"),
    [
        ("## One\n\n## Two\n", "## One\n\n<!-- not done\n"),
        ("## One\n\n```\nopen\n", "## Mine\n"),
        ("## Zero\n\n## One\n\n<!-- open\n", "## Zero\n\n## Mine\n"),
    ],
)
def test_what_would_swallow_a_heading_is_refused_too(s, template_text, text):
    template(s, template_text)
    id_ = made(s, text)
    result = s.dispatch("docs.add_sections", doc=id_)
    if "```" in template_text:  # nothing comes after it, so it may stay open
        assert ok(result)["added"] == 1
        return
    assert "-->" in refused(result, "SECTIONS_NOT_ADDED").hint
    assert text_of(s, id_) == text


# -- a version, and the way back -------------------------------------------------------------------


def test_it_is_one_version_and_the_one_before_brings_the_text_back(s):
    template(s)
    id_ = made(s, "## Context\n")
    done = add(s, id_)
    assert (done["version"], show(s, id_)["version"]) == (2, 2)
    ok(s.dispatch("docs.save", doc=id_, from_version=done["version"] - 1))
    assert text_of(s, id_) == "## Context\n"


def test_a_draft_is_kept_as_a_version_of_its_own_first(s):
    template(s, "## One\n\n## Two\n")
    id_ = made(s, "## One\n")
    ok(s.dispatch("docs.draft", id=id_, text="## One\n\ntyped\n", base=1, writer="tab", number=1))
    done = add(s, id_)
    assert text_of(s, id_) == "## One\n\ntyped\n\n## Two\n"
    assert done["version"] == 3
    assert show(s, id_, from_version=2)["text"] == "## One\n\ntyped\n"


def test_what_is_typed_as_they_are_put_in_stays(s, monkeypatch):
    """Another page saves between the look at the text and its new one."""
    template(s, "## One\n\n## Two\n")
    id_ = made(s, "## One\n")
    real, typed = missing.cut, ["## One\n\nTyped meanwhile.\n"]

    def cut(catalog, doc, text, *more):
        if text is not None and typed:
            with inline_session(modules=(toft_docs.MODULE,)) as other:
                ok(other.dispatch("docs.save", doc=doc, text=typed.pop()))
        return real(catalog, doc, text, *more)

    monkeypatch.setattr(missing, "cut", cut)
    assert add(s, id_)["added"] == 1 and not typed
    assert text_of(s, id_) == "## One\n\nTyped meanwhile.\n\n## Two\n"


def test_a_page_that_writes_on_is_told_that_the_text_is_another(s):
    template(s, "## One\n\n## Two\n")
    id_ = made(s, "## One\n")
    edit = show(s, id_)["edit"]
    ok(s.dispatch("docs.draft", id=id_, text="## One\n\na\n", base=edit, writer="tab", number=1))
    add(s, id_)
    late = {"text": "## One\n\nab\n", "base": edit, "writer": "tab", "number": 2}
    refused(s.dispatch("docs.draft", id=id_, **late), "DRAFT_STALE")


def test_one_in_the_trash_is_refused(s):
    id_ = made(s, "x\n")
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("docs.add_sections", doc=id_, dry_run=True), "DOCUMENT_TRASHED")


def test_personals_is_refused_in_a_tenant(s):
    with inline_session("personal", modules=(toft_docs.MODULE, toft_work.MODULE)) as personal:
        made(personal, "x\n", title="Mine")
    result = s.dispatch("docs.add_sections", doc="personal:Mine", dry_run=True)
    refused(result, "PERSONAL_READ_ONLY")


def test_run_history_keeps_no_word_of_it(s):
    template(s, "## Pay of Ana\n")
    id_ = made(s, "x\n", title="Secret plan")
    add(s, id_, sections=["Pay of Ana"])
    refused(s.dispatch("docs.add_sections", doc=id_, sections=["Pay of Bo"]), "SECTION_NOT_MISSING")
    kept = repr(rows("SELECT * FROM runs WHERE operation = 'docs.add_sections'", module="runs"))
    assert "Ana" not in kept and "Secret" not in kept and "Pay of" not in kept


# -- how long it takes -----------------------------------------------------------------------------

LETTERS = 1_000_000  # of a text, or of all its versions
PROSE = ("the reload of the orders table is slow " * 60 + "\n\n") * (LETTERS // 2_342)


def worked_s(work: Callable[[], object]) -> float:
    """What this thread worked for it, as the computer has others to serve."""
    began = time.thread_time()
    work()
    return time.thread_time() - began


def takes_less(work: Callable[[], object], bound: Callable[[], float]) -> bool:
    """Whether one of three tries takes less than `bound` seconds, asked anew for each: a slow
    moment of the computer can fall into one, and a slow work is slow each time."""
    return any(worked_s(work) < bound() for _ in range(3))


@pytest.mark.parametrize(
    "text",
    [
        PROSE,
        ("## H\n" + "word word\n" * 10_000) * 10,
        "# a\n\nb\n\n" * 20_000 + "c\n" * 100_000,
        "#\n" * 100_000,
        "a" * LETTERS + "\nb\n",
        "## " + "a" * LETTERS + "\n",
        "## a" + "-" * LETTERS + "b\n",
        "## " + "-" * LETTERS + "\n",
        "## " + "1" * LETTERS + "\n",
        "## " + "1." * (LETTERS // 2) + "x\n",
        "## " + "[](" * (LETTERS // 3) + "\n",
        "## " + "](a)" * (LETTERS // 4) + "\n",
        "a\n---\n" * (LETTERS // 6),
    ],
    ids=lambda text: f"{text[:6]!r}",
)
def test_a_text_of_a_million_letters_takes_as_long_as_it_takes_to_read_it(text):
    """What grows with the square stands still for minutes here, and every other thread with it."""
    parts = parts_of(DECISION, str)

    def ours() -> None:
        now = Now.of(text)
        with_sections(now, gaps_in(now, parts))
        were_there([text], parts, range(len(parts)))

    assert takes_less(ours, lambda: 12 * worked_s(lambda: outline_of(text)) + 1)


def test_a_section_of_an_old_version_is_found_behind_many_long_ones_without_it():
    """Those are not read whole, which has a limit: a look at their headings is enough."""
    parts = parts_of("## Context\n\n## Options\n", str)
    longer = "## Context\n\n" + "Some words of it.\n" * 50_000
    assert were_there([longer] * 10 + ["## Options\n"], parts, [1]) == {1}


def test_a_template_with_many_fill_ins_in_a_heading_is_as_quick():
    parts = parts_of("## " + "{{date}} a " * 50 + "z\n", lambda text: text)
    now = Now.of("## " + "a " * 100_000 + "\n")
    assert takes_less(lambda: gaps_in(now, parts), lambda: 1)
    assert len(gaps_in(now, parts)) == 1


def test_a_template_of_many_sections_is_as_quick():
    parts = parts_of("".join(f"## S {n}\n\nx\n\n" for n in range(3_000)), str)
    now = Now.of("".join(f"## S {n}\n\nx\n\n" for n in range(0, 3_000, 2)))
    gaps = gaps_in(now, parts)
    assert len(gaps) == 1_500 and len(gaps_in(Now.of(with_sections(now, gaps)), parts)) == 0
    assert takes_less(lambda: with_sections(now, gaps_in(now, parts)), lambda: 3)
