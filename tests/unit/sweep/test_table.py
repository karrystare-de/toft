"""The table of operations has a row for each, and no cell of it is empty."""

from __future__ import annotations

from toft.modules import MODULES
from toft.session import operations

from .table import RULES, main, table


def test_each_operation_has_a_word_in_each_cell():
    made = table()
    assert made.keys() == {o.name for o in operations()}
    assert made.keys() >= {h.name for m in MODULES for h in m.handlers}
    assert not [(n, rule) for n, cells in made.items() for rule in RULES if not cells[rule].strip()]


def test_it_is_printed_with_its_numbers(capsys):
    assert main(["--gaps"]) == 0
    said = capsys.readouterr().out.splitlines()
    assert said[0].startswith(f"{len(operations())} operations, ") and len(said) == 1 + len(RULES)
