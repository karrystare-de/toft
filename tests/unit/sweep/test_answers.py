"""What each operation answers when it goes well, as a person meets it: typed with `--json`,
printed for a person, and shown in a notebook."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pyarrow as pa
import pytest

from toft.api import facade_result, table_html
from toft.cli.on_level import OnLevel
from toft.cli.render import exit_code, json_text, render
from toft.contracts import ExecutionResult
from toft.dispatch import Returns

from .calls import PASSPHRASE, VALUES, shown
from .level import PLANTED, Place

OPERATIONS = shown()
COLOUR = re.compile(r"\x1b\[")
COMMAND = re.compile(r"\btoft ([a-z][a-z-]*) ([a-z][a-z_-]*)")
IN_LEVEL = {
    (o.module, spelled)
    for o in OPERATIONS
    if o.needs_tenant
    for name in [o.name.partition(".")[2]]
    for spelled in (name, name.replace("_", "-"))
}
NO_HINT = {  # a command that is told of, for whoever reads it: nothing to type now
    "docs.kinds": {("day", "week-finish")},
    "docs.templates": {("day", "week-finish")},
    "runtimes.plugins": {("runtimes", "plugins")},
    "runtimes.show": {("runtimes", "reset"), ("runtimes", "install")},  # in the file it shows
}
FINDS = 5  # the exit code of a doctor that found something


def in_a_cell(at: Place, result: ExecutionResult) -> tuple[str, str]:
    """What a notebook shows of the call, and what a plain Python prompt does."""
    if at.info.returns in (Returns.REPORT, Returns.PREVIEW):
        shown = facade_result(result, at.info, None)  # type: ignore[arg-type]
        return shown._repr_html_(), repr(shown)
    with at.session() as s:  # a fetch: its rows are no part of what was printed
        module, verb = at.operation.split(".")
        shown = getattr(getattr(s, module), verb)(**at.params)
        if isinstance(shown, pa.Table):  # a cell shows it by `show_tables`
            return table_html(shown), str(shown)
        assert shown.to_arrow().num_rows
        return shown._repr_html_(), repr(shown)


@pytest.mark.parametrize("info", OPERATIONS, ids=lambda o: o.name)
def test_an_answer_is_the_same_wherever_it_is_read(level, place, capsys, info):
    at = place(info.name)
    words = at.words()
    if info.name in VALUES:
        typed = at.typed(*words, "--json", capsys=capsys)
        assert typed.code == 2 and typed.result.errors[0].hint
        return
    typed = at.typed("--json", *words, capsys=capsys, tty=info.needs_terminal)
    assert typed.code in (0, FINDS), (typed.out, typed.err)
    printed = json.loads(typed.out)
    result = OnLevel("acme", OPERATIONS)(typed.result).to_dict()
    assert {**printed, "value": 0} == {**json.loads(json_text(result)), "value": 0}
    assert exit_code(typed.result) == typed.code
    render(typed.result, as_json=False, value=typed.value)
    plain = capsys.readouterr()
    html, text = in_a_cell(at, typed.result)
    assert html and text
    for said in (typed.out, typed.err, plain.out, plain.err, html, text):
        assert not COLOUR.search(said)
        assert PLANTED not in said and PASSPHRASE not in said
    commands = {one for one in COMMAND.findall(typed.out + typed.err) if one in IN_LEVEL}
    assert commands == NO_HINT.get(info.name, set())  # each other one has the level that was typed
    assert typed.out.isascii()  # each other letter is written out, so none can colour anything
    for file in level.changed():
        data = file.read_bytes()
        assert PLANTED.encode() not in data and PASSPHRASE.encode() not in data, file


@pytest.mark.parametrize("colour", ["\x1b[31m", "\x9b31m"])
def test_a_colour_in_an_answer_is_shown_and_colours_nothing(place, capsys, colour):
    """toft gives its own words none. This one is in a file: `--json` has it as JSON writes it, and
    a person sees that it is there."""
    at = place("files.fetch_all")
    raw = Path(at.call("storage.path", scope="raw").report["path"])
    (raw / "orders.csv").write_text(f"id,{colour}note\n1,{colour}red\n", "utf-8")
    typed = at.typed("--json", *at.words(), capsys=capsys)
    assert typed.code == 0 and typed.out.isascii() and "\x1b" not in typed.out
    assert json.loads(typed.out)["value"] == [{"id": 1, f"{colour}note": f"{colour}red"}]
    render(typed.result, as_json=False, value=typed.value)
    for said in (capsys.readouterr().out, *in_a_cell(at, typed.result)[:1]):
        assert colour not in said and said.count("31mred") == 1
