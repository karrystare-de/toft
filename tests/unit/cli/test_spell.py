"""The command of a call that was kept (`toft.cli.spell`): read by the CLI, it is the same call,
whatever its values, and what was dropped is a placeholder."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest

from toft.cli.escaped import BATCH, ESCAPED, unescaped
from toft.cli.main import read_words
from toft.cli.spell import command
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, OperationInfo, Outcome, Request
from toft.dispatch.dispatcher import _operation_info
from toft.session import operations


@dataclass(frozen=True, kw_only=True)
class TakesParams(Params):
    name: str = field(metadata={"help": "A name.", "positional": True})
    more: str | None = field(default=None, metadata={"help": "More.", "positional": True})
    count: int = field(default=1, metadata={"help": "How many."})
    ratio: float | None = field(default=None, metadata={"help": "A ratio."})
    on: bool = field(default=True, metadata={"help": "Whether."})
    mode: Literal["a", "b"] = field(default="a", metadata={"help": "Which."})
    text: str | None = field(default=None, metadata={"help": "Text."})
    piped: str | None = field(default=None, metadata={"help": "Text or stdin.", "piped": True})
    names: tuple[str, ...] = field(default=(), metadata={"help": "Names."})
    sizes: tuple[int, ...] = field(default=(), metadata={"help": "Sizes."})
    settings: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Settings."})
    either: int | str | None = field(default=None, metadata={"help": "A number or a text."})
    password: str | None = field(default=None, metadata={"help": "A secret.", "secret": True})


class Takes(Handler):
    """Take every kind of param."""

    name = "demo.takes"
    module = "demo"
    safety_tier = "S0"
    params_cls = TakesParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


INFO: OperationInfo = _operation_info(Takes)


@dataclass(frozen=True, kw_only=True)
class PacksParams(Params):
    scope: str = field(metadata={"help": "A scope.", "positional": True})
    dir: str = field(
        default="", metadata={"help": "A folder.", "positional": True, "complete": "scope_path"}
    )
    names: tuple[str, ...] = field(metadata={"help": "Names.", "positional": True})


class Packs(Handler):
    """Take a folder that may be left out before names that may not, as `files.pack` does."""

    name = "demo.packs"
    module = "demo"
    safety_tier = "S0"
    params_cls = PacksParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


def words_of(line: str) -> list[str]:
    """The words of a line, by the rules every shell shares: bare, '...', "..."."""
    found = re.findall(r"""'([^']*)'|"([^"]*)"|(\S+)""", line)
    words = ["".join(parts) for parts in found]
    return unescaped(words[1:]) if words[:1] == [ESCAPED] else words


def read(line: str) -> dict[str, Any] | None:
    return read_words(INFO, words_of(line))


@pytest.mark.parametrize(
    ("params", "line"),
    [
        ({"name": "raw"}, "demo takes raw"),
        ({"name": "raw", "count": 1, "on": True, "text": None}, "demo takes raw"),
        ({"name": "a", "count": 5, "on": False}, "demo takes --count 5 --no-on a"),
        ({"name": "a", "count": -5}, "demo takes '--count=-5' a"),
        ({"name": "-a"}, "demo takes '--' -a"),
        ({"name": "a", "more": "b c"}, "demo takes a 'b c'"),
        ({"name": "a", "names": ["x", "y z"]}, "demo takes --names x --names 'y z' a"),
        ({"name": "a", "settings": {"host": "db", "port": 1}},
         "demo takes --settings 'host=db' --settings 'port=1' a"),
        ({"name": "a", "settings": {"id": "7"}},
         f"{ESCAPED} demo takes --settings 'id=\\u00227\\u0022' a"),
        ({"name": "a", "text": ""}, f"{ESCAPED} demo takes --text '\\z' a"),
    ],
)  # fmt: skip
def test_it_is_what_a_person_would_type(params, line):
    assert command(INFO, params) == line


def test_what_was_dropped_is_a_placeholder_at_the_end():
    line = command(INFO, {"name": "a", "count": 2}, ["password", "settings"], tenant="acme")
    end = "--settings <settings> --password <password>"
    assert line == f"--tenant acme demo takes --count 2 a {end}"
    assert command(INFO, {}, ["name"]) == "demo takes <name>"
    assert command(INFO, {"name": "a"}, tenant="acme", environment="prod") == (
        "--tenant acme --environment prod demo takes a"
    )


def test_what_is_left_of_a_dropped_param_stands_before_its_placeholder():
    line = command(INFO, {"name": "a", "settings": {"day": "@today"}}, ["settings"])
    assert line == "demo takes --settings 'day=@today' a --settings <settings>"


def test_what_is_typed_in_a_placeholders_place_is_no_escape():
    line = command(INFO, {"name": "a", "text": 'x "y"'}, ["password"])
    assert line.endswith(f" {ESCAPED} --password <password>")
    typed = line.replace("<password>", "'n\\new\\q'")
    assert read(typed) == {"name": "a", "text": 'x "y"', "password": "n\\new\\q"}


def test_a_placeholder_has_no_place_after_words_that_begin_with_a_dash():
    with pytest.raises(HandlerError) as refused:
        command(INFO, {"name": "-a"}, ["password"])
    assert refused.value.code == "NO_COMMAND"


def test_a_folder_left_out_before_the_names_is_the_scopes_top_folder():
    packs, given = _operation_info(Packs), {"scope": "raw", "names": ["a.csv"]}
    assert command(packs, given) == "demo packs raw '.' a.csv"
    assert command(packs, {**given, "dir": "in"}) == "demo packs raw in a.csv"


def test_a_value_the_cli_reads_as_another_is_never_written():
    # where a number or a text is taken, the CLI reads a text
    assert read(command(INFO, {"name": "a", "either": "7"})) == {"name": "a", "either": "7"}
    # and `-` for a text that may be piped in reads stdin
    assert read(command(INFO, {"name": "a", "text": "-"})) == {"name": "a", "text": "-"}
    for params in ({"either": 7}, {"text": "x\ud800"}, {"piped": "-"}):
        params = {"name": "a", **params}
        with pytest.raises(HandlerError) as refused:
            command(INFO, params)
        assert refused.value.code == "NO_COMMAND" and refused.value.hint


def test_every_random_call_reads_back_as_itself_or_is_refused():
    pick = random.Random(68)
    odd = "ab1 '\"$`%!\\/\n-=,;&|<>^(){}[]@#~*?é日😀’“"

    def text() -> str:
        return "".join(pick.choices(odd, k=pick.randint(0, 9)))

    def value(depth: int = 0) -> Any:
        kinds = [text, lambda: pick.randint(-9, 9), lambda: pick.random(), lambda: None]
        kinds += [lambda: True, lambda: pick.choice(["7", "true", "null", "1.0", "[1]", "none"])]
        if depth < 2:
            kinds.append(lambda: [value(depth + 1) for _ in range(pick.randint(0, 3))])
            kinds.append(lambda: {text(): value(depth + 1) for _ in range(pick.randint(0, 3))})
        return pick.choice(kinds)()

    written = 0
    for _ in range(400):
        params = {
            "name": text(),
            "more": pick.choice([None, text()]),
            "count": pick.randint(-99, 99),
            "ratio": pick.choice([None, 0.5, -2.0, 1e30]),
            "on": pick.random() < 0.5,
            "text": pick.choice([None, text(), "none", "null", "12"]),
            "names": [pick.choice([text(), "[1]", "none", "3"]) for _ in range(pick.randint(0, 3))],
            "sizes": [pick.randint(-9, 9) for _ in range(pick.randint(0, 3))],
            "settings": {text().strip() or "k": value() for _ in range(pick.randint(0, 3))},
            "either": pick.choice([None, "7", "x", text()]),
        }
        try:
            line = command(INFO, params)
        except HandlerError as exc:
            assert exc.code == "NO_COMMAND"
            continue
        written += 1
        said = json.loads(json.dumps(read(line)))
        for name, one in params.items():
            default = getattr(TakesParams(name=""), name)
            assert said.get(name, json.loads(json.dumps(default))) == one, line
    assert written > 350


def test_a_line_too_long_for_a_program_is_refused():
    with pytest.raises(HandlerError) as refused:
        command(INFO, {"name": "a", "text": "x" * 40_000})
    assert refused.value.code == "NO_COMMAND"
    assert command(INFO, {"name": "a", "text": "x" * 9_000})
    with pytest.raises(HandlerError):
        command(INFO, {"name": "a", "text": "x" * 9_000}, hard=BATCH)


def test_every_operation_of_toft_can_be_written_with_nothing_known(specs):
    for info in operations(specs):
        if not (info.hidden or info.child_only):
            fields = info.params_cls.__dataclass_fields__.values()
            asked = [f.name for f in fields if not f.metadata.get("internal")]
            assert command(info, {}, asked).startswith(info.name.replace(".", " ", 1))
