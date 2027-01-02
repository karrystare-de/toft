"""The parcel commands as a person types them: the password typed hidden, `--json`, names that
complete, the last run, and what each says."""

from __future__ import annotations

import builtins
import getpass
import json
from pathlib import Path

import pytest

from .conftest import PASSWORD, TenantCli


@pytest.fixture
def typed(monkeypatch):
    """`typed(*answers)`: what the person types at each hidden prompt; the prompts shown."""
    shown: list[str] = []
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail(f"asked in the clear: {p}"))

    def answer(*answers: str) -> list[str]:
        left = list(answers)
        monkeypatch.setattr(getpass, "getpass", lambda p="": shown.append(p) or left.pop(0))
        return shown

    return answer


def report(cli: TenantCli, *argv: str, **more) -> dict:
    code, out, err = cli(*argv, "--json", **more)
    assert code == 0, out + err
    return json.loads(out)["report"]


@pytest.fixture
def doc(cli) -> str:
    return report(cli, "docs", "new", "Kafka naming", "--text", "x")["id"]


def sent(cli: TenantCli, out: Path, *more: str) -> str:
    """The file of the document's parcel."""
    words = ("parcel", "export", "Kafka naming", "--for-whom", "me", "--to", str(out))
    return report(cli, *words, *more)["file"]


def test_the_password_is_asked_hidden_and_twice_and_may_be_left_out(cli, doc, out, typed):
    words = ("parcel", "export", "Kafka naming", "--for-whom", "me", "--to", str(out))
    shown = typed(PASSWORD, PASSWORD, "")
    code, said, err = cli(*words, tty=True)
    assert code == 0 and PASSWORD not in said + err, said + err
    assert "without it nobody opens the parcel again" in shown[0]
    assert shown[1] == "password (again): " and len(shown) == 2
    assert cli(*words, tty=True)[0] == 0  # Enter: none
    assert sorted(one.suffix for one in out.iterdir()) == [".toft", ".zip"]


def test_a_dry_run_asks_for_none_and_off_a_terminal_nothing_is_asked(cli, doc, out, typed):
    shown = typed()
    words = ("parcel", "export", doc, "--for-whom", "me", "--to", str(out))
    assert cli(*words, "--dry-run", tty=True)[0] == 0 and list(out.iterdir()) == []
    assert cli(*words)[0] == 0
    assert shown == []


def test_a_parcel_with_a_password_asks_for_it_once_and_one_without_never(cli, doc, out, typed):
    sealed, plain = sent(cli, out, "--password", PASSWORD), sent(cli, out)
    shown = typed(PASSWORD)
    code, said, err = cli("parcel", "look", sealed, tty=True)
    assert code == 0 and "Kafka naming" in said and "has a password" in err, said + err
    assert len(shown) == 1 and PASSWORD not in said + err
    assert cli("parcel", "look", plain, tty=True)[0] == 0 and len(shown) == 1


def test_off_a_terminal_a_missing_password_says_how_to_give_it(cli, doc, out):
    path = sent(cli, out, "--password", PASSWORD)
    for operation in ("look", "take"):
        code, _, err = cli("parcel", operation, path)
        assert code == 2 and "PARCEL_PASSWORD_NEEDED" in err and "--password -" in err


def test_a_take_and_its_undo_as_a_person_types_them(cli, doc, out):
    path = sent(cli, out)
    assert report(cli, "parcel", "take", path)["here"] == 1
    assert cli("docs", "delete", doc)[0] == 0
    code, said, _ = cli("parcel", "take", path)
    assert code == 0 and "Kafka naming" in said and "back" in said
    code, said, err = cli("parcel", "undo", "@last-run")
    assert code == 0 and "Kafka naming" in said, said + err
    (gone,) = report(cli, "docs", "list", "--status", "trashed")["documents"]
    assert gone["id"] == doc


def test_the_last_thing_that_was_made_goes_as_last(cli, doc, out):
    words = ("parcel", "export", "@last", "--for-whom", "me", "--to", str(out))
    path = report(cli, *words)["file"]
    (one,) = report(cli, "parcel", "look", path)["things"]
    assert one["id"] == doc


def test_what_can_be_undone_is_completed_and_so_is_what_can_go(cli, doc, out):
    path = sent(cli, out)
    cli("docs", "delete", doc)
    run = report(cli, "parcel", "take", path)["undo"]
    assert run in cli("_complete", "parcel", "undo", "")[1].split()
    assert "Kafka naming" in cli("_complete", "parcel", "export", "Kaf")[1]
    assert "someone" in cli("_complete", "parcel", "export", "x", "--for-whom", "")[1]


def test_a_taken_name_says_what_to_type_and_that_works(cli, doc, out):
    path = sent(cli, out)
    cli("docs", "delete", doc)
    report(cli, "docs", "new", "Kafka naming", "--text", "mine")
    code, _, err = cli("parcel", "take", path)
    assert code != 0 and "PARCEL_NAME_TAKEN" in err and f'--names {doc}="NEW NAME"' in err
    code, said, err = cli("parcel", "take", path, "--names", f"{doc}=Kafka names")
    assert code == 0, said + err
    assert report(cli, "docs", "show", "Kafka names")["id"] == doc


def test_each_command_has_its_help_and_a_close_word_is_named(cli, capsys):
    def help_of(*argv: str) -> str:
        with pytest.raises(SystemExit) as done:
            cli("parcel", *argv, "--help")
        assert done.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    every = help_of()
    for operation in ("plan", "export", "look", "take", "undo", "doctor"):
        assert operation in every
    assert "undoable" not in every and "modules only" not in every
    assert "toft keeps it nowhere" in help_of("export")
    code, _, err = cli("parcel", "exprot")
    assert code == 2 and "Did you mean `export`?" in err, err


def test_one_of_another_tenant_is_warned_of_in_the_terminal_and_in_json(cli, doc, out):
    """`PARCEL_FROM_ANOTHER_TENANT` goes to the person and to a script, and the take goes on."""
    path = sent(cli, out, "--password", PASSWORD)
    words = ("--tenant", "personal", "parcel", "take", path, "--password", PASSWORD)
    code, said, err = cli(*words, "--dry-run")
    assert code == 0 and "the parcel was made in the tenant acme" in err, said + err
    code, said, err = cli(*words, "--json")
    answer = json.loads(said)
    (told,) = answer["warnings"]
    assert code == 0 and told["code"] == "PARCEL_FROM_ANOTHER_TENANT", said + err
    assert f"toft --tenant personal parcel undo {answer['report']['undo']}." in told["hint"]
