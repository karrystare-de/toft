"""mail on the command line: the first steps as they are typed, a refresh token piped in, a
profile's name completing, a missing param asked for in a terminal, and `--json`."""

from __future__ import annotations

import io
import json
import shlex
import sys

import pytest

from toft.testing import answer_prompts

from .conftest import OWA, SECRET
from .world import File, Mail


@pytest.fixture
def ann(cli, server) -> str:
    settings = [a for k, v in OWA.items() for a in ("--settings", f"{k}={v}")]
    code, out, err = cli("vault", "add", "ann", "--platform", "owa", *settings, "--secret", SECRET)
    assert code == 0, out + err
    server.world.add(Mail("Your <b>invoice</b>", [File("orders.csv", b"id\n1\n"), File("a.pdf")]))
    return "ann"


def test_the_first_steps_as_they_are_typed(cli, server, ann):
    code, out, err = cli("vault", "test", "ann")
    assert code == 0 and "ann@example.com" in out, err
    code, out, err = cli("mail", "list", "ann", "--since", "2026-12-01", "--query", "invoice")
    assert code == 0 and "Your <b>invoice</b>" in out and "orders.csv" in out, err
    label = next(word for word in out.split() if word.startswith("20261204-"))
    assert cli("storage", "create", "raw")[0] == 0
    code, out, err = cli("mail", "download", "ann", "--messages", label, "--to-scope", "raw")
    assert code == 0 and f"orders_{label}.csv" in out, err
    code, out, err = cli("mail", "fetch-all", "ann", "--attachment", "*.csv")
    assert code == 0 and "id" in out and "1" in out, err


def test_json_holds_the_error_and_what_fixes_it(cli, ann):
    code, out, err = cli("--json", "mail", "list", "ann", "--folder", "Inbx")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "FOLDER_NOT_FOUND" and error["hint"], err


def test_profiles_complete_and_the_hidden_operation_is_not_listed(cli, ann):
    assert cli("_complete", "mail", "list", "")[1].split() == ["ann", "@last"]
    shown = cli("_complete", "mail", "")[1]
    assert "download" in shown and "connector_schema" not in shown


def test_a_missing_param_is_asked_for_in_a_terminal(cli, server, ann, monkeypatch):
    asked = answer_prompts(monkeypatch, "ann")
    code, out, err = cli("mail", "list", tty=True)
    assert code == 0, out + err
    assert [p.split(" ")[0] for p in asked] == ["profile"]


def test_a_sign_in_is_piped_in_and_no_call_ever_asks_for_one(cli, server, ann, monkeypatch):
    settings = [a for k, v in OWA.items() for a in ("--settings", f"{k}={v}")]
    given = ("--platform", "owa", *settings, "--settings", "login=oauth_device")
    assert cli("vault", "add", "me", *given)[0] == 0
    asked = answer_prompts(monkeypatch)
    code, out, err = cli("mail", "list", "me", tty=True)
    assert code != 0 and "SIGN_IN_REQUIRED" in err and asked == [], out
    piped = io.TextIOWrapper(io.BytesIO(SECRET.encode() + b"\n"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", piped)
    code, out, err = cli("vault", "edit", "me", "--secret", "-")
    assert code == 0 and SECRET not in out + err, err
    assert cli("mail", "list", "me")[0] == 0
    assert server.form()["refresh_token"] == SECRET


# -- what a hint says, typed as it says it --------------------------------------------------------


def typed(hint: str, start: str) -> list[str]:
    """The words of the command in `hint` after `start`, as a shell gives them."""
    return shlex.split(hint.partition(start)[2])


@pytest.mark.parametrize(
    ("name", "ending"),
    [
        ("CON.pdf", ".pdf"), ("nul", ""), ("x" * 256 + ".csv", ".csv"), ("--force/AUX.txt", ".txt"),
        ("a[1]*\x1b[2J/CON.csv", ".csv"), ("it's/$HOME/PRN.csv", ".csv"),
    ],
)  # fmt: skip
def test_the_hint_for_a_name_no_file_can_have_brings_it(cli, server, ann, name, ending):
    server.world.add(Mail("odd", [File(name, b"odd"), File("ok.csv")]))
    assert cli("storage", "create", "raw")[0] == 0
    _, out, err = cli("--json", "mail", "download", "ann", "--to-scope", "raw", "--to-dir", "d")
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "INVALID_NAME", err
    code, out, err = cli("--json", *typed(error["hint"], ": toft "))
    (row,) = json.loads(out)["report"]["files"]
    assert code == 0 and (row["to_dir"], row["to_name"]) == ("d", f"attachment{ending}"), err


def test_one_without_a_name_is_for_outlook(cli, server, ann):
    server.world.add(Mail("odd", [File("", b"odd"), File("ok.csv")]))
    assert cli("storage", "create", "raw")[0] == 0
    _, out, _ = cli("--json", "mail", "download", "ann", "--to-scope", "raw")
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "INVALID_NAME" and "Outlook" in error["hint"]


def test_the_hint_for_more_than_one_match_names_one(cli, server, ann):
    server.world.add(Mail("Orders", [File("orders.csv", b"id\n7\n"), File("more.csv")]))
    _, out, _ = cli("--json", "mail", "fetch-all", "ann", "--attachment", "*.csv")
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "MULTIPLE_FILES" and "(Orders, 20261204-" in error["message"]
    options = typed(error["hint"].partition(")")[0], "one of them (")
    assert options[0] == "--messages"
    code, out, err = cli("mail", "fetch-all", "ann", *options)
    assert code == 0, out + err
