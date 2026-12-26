"""work.add: a task in one line, which says at its end by when, how pressing and what about."""

from __future__ import annotations

import json

import pytest

import toft_work
from toft.testing import inline_session

from .conftest import MAKER, initiative, killed_adding, listed, new, ok, refused, rows, show, start

LINE = "Ask the DBA fri !high #oracle #scn/logs"


def test_a_line_makes_the_task_that_it_says(s):
    made = ok(s.dispatch("work.add", line=LINE))
    assert (made["title"], made["due"], made["priority"]) == ("Ask the DBA", "2026-12-25", "high")
    assert made["tags"] == ["oracle", "scn/logs"]
    task = show(s, made["id"])
    assert (task["title"], task["due"], task["priority"]) == ("Ask the DBA", "2026-12-25", "high")
    assert sorted(task["tags"]) == ["oracle", "scn/logs"]


def test_a_line_that_says_nothing_more_is_the_title_of_an_ordinary_task(s):
    made = ok(s.dispatch("work.add", line="Reply by fri"))
    assert (made["title"], made["due"], made["priority"]) == ("Reply by fri", None, "normal")
    assert made["tags"] == [] and show(s, made["id"])["tags"] == []


def test_words_are_kept_in_the_title_when_one_says_so(s):
    made = ok(s.dispatch("work.add", line="Watch the film fri #oracle", keep=["fri"]))
    assert (made["title"], made["due"], made["tags"]) == ("Watch the film fri", None, ["oracle"])


def test_each_word_that_left_the_title_is_said(s):
    made = ok(s.dispatch("work.add", line="Ask the DBA fri, !Normal #Oracle"))
    assert made["read"] == [
        {"what": "day", "words": "fri", "value": "2026-12-25"},
        {"what": "priority", "words": "!Normal", "value": "normal"},
        {"what": "tag", "words": "#Oracle", "value": "Oracle"},
    ]
    assert ok(s.dispatch("work.add", line="Ask the DBA fri", keep=["fri"]))["read"] == []


def test_a_line_that_was_read_before_midnight_means_the_same_after_it(s, clock):
    line = "Close the books fri"
    clock.set(2026, 12, 24, 23, 59)
    said = ok(s.read("work.read_line", line=line))
    assert (said["due"], said["read_on"]) == ("2026-12-25", "2026-12-24")
    clock.set(2026, 12, 25, 0, 1)
    made = ok(s.dispatch("work.add", line=line, read_on=said["read_on"]))
    assert made["due"] == "2026-12-25"
    assert ok(s.dispatch("work.add", line=line))["due"] == "2027-01-01"  # nobody read it before
    error = refused(s.dispatch("work.add", line=line, read_on="Atreyu"), "INVALID_PARAMS")
    assert "`read_on`" in error.message and "Atreyu" not in error.message


@pytest.mark.parametrize(
    ("line", "more"),
    [("Ask the DBA fri\nabout Atreyu\n\n  \nand the lock", "2 more lines are"),
     ("\n Ask the DBA fri\r\nabout Atreyu", "1 more line is"), ("Ask the DBA fri\n \n", None)],
)  # fmt: skip
def test_lines_after_the_first_are_in_no_task_and_it_says_so(s, line, more):
    result = s.dispatch("work.add", line=line)
    made = ok(result)
    assert (made["title"], made["due"]) == ("Ask the DBA", "2026-12-25")
    assert [w.code for w in result.warnings] == (["LINES_LEFT"] if more else [])
    for warning in result.warnings:
        assert more in warning.message and "Atreyu" not in warning.message + warning.hint
        assert f"toft work update {made['id']} --description" in warning.hint


def test_it_may_be_a_subtask_or_belong_to_an_initiative(s):
    parent, billing = new(s, "Compare the engines"), start(s, "Billing")
    sub = ok(s.dispatch("work.add", line="Time a full load fri", parent=parent))
    assert sub["part_of"] == "Compare the engines"
    of = ok(s.dispatch("work.add", line="Copy the invoices !low", initiative="Billing"))
    assert of["initiative"] == "Billing"
    assert [one["title"] for one in initiative(s, billing)["tasks"]] == ["Copy the invoices"]


def test_undo_takes_it_away_with_its_tags(s):
    made = ok(s.dispatch("work.add", line=LINE))
    ok(s.dispatch("work.undo", run_id=made["undo"]))
    assert listed(s) == []
    assert ok(s.dispatch("artifacts.find", tags=["oracle"]))["artifacts"] == []


def test_one_that_is_killed_halfway_leaves_no_task(s):
    killed_adding("work.add", line=LINE)
    assert listed(s) == []


@pytest.mark.parametrize(
    ("line", "code"),
    [("", "INVALID_PARAMS"), ("a" * 201 + " fri", "INVALID_PARAMS"),
     ("  \n", "INVALID_PARAMS"), ("personal:Reply fri", "PERSONAL_READ_ONLY"),
     ("password=hunter2-hunter2 fri", "SECRET_IN_TEXT")],
)  # fmt: skip
def test_a_title_that_can_t_be_one_is_refused_as_ever(s, line, code):
    error = refused(s.dispatch("work.add", line=line), code)
    assert "hunter2" not in error.message
    assert listed(s) == []


def test_a_refusal_says_the_name_of_the_operation_that_was_called(s):
    error = refused(s.dispatch("work.add", line="personal:Reply fri"), "PERSONAL_READ_ONLY")
    assert "work.add" in error.message


def test_run_history_keeps_no_word_of_the_line(s):
    ok(s.dispatch("work.add", line="Call Atreyu Friday 1 Jan #Falkor", keep=["Friday 1 Jan"]))
    ok(s.dispatch("work.add", line="Call Bastian fri"))
    kept = str(rows("SELECT * FROM runs WHERE operation LIKE 'work.%'", module="runs"))
    assert "work.add" in kept and "2026-12-25" in kept
    for word in ("Atreyu", "Friday", "Falkor", "Bastian"):
        assert word not in kept, word


def test_the_help_shows_a_line_that_each_shell_takes(cli, capsys):
    """cmd.exe takes no single quotes, and a bash that one types into reads a ! itself."""
    with pytest.raises(SystemExit):
        cli("work", "add", "--help")
    said = " ".join(capsys.readouterr().out.split())
    assert '"Ask the DBA fri !high #oracle"' in said
    assert "double quotes" in said and "in single quotes there" in said
    code, _, err = cli("work", "add", "'Ask", "the", "DBA", "fri", "!high", "#oracle'")
    assert code == 2 and 'double quotes: toft work add "LINE"' in " ".join(err.split())


def test_a_person_adds_one_from_the_command_line(cli):
    code, out, err = cli("work", "add", LINE)
    assert code == 0, err
    assert "2026-12-25" in out and "Ask the DBA" in out
    code, out, err = cli("--json", "work", "add", "Watch the film fri", "--keep", "fri")
    assert code == 0, err
    assert json.loads(out)["report"]["title"] == "Watch the film fri"


@pytest.mark.parametrize("line", ["x " * 300, "password=hunter2-hunter2"])
def test_a_refusal_names_no_param_that_the_call_does_not_have(s, line):
    """Its title is of the line: a form of this call has no field `title` to say it at."""
    (error,) = s.dispatch("work.add", line=line).errors
    assert error.param is None


def test_a_task_may_wait_in_the_inbox_with_what_else_was_said(s):
    line = {"line": LINE, "description": "She has\nthe key", "unsorted": True}
    with inline_session(modules=(toft_work.MODULE, MAKER)) as maker:
        made = ok(maker.dispatch("maker.call", op="work.add", args=line))
    shown = ok(s.dispatch("work.show", task=made["id"]))
    assert (shown["description"], shown["due"]) == ("She has\nthe key", "2026-12-25")
    waiting = ok(s.dispatch("artifacts.find", unsorted=True))["artifacts"]
    assert [one["id"] for one in waiting] == [made["id"]]
    error = refused(s.dispatch("work.add", line="x", description="password=Hunter2-Zx91!"),
                    "SECRET_IN_TEXT")  # fmt: skip
    assert error.param == "description" and "Hunter2" not in error.message


def test_tags_may_be_given_beside_those_of_the_line(s):
    made = ok(s.dispatch("work.add", line="Ask the DBA #oracle", tags=["Oracle", "people"]))
    assert made["tags"] == ["Oracle", "people"]
    refused(s.dispatch("work.add", line="x", tags=[" "]), "INVALID_PARAMS")
