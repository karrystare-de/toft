"""`toft work ...` as a person types it."""

from __future__ import annotations

import json
import unicodedata

import pytest

import toft_work
from toft.testing import answer_prompts

from .conftest import initiatives, new, ok, show, start


def test_a_missing_title_is_asked_for_in_a_terminal(cli, monkeypatch):
    asked = answer_prompts(monkeypatch, "Reply to the DBA team")
    code, out, err = cli("work", "create", tty=True)
    assert code == 0, err
    assert len(asked) == 1 and "title" in asked[0]
    code, out, _ = cli("--json", "work", "list")
    assert [one["title"] for one in json.loads(out)["report"]["tasks"]] == ["Reply to the DBA team"]


def test_undo_asks_for_a_change_by_what_it_did_and_to_what(cli, monkeypatch):
    cli("work", "create", "Reply to Ana")
    answer_prompts(monkeypatch, "1")
    code, out, err = cli("work", "undo", tty=True)
    assert code == 0, err
    assert "(work.create: Reply to Ana)" in out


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


def test_an_initiative_from_the_command_line(cli, monkeypatch):
    asked = answer_prompts(monkeypatch, "Migrate billing", "All of it")
    code, _, err = cli("work", "initiative-create", tty=True)
    assert code == 0, err
    assert ["name" in asked[0], "goal" in asked[1]] == [True, True]
    code, _, err = cli("work", "create", "Load erp", "--initiative", "migrate billing")
    assert code == 0, err
    # @last is the last of what the field takes: an initiative here, a task there
    code, out, _ = cli("--json", "work", "initiative-show", "@last")
    assert code == 0 and json.loads(out)["report"]["name"] == "Migrate billing"
    code, _, err = cli("work", "initiative-set-status", "paused", "@last")
    assert code == 0, err
    code, out, _ = cli("--json", "work", "show", "@last")
    assert code == 0 and json.loads(out)["report"]["title"] == "Load erp"
    code, _, err = cli("work", "initiative-link", "@last", "@last", "--dry-run")
    code, out, _ = cli("--json", "work", "initiatives", "--status", "paused")
    (line,) = json.loads(out)["report"]["initiatives"]
    assert (line["goal"], line["next"], line["tasks_open"]) == ("All of it", "Load erp", 1)
    code, out, _ = cli("work", "initiatives")
    assert code == 0 and "Migrate billing" in out and "paused" in out
    code, out, _ = cli("work", "initiative-show", "Migrate billing")
    assert code == 0 and "Load erp" in out


def test_a_missing_name_or_goal_is_refused_out_of_a_terminal(cli):
    for argv, missing in ((("--goal", "x"), "NAME"), (("x",), "--goal")):
        code, _, err = cli("work", "initiative-create", *argv)
        assert code != 0 and missing in err


def test_the_names_of_initiatives_complete(cli):
    cli("work", "initiative-create", "Migrate billing", "--goal", "x")
    cli("work", "create", "Migrate a table")
    for argv in ("initiative-show", "initiative-set-status done", "list --initiative",
                 "create x --initiative"):  # fmt: skip
        _, out, _ = cli("_complete", "--tenant", "acme", "work", *argv.split(), "Mi")
        assert out.split("\n")[0] == "Migrate billing" and "table" not in out


def test_a_name_is_found_however_its_letters_are_written(s):
    """macOS gives a letter and its accent apart, and Vietnamese has two on one letter."""
    name = "Chuyển hoá đơn"
    start(s, name)
    start(s, "Another")
    apart = unicodedata.normalize("NFD", name)
    assert apart != name
    for part in (apart, unicodedata.normalize("NFD", "HOÁ"), "hoá"):
        assert [one["name"] for one in initiatives(s, name=part)] == [name]
    for typed in (unicodedata.normalize("NFD", "chuyể"), "chuyen", "don hoa"):
        said = ok(s.read("work.initiative_names", typed=typed))
        assert [one["name"] for one in said["initiatives"]] == [name]


@pytest.mark.parametrize("handler", [one for one in toft_work.MODULE.handlers if not one.hidden],
                         ids=lambda one: one.name)  # fmt: skip
def test_the_help_is_a_whole_sentence(handler):
    """A command's help is the first line of what its operation says of itself."""
    first = handler.__doc__.strip().partition("\n")[0]
    assert first.endswith("."), first


def helped(cli, capsys, *argv) -> str:
    with pytest.raises(SystemExit) as left:
        cli(*argv)
    assert left.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_the_help_says_what_each_command_is_for(cli, capsys):
    out = helped(cli, capsys, "work", "--help")
    for command in ("add", "create", "list", "show", "update", "set-status", "undo", "doctor"):
        assert command in out
    for command in ("initiatives", "initiative-create", "initiative-link", "initiative-unlink"):
        assert command in out
    assert (
        "read-line" not in out
        and "names" not in out
        and "initiative-things" not in out
        and "initiatives-of" not in out
    )
    out = helped(cli, capsys, "work", "create", "--help")
    assert "tomorrow" in out and "FREQ=WEEKLY" in out
    assert '"Ask the DBA fri !high #oracle"' in helped(cli, capsys, "work", "add", "--help")


def test_last_among_several_tasks(s):
    first, second = new(s, "a"), new(s, "b")
    assert ok(s.dispatch("work.set_status", status="done", tasks=[first, "@last"]))["changed"] == 2
    assert show(s, second)["status"] == "done"


def test_last_is_filled_in_for_a_call_that_is_made_again(s):
    run = s.dispatch("work.set_status", status="done", tasks=[new(s, "First")]).run_id
    second = new(s, "Second")
    again = ok(s.dispatch("runs.rerun", run_id=run, params={"tasks": ["@last"]}))
    assert again["changed"] == 1 and show(s, second)["status"] == "done"
