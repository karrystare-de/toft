"""What today's log says line by line (`docs.daily_lines`), for a page that shows its plan and its
entries beside other things. What it leaves out would look as if it were not there, so it counts
that."""

from __future__ import annotations

from datetime import time

import pytest

from .conftest import FRIDAY, MONDAY, daily, new, ok, refused, runs, show


def lines(s, **params):
    return ok(s.dispatch("docs.daily_lines", **params))


def save(s, text: str) -> str:
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=id_, text=text))
    return id_


def said(line) -> str:
    return "".join(part["text"] for part in line["says"])


def test_the_plan_and_the_log_are_told_line_by_line(s, on):
    id_ = save(
        s,
        "## Plan\n\n- [ ] Ask Bo\n  - [x] and Anna\n- 10:00 stand-up\n\n"
        "## Log\n\n- 09:05 Restarted\n- 9:30 Called Anna\n- no time\n",
    )
    report = lines(s)
    assert (report["id"], report["day"], report["status"]) == (id_, "2026-12-14", "active")
    assert report["edit"] == show(s, id_)["edit"]
    assert [(said(one), one["ticked"], one["deep"], one["line"]) for one in report["plan"]] == [
        ("Ask Bo", False, 0, 3), ("and Anna", True, 1, 4), ("10:00 stand-up", None, 0, 5),
    ]  # fmt: skip
    assert [(one["at"], said(one)) for one in report["log"]] == [
        ("09:05", "Restarted"), ("9:30", "Called Anna"), (None, "no time"),
    ]  # fmt: skip
    assert (report["unticked"], report["unticked_elsewhere"], report["log_before"]) == (1, 0, 0)


def test_no_log_is_told_and_none_is_made(s, on):
    new(s, "Another")
    before = runs()
    report = lines(s)
    assert (report["id"], report["plan"], report["log"]) == (None, [], [])
    assert (report["day"], report["read_only"]) == ("2026-12-14", False)
    assert lines(s)["id"] is None and runs() == before


def test_a_log_in_the_trash_says_until_when_it_comes_back(s, on):
    id_ = save(s, "## Plan\n\n- [ ] a\n")
    ok(s.dispatch("docs.delete", doc=id_))
    report = lines(s)
    assert (report["id"], report["status"], report["plan"]) == (id_, "trashed", [])
    assert report["restore_by"]


def test_what_is_not_ticked_outside_the_plan_is_counted(s, on):
    save(s, "- [ ] top\n\n## Plan\n\n- [ ] a\n\n## Open questions\n\n- [ ] Who?\n- [x] What?\n")
    report = lines(s)
    assert [said(one) for one in report["plan"]] == ["a"]
    assert (report["unticked"], report["unticked_elsewhere"]) == (1, 2)


def test_a_log_without_a_plan_has_its_checklist_told(s, on):
    """The heading was renamed: what is to be done is there still."""
    save(s, "## To do\n\n- [ ] a\n- plain\n\n## Log\n")
    report = lines(s)
    assert [said(one) for one in report["plan"]] == ["a"] and report["has_plan"] is False


def test_what_the_plan_says_that_is_no_list_is_told_of(s, on):
    save(s, "## Plan\n\nFirst the slot.\n\n- [ ] a\n")
    assert lines(s)["plan_says_more"] is True
    save(s, "## Plan\n\n- [ ] a\n  Bo knows.\n- [ ] b\n  - c\n\n## Log\n")
    report = lines(s)
    assert report["plan_says_more"] is False
    assert [one["more"] for one in report["plan"]] == [True, False, False]


def test_the_links_of_a_line_say_what_they_name(s, on):
    id_ = new(s, "Slot plan")
    save(
        s,
        "## Plan\n\n- [ ] Read [[Slot plan]] and [[Slot plan#Why|the reasons]], not [[Nothing]]\n"
        "- [ ] `[[Slot plan]]` in code\n\n## Log\n\n- 10:00 Read [[document:Slot plan]]\n",
    )
    report = lines(s)
    first, code = report["plan"]
    assert [(p["text"], p["to"] and p["to"]["id"]) for p in first["says"]] == [
        ("Read ", None), ("Slot plan", id_), (" and ", None), ("the reasons", id_),
        (", not [[Nothing]]", None),
    ]  # fmt: skip
    assert first["says"][1]["to"] == {
        "id": id_, "type": "document", "kind": "note", "name": "Slot plan", "status": "active",
    }  # fmt: skip
    assert said(code) == "`[[Slot plan]]` in code"
    assert [part["to"] and part["to"]["id"] for part in report["log"][0]["says"]] == [None, id_]


def test_a_long_log_says_how_many_are_before_the_last(s, on):
    entries = "".join(f"- {n // 60:02d}:{n % 60:02d} entry {n}\n" for n in range(300))
    plan = "".join(f"- [ ] line {n}\n" for n in range(300))
    save(s, f"## Plan\n\n{plan}\n## Log\n\n{entries}")
    report = lines(s)
    assert said(report["log"][-1]) == "entry 299"
    assert report["log_before"] == 300 - len(report["log"]) > 0
    assert len(report["plan"]) + report["plan_after"] == 300 and report["unticked"] == 300


def test_a_very_long_line_is_cut_and_says_so(s, on):
    save(s, f"## Plan\n\n- [ ] {'a' * 5000}\n")
    (line,) = lines(s)["plan"]
    assert len(said(line)) < 1000 and line["more"] is True


@pytest.mark.parametrize("pad", range(290, 302))
def test_a_line_says_what_all_of_it_links_to_wherever_it_is_cut(s, on, pad):
    """The cut at 300 characters falls before, right at and after the second link."""
    a, b = new(s, "Alpha"), new(s, "Beta")
    save(s, f"## Plan\n\n- [ ] [[Alpha]]{'x' * pad}[[Beta]] and [[Alpha]]\n")
    (line,) = lines(s)["plan"]
    assert [(one["id"], one["alike"]) for one in line["links"]] == [(a, []), (b, [])]
    assert line["more"] is True
    assert len(said(line)) <= 300


def test_the_lines_of_the_last_log_are_offered(s, on):
    on(FRIDAY)
    save(s, "## Plan\n\n- [ ] Ask Bo\n- [ ] Ask Anna\n- [x] Ask Ana\n")
    on(MONDAY)
    # today's is not there yet, and they wait for it: a day with no log is not one with no work
    assert (lines(s)["id"], lines(s)["offer"]) == (None, {"day": "2026-12-11", "lines": 2})
    assert lines(s, day="2026-12-12")["offer"] is None  # no other day gets any
    daily(s)
    assert lines(s)["offer"] == {"day": "2026-12-11", "lines": 2}
    ok(s.dispatch("docs.daily_carry", leave=True))
    assert lines(s)["offer"] is None


def test_a_last_log_that_was_done_with_or_can_t_be_read_is_told_apart(s, on, monkeypatch):
    on(FRIDAY)
    save(s, "## Plan\n\n- [x] Ask Bo\n")
    on(MONDAY)
    result = s.dispatch("docs.daily_lines")
    assert (ok(result)["offer"], result.warnings) == (None, ())
    monkeypatch.setattr("toft_docs.catalog.DocsCatalog.current", lambda *_: None)
    result = s.dispatch("docs.daily_lines")
    assert result.report["offer"] is None
    assert [one.code for one in result.warnings] == ["DAILY_LOG_UNREADABLE"]


def test_another_day_s_is_asked_for_by_its_day(s, on):
    on(FRIDAY, time(23, 59))
    save(s, "## Plan\n\n- [ ] Ask Bo\n")
    on(MONDAY)
    assert said(lines(s, day="2026-12-11")["plan"][0]) == "Ask Bo"


def test_personal_s_log_is_its_own(s, personal, on):
    save(s, "## Plan\n\n- [ ] of the tenant\n")
    assert lines(personal)["id"] is None


def test_a_text_that_can_t_be_read_is_no_empty_plan(s, on, monkeypatch):
    save(s, "## Plan\n\n- [ ] a\n")
    monkeypatch.setattr("toft_docs.catalog.DocsCatalog.current", lambda *_: None)
    refused(s.dispatch("docs.daily_lines"), "DAILY_LOG_UNREADABLE")


@pytest.mark.parametrize("text", ["", "\n", "Words alone.\n"])
def test_a_log_that_was_emptied_says_so(s, on, text):
    save(s, text)
    report = lines(s)
    assert report["id"] and (report["plan"], report["log"]) == ([], [])
