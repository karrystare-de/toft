"""The lookups commands from the CLI, in a real tenant: a value as text or as JSON, `--json`,
names completed on Tab (personal's with their prefix) and a missing name asked for in a
terminal."""

from __future__ import annotations

import builtins
import json
from collections.abc import Callable
from types import SimpleNamespace

import pytest

from toft.cli import main
from toft.testing import run_cli, tenant_command

from .conftest import CURRENCY, put

Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(capsys, monkeypatch) -> Run:
    """`run(*argv)` in tenant t: the exit code, stdout and stderr. `run.tty = True` makes
    stdin and stdout a terminal."""
    tenant_command("tenant.create", name="t")

    def call(*argv: str) -> tuple[int, str, str]:
        return run_cli(["--tenant", "t", *argv], capsys, monkeypatch, tty=call.tty)

    call.tty = False
    return call


def report(run: Run, *argv: str) -> dict:
    code, out, err = run("--json", *argv)
    assert code == 0, err
    return json.loads(out)["report"]


def offered(capsys, *words: str) -> list[str]:
    """What Tab offers after `toft --tenant t WORDS...`."""
    code = main(["_complete", "--tenant", "t", *words])
    out, err = capsys.readouterr()
    assert code == 0 and err == "", err
    return out.split()


def test_a_value_is_text_unless_it_is_given_as_json(run):
    assert run("lookups", "set", "code", "007")[0] == 0
    assert run("lookups", "set", "fx", '{"704": "VND"}', "--json-value")[0] == 0
    assert run("lookups", "set", "codes", "001", "002")[0] == 0  # several words: a list
    assert report(run, "lookups", "get", "code")["value"] == "007"  # text keeps its zeros
    assert report(run, "lookups", "get", "fx")["value"] == {"704": "VND"}
    assert report(run, "lookups", "get", "codes")["value"] == ["001", "002"]
    code, out, err = run("lookups", "set", "bad", "{oops", "--json-value")
    assert code == 2 and "error INVALID_VALUE" in err and "{oops" not in err


def test_json_that_lost_its_quotes_on_windows_says_how_it_is_written(run, monkeypatch):
    monkeypatch.setattr("toft.core.shell.sys", SimpleNamespace(platform="win32"))
    code, _, err = run("lookups", "set", "fx", "{704: VND}", "--json-value")
    assert code == 2 and """there write --json-value '{\\"704\\": \\"VND\\"}', with""" in err
    assert "VND}" not in err.replace('VND\\"}', "")


def test_get_list_search_and_remove_print_their_reports(run):
    run("lookups", "set", "fx", '{"704": "VND"}', "--json-value", "--tags", "iso")
    code, out, _ = run("lookups", "get", "fx")
    assert code == 0 and "name: fx" in out and '{"704":"VND"}' in out
    code, out, _ = run("lookups", "list")
    assert code == 0 and out.split()[:6] == [
        "name",
        "tags",
        "description",
        "size",
        "updated_at",
        "fx",
    ]
    rows = report(run, "lookups", "list", "--tag", "iso")["lookups"]
    assert [r["name"] for r in rows] == ["fx"] and rows[0]["bytes"] == len(b'{"704": "VND"}')
    assert [r["name"] for r in report(run, "lookups", "search", "VND")["lookups"]] == ["fx"]
    assert run("lookups", "remove", "fx")[0] == 0
    code, _, err = run("lookups", "get", "fx")
    assert code == 3 and "error LOOKUP_NOT_FOUND" in err


def test_names_complete_with_personal_s_after_the_tenant_s(run, capsys):
    from toft.testing import inline_session

    with inline_session("personal") as personal:
        put(personal, "currency", CURRENCY)
    run("lookups", "set", "branch", "x")
    run("lookups", "set", "codes", "x")
    for op in ("get", "set", "remove"):
        assert offered(capsys, "lookups", op, "") == ["branch", "codes", "personal:currency"]
    assert offered(capsys, "lookups", "get", "personal:") == ["personal:currency"]


def test_a_missing_name_is_asked_for_in_a_terminal_with_the_known_names(run, monkeypatch):
    run("lookups", "set", "branch", "x")
    run("lookups", "set", "currency", "y")
    asked: list[str] = []
    monkeypatch.setattr(builtins, "input", lambda prompt="": asked.append(prompt) or "2")
    run.tty = True
    code, out, err = run("lookups", "get")
    assert code == 0, err
    assert "1) branch" in out and "2) currency" in out and "name: currency" in out
    assert [p.split(" ")[0] for p in asked] == ["name"]


def test_off_a_terminal_a_missing_name_is_invalid_params(run):
    code, out, err = run("lookups", "get")
    assert code == 2 and "missing required parameter `NAME`" in err
