"""`toft tenant settings NAME` and the commands that change them, as typed in a shell: shown,
replaced, cleared, read from stdin, asked for, completed and undone."""

from __future__ import annotations

import io
import json
import sys

import pytest

from .test_prompts import answers


@pytest.fixture
def acme(run) -> None:
    assert run("tenant", "create", "acme", "--display-name", "Acme Retail")[0] == 0


def words(run) -> list[str]:
    code, out, err = run("--json", "tenant", "settings", "acme")
    assert code == 0, err
    return json.loads(out)["report"]["promote_words"]


def test_the_settings_are_shown_and_the_list_is_replaced(acme, run):
    code, out, err = run("tenant", "settings", "acme")
    assert code == 0, err
    assert "promote_words: none" in out and "display_name: Acme Retail" in out
    code, out, err = run("tenant", "set-promote-words", "acme", "Acme Retail", "ORA7")
    assert code == 0, err
    assert "word_count: 2" in out and "ORA7" not in out + err
    assert "promote_words: Acme Retail, ORA7" in run("tenant", "settings", "acme")[1]
    assert run("tenant", "set_promote_words", "acme", "Contoso")[0] == 0
    assert words(run) == ["Contoso"]


def test_words_are_added_and_what_is_taken_away_is_said(acme, run):
    run("tenant", "set-promote-words", "acme", "Contoso", "Acme Retail")
    code, out, err = run("tenant", "set-promote-words", "acme", "ORA7", "--add")
    assert code == 0 and "taken_away: none" in out, err
    assert words(run) == ["Contoso", "Acme Retail", "ORA7"]
    code, out, err = run("tenant", "set-promote-words", "acme", "ORA7")
    assert code == 0 and "taken_away: Contoso, Acme Retail" in out, err


def test_an_empty_list_clears_it(acme, run):
    run("tenant", "set-promote-words", "acme", "Contoso")
    code, out, err = run("tenant", "set-promote-words", "acme", "[]")
    assert code == 0 and "removed: 1" in out, err
    assert words(run) == []


def test_the_words_are_read_one_a_line_from_stdin(acme, run, monkeypatch):
    piped = io.TextIOWrapper(io.BytesIO("\ufeffAcme Retail\r\nORA7\r\n\r\n".encode()))
    monkeypatch.setattr(sys, "stdin", piped)
    code, out, err = run("tenant", "set-promote-words", "acme", "-")
    assert code == 0 and "word_count: 2" in out, err
    assert words(run) == ["Acme Retail", "ORA7"]


def test_a_number_and_a_dash_are_words_like_any_other(acme, run):
    code, _, err = run("tenant", "set-promote-words", "acme", "--", "2024", "-dw", "true")
    assert code == 0, err
    assert words(run) == ["2024", "-dw", "true"]
    assert run("tenant", "set-promote-words", "acme", "2024")[0] == 0
    assert words(run) == ["2024"]


def test_the_last_change_is_undone_by_its_run(acme, run):
    run("tenant", "set-promote-words", "acme", "Contoso")
    code, out, _ = run("--json", "tenant", "set-promote-words", "acme", "ORA7")
    undo = json.loads(out)["report"]["undo"]
    code, out, err = run("tenant", "undo-settings", "acme", undo)
    assert code == 0 and "word_count: 1" in out, err
    assert words(run) == ["Contoso"]


def test_a_missing_name_is_asked_for_from_the_tenants_there_are(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "1")
    code, out, err = run("tenant", "settings")
    assert code == 0, err
    assert "1) acme" in out and "2) personal" in out and "promote_words: none" in out
    assert len(asked) == 1


def test_without_a_terminal_a_missing_name_is_an_error_that_names_it(acme, run, no_tty):
    code, _, err = run("tenant", "settings")
    assert code == 2 and "missing required parameter `NAME`" in err


def test_an_unknown_name_gives_the_close_one(acme, run):
    code, _, err = run("tenant", "set-promote-words", "acmee", "Contoso")
    assert code != 0 and "TENANT_NOT_FOUND" in err and "Did you mean `acme`?" in err
    assert "Contoso" not in err


def test_a_refused_word_is_never_shown_back(acme, run):
    code, out, err = run("tenant", "set-promote-words", "acme", "ORA7", "Con\u200btoso")
    assert code == 2 and "INVALID_WORD: word 2" in err
    assert "toso" not in out + err and "ORA7" not in out + err


def test_the_help_says_how_to_give_the_words(acme, run, capsys):
    with pytest.raises(SystemExit):
        run("tenant", "set-promote-words", "--help")
    said = " ".join(capsys.readouterr().out.split())
    assert "Replace a tenant's promote word list" in said and "'[]' clears the list" in said


def test_a_tenants_colour_is_changed_completed_and_refused_with_those_there_are(acme, run):
    assert run("tenant", "create", "beta")[0] == 0
    code, out, err = run("tenant", "set-colour", "acme", "brown")
    assert code == 0, err
    assert "colour: brown" in out and "was: blue" in out and "swapped_with: beta" in out
    code, out, err = run("--json", "tenant", "set-colour", "acme", "teal")
    assert code == 0 and json.loads(out)["report"]["swapped_with"] is None, err
    offered = run("_complete", "tenant", "set-colour", "acme", "")[1].split()
    assert offered[:8] == ["blue", "brown", "teal", "pink", "olive", "wine", "navy", "slate"]
    assert run("_complete", "tenant", "set-colour", "acme", "b")[1].split() == ["blue", "brown"]
    assert run("_complete", "tenant", "set-colour", "b")[1].split() == ["beta"]
    code, _, err = run("tenant", "set-colour", "acme", "blau")
    assert code != 0 and "blue, brown, teal, pink, olive, wine, navy, slate" in err
