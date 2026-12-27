"""Where other texts say a document's title in plain words (`docs.unlinked`), the link that one
press makes of one of them (`docs.link_mention`), and taking it back (`docs.undo`)."""

from __future__ import annotations

import json
from datetime import time, timedelta

import pytest

from toft.testing import inline_session, tenant_command
from toft_docs import MODULE, DocsConfig, clock, unlinked

from .conftest import MONDAY, new, ok, refused, rows

NAME = "Orders extract"


def text_of(s, id_: str) -> str:
    return ok(s.dispatch("docs.show", doc=id_))["text"]


def said(s, of: str, **more) -> dict:
    return ok(s.dispatch("docs.unlinked", of=of, **more))


def lines(report: dict) -> list[str]:
    return [
        f"{one['title']}: {at['before']}|{at['words']}|{at['after']}"
        for one in report["documents"]
        for at in one["places"]
    ]


def press(s, of: str, nth: int = 0, **other):
    """The press on the `nth` place that is told."""
    places = [
        {"doc": one["id"], "edit": one["edit"], "start": at["start"], "end": at["end"]}
        for one in said(s, of)["documents"]
        for at in one["places"]
    ]
    return s.dispatch("docs.link_mention", to=of, **(places[nth] | other))


@pytest.fixture
def of(s) -> str:
    return new(s, NAME, "It is about orders extract itself.")


# -- what is told ----------------------------------------------------------------------------------


def test_each_place_is_told_with_its_sentence_the_last_changed_text_first(s, of):
    new(s, "Plan", "First. We need the orders extract daily. Then\n\n- Orders  Extract, again\n")
    new(s, "Other", "Nothing of it: order extracts.")
    runbook = new(s, "Runbook", "Stop the ORDERS EXTRACT.", kind="runbook")
    report = said(s, of)
    assert lines(report) == [
        "Runbook: Stop the |ORDERS EXTRACT|.",
        "Plan: We need the |orders extract| daily.",
        "Plan: |Orders  Extract|, again",
    ]
    assert report["looked"] and report["why"] is None and not report["more"]
    first = report["documents"][0]
    assert (first["id"], first["kind"], first["edit"], first["more"]) == (runbook, "runbook", 1, 0)


def test_an_unsaved_text_is_looked_in_and_one_that_is_put_away_is_not(s, of):
    draft = new(s, "Draft", "Nothing yet.")
    ok(s.dispatch("docs.draft", id=draft, text="Of the orders extract.", base=1))
    gone = new(s, "Gone", "Of the orders extract.")
    ok(s.dispatch("docs.delete", doc=gone))
    old = new(s, "Old", "Of the orders extract.")
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    assert lines(said(s, of)) == ["Draft: Of the |orders extract|."]


def test_a_link_is_no_plain_word(s, of):
    new(s, "Plan", f"[[{NAME}]] and [[{NAME}|orders extract]]")
    assert said(s, of)["documents"] == []


def test_so_many_are_told_and_that_there_are_more(s, of, monkeypatch):
    new(s, "Often", "orders extract, " * 9)
    for n in range(3):
        new(s, f"D{n}", "orders extract")
    report = said(s, of, limit=3)
    assert [one["title"] for one in report["documents"]] == ["D2", "D1", "D0"] and report["more"]
    (often,) = [one for one in said(s, of)["documents"] if one["title"] == "Often"]
    assert len(often["places"]) == unlinked.OF_ONE and often["more"] == 9 - unlinked.OF_ONE
    # those that are put away don't take the place of one that is told
    for n in range(3):
        ok(
            s.dispatch(
                "artifacts.set_status",
                id=s.dispatch("docs.show", doc=f"D{n}").report["id"],
                status="archived",
            )
        )
    assert [one["title"] for one in said(s, of, limit=1)["documents"]] == ["Often"]


def test_no_more_text_is_read_than_a_page_waits_for_and_it_is_said(s, of, monkeypatch):
    for n in range(4):
        new(s, f"D{n}", f"[[{NAME}]] orders extract")
    monkeypatch.setattr(unlinked, "MOST_READ", 60)
    report = said(s, of)
    assert [one["title"] for one in report["documents"]] == ["D3", "D2"] and report["more"]


@pytest.mark.parametrize("limit", [0, 201])
def test_a_limit_that_is_none_is_refused(s, of, limit):
    refused(s.dispatch("docs.unlinked", of=of, limit=limit), "INVALID_PARAMS")


def test_a_daily_log_and_a_title_without_letters_are_not_looked_for(s):
    of = new(s, "2026-12-24")
    new(s, "Plan", "Since 2026-12-24 it is slow.")
    report = said(s, of)
    assert (report["looked"], report["why"], report["documents"]) == (False, "no_letters", [])


def test_a_title_that_another_has_too_is_not_offered(s, of):
    ok(s.dispatch("artifacts.set_status", id=of, status="archived"))
    new(s, NAME)
    new(s, "Plan", "Of the orders extract.")
    report = said(s, of)
    assert (report["looked"], report["why"], report["documents"]) == (False, "another", [])


def test_personals_document_is_looked_for_in_the_tenants_texts_alone(s, personal):
    mine = new(personal, NAME)
    new(personal, "My plan", "Of the orders extract.")
    new(s, "Plan", "Of the orders extract.")
    assert lines(said(personal, mine)) == ["My plan: Of the |orders extract|."]
    assert lines(said(s, f"personal:{mine}")) == ["Plan: Of the |orders extract|."]
    ok(press(s, f"personal:{mine}"))
    assert text_of(s, "Plan") == f"Of the [[personal:{NAME}|orders extract]]."
    assert said(s, f"personal:{mine}")["documents"] == []


def test_nothing_of_another_tenant_is_told(s, of):
    with inline_session("other", modules=(MODULE,)) as other:
        new(other, "Theirs", "Of the orders extract.")
    assert said(s, of)["documents"] == []


def test_an_archived_tenants_places_are_told_as_none_to_link(s, of):
    new(s, "Plan", "Of the orders extract.")
    assert said(s, of)["read_only"] is False
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=(MODULE,)) as archived:
        assert said(archived, of)["read_only"] is True
        refused(press(archived, of), "TENANT_ARCHIVED")


def test_what_is_told_can_be_linked(s, of):
    new(
        s, "Plan", f"When a<b use `x`, and {NAME}. [[Of [draft] orders extract]], orders extract(1)"
    )
    assert said(s, of)["documents"] == []


def test_a_look_is_no_run_and_keeps_nothing_of_a_text(s, of):
    new(s, "Plan", "Of the orders extract, zebra.")
    before = s.dispatch("runs.list", limit=100).report["runs"]
    said(s, of)
    assert s.dispatch("runs.list", limit=100).report["runs"] == before


# -- the link --------------------------------------------------------------------------------------


def test_one_press_links_the_place_that_was_shown_and_an_undo_has_the_words_back(s, of):
    text = "The orders extract.\nThe orders extract.\n"
    plan = new(s, "Plan", text)
    done = ok(press(s, of, 1))
    link = f"[[{NAME}|orders extract]]"
    assert text_of(s, plan) == f"The orders extract.\nThe {link}.\n"
    assert (done["id"], done["of"], done["version"], done["edit"]) == (plan, of, 2, 2)
    assert (done["start"], done["grew"]) == (24, len(link) - 14)
    linked = s.dispatch("artifacts.related", id=of, direction="in").report["links"]
    assert [(one["id"], one["type"]) for one in linked] == [(plan, "mentions")]
    assert len(said(s, of)["documents"][0]["places"]) == 1
    (change,) = ok(s.dispatch("docs.undoable"))["changes"]
    assert (change["run_id"], change["operation"]) == (done["undo"], "docs.link_mention")
    back = ok(s.dispatch("docs.undo", run_id=done["undo"]))
    assert back["undone"] == "docs.link_mention" and text_of(s, plan) == text
    assert s.dispatch("artifacts.related", id=of, direction="in").report["links"] == []
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")


def test_a_place_that_is_another_by_now_is_refused_and_nothing_is_changed(s, of):
    plan = new(s, "Plan", "The orders extract, and orders extract.")
    (one,) = said(s, of)["documents"]
    first, last = one["places"]
    here = {
        "doc": plan,
        "to": of,
        "edit": one["edit"],
        "start": first["start"],
        "end": first["end"],
    }
    for other in ({"edit": 2}, {"start": 5}, {"end": 17}, {"start": -1}, {"end": 10**9}):
        refused(s.dispatch("docs.link_mention", **(here | other)), "MENTION_CHANGED")
    ok(
        s.dispatch(
            "docs.draft", id=plan, text="Now, the orders extract, and orders extract", base=1
        )
    )
    refused(s.dispatch("docs.link_mention", **here), "MENTION_CHANGED")
    assert ok(s.dispatch("docs.show", doc=plan))["latest"] == 1
    ok(s.dispatch("docs.rename", doc=of, to="Sales extract"))
    assert last["start"] == 24


def test_a_link_that_makes_the_text_too_long_is_refused():
    text = "Of the orders extract."
    config = DocsConfig(max_text_bytes=len(text) + 5)
    with inline_session(modules=(MODULE,), docs=config) as s:
        of, plan = new(s, NAME, ""), new(s, "Plan", text)
        refused(press(s, of), "TEXT_TOO_LARGE")
        assert text_of(s, plan) == text and ok(s.dispatch("docs.undoable"))["changes"] == []


def test_an_undo_is_offered_to_the_page_and_to_no_module_that_calls(s, of, maker):
    new(s, "Plan", "Of the orders extract, and orders extract.")
    assert "undo" in ok(press(s, of))
    (one,) = said(s, of)["documents"]
    at = one["places"][0]
    done = ok(
        maker(
            "docs.link_mention",
            doc=one["id"], to=of, edit=one["edit"], start=at["start"], end=at["end"],
        )
    )  # fmt: skip
    assert done["edit"] == one["edit"] + 1 and "undo" not in done


def test_what_is_kept_for_a_text_typed_before_is_forgotten_after_a_day(s, of, on):
    new(s, "Plan", "Of the orders extract, and orders extract, and orders extract.")
    ok(press(s, of))
    on(MONDAY + timedelta(days=1), time(11))
    ok(press(s, of))
    assert rows("SELECT count(*) FROM carried") == [(2,)]
    on(MONDAY + timedelta(days=1), time(13))
    ok(press(s, of))
    assert rows("SELECT count(*) FROM carried") == [(2,)]


def test_personals_text_is_read_only_in_a_tenant(s, personal, of):
    mine = new(personal, "Mine", "Of the orders extract.")
    params = {"to": of, "edit": 1, "start": 7, "end": 21}
    refused(s.dispatch("docs.link_mention", doc=f"personal:{mine}", **params), "PERSONAL_READ_ONLY")
    assert text_of(personal, mine) == "Of the orders extract."


def test_the_link_leads_to_that_document_where_another_thing_has_its_name(s, of):
    ok(s.dispatch("artifacts.set_status", id=of, status="archived"))
    other = new(s, NAME)
    plan = new(s, "Plan", "Of the orders extract.")
    params = {"doc": plan, "edit": 1, "start": 7, "end": 21}
    refused(s.dispatch("docs.link_mention", to=of, **params), "NAME_LEADS_ELSEWHERE")
    ok(s.dispatch("docs.link_mention", to=other, **params))


def test_no_title_or_word_of_a_text_is_in_a_run(s, of):
    plan = new(s, "Zebra", "Of the orders extract, giraffe.")
    done = ok(press(s, of))
    kept = json.dumps(s.dispatch("runs.show", run_id=done["undo"]).report, default=str).casefold()
    assert plan.casefold() in kept
    assert not any(word in kept for word in ("zebra", "orders", "giraffe"))


# -- words that are typed meanwhile ----------------------------------------------------------------


def test_what_another_page_types_meanwhile_is_kept_and_gets_the_link_too(s, of):
    plan = new(s, "Plan", "The orders extract.\n")
    ok(press(s, of))
    link = f"[[{NAME}|orders extract]]"
    typed = "The orders extract.\nMore words"  # from the text before the link
    done = ok(s.dispatch("docs.draft", id=plan, text=typed, base=1))
    assert done["edit"] == 3 and text_of(s, plan) == f"The {link}.\nMore words"


def test_no_other_line_gets_the_link_where_the_one_that_was_pressed_is_gone(s, of):
    plan = new(s, "Plan", "- check orders extract\n- count orders extract\n")
    ok(press(s, of, 1))
    typed = "- check orders extract\n"  # by a page that had the text before the link
    done = ok(s.dispatch("docs.draft", id=plan, text=typed, base=1))
    assert done["kept"] and text_of(s, plan) == typed


def test_an_undo_leaves_the_link_that_its_writer_typed_and_says_so(s, of):
    plan = new(s, "Plan", f"- see [[{NAME}]]\n- count {NAME}\n")
    done = ok(press(s, of))
    typed = f"- see [[{NAME}]]\n"  # the line that was linked is gone
    ok(s.dispatch("docs.save", doc=plan, text=typed))
    said_so = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "stays" in said_so.message and text_of(s, plan) == typed


def test_where_the_place_itself_was_typed_in_the_words_stay_as_typed(s, of):
    plan = new(s, "Plan", "The orders extract.\n")
    ok(press(s, of))
    typed = "The old orders extracts.\n"
    ok(s.dispatch("docs.draft", id=plan, text=typed, base=1))
    assert text_of(s, plan) == typed


def test_an_unsaved_text_is_kept_with_the_link_and_so_is_one_typed_after_the_undo(s, of):
    plan = new(s, "Plan", "Nothing.")
    ok(s.dispatch("docs.draft", id=plan, text="Of orders extract now", base=1))
    done = ok(press(s, of))
    linked = f"Of [[{NAME}|orders extract]] now"
    assert text_of(s, plan) == linked
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    # one page typed from the text before the link, and another from the one with it
    ok(s.dispatch("docs.draft", id=plan, text=f"{linked}, and more", base=3))
    assert text_of(s, plan) == "Of orders extract now, and more"
    ok(s.dispatch("docs.draft", id=plan, text="Of orders extract now!", base=5))
    assert text_of(s, plan) == "Of orders extract now!"


def test_an_undo_is_refused_where_the_link_is_another_by_now_and_after_an_hour(s, of, on):
    on(clock.today())
    plan = new(s, "Plan", "Of orders extract.")
    done = ok(press(s, of))
    ok(s.dispatch("docs.save", doc=plan, text=f"Of [[{NAME}|these]]."))
    said_so = refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "link" in said_so.message and text_of(s, plan) == f"Of [[{NAME}|these]]."
    other = new(s, "Other", "Of orders extract.")
    done = ok(press(s, of))
    later = clock.now() + clock.UNDO_FOR + timedelta(minutes=1)
    clock_now = clock.now
    try:
        clock.now = lambda: later
        refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")
    finally:
        clock.now = clock_now
    assert "[[" in text_of(s, other)


def test_an_undo_follows_a_document_that_was_renamed_since(s, of):
    plan = new(s, "Plan", "Of orders extract.")
    done = ok(press(s, of))
    ok(s.dispatch("docs.rename", doc=of, to="Sales [x]"))
    assert text_of(s, plan) == r"Of [[Sales \[x\]|orders extract]]."
    ok(s.dispatch("docs.undo", run_id=done["undo"]))
    assert text_of(s, plan) == "Of orders extract."
