"""`toft use personal:NAME`: the short word for `tenant.use_here`, with its help, its Tab and what
a terminal asks for. Presets are what these tests use: the runs module keeps them."""

from __future__ import annotations

import json

import pytest

from toft import modules
from toft.cli.main import main
from toft.testing import answer_prompts

from .conftest import DEMO, MARKER

EVERY = modules.MODULES  # the tests beside these run without the plugins


@pytest.fixture(autouse=True)
def every_module(demo, monkeypatch) -> None:
    monkeypatch.setattr(modules, "MODULES", (*EVERY, DEMO))


@pytest.fixture
def personal(run, acme):
    """Make presets in personal, by name."""

    def make(*names: str, level: str = "personal") -> None:
        for name in names:
            code, out, err = run(
                "--tenant", level, "runs", "preset_save", name, "demo.say", "hi", "--color", "red"
            )
            assert code == 0, out + err

    return make


def used(run, *argv: str) -> dict:
    code, out, err = run("--tenant", "acme", "use", *argv, "--json")
    assert code == 0, out + err
    return json.loads(out)["report"]


def test_the_word_runs_the_operation(run, personal):
    personal("greet")
    looked = used(run, "personal:greet", "--dry-run")
    assert (looked["dry_run"], looked["taken"], looked["name"]) == (True, False, "greet")
    made = used(run, "personal:greet")
    assert made["id"] and made["original"] == "personal:greet"
    code, out, err = run("--tenant", "acme", "runs", "preset_run", "greet")
    assert code == 0, out + err
    code, out, _ = run("--tenant", "acme", "tenant", "use-here", "personal:greet", "--to", "hello")
    assert code == 0 and "hello" in out


def test_its_help_is_the_operation_s(capsys):
    def help_of(*argv: str) -> str:
        with pytest.raises(SystemExit) as e:
            main([*argv, "--help"])
        assert e.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    own = help_of("use")
    assert "usage: toft use" in own and "A tenant runs only what is its own" in own
    for word in ("personal:NAME", "--to", "--type", "--dry-run", "--json", "--tenant"):
        assert word in own
    assert "use Take a copy of something of personal's into this tenant" in help_of()


def test_a_taken_name_fails_with_a_command_that_works(run, personal):
    personal("greet")
    personal("greet", level="acme")
    code, out, err = run("--tenant", "acme", "use", "personal:greet")
    assert code != 0 and "error USE_NAME_TAKEN" in err
    assert "toft --tenant acme use personal:greet --to greet-2" in err
    assert used(run, "personal:greet", "--to", "greet-2")["name"] == "greet-2"


def test_the_last_one_is_the_tenant_s_and_none_of_personal_s(run, personal):
    personal("greet")
    code, _, err = run("--tenant", "acme", "use", "@last")
    assert code != 0 and "@last names no personal thing" in err


def test_a_terminal_asks_for_another_name(run, personal, tty, monkeypatch):
    personal("greet")
    personal("greet", level="acme")
    asked = answer_prompts(monkeypatch, "hello")
    code, out, err = run("--tenant", "acme", "use", "personal:greet")
    assert code == 0 and "has a preset of that name already" in err
    assert len(asked) == 1 and asked[0].startswith("to (")
    assert used(run, "personal:greet", "--dry-run", "--to", "hello")["taken"] is True


def test_a_terminal_lists_personal_s_names_when_none_is_given(run, personal, tty, monkeypatch):
    personal("greet", "bye")
    asked = answer_prompts(monkeypatch, "2")
    code, out, err = run("--tenant", "acme", "use")
    assert code == 0, err
    assert "1) personal:bye" in out and "2) personal:greet" in out and len(asked) == 1
    assert used(run, "personal:greet", "--dry-run")["taken"] is True


def test_tab_offers_the_word_personal_s_names_and_the_flags(run, personal):
    personal("greet", "bye")
    personal("mine", level="acme")

    def tab(*words: str) -> list[str]:
        code, out, err = run("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    assert "use" in tab("") and tab("us") == ["use"]
    assert tab("--tenant", "acme", "use", "") == ["personal:bye", "personal:greet"]
    assert tab("--tenant", "acme", "use", "per") == ["personal:bye", "personal:greet"]
    assert tab("--tenant", "acme", "use", "personal:g") == ["personal:greet"]
    assert tab("--tenant", "acme", "tenant", "use_here", "personal:b") == ["personal:bye"]
    assert tab("--tenant", "personal", "use", "") == []

    code, out, err = run("--tenant", "personal", "artifacts", "set_status", "bye", "archived")
    assert code == 0, out + err
    assert tab("--tenant", "acme", "use", "") == ["personal:greet"]  # the other can't be copied
    assert {"--to", "--type", "--dry-run", "--json", "--tenant"} <= set(tab("use", "--"))
    assert tab("use", "personal:greet", "--type", "p") == ["pipeline", "preset"]


def test_what_was_typed_is_not_repeated(run, personal):
    personal("greet")
    code, out, err = run("--tenant", "acme", "use", f"personal:{MARKER}")
    assert code != 0 and "USE_NOT_FOUND" in err and MARKER not in out + err
