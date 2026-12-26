"""`toft docs template-...` as it is typed: with --json, a text piped in, fields as words, what is
printed, and what completes."""

from __future__ import annotations

import io
import json
import sys

import pytest

from .test_cli import report

TEXT = "## Why\n\n{{title}}, {{date}}\n"


@pytest.fixture
def save(cli, monkeypatch):
    """`save(text, *argv)`: a template saved with a text that is piped in."""

    def run(text: str, *argv: str):
        piped = io.TextIOWrapper(io.BytesIO(text.encode()), encoding="cp1252")
        monkeypatch.setattr(sys, "stdin", piped)
        return cli("docs", "template-save", *argv, "--text", "-", "--json")

    return run


def test_a_template_goes_its_whole_way_with_json(cli, save):
    done = report(save(TEXT, "decision", "--fields", "outcome=kept|dropped", "--field-help",
                       "outcome=How it ended"))  # fmt: skip
    assert (done["version"], done["changed"]) == (1, True)
    shown = report(cli("docs", "template-show", "decision", "--json"))
    assert shown["text"] == TEXT
    assert [one["name"] for one in shown["fields"]] == ["status", "outcome"]
    assert report(save("## Another\r\n", "decision"))["version"] == 2
    assert report(cli("docs", "template-show", "decision", "--json"))["text"] == "## Another\n"
    listed = report(cli("docs", "template-versions", "decision", "--json"))["versions"]
    assert [one["version"] for one in listed] == [2, 1]
    reset = report(cli("docs", "template-reset", "decision", "--json"))
    assert (reset["was"], reset["changed"]) == (2, True)
    undone = report(cli("docs", "undo", reset["undo"], "--json"))
    assert (undone["undone"], undone["version"]) == ("docs.template_reset", 2)


@pytest.mark.parametrize(
    ("argv", "code"),
    [(("template-show", "decison"), "TEMPLATE_UNKNOWN"),
     (("template-show", "decision", "--from-version", "3"), "VERSION_NOT_FOUND"),
     (("template-save", "decision", "--fields", "outcome=kept"), "INVALID_PARAMS"),
     (("template-save", "decision", "--text", "{{day}}"), "FILL_IN_UNKNOWN"),
     (("template-save", "decision", "--text", "##"), "SECTION_UNNAMED"),
     (("template-save", "decision", "--text", "x", "--after", "3"), "TEMPLATE_CHANGED"),
     (("template-save", "decision", "--text", "x", "--from-version", "1"), "INVALID_PARAMS"),
     (("template-reset", "decision", "--after", "3"), "TEMPLATE_CHANGED"),
     (("template-save", "personal:decision", "--text", "x"), "PERSONAL_READ_ONLY"),
     (("new", "X", "--initiative", "Nothing"), "INITIATIVE_NOT_FOUND"),
     (("undo", "01MARV00000000000000000000"), "CHANGE_NOT_FOUND")],
)  # fmt: skip
def test_what_is_refused_says_what_to_do(cli, argv, code):
    status, out, _ = cli("docs", *argv, "--json")
    (error,) = json.loads(out)["errors"]
    assert status and error["code"] == code
    assert error["hint"]


def test_what_is_printed_reads_well(cli, save):
    save(TEXT, "decision")
    code, out, err = cli("docs", "templates")
    assert code == 0, err
    assert "decision" in out
    code, out, err = cli("docs", "template-versions", "decision")
    assert code == 0 and "version" in out, err
    code, out, err = cli("docs", "template-save", "decision", "--from-version", "1")
    assert code == 0 and "nothing changed" in out, err
