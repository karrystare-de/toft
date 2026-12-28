"""`toft schedule ...` as a person types it."""

from __future__ import annotations

import json

import pytest

import toft_schedule
from toft.testing import answer_prompts

MEETING = ("schedule", "create", "Grants review", "--day", "24 Dec", "--at", "14:30")


def report(cli, *argv) -> dict:
    code, out, err = cli("--json", *argv)
    assert code == 0, err
    return json.loads(out)["report"]


def test_what_is_missing_is_asked_for_in_a_terminal(cli, monkeypatch):
    asked = answer_prompts(monkeypatch, "Grants review", "24 Dec")
    code, _, err = cli("schedule", "create", "--at", "14:30", tty=True)
    assert code == 0, err
    assert ["title" in asked[0], "day" in asked[1], len(asked)] == [True, True, 2]
    assert report(cli, "schedule", "list")["entries"][0]["title"] == "Grants review"


def test_what_is_missing_is_refused_out_of_a_terminal(cli):
    code, _, err = cli("schedule", "create", "Review")
    assert code != 0 and "--day" in err


def test_one_day_and_every_one(cli):
    assert cli(*MEETING, "--repeat", "weekly")[0] == 0
    code, _, err = cli("schedule", "update", "@last", "--at", "15:00")
    assert code != 0 and "--on 2026-12-24" in err and "--every" in err
    assert cli("schedule", "update", "@last", "--at", "15:00", "--on", "2026-12-24")[0] == 0
    assert cli("schedule", "remove", "grants review", "--on", "31 Dec")[0] == 0
    entries = report(cli, "schedule", "list", "2026-12-21..2027-01-10")["entries"]
    assert [(one["day"], one["at"]) for one in entries] == [
        ("2026-12-24", "15:00"), ("2027-01-07", "14:30"),
    ]  # fmt: skip
    code, _, err = cli("schedule", "update", "@last", "--on", "31 Dec", "--at", "9")
    argv = err.split("toft ")[-1].split()  # what the hint says does it
    assert code != 0 and argv[:4] == ["--tenant", "acme", "schedule", "put-back"]
    assert cli(*argv)[0] == 0
    assert len(report(cli, "schedule", "list", "2026-12-21..2027-01-10")["entries"]) == 3


def test_a_change_is_undone_by_the_run_it_names(cli):
    made = report(cli, *MEETING)
    assert cli("schedule", "undo", made["undo"])[0] == 0
    assert report(cli, "schedule", "list")["entries"] == []


def test_the_titles_complete(cli):
    cli(*MEETING)
    _, out, _ = cli("_complete", "--tenant", "acme", "schedule", "show", "Gra")
    assert out.strip() == "Grants review"


@pytest.mark.parametrize("handler", [one for one in toft_schedule.MODULE.handlers
                                     if not one.hidden], ids=lambda one: one.name)  # fmt: skip
def test_the_help_is_a_whole_sentence(handler):
    first = handler.__doc__.strip().partition("\n")[0]
    assert first.endswith("."), first
