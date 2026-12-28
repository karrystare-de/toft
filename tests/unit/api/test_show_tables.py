"""How a notebook shows an Arrow table: as a result of toft, unless its owner chose another way."""

from __future__ import annotations

import subprocess
import sys

import pyarrow as pa
import pytest
from IPython.core.interactiveshell import InteractiveShell

from toft.api import show_tables, table_html, table_text

TABLE = pa.table({"id": [1, 2]})
PLACE = ("pyarrow.lib", "Table")


@pytest.fixture
def shell() -> InteractiveShell:
    return InteractiveShell()


def shown(shell: InteractiveShell) -> str:
    return shell.display_formatter.format(TABLE)[0]["text/html"]


def by_type(shell: InteractiveShell) -> None:
    shell.display_formatter.formatters["text/html"].for_type(pa.Table, lambda table: "<b>mine</b>")


def by_name(shell: InteractiveShell) -> None:
    html = shell.display_formatter.formatters["text/html"]
    html.for_type_by_name(*PLACE, lambda table: "<b>mine</b>")


def test_a_table_is_shown_as_toft_shows_one(shell):
    show_tables(shell)
    show_tables(shell)  # toft.init() again
    assert shown(shell) == table_html(TABLE)


def test_a_long_text_is_cut(shell):
    """What a cell shows stays in the notebook's file: 60 rows of 2 MB made it 200 MB."""
    show_tables(shell)
    long = pa.table({"text": ["<b>" * 700_000] * 60, "raw": [b"\0" * 2**21] * 60})
    html = shell.display_formatter.format(long)[0]["text/html"]
    assert len(html) < 200_000 and "…" in html and "… 10 more rows" in html
    assert len(table_text(long, 5)) < 1_000


def test_a_value_python_has_no_type_for_is_shown(shell, capsys):
    """A lake or a file may hold one: a moment to the nanosecond, 9999-12-31 in +07:00."""
    show_tables(shell)
    odd = pa.table(
        {
            "id": [1],
            "at": pa.array([1_700_000_000_000_000_001], pa.timestamp("ns")),
            "until": pa.array([253_402_300_799_000_000], pa.timestamp("us", "+07:00")),
        }
    )
    html = shell.display_formatter.format(odd)[0]["text/html"]
    shown = capsys.readouterr()  # IPython prints a formatter's traceback, and goes on without it
    assert shown.out + shown.err == ""
    for said in (html, table_text(odd)):
        assert "2023-11-14 22:13:20.000000001" in said and "9999-12-31 23:59:59" in said


@pytest.mark.parametrize("mine", [by_type, by_name])
@pytest.mark.parametrize("when", ["before", "after", "after one was shown"])
def test_what_its_owner_chose_stays(shell, mine, when):
    if when == "before":
        mine(shell)
    show_tables(shell)
    if when != "before":
        if when == "after one was shown":
            shown(shell)
        mine(shell)
    assert shown(shell) == "<b>mine</b>"
    show_tables(shell)
    assert shown(shell) == "<b>mine</b>"


def test_it_loads_no_pyarrow():
    said = (
        "import sys\n"
        "from IPython.core.interactiveshell import InteractiveShell\n"
        "from toft.api import show_tables\n"
        "show_tables(InteractiveShell())\n"
        "print('pyarrow' in sys.modules)"
    )
    ran = subprocess.run([sys.executable, "-c", said], capture_output=True, text=True, timeout=60)
    assert ran.stdout.strip() == "False", ran.stderr


@pytest.mark.parametrize("shell", [None, object()])
def test_without_a_notebook_there_is_nothing_to_do(shell):
    show_tables(shell)
