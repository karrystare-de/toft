"""The backup commands as a person types them: the passphrase asked hidden, `--json`, names that
complete, and what each says."""

from __future__ import annotations

import builtins
import getpass
import json

import pytest

import toft_echo
from toft.testing import tenant_cli

from .conftest import PASSPHRASE, level, place


@pytest.fixture
def cli(capsys, monkeypatch):
    return tenant_cli(capsys, monkeypatch, toft_echo.MODULE)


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


def create(cli) -> str:
    code, out, _ = cli("backup", "create", "--passphrase", PASSPHRASE, "--json")
    assert code == 0
    return json.loads(out)["report"]["name"]


def test_the_passphrase_is_asked_hidden_and_twice(cli, typed):
    shown = typed(PASSPHRASE, PASSPHRASE)
    code, out, err = cli("backup", "create", tty=True)
    assert code == 0 and PASSPHRASE not in out + err
    assert len(shown) == 2 and shown[1] == "passphrase (again): "
    assert "restoring asks for it" in shown[0]


def test_two_passphrases_that_differ_make_no_backup(cli, typed):
    typed("one", "two", "three", "four", "five", "six")
    code, _, err = cli("backup", "create", tty=True)
    assert code == 2 and "CONFIRM_MISMATCH" in err and not place().exists()


def test_a_dry_run_asks_for_nothing(cli, typed):
    shown = typed()
    assert cli("backup", "create", "--dry-run", tty=True)[0] == 0
    name = create(cli)
    assert cli("backup", "restore", name, "--dry-run", tty=True)[0] == 0
    assert shown == [] and not (level("acme") / "restore/new").exists()


def test_a_restore_without_secrets_asks_for_nothing_and_says_what_to_do(cli, typed):
    name = create(cli)
    shown = typed()
    code, out, err = cli("backup", "restore", name, "--without-secrets", tty=True)
    assert code == 0 and shown == [], out + err
    code, _, err = cli(
        "backup", "restore", name, "--without-secrets", "--passphrase", PASSPHRASE, tty=True
    )
    assert code == 2 and "not both" in err and PASSPHRASE not in err


def test_an_empty_answer_names_the_way_without_the_passphrase(cli, typed):
    name = create(cli)
    typed("")
    code, _, err = cli("backup", "restore", name, tty=True)
    assert code == 2 and "PASSPHRASE_REQUIRED" in err
    assert f"toft --tenant acme backup restore {name} --without-secrets" in err


def test_a_restore_asks_once(cli, typed):
    name = create(cli)
    shown = typed(PASSPHRASE)
    code, out, err = cli("backup", "restore", name, tty=True)
    assert code == 0, out + err
    assert len(shown) == 1 and PASSPHRASE not in out + err


def test_off_a_terminal_a_missing_passphrase_says_how_to_give_it(cli):
    code, _, err = cli("backup", "create")
    assert code == 2 and "PASSPHRASE_REQUIRED" in err and "--passphrase -" in err


def test_the_list_as_json_has_each_backup_with_its_level_time_and_size(cli):
    names = [create(cli), create(cli)]
    code, out, _ = cli("backup", "list", "--json")
    report = json.loads(out)["report"]
    assert code == 0 and [b["name"] for b in report["backups"]] == sorted(names, reverse=True)
    for backup in report["backups"]:
        assert backup["level"] == "acme" and backup["bytes"] > 0
        assert backup["made_at"].endswith("+00:00")


def test_the_names_complete(cli):
    name = create(cli)
    assert cli("_complete", "backup", "restore", "")[1].split() == [name]


def test_prune_and_delete_say_what_they_did(cli):
    name = create(cli)
    code, out, _ = cli("backup", "prune")
    assert code == 0 and name in out
    code, out, _ = cli("backup", "delete", name)
    assert code == 0 and name in out and list(place().iterdir()) == []


def test_the_help_names_every_operation_and_its_passphrase(cli, capsys):
    def help_of(*argv: str) -> str:
        with pytest.raises(SystemExit) as done:
            cli("backup", *argv, "--help")
        assert done.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    every = help_of()
    for operation in ("create", "list", "restore", "prune", "delete", "doctor"):
        assert operation in every
    assert "toft keeps it nowhere" in help_of("create")
    assert "tries it when it is given" in help_of("restore")


def test_personal_is_backed_up_too(cli):
    argv = ("--tenant", "personal", "backup", "create", "--passphrase", PASSPHRASE, "--json")
    code, out, err = cli(*argv)
    assert code == 0, out + err
    assert json.loads(out)["report"]["name"].startswith("personal-")
