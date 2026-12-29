"""Words a hint shows inside a command, quoted so the command pastes into a shell."""

from __future__ import annotations

import shlex

import pytest

from toft.core.shell import quoted, quotes_lost, word

MARKER = "requests==2.32.3; python_version >= '3.12'"


@pytest.mark.parametrize(
    "value",
    [
        "requests==2.32.3",
        "requests>=2.31",
        "requests!=2.0",
        MARKER,
        'requests; python_version >= "3.12"',
        "a 'b' \"c\"",
        "cost$HOME",
        "50%",
        "back\\slash",
        "",
    ],
)
def test_a_quoted_value_parses_back_as_one_word(value):
    said = f"toft runtimes install dev --package {quoted(value)}"
    assert shlex.split(said) == ["toft", "runtimes", "install", "dev", "--package", value]


@pytest.mark.parametrize("value", ["requests==2.32.3", "requests>=2.31", "requests!=2.0", MARKER])
def test_double_quotes_when_nothing_in_the_value_expands(value):
    # bash, zsh, cmd.exe and PowerShell all take a double-quoted word with no " $ ` \ % or !
    assert quoted(value) == f'"{value}"'


@pytest.mark.parametrize("value", ['requests; python_version >= "3.12"', "cost$HOME", "50%"])
def test_single_quotes_when_double_quotes_would_expand_it(value):
    assert quoted(value) == f"'{value}'"


@pytest.mark.parametrize("feature", ["db", "dataset", "db[oracle]", "db[oracle,postgres]"])
def test_a_word_is_quoted_only_when_a_shell_needs_it(feature):
    assert shlex.split(f"toft runtimes install dev {word(feature)}")[-1] == feature
    assert (word(feature) == feature) == ("[" not in feature)


EXAMPLE = """--csv '{"k": 1}'"""


@pytest.mark.parametrize("given", ["{delimiter: ;}", "[1, two]", " {a:\n1} "])
def test_json_whose_quotes_powershell_5_1_took_out_is_told_how_it_is_written_there(
    given, monkeypatch
):
    monkeypatch.setattr("toft.core.shell.sys.platform", "win32")
    said = quotes_lost(given, EXAMPLE)
    assert """there write --csv '{\\"k\\": 1}', with""" in said
    # `'{\\"a\\":\\"b c\\"}'` arrives as two words, and with a blank after the colon as one
    assert said.endswith("with the blank after the colon.")
    monkeypatch.setattr("toft.core.shell.sys.platform", "linux")
    assert quotes_lost(given, EXAMPLE) == ""


@pytest.mark.parametrize("given", ['{"a": b}', "delimiter=;", "", "{", None, ["{a: 1}", "x"], 7])
def test_json_that_is_wrong_in_another_way_is_not_told_of_powershell(given, monkeypatch):
    monkeypatch.setattr("toft.core.shell.sys.platform", "win32")
    assert quotes_lost(given, EXAMPLE) == ""
