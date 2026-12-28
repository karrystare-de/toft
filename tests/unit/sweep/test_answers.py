"""What each operation answers when it goes well, as a person meets it: typed with `--json`,
printed for a person, and shown in a notebook."""

from __future__ import annotations

import json
import re

import pyarrow as pa
import pytest

from toft.api import facade_result, table_html
from toft.cli.render import exit_code, json_text, render
from toft.contracts import ExecutionResult
from toft.dispatch import Returns
from toft.session import operations

from .calls import PASSPHRASE, VALUES
from .level import PLANTED, Place

# one that a person runs, and that main knows the params of
OPERATIONS = [o for o in operations() if not (o.hidden or o.child_only or o.late)]
COLOUR = re.compile(r"\x1b\[")
FINDS = 5  # the exit code of a doctor that found something


def in_a_cell(at: Place, result: ExecutionResult) -> tuple[str, str]:
    """What a notebook shows of the call, and what a plain Python prompt does."""
    if at.info.returns is Returns.REPORT:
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
    result = typed.result.to_dict()
    assert {**printed, "value": 0} == {**json.loads(json_text(result)), "value": 0}
    assert exit_code(typed.result) == typed.code
    render(typed.result, as_json=False, value=typed.value)
    plain = capsys.readouterr()
    html, text = in_a_cell(at, typed.result)
    assert html and text
    for said in (typed.out, typed.err, plain.out, plain.err, html, text):
        assert not COLOUR.search(said)
        assert PLANTED not in said and PASSPHRASE not in said
    for file in level.changed():
        data = file.read_bytes()
        assert PLANTED.encode() not in data and PASSPHRASE.encode() not in data, file
