"""How a notebook shows an Arrow table: as a result of toft, unless its owner chose another way."""

from __future__ import annotations

import subprocess
import sys

import pyarrow as pa
import pytest
from IPython.core.interactiveshell import InteractiveShell

from toft.api import show_tables, table_html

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
