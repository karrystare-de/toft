"""`toft today`, the day in a terminal."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from toft.testing import answer_prompts

from .conftest import Clock, damage


def run(cli: Any, *argv: str) -> str:
    code, out, err = cli(*argv)
    assert code == 0, (argv, err)
    return out


def test_today_prints_the_same_as_the_page(cli, clock: Clock):
    run(cli, "work", "add", "Call Anna today")
    run(cli, "work", "create", "Load the orders", "--due", "18 Dec")
    run(cli, "work", "create", "Get the grant", "--due", "today")
    run(cli, "work", "set-status", "waiting", "Get the grant", "--waiting-for", "the DBA team")
    run(cli, "docs", "daily")
    text = "## Plan\n\n- [ ] [[Call Anna]] first\n\n## Log\n\n- 08:40 Restarted the slot\n"
    run(cli, "docs", "save", "Daily log 2026-12-21", "--text", text)
    run(cli, "capture", "Ask Bo about the lock")
    call = "https://meet.example.com/dba?pwd=mAdeUp1"
    about = ("--description", call)
    run(cli, "schedule", "create", "DBA review", "--day", "today", "--at", "10:00", *about)
    assert cli("docs", "archive", "no such document")[0] == 3
    out = run(cli, "today")
    for said in (
        "day: 2026-12-21", "10:00-11:00", "next", f"DBA review: {call}",
        "Load the orders", "2026-12-18", "Chase: the DBA team",
        "Call Anna first", "08:40  Restarted the slot", "docs.archive", "Ask Bo about the lock",
        "Nothing runs now", "no backup",
    ):  # fmt: skip
        assert said in out, said
    assert "{" not in out  # never a raw dict
    result = json.loads(run(cli, "today", "--json"))
    assert (result["operation"], result["status"]) == ("day.show", "success")
    assert [one["title"] for one in result["report"]["tasks"]["due"]] == [
        "Load the orders", "Call Anna", "Get the grant",
    ]  # fmt: skip
    assert result["report"]["failures"]["runs"][0]["operation"] == "docs.archive"


def test_a_part_that_is_not_known_ends_it_with_an_error_and_is_never_empty(cli, breaks):
    breaks("toft_work.listing.List")
    code, out, err = cli("today")
    assert code == 5 and "not_known: tasks" in out.replace("not known", "not_known")
    assert "tasks not known: it can't be read" in err and "hint: Mend it" in err
    assert "Nothing is due" not in out


def test_a_part_of_which_some_is_left_out_ends_it_so_too(cli):
    run(cli, "--tenant", "personal", "work", "create", "Pay the rent", "--due", "today")
    damage("work", "personal")
    for argv in (("today", "tasks"), ("today", "tasks", "--json"), ("today",)):
        code, out, err = cli(*argv)
        assert code == 5 and "Nothing is due" not in out, argv
        assert "personal's tasks are left out" in out + err, argv


def test_only_the_parts_that_were_asked_for(cli):
    out = run(cli, "today", "tasks", "failures")
    assert "tasks:" in out and "failures:" in out and "inbox" not in out


def test_a_line_is_ticked_by_what_the_day_lists_and_its_words_are_said(cli):
    run(cli, "work", "create", "Load the ledger")
    run(cli, "docs", "daily")
    text = "## Plan\n\n- [ ] [[Load the ledger]] before ten\n"
    run(cli, "docs", "save", "Daily log 2026-12-21", "--text", text)
    out = run(cli, "today", "log")
    (asks,) = re.findall(r"toft (?:--tenant acme )?(day tick \d+ [0-9a-f]{6})\b", out)
    out = run(cli, *asks.split())
    assert "Load the ledger before ten" in out and "title: Load the ledger" in out
    assert "undo: " in out


def test_one_that_ran_well_since_is_left_out_as_on_the_page(cli):
    for scope in ("depot", "elsewhere"):
        assert cli("storage", "show", scope)[0] == 3
    run(cli, "storage", "create", "depot")
    run(cli, "storage", "show", "depot")
    out = run(cli, "today", "failures")
    assert "no scope 'elsewhere'" in out and "no scope 'depot'" not in out
    assert "mended: 1" in out and "1 failed and ran well since: toft " in out
    said = json.loads(run(cli, "today", "--json"))["report"]["failures"]
    assert (len(said["runs"]), said["total"], said["mended"]) == (1, 1, 1)
    out = run(cli, "today", "failures", "--wide")
    assert "mended_runs:" in out and "no scope 'depot'" in out


def test_what_was_seen_is_said_by_id_and_taken_back(cli):
    assert cli("docs", "archive", "no such document")[0] == 3
    report = json.loads(run(cli, "today", "--json"))["report"]
    run_id = report["failures"]["runs"][0]["run_id"]
    out = run(cli, "day", "seen", run_id)
    assert "seen: 1" in out and "undo: " in out
    assert "undone: day.seen" in run(cli, "day", "undo", "@last-run")


def test_a_seen_asks_with_the_failures_that_show_and_what_each_is(cli, monkeypatch):
    assert cli("docs", "archive", "no such document")[0] == 3
    run(cli, "docs", "new", "Runbook")  # the last run: it went well
    report = json.loads(run(cli, "today", "--json"))["report"]
    run_id = report["failures"]["runs"][0]["run_id"]
    assert cli("_complete", "day", "seen", "")[1].split() == [run_id, "@last-run"]
    asked = answer_prompts(monkeypatch, "1")
    code, out, err = cli("day", "seen", tty=True)
    assert code == 0 and len(asked) == 1, out + err
    assert f"1) {run_id} (docs.archive)" in out and "2)" not in out
    assert "seen: 1" in out


def test_several_are_seen_by_their_numbers_and_with_none_nothing_is_asked(cli, monkeypatch):
    for n in range(3):
        assert cli("docs", "archive", f"no such document {n}")[0] == 3
    asked = answer_prompts(monkeypatch, "1, 3")
    code, out, err = cli("day", "seen", tty=True)
    assert code == 0 and len(asked) == 1, out + err
    assert "seen: 2" in out and "left: 1" in out
    asked = answer_prompts(monkeypatch, "")
    code, out, err = cli("day", "seen", tty=True)
    assert code == 2 and "no run is named" in err and "today failures" in err, out + err
    assert len(asked) == 1 and "Enter for none" not in asked[0]
    answer_prompts(monkeypatch, "1")
    assert cli("day", "seen", tty=True)[0] == 0
    asked = answer_prompts(monkeypatch, "1")
    code, out, err = cli("day", "seen", tty=True)
    assert (code, asked) == (0, []), out + err
    assert "Nothing failed since 20" in out and "undo" not in out
    code, out, err = cli("day", "seen")  # nor is a script told that it did something wrong
    assert code == 0 and "Nothing failed since 20" in out, err


def test_the_help_says_what_it_shows(cli, capsys):
    with pytest.raises(SystemExit):
        cli("today", "--help")
    out = " ".join(capsys.readouterr().out.split())
    assert "tasks that are due, today's log, what runs and what failed" in out
    assert "tasks, log, running" in out


def test_the_week_in_a_terminal(cli, clock: Clock):
    run(cli, "work", "create", "Load the orders", "--due", "18 Dec")
    run(cli, "work", "create", "Get the grant", "--due", "fri")
    run(cli, "work", "add", "Call Anna today")
    run(cli, "work", "set-status", "done", "Call Anna")
    run(cli, "capture", "Ask Bo about the lock")
    run(cli, "docs", "new", "Runbook")
    out = run(cli, "day", "week")
    for said in (
        "week: 2026-W52", "Call Anna", "to_decide: 2", "Load the orders", "2026-12-18",
        "Get the grant", "Ask Bo about the lock", "Runbook", "Nothing failed",
        "toft --tenant acme work set-due",
    ):  # fmt: skip
        assert said in out.replace("to decide", "to_decide"), said
    assert "{" not in out  # never a raw dict
    result = json.loads(run(cli, "day", "week", "last", "--parts", "done", "--json"))
    assert (result["operation"], result["report"]["week"]) == ("day.week", "2026-W51")
    assert result["report"]["done"]["total"] == 0


def test_a_week_that_is_none_says_how_to_name_one(cli):
    code, _, err = cli("day", "week", "someday")
    assert code == 2 and "hint: Give this (default), last, 2026-W51" in err
