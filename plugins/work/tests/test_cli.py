"""`toft work ...` as a person types it."""

from __future__ import annotations

import json

import pytest

from toft.testing import answer_prompts

from .conftest import new, ok, show


def test_a_missing_title_is_asked_for_in_a_terminal(cli, monkeypatch):
    asked = answer_prompts(monkeypatch, "Reply to the DBA team")
    code, out, err = cli("work", "create", tty=True)
    assert code == 0, err
    assert len(asked) == 1 and "title" in asked[0]
    code, out, _ = cli("--json", "work", "list")
    assert [one["title"] for one in json.loads(out)["report"]["tasks"]] == ["Reply to the DBA team"]


def test_a_missing_title_is_refused_out_of_a_terminal(cli):
    code, _, err = cli("work", "create")
    assert code != 0 and "TITLE" in err


def test_last_is_the_last_task(cli):
    for argv in (("work", "create", "First"), ("work", "create", "Second", "--due", "today"),
                 ("storage", "create", "erp")):  # fmt: skip
        code, _, err = cli(*argv)  # erp is the last artifact, and no task
        assert code == 0, err
    code, _, err = cli("work", "set-status", "in_progress", "@last")
    assert code == 0, err
    code, out, _ = cli("--json", "work", "show", "@last")
    assert code == 0 and json.loads(out)["report"]["title"] == "Second"
    assert json.loads(out)["report"]["status"] == "in_progress"


def test_a_task_waits_from_the_command_line_and_is_told_how_to_say_for_what(cli):
    cli("work", "create", "Reply")
    code, out, _ = cli("work", "set-status", "waiting", "Reply")
    assert code == 0 and "--waiting-for" in out
    code, out, err = cli("work", "update", "Reply", "--waiting-for", "the DBA team")
    assert code == 0, err
    code, out, _ = cli("work", "list", "--status", "waiting")
    assert "the DBA team" in out


def test_a_wrong_status_is_answered_with_the_closest(cli):
    cli("work", "create", "x")
    code, _, err = cli("work", "set-status", "dne", "x")
    assert code != 0 and "Did you mean `done`?" in err


def test_the_titles_complete(cli):
    cli("work", "create", "Reply to the DBA team")
    cli("work", "create", "Old one")
    cli("work", "set-status", "done", "Old one")
    _, out, _ = cli("_complete", "--tenant", "acme", "work", "set-status", "done", "Re")
    assert out.split("\n")[0] == "Reply to the DBA team" and "Old" not in out
    _, out, _ = cli("_complete", "--tenant", "acme", "work", "set-status", "wai")
    assert out.strip() == "waiting"


def helped(cli, capsys, *argv) -> str:
    with pytest.raises(SystemExit) as left:
        cli(*argv)
    assert left.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_the_help_says_what_each_command_is_for(cli, capsys):
    out = helped(cli, capsys, "work", "--help")
    for command in ("create", "list", "show", "update", "set-status", "undo", "doctor"):
        assert command in out
    assert "names" not in out
    out = helped(cli, capsys, "work", "create", "--help")
    assert "tomorrow" in out and "FREQ=WEEKLY" in out


def test_last_among_several_tasks(s):
    first, second = new(s, "a"), new(s, "b")
    assert ok(s.dispatch("work.set_status", status="done", tasks=[first, "@last"]))["changed"] == 2
    assert show(s, second)["status"] == "done"


def test_last_is_filled_in_for_a_call_that_is_made_again(s):
    run = s.dispatch("work.set_status", status="done", tasks=[new(s, "First")]).run_id
    second = new(s, "Second")
    again = ok(s.dispatch("runs.rerun", run_id=run, params={"tasks": ["@last"]}))
    assert again["changed"] == 1 and show(s, second)["status"] == "done"
