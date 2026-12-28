"""What a notebook's cell shows of a refusal: the person's own lines, the message and the hint,
and none of toft's lines between them. A bug's error and `%xmode Verbose` show them all, whatever
else is raised looks as it did, and whoever shows errors in a way of their own goes on doing so."""

from __future__ import annotations

import re
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import IPython
import pytest
from IPython.core.interactiveshell import InteractiveShell
from jupyter_client.manager import start_new_kernel

from toft.api.errors import OperationError
from toft.core.errors import ErrorCategory, HandlerError

COLOUR = re.compile(r"\x1b\[[0-9;]*m")
CELL = "def load():\n    ask()\nload()"
OF_TOFT = """
import contextlib
import copy
def ask(): deeper()
def deeper():
    with told(): raise error
@contextlib.contextmanager
def told():  # Python's own lines stand between these two of toft's
    try: yield
    except Exception as e: raise copy.copy(e) from e.__cause__
def call(function): return function()
def refuse_after(function):
    try: function()
    except Exception as why: raise error from why
"""


@pytest.fixture
def shell(monkeypatch) -> InteractiveShell:
    shell = InteractiveShell()
    monkeypatch.setattr(IPython, "get_ipython", lambda: shell)
    return shell


@pytest.fixture
def shown(shell, capsys) -> Callable[..., str]:
    """What a cell shows that calls toft's code, which raises `error` two calls deep."""

    def show(error: Exception, code: str = CELL) -> str:
        own = types.ModuleType("toft.made_up")
        own.error = error
        exec(compile(OF_TOFT, "made_up.py", "exec"), own.__dict__)
        shell.user_ns.update({name: getattr(own, name) for name in ("ask", "call", "refuse_after")})
        capsys.readouterr()
        shell.run_cell(code)
        return COLOUR.sub("", capsys.readouterr().out)

    return show


def refusal(
    kind: type[HandlerError] = OperationError, category: ErrorCategory = ErrorCategory.CONFLICT
) -> HandlerError:
    return kind(category, "TAKEN", "the name is taken", "Take another: --name OTHER")


def is_short(said: str) -> bool:
    """Whether it has the message and the hint once, and no line but the person's."""
    return (
        "TAKEN: the name is taken" in said
        and said.count("hint: Take another: --name OTHER") == 1
        and "made_up" not in said
        and "contextlib" not in said
        and "IPython" not in said
    )


@pytest.mark.parametrize("kind", [OperationError, HandlerError])
def test_a_refusal_shows_the_person_s_lines_the_message_and_the_hint_once(shown, kind):
    said = shown(refusal(kind))
    assert "load()" in said and "ask()" in said  # both of the cell's own lines
    assert is_short(said)


def test_a_refusal_without_a_hint_says_none(shown):
    said = shown(OperationError(ErrorCategory.CONFLICT, "TAKEN", "the name is taken"))
    assert "TAKEN: the name is taken" in said and "hint" not in said


@pytest.mark.parametrize("mode", ["Verbose", "a bug"])
def test_a_bug_and_a_verbose_shell_show_every_line(shown, shell, mode):
    category = ErrorCategory.INTERNAL if mode == "a bug" else ErrorCategory.CONFLICT
    if mode == "Verbose":
        shell.InteractiveTB.set_mode("Verbose")
    said = shown(refusal(category=category))
    assert "deeper" in said and "ask()" in said and "TAKEN: the name is taken" in said
    assert "run_code" not in said  # IPython leaves its own lines out, as ever


@pytest.mark.parametrize("mode", ["Plain", "Context", "Minimal"])
def test_it_is_shown_in_the_way_the_person_chose(shown, shell, mode):
    shell.InteractiveTB.set_mode(mode)
    said = shown(refusal())
    assert is_short(said) and ("load()" in said) == (mode != "Minimal")


def test_the_error_keeps_its_whole_traceback(shown):
    """Only what is shown is shorter: a debugger, a log and `raise ... from` have it all."""
    shown(refusal())
    names, at = [], sys.last_value.__traceback__
    while at is not None:
        names.append(at.tb_frame.f_code.co_name)
        at = at.tb_next
    assert names[-4:] == ["ask", "deeper", "__exit__", "told"]


# -- where the person's line is -------------------------------------------------------------------

WHERE = {
    "a nested function": ("def out():\n    def within():\n        ask()\n    within()\nout()", 3),
    "a cell that is timed": ("%%time\nn = 1\nask()", 2),
    "a line that is timed": ("%time ask()", 1),
    "after a try of the person's": ("try:\n    1 / 0\nexcept ZeroDivisionError:\n    ask()", 4),
    "raised again by the person": ("try:\n    ask()\nexcept Exception:\n    raise", 2),
    "a comprehension": ("n = 1\n[ask() for _ in range(2)]", 2),
}


@pytest.mark.parametrize("where", WHERE)
def test_it_names_the_line_of_the_person(shown, where):
    code, line = WHERE[where]
    said = shown(refusal())  # nothing of an earlier cell's
    said = shown(refusal(), code)
    assert is_short(said)
    assert re.search(rf"(-> *{line} .*ask\(\)|:{line}\b|line {line}\b)", said), said
    assert ("ZeroDivisionError" in said) == ("1 / 0" in code)  # what they were in the midst of


def test_the_line_of_a_file_of_the_person_s_is_there(shown, shell, tmp_path, monkeypatch):
    (tmp_path / "my_reports.py").write_text("def monthly(ask):\n    return ask()\n", "utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.delitem(sys.modules, "my_reports", raising=False)
    said = shown(refusal(), "import my_reports\nmy_reports.monthly(ask)")
    assert is_short(said) and "return ask()" in said and "my_reports.monthly(ask)" in said


def test_a_function_of_the_person_that_toft_called_is_there(shown):
    """Theirs before toft's lines and after them; not those of a library in between."""
    said = shown(refusal(), "def mine():\n    ask()\ncall(mine)")
    assert is_short(said) and "call(mine)" in said and re.search(r"-> *2 +ask\(\)", said)


def test_a_library_that_the_person_called_first_keeps_its_lines(shown):
    """It is between two lines of theirs, and says how one came to the other."""
    said = shown(refusal(), "import json\njson.loads('{}', object_hook=lambda _: ask())")
    assert "TAKEN: the name is taken" in said and "made_up" not in said
    assert "JSONDecoder" in said or "decoder.py" in said


def test_an_error_of_the_person_s_own_that_is_the_cause_is_there_with_its_line(shown):
    said = shown(refusal(), "def mine():\n    return {}['amount']\nrefuse_after(mine)")
    assert "KeyError: 'amount'" in said and "return {}['amount']" in said
    assert "refuse_after(mine)" in said and "TAKEN: the name is taken" in said


def test_a_refusal_that_the_person_catches_shows_nothing(shown):
    said = shown(refusal(), "try:\n    ask()\nexcept Exception as e:\n    print(e.code)")
    assert said == "TAKEN\n"


# -- what is not toft's ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["1 / 0", "%%time\n1 / 0", "ask()", "def f(:", "raise KeyError"])
def test_an_error_that_is_not_toft_s_looks_as_it_did(shown, monkeypatch, code):
    """Word for word what IPython shows without toft's say, also one that toft's code raised."""
    timed = re.compile(r"(time|times): .*")  # what `%%time` measured
    now = timed.sub("", shown(ValueError("no such day"), code))
    monkeypatch.delattr(HandlerError, "_render_traceback_")
    assert now == timed.sub("", shown(ValueError("no such day"), code)) != ""


@pytest.mark.parametrize("kind", [HandlerError, Exception])
@pytest.mark.parametrize("when", ["before", "after"])
def test_a_handler_that_somebody_set_stays_theirs(shell, shown, capsys, kind, when):
    def mine(shell, etype, value, tb, tb_offset=None):
        print("mine:", etype.__name__)

    if when == "after":
        assert is_short(shown(refusal()))  # toft showed one before it was set
    shell.set_custom_exc((kind,), mine)
    assert shown(refusal()) == "mine: OperationError\n"
    assert shell.custom_exceptions == (kind,)  # toft put nothing in its place


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_library_that_shows_errors_itself_goes_on_doing_so(shell, shown, monkeypatch, when):
    """rich's `traceback.install()` puts a function of its own in the shell's place."""
    if when == "after":
        assert is_short(shown(refusal()))
    monkeypatch.setattr(shell, "showtraceback", lambda *_, **__: print("theirs"))
    assert shown(refusal()) == "theirs\n"


def test_a_shell_that_is_not_the_program_s_own_shows_the_whole(shown, monkeypatch):
    monkeypatch.setattr(IPython, "get_ipython", lambda: None)
    said = shown(refusal())
    assert "ask()" in said and "deeper" in said and "TAKEN: the name is taken" in said


# -- a real kernel, as JupyterLab and VS Code ask one ---------------------------------------------


def test_a_kernel_tells_the_name_and_the_words_and_a_run_of_all_stops_there(tmp_path: Path):
    """The red box has `ename` and `evalue`; the cells that wait after it are not run."""
    manager, client = start_new_kernel(cwd=str(tmp_path))
    try:
        cells = [
            "import toft",
            "def mine():\n    toft.init(tenant='nobody')\nmine()",
            "print(1 + 1)",
        ]
        asked = [client.execute(cell) for cell in cells]
        replies: dict[str, dict[str, Any]] = {}
        while not replies.keys() >= {*asked}:
            reply = client.get_shell_msg(timeout=60)
            replies[reply["parent_header"]["msg_id"]] = reply["content"]
        first, refused, after = (replies[one] for one in asked)
        assert (first["status"], refused["status"], after["status"]) == ("ok", "error", "aborted")
        while (shown := client.get_iopub_msg(timeout=60))["msg_type"] != "error":
            pass
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)
    for told in (refused, shown["content"]):
        assert told["ename"] in ("OperationError", "HandlerError")
        assert told["evalue"].startswith("TENANT_NOT_FOUND: ")
        said = COLOUR.sub("", "\n".join(told["traceback"]))
        assert told["evalue"].splitlines()[0] in said and "hint: " in said
        assert "toft.init(tenant='nobody')" in said and "session.py" not in said
