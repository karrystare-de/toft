"""`toft capture` and `toft log`, the two short commands, and the Inbox's own."""

from __future__ import annotations

import json
from typing import Any

import pytest


@pytest.fixture
def said(cli):
    """`said(*argv)`: what the command's result contract says, of one that succeeded."""

    def said(*argv: str, **more: Any) -> dict[str, Any]:
        code, out, err = cli(*argv, "--json", **more)
        assert code == 0, err
        return json.loads(out)

    return said


def waiting(said) -> list[str]:
    return [one["name"] for one in said("inbox", "list")["report"]["captures"]]


def test_a_thought_is_captured_from_a_terminal(cli, said):
    result = said("capture", "Call Anna about the lock")
    assert (result["status"], result["operation"]) == ("success", "inbox.capture")
    assert result["report"]["id"] and waiting(said) == ["Call Anna about the lock"]
    code, out, _ = cli("capture", "Ask the DBA fri", "--kind", "task")
    assert code == 0 and "name: Ask the DBA\n" in out and "id: " in out and "level: acme" in out


def test_a_missing_text_is_asked_for_in_a_terminal(cli, said, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: "Call Anna")
    code, out, _ = cli("capture", tty=True)
    assert code == 0 and "Call Anna" in out and waiting(said) == ["Call Anna"]


def test_without_a_terminal_a_missing_text_says_what_to_type(cli, said):
    code, _, err = cli("capture")
    assert code != 0 and 'toft --tenant acme capture "' in err and waiting(said) == []


def test_a_file_needs_no_text(cli, tmp_path):
    file = tmp_path / "plan.txt"
    file.write_text("x", encoding="utf-8")
    code, out, _ = cli("capture", "--file", str(file), tty=True)
    assert code == 0 and "plan.txt" in out


def test_a_line_goes_to_the_log(said):
    result = said("log", "Restarted the slot")
    assert (result["operation"], result["report"]["at"]) == ("docs.daily_line", "09:00")
    assert waiting(said) == []


def test_what_waits_is_sorted_and_deleted_from_a_terminal(said):
    for title in ("Load failed", "Call Anna"):
        said("capture", title)
    said("inbox", "sort", "Call Anna", "--as", "task")
    assert said("inbox", "delete", "Load failed", "--dry-run")["report"]["changed"] == 1
    assert waiting(said) == ["Load failed"]
    run_id = said("inbox", "delete", "Load failed")["report"]["undo"]
    assert waiting(said) == []
    said("inbox", "undo", run_id)
    assert waiting(said) == ["Load failed"]
