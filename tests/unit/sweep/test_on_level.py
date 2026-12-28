"""A command that a hint names works as it stands, on the level that the hint is about: after
`toft --tenant NAME ...` it has that `--tenant NAME` too (`toft.cli.on_level`). The home has two
active tenants and Personal, so without it a command would ask which tenant, or mend another."""

from __future__ import annotations

import json
import re
import shlex

import pytest

from toft.cli.on_level import OnLevel
from toft.session import operations

from .test_doctor import rows

LEVELS = ("acme", "beta", "personal")


@pytest.mark.parametrize(
    ("text", "then"),
    [
        ("Run: toft lookups doctor --repair", "Run: toft --tenant one lookups doctor --repair"),
        ("`toft storage git-status`? no", "`toft storage git-status`? no"),
        ("`toft docs name_version X`", "`toft --tenant one docs name_version X`"),
        ("`toft docs name-version X`", "`toft --tenant one docs name-version X`"),
        ("See: toft doctor", "See: toft --tenant one doctor"),
        ("Put it here: toft use personal:x", "Put it here: toft --tenant one use personal:x"),
        ("toft can't read what the newer toft docs wrote", None),
        ("Make it: toft tenant create NAME. See all: toft tenant list", None),
        ("Look there: toft --tenant personal docs list", None),
        ("Look there: toft docs list --tenant personal", None),
        ("Run: toft storage --help", None),
        ("Did you mean `--limit`? Run: toft docs list --help", None),  # it needs no level
        (
            "toft --tenant personal docs list, or toft docs list; toft tenant list",
            "toft --tenant personal docs list, or toft --tenant one docs list; toft tenant list",
        ),
    ],
)
def test_a_command_is_known_by_its_words(text, then):
    ops = operations()
    assert OnLevel("one", ops).text(text) == (then or text)


@pytest.mark.parametrize("command", [("doctor",), ("lookups", "doctor")])
@pytest.mark.parametrize("as_json", [False, True])
def test_a_hint_mends_the_level_that_it_is_about(place, capsys, command, as_json):
    at = place("lookups.doctor")
    for level in LEVELS:
        with at.session(level) as s:
            s.dispatch("lookups.set", name="planted", data="walnut").raise_for_error()
        rows("lookups", "DELETE FROM lookups_words_data", level=level)(at)

    def finds(level: str) -> bool:
        said = at.toft("--tenant", level, "lookups", "doctor", capsys=capsys)
        return "SEARCH_INDEX_STALE" in said[2]

    assert all(map(finds, LEVELS))
    for n, level in enumerate(LEVELS):
        _, out, err = at.toft(*["--json"] * as_json, "--tenant", level, *command, capsys=capsys)
        ((said,),) = [set(re.findall(r"toft [^\n`\".]*lookups doctor --repair", out + err))]
        assert said == f"toft --tenant {level} lookups doctor --repair"
        assert at.toft(*shlex.split(said)[1:], capsys=capsys)[0] == 0
        assert [finds(each) for each in LEVELS] == [False] * (n + 1) + [True] * (2 - n)


@pytest.mark.parametrize(
    ("operation", "words", "says"),
    [
        ("dataset.show", ("dataset", "show", "nolake.x"), "storage list"),  # a refusal
        ("dataset.fetch_many", ("dataset", "fetch-many", "nolake.x"), "storage list"),
        ("vault.add", ("vault", "add", "new", "--platform", "sqlite"), "vault edit new"),  # a note
        ("storage.trash", ("storage", "trash", "raw"), "storage restore"),  # its way back
        ("runtimes.remove", ("runtimes", "remove", "dev", "--dry-run"), "storage gc"),
        ("runs.show", ("runs", "show", "nope"), "runs list"),
    ],
)
@pytest.mark.parametrize("as_json", [False, True])
def test_whatever_way_an_answer_says_it(place, capsys, operation, words, says, as_json):
    at = place(operation)
    _, out, err = at.toft(*["--json"] * as_json, "--tenant", "acme", *words, capsys=capsys)
    assert f"toft --tenant acme {says}" in out + err
    assert f"toft {says}" not in out + err


def test_the_question_before_a_deletion_says_it_too(place, capsys, monkeypatch):
    at = place("runtimes.remove")
    monkeypatch.setattr("toft.cli.deleting.interactive", lambda: True)
    monkeypatch.setattr("toft.cli.deleting.ask", lambda _: "n")
    code, _, err = at.toft("--tenant", "acme", "runtimes", "remove", "dev", capsys=capsys)
    assert code == 4 and "toft --tenant acme storage gc" in err


def test_the_answer_of_a_tenant_command_is_of_the_tenant_that_it_names(place, capsys):
    """`--tenant` does nothing there, and says so: its hints name no level of toft's making."""
    at = place("tenant.show")
    words = ("tenant", "delete", "beta")
    alone, there = (at.toft(*level, *words, capsys=capsys) for level in ((), ("--tenant", "acme")))
    assert "toft " in alone[2] and "--tenant acme" not in there[2].replace("--tenant has", "")


def test_without_a_level_that_was_typed_a_command_stays_as_it_is(place, capsys):
    """The same command takes the same level again."""
    _, _, err = place("runs.show").toft("runs", "show", "nope", capsys=capsys)
    assert "toft runs list" in err


def test_what_a_person_wrote_is_shown_as_they_wrote_it(place, capsys):
    at, note = place("dataset.show"), "Made by toft pipeline run daily"
    words = ("--json", "--tenant", "acme", "dataset")
    for said in (("annotate", "sales.orders", note), ("show", "sales.orders")):
        code, out, _ = at.toft(*words, *said, capsys=capsys)
        assert code == 0 and json.loads(out)["report"]["note"] == note
