"""In a terminal the CLI asks for what is missing: a required param, an optional one marked
`ask` (Enter leaves it out), a secret hidden, a `confirm` field twice. Off a terminal it asks
nothing. No secret's value appears in the CLI's output, its errors or its prompts."""

from __future__ import annotations

import builtins
import dataclasses
import getpass
import io
import json
import os
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Literal

import pytest

from toft import modules
from toft.cli.complete import LazyRunner, NameFinder
from toft.cli.prompts import ask_missing, read_stdin
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, cli_value, describe
from toft.core.terminal import is_terminal
from toft.dispatch import Handler, ModuleSpec, Outcome, Request

from .conftest import MARKER


def answers(monkeypatch, *typed: str) -> list[tuple[str, str]]:
    """Answer each prompt from `typed`, in order; return what was asked, and how (`input`,
    or `getpass`: hidden)."""
    asked: list[tuple[str, str]] = []
    left = iter(typed)

    def answer(how: str):
        return lambda prompt="": asked.append((how, prompt)) or next(left)

    monkeypatch.setattr(builtins, "input", answer("input"))
    monkeypatch.setattr(getpass, "getpass", answer("getpass"))
    return asked


# -- a required param ---------------------------------------------------------------------------


def test_a_missing_required_param_is_asked_for_with_a_literal_s_choices(
    acme, run, tty, monkeypatch
):
    asked = answers(monkeypatch, "hi", "2")
    code, out, err = run("demo", "say")
    assert code == 0, err
    assert "text: hi" in out and "color: blue" in out
    assert "1) red" in out and "2) blue" in out
    assert [p.split(" ")[0] for _, p in asked] == ["text", "color"]
    assert asked[0][1] == "text (Text to echo): "


def test_a_wrong_answer_is_asked_again(acme, run, tty, monkeypatch):
    answers(monkeypatch, "hi", "9", "green", "2")
    code, out, err = run("demo", "say")
    assert code == 0, err
    assert "color: blue" in out and "pick 1-2 or one of: red, blue" in out
    answers(monkeypatch, "x", "3")
    code, out, err = run("demo", "count")
    assert code == 0, err
    assert "n: 3" in out and "expected int, got 'x'; try again" in out


def test_off_a_terminal_a_missing_param_is_invalid_params_naming_its_flag(
    acme, run, no_tty, monkeypatch
):
    asked = answers(monkeypatch)
    code, out, err = run("demo", "count")
    assert code == 2 and out == "" and asked == []
    assert err.startswith("error INVALID_PARAMS: CountParams: missing required parameter `--n`")
    assert "hint: Pass `--n` (int)." in err


def test_json_asks_nothing_even_in_a_terminal(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch)
    code, out, _ = run("--json", "demo", "say")
    assert code == 2 and json.loads(out)["errors"][0]["code"] == "INVALID_PARAMS"
    assert asked == []


def test_a_known_name_is_listed_and_can_be_picked_by_number(acme, run, tty, monkeypatch):
    run("tenant", "create", "beta")
    asked = answers(monkeypatch, "3")
    code, out, err = run("tenant", "show")
    assert code == 0, err
    assert "1) acme" in out and "2) beta" in out and "3) personal" in out
    assert "name: personal" in out and len(asked) == 1


def test_names_a_tenant_command_lists_are_listed_in_a_tenant_s_command(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "1")
    code, out, err = run("demo", "visit")
    assert code == 0, err
    assert "1) acme" in out and "2) personal" in out and "to: acme" in out and len(asked) == 1


def test_enter_leaves_a_required_param_out_and_the_operation_says_so(acme, run, tty, monkeypatch):
    answers(monkeypatch, "")
    code, _, err = run("demo", "count")
    assert code == 2 and "missing required parameter `--n`" in err


# -- an optional param marked ask ------------------------------------------------------------------


def test_an_ask_field_is_asked_for_and_enter_leaves_it_out(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "", "")  # Enter twice: no secret, no note
    code, out, err = run("demo", "add", "x")
    assert code == 0, err
    assert [how for how, _ in asked] == ["getpass", "input"]  # the secret hidden
    assert "secret" in asked[0][1] and "Enter for none" in asked[0][1]
    assert "note" in asked[1][1]
    assert "length: -" in out and "note: -" in out


def test_an_ask_field_s_answer_is_used(acme, run, tty, monkeypatch):
    answers(monkeypatch, MARKER, "a note")
    code, out, err = run("demo", "add", "x")
    assert code == 0, err
    assert f"length: {len(MARKER)}" in out and "note: a note" in out
    assert MARKER not in out + err


def test_an_ask_field_given_or_off_a_terminal_is_not_asked(acme, run, no_tty, monkeypatch):
    asked = answers(monkeypatch)
    code, out, err = run("demo", "add", "x", "--note", "n")
    assert code == 0, err
    assert asked == [] and "length: -" in out and "note: n" in out


# -- secrets -------------------------------------------------------------------------------------


def test_a_secret_is_typed_hidden(acme, run, tty, monkeypatch):
    monkeypatch.setattr(builtins, "input", lambda p="": pytest.fail("a secret read with input"))
    asked = []
    monkeypatch.setattr(getpass, "getpass", lambda p="": asked.append(p) or MARKER)
    code, out, err = run("demo", "login")
    assert code == 0, err
    assert len(asked) == 1 and asked[0].startswith("password")
    assert f"length: {len(MARKER)}" in out and MARKER not in out + err


def test_a_secret_given_as_dash_is_typed_hidden_in_a_terminal(acme, run, tty, monkeypatch):
    monkeypatch.setattr(getpass, "getpass", lambda p="": "abc")
    code, out, _ = run("demo", "login", "--password", "-")
    assert code == 0 and "length: 3" in out


def test_a_secret_given_as_dash_is_read_from_a_pipe(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{MARKER}\n"))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code, out, err = run("demo", "login", "--password", "-")
    assert code == 0, err
    assert f"length: {len(MARKER)}" in out and MARKER not in out + err


def test_a_pipe_gives_one_secret_only(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code, _, err = run("demo", "login", "--password", "-")
    assert code == 2 and "error STDIN_EMPTY: `--password`: nothing to read on stdin" in err
    assert "hint: Pipe the secret in, e.g. `... --password - < file`." in err


def test_a_second_secret_from_the_same_pipe_is_refused(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{MARKER}\n{MARKER}\n"))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code, out, err = run("demo", "login", "--password", "-", "--code", "-")
    assert code == 2 and "error STDIN_USED: `--code`: stdin already gave another secret" in err
    assert "hint: " in err and MARKER not in out + err


def piped(data: bytes) -> io.TextIOWrapper:
    """stdin as a Windows pipe has it: the locale's code page (cp1252), whatever the bytes."""
    return io.TextIOWrapper(io.BytesIO(data), encoding="cp1252")


def test_a_piped_secret_is_read_as_utf_8_whatever_stdin_s_code_page(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", piped("p\u00e4\u2603\n".encode()))
    code, out, err = run("demo", "login", "--password", "-")
    assert code == 0, err
    assert "length: 3" in out  # cp1252 would make 6 characters of it, or fail


def test_a_piped_secret_with_a_utf_8_bom_loses_the_bom(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", piped(b"\xef\xbb\xbfabc\r\n"))
    code, out, err = run("demo", "login", "--password", "-")
    assert code == 0 and "length: 3" in out, err


def test_a_piped_secret_that_is_not_utf_8_is_refused_never_shown(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", piped("S3CRET-\u00e9t\u00e9\n".encode("latin-1")))
    code, out, err = run("demo", "login", "--password", "-", "--json")
    error = json.loads(out)["errors"][0]
    assert code == 2 and error["code"] == "STDIN_NOT_UTF8" and "`--password`" in error["message"]
    assert "UTF-8" in error["hint"] and "S3CRET" not in out + err


@dataclass(frozen=True, kw_only=True)
class TextParams(Params):
    token: str | None = field(default=None, metadata={"help": "T.", "secret": True})
    text: str | None = field(default=None, metadata={"help": "T.", "piped": True})
    note: str | None = field(default=None, metadata={"help": "N.", "piped": True})
    name: str | None = field(default=None, metadata={"help": "N."})


def test_a_text_marked_piped_is_all_of_stdin_exactly(monkeypatch, capsys):
    fields = describe(TextParams)
    text = "a\u00e9\U0001f600\r\n\ttab  \n\n\0no end"
    for data in (text.encode(), b"\xef\xbb\xbf" + text.encode()):
        monkeypatch.setattr(sys, "stdin", piped(data))
        assert read_stdin({"text": "-", "name": "-"}, fields) == {"text": text, "name": "-"}
    assert capsys.readouterr().err == ""
    monkeypatch.setattr(sys, "stdin", piped(b""))
    assert read_stdin({"text": "-"}, fields) == {"text": ""}  # an empty text is one
    assert "`--text`: nothing came on stdin" in capsys.readouterr().err


class Console(io.RawIOBase):
    """A Windows console: it gives what was typed a line at a time and ends at a Ctrl-Z of its own
    line, more may be typed after that, and one read of more than 32 MiB is an error."""

    def __init__(self, *lines: bytes) -> None:
        self.lines = list(lines)

    def readable(self) -> bool:
        return True

    def readinto(self, into) -> int:
        if len(into) > 32 * 1024 * 1024:
            raise ValueError("cannot read more than 33554432 bytes")
        line = self.lines.pop(0)
        assert len(line) <= len(into)
        into[: len(line)] = line
        return len(line)


def test_a_text_is_typed_at_a_windows_console_to_its_first_end(monkeypatch):
    """The end of input is no end of the console: to read on there waits for more to be typed."""
    typed = io.TextIOWrapper(io.BufferedReader(Console(b"SELECT 1\r\n", b"FROM t\r\n", b"", b"?")))
    monkeypatch.setattr(sys, "stdin", typed)
    text = read_stdin({"text": "-"}, describe(TextParams))["text"]
    assert text == "SELECT 1\r\nFROM t\r\n"


def test_a_long_text_is_read_whole_and_not_a_byte_more_than_may_be(monkeypatch):
    monkeypatch.setattr("toft.cli.prompts.PIECE", 4)
    monkeypatch.setattr("toft.cli.prompts.MAX_TEXT_BYTES", 10)
    for size in (3, 4, 5, 8, 10):
        monkeypatch.setattr(sys, "stdin", piped(b"x" * size))
        assert read_stdin({"text": "-"}, describe(TextParams)) == {"text": "x" * size}
    stdin = piped(b"x" * 50)
    monkeypatch.setattr(sys, "stdin", stdin)
    with pytest.raises(HandlerError) as refused:
        read_stdin({"text": "-"}, describe(TextParams))
    assert refused.value.code == "STDIN_TOO_LONG" and stdin.buffer.tell() == 11


@pytest.mark.parametrize(
    ("data", "raw", "code"),
    [
        (b"caf\xe9", {"text": "-"}, "STDIN_NOT_UTF8"),
        (b"x" * 11, {"text": "-"}, "STDIN_TOO_LONG"),
        (b"one\n", {"text": "-", "note": "-"}, "STDIN_USED"),
        (b"one\n", {"token": "-", "text": "-"}, "STDIN_USED"),
    ],
)
def test_a_piped_text_stdin_cannot_give_is_refused(monkeypatch, data, raw, code):
    monkeypatch.setattr(sys, "stdin", piped(data))
    monkeypatch.setattr("toft.cli.prompts.MAX_TEXT_BYTES", 10)
    with pytest.raises(HandlerError) as refused:
        read_stdin(raw, describe(TextParams))
    assert refused.value.code == code and refused.value.hint


KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\nBBBB\n-----END OPENSSH PRIVATE KEY-----\n"


CERTIFICATE = "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"


@pytest.mark.parametrize("before", ["", "\n", "# my key\n", "Bag Attributes\n    id: 01\n"])
@pytest.mark.parametrize("after", ["", "pass phrase\n"])
def test_a_piped_private_key_is_read_whole_with_its_passphrase(
    acme, run, no_tty, monkeypatch, before, after
):
    text = before + KEY + after
    for ends in ("\n", "\r\n"):  # as Windows' own editors save it
        monkeypatch.setattr(sys, "stdin", piped(text.replace("\n", ends).encode()))
        code, out, err = run("demo", "login", "--password", "-")
        assert code == 0, err
        assert f"length: {len(text.rstrip())}" in out and "AAAA" not in out + err


def test_a_piped_password_that_begins_as_a_comment_is_its_first_line(
    acme, run, no_tty, monkeypatch
):
    monkeypatch.setattr(sys, "stdin", piped(b"#1 pass\nmore\n"))
    code, out, err = run("demo", "login", "--password", "-")
    assert code == 0 and "length: 7" in out, err


def test_a_pipe_that_never_ends_its_key_is_read_so_far_only(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", piped(KEY.encode() + b"x" * 10_000_000))
    code, out, err = run("demo", "login", "--password", "-", "--json")
    assert code == 2 and json.loads(out)["errors"][0]["code"] == "SECRET_NOT_READ"
    assert "x" * 100 not in out + err


def test_a_private_key_pasted_in_a_terminal_leaves_no_line_for_the_shell(
    acme, run, tty, monkeypatch
):
    lines = KEY.splitlines()
    for argv in (("demo", "login"), ("demo", "login", "--password", "-")):
        for typed, length in (("", len(KEY) - 1), ("opens it", len(KEY) + 8)):
            asked = answers(monkeypatch, *lines, typed)
            code, out, err = run(*argv)
            assert code == 0, err
            assert f"length: {length}" in out and "AAAA" not in out + err
            assert [how for how, _ in asked] == ["getpass"] * 5
            assert "passphrase" in asked[-1][1] and "Enter for none" in asked[-1][1]


def test_a_pasted_certificate_has_no_passphrase_to_ask_for(acme, run, tty, monkeypatch):
    """What no private key is, is read whole too, and refused by what logs in with it."""
    putty = "PuTTY-User-Key-File-3: ssh-ed25519\nPrivate-Lines: 1\nAAAA\nPrivate-MAC: 00\n"
    for text in (CERTIFICATE, putty):
        asked = answers(monkeypatch, *text.splitlines())
        code, out, err = run("demo", "login")
        assert code == 0, err
        assert f"length: {len(text) - 1}" in out and "AAAA" not in out + err
        assert "passphrase" not in "".join(prompt for _, prompt in asked)


def test_the_null_device_on_stdin_is_no_terminal(acme, run, monkeypatch):
    """Windows calls NUL a tty; only a console is a terminal there, so nothing is asked."""

    def asked(prompt=""):
        raise AssertionError(f"asked: {prompt}")

    monkeypatch.setattr(getpass, "getpass", asked)
    monkeypatch.setattr(builtins, "input", asked)
    with open(os.devnull, encoding="utf-8") as null:
        monkeypatch.setattr(sys, "stdin", null)
        assert not is_terminal(null)
        code, _, err = run("demo", "login", "--password", "-")
        assert code == 2 and "error STDIN_EMPTY" in err
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        code, _, err = run("demo", "count")  # --n missing, and no terminal to ask in
        assert code == 2 and "error INVALID_PARAMS" in err and "`--n`" in err


def test_no_secret_appears_in_output_errors_or_prompts(acme, run, tty, monkeypatch, capsys):
    """A marker secret passed through a secret field every way the CLI takes one: as a flag,
    typed at a prompt, refused by the params, and in --json; it is found nowhere the CLI
    wrote, prompts included."""
    asked = answers(monkeypatch, MARKER, MARKER, MARKER)
    said = []
    for argv in (
        ["demo", "login", "--password", MARKER],
        ["demo", "login", "--password", MARKER, "--json"],
        ["demo", "login"],  # typed at the prompt
        ["demo", "say", "hi", "--color", "red", "--token", MARKER, "--times", "x"],  # refused
        ["demo", "say", "hi", "--color", "red", "--tokn", MARKER],  # an unknown flag
        ["demo", "seal", "--path", "f"],  # typed twice
    ):
        code, out, err = run(*argv)
        said.append(out + err)
    assert all(MARKER not in text for text in said), said
    assert all(MARKER not in prompt for _, prompt in asked)
    with pytest.raises(SystemExit):
        from toft.cli import main

        main(["demo", "login", "--help"])
    assert MARKER not in capsys.readouterr().out


# -- a field marked confirm ------------------------------------------------------------------------


def test_a_confirm_field_is_typed_twice_after_the_file(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "out.bin", "pass-word-1", "pass-word-1")
    code, out, err = run("demo", "seal")
    assert code == 0, out + err
    assert [how for how, _ in asked] == ["input", "getpass", "getpass"]  # the file first
    assert asked[0][1].startswith("path (")
    assert asked[1][1].startswith("passphrase (") and asked[2][1] == "passphrase (again): "
    assert "length: 11" in out and "path: out.bin" in out and "pass-word-1" not in out + err


def test_a_confirm_mismatch_asks_again(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "out.bin", "typo-1", "type-1", "right-22", "right-22")
    code, out, err = run("demo", "seal")
    assert code == 0, out + err
    assert len(asked) == 5 and "length: 8" in out and "did not match" in out + err
    assert all(word not in out + err for word in ("typo-1", "type-1", "right-22"))


def test_three_confirm_mismatches_fail_having_done_nothing(acme, run, tty, monkeypatch):
    pairs = ("a-1", "a-2", "b-1", "b-2", "c-1", "c-2")
    asked = answers(monkeypatch, "out.bin", *pairs)
    code, out, err = run("demo", "seal")
    assert code == 2, out + err
    assert len(asked) == 7  # the file, then three pairs: never a fourth
    assert "error CONFIRM_MISMATCH" in err and "hint: " in err and "nothing was done" in err
    assert "length" not in out  # the operation never ran
    assert all(word not in out + err for word in pairs)


def test_a_confirm_field_given_as_dash_in_a_terminal_is_typed_twice(acme, run, tty, monkeypatch):
    asked = answers(monkeypatch, "pass-1", "pass-2", "pass-3", "pass-3")
    code, out, err = run("demo", "seal", "--path", "f", "--passphrase", "-")
    assert code == 0, out + err
    assert [how for how, _ in asked] == ["getpass"] * 4 and "length: 6" in out
    assert asked[1][1] == "passphrase (again): "


def test_a_confirm_field_read_from_a_pipe_is_read_once(acme, run, no_tty, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("piped-pass\n"))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    asked = answers(monkeypatch)  # any prompt fails: nothing is left to answer
    code, out, err = run("demo", "seal", "--path", "f", "--passphrase", "-")
    assert code == 0, out + err
    assert asked == [] and "length: 10" in out


def listing(*names: str, none: str | None = None) -> SimpleNamespace:
    """A finder that has these names for everything."""
    return SimpleNamespace(
        names=lambda *_: list(names), beside=lambda _: {}, none_of=lambda *_: none
    )


@dataclasses.dataclass(frozen=True, kw_only=True)
class SeveralParams(Params):
    tenants: list[str] = dataclasses.field(metadata={"help": "Which.", "complete": "tenant"})


@pytest.mark.parametrize(
    ("typed", "given"),
    [
        (["1 3"], ["acme", "gamma"]),
        (["1, 3"], ["acme", "gamma"]),
        (["3,1 3"], ["gamma", "acme"]),
        (["2"], ["beta"]),
        (["beta"], ["beta"]),  # a name, as it is
        (["the 2 of them"], ["the 2 of them"]),  # and one that has a space
        (["beta, the 2 of them"], ["beta", "the 2 of them"]),  # so a comma parts them
        (["Gamma, delta"], ["Gamma, delta"]),  # but not one of the list, in any case
        (["1 abc"], ["1 abc"]),  # also when its first word is a number
        (["2026 report"], ["2026 report"]),
        (["1 and 2"], ["1 and 2"]),  # or two of its words are
        (['["beta", "1"]'], ["beta", "1"]),
        (["1 5", "0 1", "1"], ["acme"]),  # one that is none of them is asked for again
    ],
)
def test_several_of_a_list_are_picked_by_their_numbers(monkeypatch, capsys, typed, given):
    asked, raw = answers(monkeypatch, *typed), {}
    (f,) = describe(SeveralParams)
    ask_missing(raw, [f], listing("acme", "beta", "gamma", "gamma, delta"))
    assert cli_value(raw["tenants"], f.type) == given
    says = "tenants (Which) [several: 1 2, or names with a comma between]: "
    assert len(asked) == len(typed) and asked[0][1] == says
    assert ("pick from 1 to 4" in capsys.readouterr().out) is (len(typed) > 1)


def test_a_list_of_no_names_is_typed_as_before(monkeypatch):
    """A package's versions have commas: `httpx>=0.27,<1`."""

    @dataclasses.dataclass(frozen=True, kw_only=True)
    class Packages(Params):
        packages: tuple[str, ...] = dataclasses.field(metadata={"help": "Which."})

    asked, raw = answers(monkeypatch, "httpx>=0.27,<1"), {}
    ask_missing(raw, describe(Packages), listing())
    assert raw == {"packages": "httpx>=0.27,<1"} and asked[0][1] == "packages (Which): "


def test_several_are_parted_by_a_comma_where_there_is_no_list_too(monkeypatch):
    asked, raw = answers(monkeypatch, "red, dark blue"), {}
    (f,) = describe(SeveralParams)
    ask_missing(raw, [f], listing())
    assert cli_value(raw["tenants"], f.type) == ["red", "dark blue"]
    assert asked[0][1] == "tenants (Which) [several: with a comma between]: "


@dataclasses.dataclass(frozen=True, kw_only=True)
class OneParams(Params):
    query: str = dataclasses.field(metadata={"help": "Which.", "complete": "query"})


NUMBERED = ("1", "1e5", "2", "200", "3")  # the third is called 2, and the fifth is called 3


@pytest.mark.parametrize("cls", [OneParams, SeveralParams])
@pytest.mark.parametrize(
    ("typed", "given"),
    [
        (["3", "3)"], "2"),
        (["3", "5)"], "3"),
        (["3", "2e5"], "2e5"),  # a name, as it is
        (["2", "2)"], "1e5"),
        (["1"], "1"),  # the first is called that
        (["5"], "3"),  # none is called 5
        (["200"], "200"),
        (["4)"], "200"),
        (["9)", "4)"], "200"),
    ],
)
def test_a_number_that_is_the_place_of_one_and_the_name_of_another_is_asked_again(
    monkeypatch, capsys, cls, typed, given
):
    asked, raw = answers(monkeypatch, *typed), {}
    (f,) = describe(cls)
    ask_missing(raw, [f], listing(*NUMBERED))
    assert raw[f.name] == given and len(asked) == len(typed)
    says = "3 is two of them: 3) is 2, and 5) is called 3. Type 3) or 5)."
    assert (says in capsys.readouterr().out) is (typed[0] == "3")


def test_so_is_one_of_several_numbers(monkeypatch, capsys):
    asked, raw = answers(monkeypatch, "1 3", "1 9", "1) 3)"), {}
    (f,) = describe(SeveralParams)
    ask_missing(raw, [f], listing(*NUMBERED))
    assert raw["tenants"] == ["1", "2"] and len(asked) == 3
    assert "Type 3) or 5)." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("typed", "given", "says"),
    [
        (["4, new"], ["200", "new"], None),  # a place, and one that is not there yet
        (["new, 4), 4"], ["new", "200"], None),
        (["1, 2e5"], ["1", "2e5"], None),  # the first is called that
        (["9, new"], ["9", "new"], None),  # neither a place nor a name of these: as it is typed
        (["3, new", "3), new"], ["2", "new"], "Type 3) or 5)."),
        (["9), new", "5), new"], ["3", "new"], "pick from 1 to 5"),
    ],
)
def test_a_number_beside_a_name_goes_by_the_rule_for_one(monkeypatch, capsys, typed, given, says):
    asked, raw = answers(monkeypatch, *typed), {}
    (f,) = describe(SeveralParams)
    ask_missing(raw, [f], listing(*NUMBERED))
    assert raw["tenants"] == given and len(asked) == len(typed)
    assert says is None or says in capsys.readouterr().out


def test_a_question_with_nothing_to_offer_says_so_and_is_asked(monkeypatch, capsys):
    asked, raw = answers(monkeypatch, "x"), {}
    ask_missing(raw, describe(OneParams), listing(none="document in the trash"))
    assert capsys.readouterr().out == "  there is no document in the trash here\n"
    assert raw == {"query": "x"} and len(asked) == 1


def test_a_call_that_makes_what_it_names_is_not_told_that_there_is_none(monkeypatch, capsys):
    @dataclasses.dataclass(frozen=True, kw_only=True)
    class Makes(Params):
        table: str = dataclasses.field(
            metadata={"help": "Which.", "complete": "table", "makes": True}
        )

    raw = {}
    answers(monkeypatch, "x")
    ask_missing(raw, describe(Makes), listing(none="table"))
    assert capsys.readouterr().out == "" and raw == {"table": "x"}


@dataclasses.dataclass(frozen=True, kw_only=True)
class OneOfThemParams(Params):
    tenant: str = dataclasses.field(metadata={"help": "Which.", "complete": "tenant"})
    color: Literal["red", "blue"] = dataclasses.field(metadata={"help": "Its color."})


def test_a_param_that_takes_one_value_is_given_no_list(monkeypatch, capsys):
    """`1 2` is a name as it stands where any may be typed, and no choice where only those are."""
    asked, raw = answers(monkeypatch, "1 2", "1 2", "2"), {}
    ask_missing(raw, describe(OneOfThemParams), listing("acme", "beta", "gamma"))
    assert raw == {"tenant": "1 2", "color": "blue"}
    assert not any("several" in prompt for _, prompt in asked)
    assert capsys.readouterr().out.count("pick 1-2 or one of: red, blue") == 1


@dataclasses.dataclass(frozen=True, kw_only=True)
class EitherParams(Params):
    table: str | None = dataclasses.field(
        default=None, metadata={"help": "A table.", "ask": True, "ask_unless": ("sql",)}
    )
    sql: str | None = dataclasses.field(default=None, metadata={"help": "A query."})


def test_an_ask_field_is_not_asked_when_a_field_that_stands_in_for_it_is_given(monkeypatch):
    """`ask_unless`: a lake table is asked for when no query is given, and not when one is."""
    fields = describe(EitherParams)
    asked = answers(monkeypatch, "sales.orders")
    raw: dict[str, object] = {}
    ask_missing(raw, fields, NameFinder((), (), in_tenant=LazyRunner()))
    assert raw == {"table": "sales.orders"} and [p.split(" ")[0] for _, p in asked] == ["table"]
    asked = answers(monkeypatch)
    raw = {"sql": "SELECT 1"}
    ask_missing(raw, fields, NameFinder((), (), in_tenant=LazyRunner()))
    assert raw == {"sql": "SELECT 1"} and asked == []


# -- a field asked for after the refusal it answers ---------------------------------------------


@dataclasses.dataclass(frozen=True, kw_only=True)
class GuessParams(Params):
    kind: str | None = dataclasses.field(
        default=None,
        metadata={"help": "The kind.", "ask_after": ("KIND_REQUIRED",)},
    )


class Guess(Handler):
    """Refuse a call that gives no kind, as files refuses a file with no format."""

    name = "guess.it"
    params_cls = GuessParams
    module = "guess"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        if request.params.kind is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT, "KIND_REQUIRED", "cannot tell the kind", "Pass it."
            )
        return Outcome(report={"kind": request.params.kind})


def test_a_field_is_asked_for_after_the_refusal_its_metadata_names(acme, run, tty, monkeypatch):
    """`ask_after` in a field's metadata, as `ask` and `confirm` are: the refusal is shown,
    then the field asked for once, and the call run again with the answer."""
    guess = ModuleSpec("guess", ModuleConfig, (Guess,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, guess), raising=False)
    asked = answers(monkeypatch, "round")
    code, out, err = run("guess", "it")
    assert code == 0, err
    assert "kind: round" in out and "cannot tell the kind:" in err
    assert [p.split(" ")[0] for _, p in asked] == ["kind"]
    assert describe(GuessParams)[0].ask_after == ("KIND_REQUIRED",)
