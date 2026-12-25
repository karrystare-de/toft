"""Carrying the unticked lines of the last daily log over into today's: which are offered, what the
owner picks, and that no text typed meanwhile is lost or asked about."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, time, timedelta

import pytest

import toft_docs
from toft.core.catalog import held_catalog
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.testing import inline_session, tenant_command
from toft_docs import carrying, checklist, writing
from toft_docs.catalog import DocsCatalog

from .conftest import (
    FRIDAY,
    MODULES,
    MONDAY,
    catalog_file,
    daily,
    days,
    new,
    not_kept,
    ok,
    refused,
    rows,
    runs,
    show,
)  # fmt: skip

OLD = """## Plan

- [x] Read the lake paper
- [ ] Check the replication slot
  on both sides
- [ ] Ask Ana for the key

## Log

09:00 Began
"""
TWO = "- [ ] Check the replication slot\n  on both sides\n- [ ] Ask Ana for the key\n"
TODAY = "## Plan\n\n## Log\n\n## Open questions\n"
CARRIED = f"## Plan\n\n{TWO}\n## Log\n\n## Open questions\n"


@pytest.fixture
def logs(s, on) -> tuple[str, str]:
    """Friday's log, with two unticked lines, and Monday's, made just now: their ids."""
    on(FRIDAY)
    friday = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=friday, text=OLD))
    on(MONDAY)
    return friday, daily(s)["id"]


def carry(s, **params) -> dict:
    return ok(s.dispatch("docs.daily_carry", **params))


def undo(s, run_id: str) -> dict:
    return ok(s.dispatch("docs.undo", run_id=run_id))


def draft(s, id_: str, text: str, base: int, **params) -> dict:
    return ok(s.dispatch("docs.draft", id=id_, text=text, base=base, **params))


# -- what is offered ---------------------------------------------------------------------------


def test_the_unticked_lines_of_the_last_log_are_offered_and_nothing_is_carried_over(s, logs):
    friday, monday = logs
    offer = days(s)["offer"]
    assert (offer["id"], offer["day"], offer["answered"]) == (friday, "2026-12-11", False)
    assert len({one.pop("key") for one in offer["lines"]}) == 2
    assert offer["lines"] == [
        {"line": 4, "text": "Check the replication slot", "under": None, "times": 1},
        {"line": 6, "text": "Ask Ana for the key", "under": None, "times": 1},
    ]
    assert offer["more"] == 0
    again = daily(s)
    assert again["offered"] == 2 and "daily-carry" in again["note"]
    assert show(s, monday)["text"] == TODAY and show(s, monday)["latest"] == 1
    assert days(s, "fri")["offer"] is None  # of today's log alone


def test_days_with_no_log_and_a_log_in_the_trash_are_skipped(s, on):
    ids = {}
    for day in (9, 10):
        on(date(2026, 12, day))
        ids[day] = daily(s)["id"]
        ok(s.dispatch("docs.save", doc=ids[day], text=f"- [ ] of the {day}th\n"))
    on(MONDAY)
    ok(s.dispatch("docs.delete", doc=ids[10]))
    daily(s)
    assert [one["text"] for one in days(s)["offer"]["lines"]] == ["of the 9th"]
    ok(s.dispatch("docs.restore", doc=ids[10]))
    assert [one["text"] for one in days(s)["offer"]["lines"]] == ["of the 10th"]
    # one with nothing left to do hides no older one: what was left there was left
    ok(s.dispatch("docs.save", doc=ids[10], text="- [x] of the 10th\n"))
    assert days(s)["offer"] is None


def damage(id_: str) -> None:
    """Every text of the document holds bytes that are no text, as a damaged page would."""
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute(
            "UPDATE versions SET text = CAST(x'2D205B205D20FF' AS TEXT) WHERE document_id = ?",
            (id_,),
        )


def warned(result) -> dict:
    """The report of a call that did what it was asked, with a warning."""
    assert result.ok, result.errors
    assert [w.code for w in result.warnings] == ["DAILY_LOG_UNREADABLE"]
    return result.report


def test_an_earlier_log_that_cannot_be_read_stops_nothing_of_todays(s, on):
    on(FRIDAY)
    friday = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=friday, text=OLD))
    damage(friday)
    on(MONDAY)
    made = s.dispatch("docs.daily")
    seen = s.dispatch("docs.daily_days")
    assert warned(made)["made"] and show(s, made.report["id"])["text"] == TODAY
    assert warned(seen)["offer"] is None and seen.report["previous"] == "2026-12-11"
    for said in (made, seen, s.dispatch("docs.daily")):
        assert warned(said) and "2026-12-11" in said.warnings[0].message
        assert "toft docs doctor" in said.warnings[0].hint
    refused(s.dispatch("docs.daily_carry"), "DAILY_LOG_UNREADABLE")
    refused(s.dispatch("docs.daily_carry", lines=[4]), "DAILY_LOG_UNREADABLE")
    left = s.dispatch("docs.daily_carry", leave=True)
    assert warned(left)["carried"] == 0
    # the owner knows it now, and is not told every time the page looks
    assert s.dispatch("docs.daily_days").warnings == s.dispatch("docs.daily").warnings == ()


def test_a_log_of_today_that_cannot_be_read_hides_no_other_day(s, logs):
    damage(logs[1])
    seen = s.dispatch("docs.daily_days")
    assert warned(seen)["id"] == logs[1] and seen.report["offer"] is None
    assert "2026-12-14" in seen.warnings[0].message
    assert days(s, "fri")["id"] == logs[0]


def test_there_is_no_offer_without_an_earlier_log_or_an_unticked_line(s, on):
    on(FRIDAY)
    id_ = daily(s)["id"]
    assert days(s)["offer"] is None and "offered" not in daily(s)
    none = carry(s)
    assert none["carried"] == 0 and "nothing to carry over" in none["note"] and "undo" not in none
    ok(s.dispatch("docs.save", doc=id_, text=OLD.replace("[ ]", "[x]")))
    on(MONDAY)
    assert "offered" not in daily(s) and days(s)["offer"] is None
    assert carry(s, dry_run=True)["lines"] == []
    assert carry(s, leave=True)["carried"] == 0
    refused(s.dispatch("docs.daily_carry", lines=[4]), "LINE_NOT_OFFERED")


def test_a_draft_of_the_last_log_counts(s, logs):
    friday, _ = logs
    draft(s, friday, OLD.replace("- [ ] Ask", "- [x] Ask"), base=2)
    assert [one["text"] for one in days(s)["offer"]["lines"]] == ["Check the replication slot"]


def test_a_long_offer_is_cut_and_says_so(s, logs):
    friday, _ = logs
    text = "".join(f"- [ ] line {n} {'x' * 400}\n" for n in range(250))
    ok(s.dispatch("docs.save", doc=friday, text=text))
    offer = days(s)["offer"]
    assert (len(offer["lines"]), offer["more"]) == (200, 50)
    assert len(offer["lines"][0]["text"]) == 300
    assert carry(s)["carried"] == 250


def test_nothing_is_carried_over_when_todays_log_is_not_there(s, on, logs):
    ok(s.dispatch("docs.delete", doc=logs[1]))
    assert days(s)["offer"] is None
    refused(s.dispatch("docs.daily_carry"), "DOCUMENT_TRASHED")
    on(MONDAY + timedelta(days=1))
    assert days(s)["offer"] is None
    assert "toft docs daily" in refused(s.dispatch("docs.daily_carry"), "DAILY_LOG_NOT_FOUND").hint


# -- carrying over -----------------------------------------------------------------------------


def test_the_picked_lines_go_into_todays_plan_as_one_recorded_change(s, logs):
    friday, monday = logs
    before = len(runs())
    listed = carry(s, dry_run=True)
    assert [one["line"] for one in listed["lines"]] == [4, 6] and listed["dry_run"]
    assert show(s, monday)["text"] == TODAY
    done = carry(s, lines=[6], of=days(s)["offer"]["of"])
    assert (done["carried"], done["left"], done["from"]) == (1, 1, "2026-12-11")
    assert done["lines"] == [{"line": 6, "text": "Ask Ana for the key", "under": None, "times": 1}]
    now = show(s, monday)
    assert now["text"] == TODAY.replace("Plan\n", "Plan\n\n- [ ] Ask Ana for the key\n")
    assert (now["latest"], now["draft"], now["edit"]) == (2, False, done["edit"])
    assert done["version"] == 2 and done["undo"]
    made = [op for op, caller in runs()[before:] if caller is None]
    assert made == ["docs.daily_carry"] * 2
    assert show(s, friday)["text"] == OLD and show(s, friday)["latest"] == 2  # it stays as it was


def test_the_offer_is_answered_once_and_the_rest_can_still_be_asked_for(s, logs):
    carry(s, lines=[6])
    offer = days(s)["offer"]
    assert offer["answered"] and [one["line"] for one in offer["lines"]] == [4]
    assert "offered" not in daily(s)
    assert carry(s)["carried"] == 1
    assert days(s)["offer"] is None


def test_a_new_log_of_the_day_is_offered_the_lines_though_the_one_before_was_answered(s, logs):
    carry(s, leave=True)
    assert days(s)["offer"]["answered"] is True
    ok(s.dispatch("docs.delete", doc=logs[1]))
    assert daily(s)["id"] != logs[1]
    offer = days(s)["offer"]
    assert offer["answered"] is False and len(offer["lines"]) == 2


def test_the_lists_show_a_log_that_lines_went_into_or_out_of_first(s, logs):
    def lately(id_: str) -> None:
        """Nothing was changed for years, but for this one."""
        with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
            con.execute("UPDATE artifacts SET updated_at = '2020-01-01T00:00:00.000+00:00'")
        ok(
            s.dispatch(
                "docs.save", doc=id_, text=OLD + "more\n" * len(rows("SELECT * FROM versions"))
            )
        )
        assert first() == id_

    def first() -> str:
        return ok(s.dispatch("docs.list"))["documents"][0]["id"]

    lately(logs[0])
    done = carry(s)
    assert first() == logs[1]
    lately(logs[0])
    undo(s, done["undo"])
    assert first() == logs[1]


def test_leaving_the_lines_answers_the_offer_and_changes_no_text(s, logs):
    left = carry(s, leave=True)
    assert (left["carried"], left["left"]) == (0, 2) and "undo" not in left
    assert days(s)["offer"]["answered"] is True
    assert show(s, logs[1])["text"] == TODAY


def test_what_was_carried_over_is_offered_from_todays_log_tomorrow(s, on, logs):
    carry(s)
    on(MONDAY + timedelta(days=1))
    daily(s)
    offer = days(s)["offer"]
    assert (offer["day"], len(offer["lines"]), offer["answered"]) == ("2026-12-14", 2, False)


def test_a_line_is_picked_from_the_text_that_was_listed(s, logs):
    friday, monday = logs
    of = days(s)["offer"]["of"]
    ok(s.dispatch("docs.save", doc=friday, text="- [ ] Other\n" + OLD))
    assert "--dry-run" in refused(s.dispatch("docs.daily_carry", lines=[4], of=of),
                                  "OFFER_CHANGED").hint  # fmt: skip
    refused(s.dispatch("docs.daily_carry", of="x"), "OFFER_CHANGED")
    refused(s.dispatch("docs.daily_carry", lines=[2]), "LINE_NOT_OFFERED")
    refused(s.dispatch("docs.daily_carry", lines=[5, 900]), "LINE_NOT_OFFERED")
    refused(s.dispatch("docs.daily_carry", lines=[]), "INVALID_PARAMS")
    refused(s.dispatch("docs.daily_carry", lines=[5], leave=True), "INVALID_PARAMS")
    assert show(s, monday)["text"] == TODAY


def test_lines_that_make_the_log_too_long_are_refused(on):
    config = toft_docs.DocsConfig(max_text_bytes=len(OLD) + 5)
    with inline_session(modules=MODULES, docs=config) as s:
        on(FRIDAY)
        ok(s.dispatch("docs.save", doc=daily(s)["id"], text=OLD))
        on(MONDAY)
        id_ = daily(s)["id"]
        ok(s.dispatch("docs.save", doc=id_, text="x" * len(OLD)))
        refused(s.dispatch("docs.daily_carry"), "TEXT_TOO_LARGE")
        assert show(s, id_)["latest"] == 2 and days(s)["offer"]["answered"] is False


# -- undo ----------------------------------------------------------------------------------------


def test_an_undo_takes_the_lines_out_again_and_offers_them_again(s, logs):
    done = carry(s)
    back = undo(s, done["undo"])
    assert (back["removed"], back["stay"], back["undone"]) == (2, 0, "docs.daily_carry")
    assert show(s, logs[1])["text"] == TODAY
    assert days(s)["offer"]["answered"] is False
    assert "once" in refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND").hint
    assert carry(s)["carried"] == 2


def test_two_carry_overs_are_taken_back_one_after_the_other(s, logs):
    """And a carry-over is still the newest change of the log once its undo's text is there."""
    first, second = carry(s, lines=[4]), carry(s, lines=[6])
    assert undo(s, second["undo"])["removed"] == 1
    assert undo(s, first["undo"])["removed"] == 1
    assert show(s, logs[1])["text"] == TODAY


def test_an_undo_takes_the_run_id_as_it_is_typed(s, logs):
    assert undo(s, f" {carry(s)['undo'].lower()} ")["removed"] == 2


class Starter(Handler):
    """Carries the lines over as a part of its own work."""

    name = "starter.go"
    module = "starter"
    params_cls = Params
    safety_tier = "S1"

    def on_handle(self, request):
        return Outcome(report=self.context.dispatch("docs.daily_carry").report)


def test_a_carry_over_that_another_operation_made_offers_no_undo_of_its_own(on):
    """`docs.undo` would take back a part of that one's work."""
    starter = ModuleSpec("starter", ModuleConfig, (Starter,))
    with inline_session(modules=(*MODULES, starter)) as s:
        on(FRIDAY)
        ok(s.dispatch("docs.save", doc=daily(s)["id"], text=OLD))
        on(MONDAY)
        daily(s)
        done = ok(s.dispatch("starter.go"))
        assert done["carried"] == 2 and "undo" not in done


def test_a_log_that_lines_were_carried_into_is_deleted_for_good_with_what_is_kept_of_them(
    s, on, logs
):
    carry(s)
    ok(s.dispatch("docs.delete", doc=logs[1]))
    on(MONDAY + timedelta(days=40))
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert rows("SELECT * FROM carried") == []


def test_an_undo_keeps_what_was_typed_and_ticked_since(s, logs):
    done = carry(s)
    typed = CARRIED.replace("Log\n", "Log\n\n10:20 Typed\n").replace("[ ] Ask", "[x] Ask")
    draft(s, logs[1], typed, base=done["edit"])
    back = undo(s, done["undo"])
    assert (back["removed"], back["stay"]) == (1, 1) and "1 of the lines stays" in back["note"]
    assert show(s, logs[1])["text"] == (
        "## Plan\n\n- [x] Ask Ana for the key\n\n## Log\n\n10:20 Typed\n\n## Open questions\n"
    )


def test_an_undo_takes_out_a_line_that_only_a_rename_changed(s, logs):
    friday, monday = logs
    doc = new(s, "Orders")
    ok(s.dispatch("docs.save", doc=friday, text="- [ ] Load [[Orders]]\n- [ ] Ask Ana\n"))
    done, base = carry(s), show(s, monday)["edit"]
    ok(s.dispatch("docs.rename", doc=doc, to="Sales"))
    assert "- [ ] Load [[Sales]]\n" in show(s, monday)["text"]
    back = undo(s, done["undo"])
    assert (back["removed"], back["stay"]) == (2, 0) and "note" not in back
    assert show(s, monday)["text"] == TODAY
    # and of a text that was typed before both: it has neither the new title nor is it without them
    typed = TODAY.replace("## Log\n", "- [ ] Load [[Orders]]\n- [ ] Ask Ana\n\n## Log\n\ntyped\n")
    sent = draft(s, monday, typed, base=base)
    assert sent["text"] == TODAY.replace("## Log\n", "## Log\n\ntyped\n")


def test_an_undo_never_takes_a_line_that_was_typed_or_ticked_by_hand(s, logs):
    done = carry(s, lines=[6])
    line = "- [ ] Ask Ana for the key\n"
    by_hand = CARRIED.replace(TWO, line.replace("[ ]", "[x]") + line)
    draft(s, logs[1], by_hand, base=done["edit"])
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert show(s, logs[1])["text"] == by_hand


def test_an_undo_of_lines_that_are_gone_changes_nothing(s, logs):
    done = carry(s)
    ok(s.dispatch("docs.save", doc=logs[1], text="Mine\n"))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert show(s, logs[1])["text"] == "Mine\n"
    ok(s.dispatch("docs.delete", doc=logs[1]))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "DOCUMENT_TRASHED")


def test_what_can_be_undone_is_told_until_it_is_or_its_hour_is_over(s, on, logs):
    def undoable() -> list[tuple[str, str, str]]:
        said = ok(s.dispatch("docs.undoable"))["changes"]
        return [(one["run_id"], one["operation"], one["artifact"]) for one in said]

    first = carry(s, lines=[4])["undo"]
    assert undoable() == [(first, "docs.daily_carry", logs[1])]
    undo(s, first)
    assert undoable() == []  # neither it nor its undo
    again = carry(s, lines=[4])["undo"]
    assert [run for run, *_ in undoable()] == [again]
    on(MONDAY, time(13, 0, 1))
    assert undoable() == []


def test_an_undo_is_for_an_hour_and_what_it_needs_goes_after_a_day(s, on, logs):
    done = carry(s, lines=[4])
    on(MONDAY, time(13, 0, 1))
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")
    refused(s.dispatch("docs.undo", run_id="nothing"), "CHANGE_NOT_FOUND")
    on(MONDAY + timedelta(days=1), time(12, 0, 1))
    daily(s)
    carry(s)
    kept = [run for (run,) in rows("SELECT run_id FROM carried")]
    assert len(kept) == 1 and done["undo"] not in kept


def test_neither_a_run_nor_what_undo_keeps_has_a_word_of_the_lines(s, logs):
    undo(s, carry(s)["undo"])
    carry(s, lines=[4])
    for sql, module in (("SELECT * FROM carried", "docs"), ("SELECT * FROM runs", "runs")):
        held = str(rows(sql, module=module))
        assert held != "[]" and "replication" not in held and "Ana" not in held


# -- while somebody types ------------------------------------------------------------------------


def test_a_text_typed_before_the_lines_came_gets_them_too(s, logs):
    """A page sent one text, and types on while the lines are carried over."""
    _, monday = logs
    page = {"writer": "page", "base": 1}
    draft(s, monday, "## Plan\n\n## Log\n\nOne\n", number=1, **page)
    carry(s)
    assert show(s, monday)["text"] == f"## Plan\n\n{TWO}\n## Log\n\nOne\n"
    sent = draft(s, monday, "## Plan\n\n## Log\n\nOne two\n", number=2, **page)
    merged = f"## Plan\n\n{TWO}\n## Log\n\nOne two\n"
    assert sent["kept"] and sent["text"] == merged == show(s, monday)["text"]
    assert sent["renamed"] is False
    # a line that the page takes away after it has seen it stays away
    draft(s, monday, "## Plan\n\nMine\n", number=3, writer="page", base=sent["edit"])
    assert show(s, monday)["text"] == "## Plan\n\nMine\n"
    not_kept(s.dispatch("docs.draft", id=monday, text="late", number=2, **page))


def test_a_text_typed_before_an_undo_loses_the_lines_too(s, logs):
    _, monday = logs
    done = carry(s)
    undo(s, done["undo"])
    # from between the two
    typed = CARRIED.replace("Log\n", "Log\n\nTyped\n")
    sent = draft(s, monday, typed, base=done["edit"])
    assert sent["text"] == TODAY.replace("Log\n", "Log\n\nTyped\n")
    # and from before both
    with DocsCatalog(catalog_file()) as catalog:
        catalog.written(monday, sent["edit"] - 1, None, None)  # as if it was not sent
    whole = draft(s, monday, "Nothing to it", base=1)
    assert "text" not in whole and show(s, monday)["text"] == "Nothing to it"


def test_a_rename_and_a_carry_over_are_both_done_to_a_text_typed_before_them(s, logs):
    _, monday = logs
    doc = new(s, "Orders")
    ok(s.dispatch("docs.save", doc=monday, text="## Plan\n\n## Log\n\n[[Orders]]\n"))
    base = show(s, monday)["edit"]
    carry(s, lines=[6])
    ok(s.dispatch("docs.rename", doc=doc, to="Sales"))
    typed = "## Plan\n\n## Log\n\n[[Orders]] typed\n"
    sent = draft(s, monday, typed, base=base)
    after = "## Plan\n\n- [ ] Ask Ana for the key\n\n## Log\n\n[[Sales]] typed\n"
    assert sent["text"] == after and sent["renamed"] is False


def test_a_rename_of_what_a_carried_line_names_reaches_a_text_typed_before_both(s, logs):
    """In the order they were made: the line comes with its old title, and is renamed then."""
    friday, monday = logs
    new(s, "Orders")
    ok(s.dispatch("docs.save", doc=friday, text="- [ ] Load [[Orders]]\n"))
    base = show(s, monday)["edit"]
    carry(s)
    ok(s.dispatch("docs.rename", doc="Orders", to="Sales"))
    sent = draft(s, monday, TODAY + "typed\n", base=base)
    assert sent["text"] == TODAY.replace("\n## Log", "\n- [ ] Load [[Sales]]\n\n## Log") + "typed\n"


def test_lines_that_came_and_went_again_are_nothing_to_a_text_typed_before_both(s, logs):
    """Also when one that says the same was typed there: it is the writer's own."""
    base = show(s, logs[1])["edit"]
    undo(s, carry(s)["undo"])
    typed = TODAY.replace("## Log", "- [ ] Ask Ana for the key\n\n## Log")
    assert draft(s, logs[1], typed, base=base).get("text") is None
    assert show(s, logs[1])["text"] == typed


def test_a_strangers_text_is_still_refused(s, logs):
    """Somebody else wrote, and the lines came: the text that saw neither is no plain replay."""
    _, monday = logs
    draft(s, monday, "Theirs\n", base=1)
    carry(s)
    stale = s.dispatch("docs.draft", id=monday, text="Mine\n", base=1)
    assert "text" not in dict(stale.report)
    refused(stale, "DRAFT_STALE")


WRITER = """
import json, sys
from datetime import UTC, datetime

from toft.testing import inline_session
from toft_docs import clock

id_, rounds = sys.argv[1], int(sys.argv[2])
codes, text, edit = [], None, 0
with inline_session() as s:
    shown = s.dispatch("docs.show", doc=id_).report
    text, edit = shown["text"], shown["edit"]
    for n in range(rounds):  # a page that types on, and takes the text an answer has
        text += f"typed {n}\\n"
        sent = s.dispatch("docs.draft", id=id_, text=text, base=edit, writer="page", number=n)
        codes += [e.code for e in (*sent.errors, *sent.warnings)]
        if sent.ok:
            edit, text = sent.report["edit"], sent.report.get("text", text)
print(json.dumps(codes))
"""


def test_a_page_types_on_in_another_process_while_lines_come_and_go(s, logs):
    _, monday = logs
    rounds, env = 60, {**os.environ, "TOFT_HOME": str(toft_home())}
    page = subprocess.Popen(
        [sys.executable, "-c", WRITER, monday, str(rounds)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
    )  # fmt: skip
    turns = 0
    try:
        while page.poll() is None:
            undo(s, carry(s)["undo"])
            turns += 1
        out, err = page.communicate(timeout=60)
    finally:
        if page.poll() is None:
            page.kill()
            page.communicate()
    assert page.returncode == 0, err
    assert json.loads(out) == [] and turns > 2
    text = show(s, monday)["text"]
    assert [x for x in text.splitlines() if x.startswith("typed")] == [
        f"typed {n}" for n in range(rounds)
    ]
    carry(s)
    assert show(s, monday)["text"].count("- [ ] Ask Ana for the key") == 1


# -- levels ----------------------------------------------------------------------------------------


def test_each_level_carries_over_its_own_lines(s, personal, on):
    on(FRIDAY)
    ok(s.dispatch("docs.save", doc=daily(s)["id"], text="- [ ] ours\n"))
    ok(personal.dispatch("docs.save", doc=daily(personal)["id"], text="- [ ] mine\n"))
    on(MONDAY)
    daily(s)
    daily(personal)
    assert [one["text"] for one in days(s)["offer"]["lines"]] == ["ours"]
    done = carry(personal)
    assert [one["text"] for one in done["lines"]] == ["mine"]
    refused(s.dispatch("docs.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")


def test_an_archived_tenant_offers_nothing_to_change(s, logs):
    done = carry(s, lines=[4])
    tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as archived:
        refused(archived.dispatch("docs.daily_carry"), "TENANT_ARCHIVED")
        refused(archived.dispatch("docs.undo", run_id=done["undo"]), "TENANT_ARCHIVED")
        assert days(archived)["read_only"] is True


def test_the_second_of_two_carry_overs_at_once_carries_over_what_is_left(s, logs, monkeypatch):
    """It read the offer before the other wrote."""
    real, first = carrying.offer_for, []

    def offer_for(catalog, log):
        offer = real(catalog, log)
        if not first:
            first.append(None)
            with ThreadPoolExecutor(1) as other:
                first[0] = other.submit(carry, s, lines=lines).result()
        return offer

    monkeypatch.setattr(carrying, "offer_for", offer_for)
    lines = [4]
    second = carry(s)
    assert (first[0]["carried"], second["carried"]) == (1, 1)
    assert [one["line"] for one in second["lines"]] == [6] and "just now" in second["note"]
    text = show(s, logs[1])["text"]
    assert text.count("- [ ] ") == 2
    assert undo(s, second["undo"])["removed"] == 1
    first.clear()
    lines = [6]
    nothing = carry(s, lines=[6])
    assert first[0]["carried"] == 1 and nothing["carried"] == 0 and nothing["lines"] == []
    assert "undo" not in nothing and "just now" in nothing["note"]
    assert len(rows("SELECT * FROM carried")) == 4  # two carry-overs, one undo, and this one
    assert show(s, logs[1])["text"] == text


def test_no_text_is_read_for_its_lines_while_the_catalog_is_locked(s, logs, monkeypatch):
    """In a long one that takes seconds, in which nobody else could write."""
    monday, read = logs[1], []
    real = checklist._Text.__init__

    def init(self, text):
        read.append(held_catalog() is not None)
        real(self, text)

    monkeypatch.setattr(checklist._Text, "__init__", init)
    base = show(s, monday)["edit"]
    done = carry(s)
    draft(s, monday, TODAY + "typed\n", base=base, writer="page", number=1)
    ok(s.dispatch("docs.save", doc=monday, text=TODAY + "typed on\n", base=base,
                  writer="page", number=2))  # fmt: skip
    base = show(s, monday)["edit"]
    undo(s, done["undo"])
    draft(s, monday, f"{CARRIED}typed on\n", base=base, writer="page", number=3)
    assert show(s, monday)["text"] == TODAY + "typed on\n"
    assert len(read) > 8 and not any(read)


@pytest.mark.parametrize("times", [1, 3, 6])
def test_what_is_written_between_the_look_and_the_lock_is_kept(s, logs, monkeypatch, times):
    """A carry-over and its undo look at the texts before they lock the catalog. Whoever writes
    just then, once or each time they look again, loses nothing."""
    real, monday, typed, left = writing.look_at, logs[1], [], [0]

    def look_at(steps):
        made = real(steps)
        if left[0]:
            left[0] -= 1
            typed.append(f"typed {len(typed)}\n")
            now = show(s, monday)
            with ThreadPoolExecutor(1) as other:  # a call of its own
                draft_it = {"id": monday, "text": now["text"] + typed[-1], "base": now["edit"]}
                ok(other.submit(s.dispatch, "docs.draft", **draft_it).result())
        return made

    monkeypatch.setattr(writing, "look_at", look_at)
    left[0] = times
    did = carry(s)
    first = len(typed)
    assert first and show(s, monday)["text"] == CARRIED + "".join(typed)
    left[0] = times
    undo(s, did["undo"])
    assert len(typed) > first and show(s, monday)["text"] == TODAY + "".join(typed)
