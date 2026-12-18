"""The fetch verbs on the command line: a fetch prints its table; `fetch-many` pages through
its cursor in a terminal and prints the first batch only with `--json` or outside one. The
echo source runs inline (a stand-in `runtimes` module), and the CLI keeps no run history
here (conftest: no runs module)."""

from __future__ import annotations

import builtins
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import pyarrow as pa
import pytest

import toft_echo
from toft import modules
from toft.cli.main import main
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import FetchConfig, FetchHandler, HandlerContext, ModuleSpec
from toft.dispatch._inline import InlineExecutor

from .conftest import MANAGING


def _executor(context: HandlerContext) -> InlineExecutor:
    return InlineExecutor(context)


RUNTIMES = ModuleSpec("runtimes", ModuleConfig, (), executor=_executor)
# toft's modules but its runtimes module, which the stand-in above replaces
OTHERS = tuple(m for m in MANAGING if m.name != RUNTIMES.name)


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    col: str = field(default="c", metadata={"help": "The name of the text column."})
    number: str = field(default="1", metadata={"help": "The number column's value, as text."})
    n: int = field(default=1, metadata={"help": "How many rows."})


class Probe(FetchHandler):
    """Rows whose column name and number the caller picks."""

    module = "probe"
    source_cls = ProbeParams

    def batches(self, params: ProbeParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        rows = {params.col: ["x"] * params.n, "f": [float(params.number)] * params.n}
        schema = pa.schema([(params.col, pa.string()), ("f", pa.float64())])
        yield pa.RecordBatch.from_pydict(rows, schema=schema)


PROBE = ModuleSpec("probe", FetchConfig, Probe.verbs())


@pytest.fixture(autouse=True)
def echo(demo, monkeypatch, acme) -> None:
    """toft's modules, echo, the probe and an inline runtime: what these commands see."""
    monkeypatch.setattr(modules, "MODULES", (*OTHERS, toft_echo.MODULE, PROBE, RUNTIMES))


def answers(monkeypatch, *typed: str) -> list[str]:
    """Answer each `input` prompt from `typed`, then end of input; what was asked."""
    asked: list[str] = []
    left = list(typed)

    def answer(prompt: str = "") -> str:
        asked.append(prompt)
        if not left:
            raise EOFError
        return left.pop(0)

    monkeypatch.setattr(builtins, "input", answer)
    return asked


def no_prompt(monkeypatch) -> None:
    def refuse(prompt: str = "") -> str:
        pytest.fail(f"asked {prompt!r}")

    monkeypatch.setattr(builtins, "input", refuse)


def row_ids(out: str) -> list[int]:
    """The ids of the rows a plain table printed (its first column)."""
    return [int(line.split()[0]) for line in out.splitlines() if line.split()[:1] != ["id"]]


Run = Callable[..., tuple[int, str, str]]


def test_fetch_all_prints_its_table(run: Run, no_tty, monkeypatch):
    no_prompt(monkeypatch)
    code, out, err = run("echo", "fetch-all", "--n", "3")
    assert code == 0, err
    assert out.splitlines()[0].split() == ["id", "name"]
    assert row_ids(out) == [0, 1, 2]


def test_a_fetch_with_no_rows_prints_its_columns(run: Run, no_tty):
    code, out, _ = run("echo", "fetch-one", "--n", "0")
    assert code == 0 and out == "id  name\n(no rows)\n"


def test_a_truncated_fetch_all_exits_partial_with_its_warning(run: Run, no_tty):
    code, out, err = run("echo", "fetch-all", "--n", "9", "--max-rows", "2")
    assert code == 5 and row_ids(out) == [0, 1]
    assert "TRUNCATED" in err and "echo.fetch_many" in err


def test_fetch_json_adds_the_rows_as_value(run: Run):
    code, out, _ = run("--json", "echo", "fetch-all", "--n", "2")
    data = json.loads(out)
    assert code == 0 and data["status"] == "success"
    assert data["value"] == [{"id": 0, "name": "row 0"}, {"id": 1, "name": "row 1"}]


def test_fetch_many_in_a_terminal_shows_a_batch_and_asks_for_more(run: Run, tty, monkeypatch):
    asked = answers(monkeypatch, "y", "n")
    code, out, err = run("echo", "fetch-many", "--size", "1000", "--n", "2500", "--batch", "500")
    assert code == 0, err
    assert row_ids(out) == list(range(2000))  # two batches of 1,000: then no more
    assert asked == ["more? [y/N] ", "more? [y/N] "]


def test_fetch_many_in_a_terminal_stops_asking_once_the_rows_run_out(run: Run, tty, monkeypatch):
    asked = answers(monkeypatch, "y", "yes", "y")
    code, out, _ = run("echo", "fetch_many", "--size", "10", "--n", "25")
    assert code == 0 and row_ids(out) == list(range(25))
    assert len(asked) == 2  # after the first and second batch: the third ran out


def test_fetch_many_takes_end_of_input_as_no(run: Run, tty, monkeypatch):
    answers(monkeypatch)
    code, out, _ = run("echo", "fetch-many", "--size", "10", "--n", "25")
    assert code == 0 and row_ids(out) == list(range(10))


@pytest.mark.parametrize("spelling", ["fetch-many", "fetch_many"])
def test_fetch_many_outside_a_terminal_shows_the_first_batch_only(
    run: Run, no_tty, monkeypatch, spelling
):
    no_prompt(monkeypatch)
    code, out, _ = run("echo", spelling, "--size", "10", "--n", "25")
    assert code == 0 and row_ids(out) == list(range(10))


def test_fetch_many_with_json_returns_the_first_batch_and_closes_the_cursor(
    run: Run, tty, monkeypatch
):
    no_prompt(monkeypatch)
    code, out, _ = run("--json", "echo", "fetch-many", "--size", "10", "--n", "25")
    data = json.loads(out)
    assert code == 0 and [r["id"] for r in data["value"]] == list(range(10))
    assert data["report"]["done"] is True  # closed before the command ended
    assert data["report"]["closed"] == 1 and data["metrics"]["rows"] == 10


def test_a_failed_batch_prints_its_error_and_exits_with_its_code(run: Run, tty, monkeypatch):
    answers(monkeypatch, "y")
    code, out, err = run(
        "echo", "fetch-many", "--size", "3", "--n", "25", "--fault", "fail", "--fault-at", "1"
    )
    table, report = out.split("opened:")
    assert code == 1 and row_ids(table) == [0, 1, 2]  # then what the source reported
    assert "closed: 1" in report and "cursor" not in report and "done" not in report
    assert "ECHO_SOURCE_FAILED" in err


def test_a_refused_fetch_many_prints_no_cursor_bookkeeping(run: Run, no_tty):
    code, out, err = run("echo", "fetch-many", "--size", "0", "--n", "3")
    assert code == 2 and "INVALID_PARAMS" in err and "--size" in err
    assert "cursor" not in out and "done" not in out


ESCAPES = "\x1b[2J\x1b]0;pwned\x07"  # clear the screen, set the window title


@pytest.mark.parametrize("verb", ["fetch-all", "fetch-many"])
def test_a_column_name_cannot_reach_the_terminal_as_escapes(run: Run, no_tty, verb):
    code, out, err = run("probe", verb, "--col", ESCAPES)
    assert code == 0, err
    assert "\x1b" not in out and "\x07" not in out
    assert out.splitlines()[0].startswith("\\x1b[2J\\x1b]0;pwned\\x07")


def test_a_column_name_of_an_empty_table_is_escaped_too(run: Run, no_tty):
    code, out, _ = run("probe", "fetch-one", "--col", ESCAPES, "--n", "0")
    assert code == 0 and "\x1b" not in out and out.endswith("f\n(no rows)\n")


@pytest.mark.parametrize(("number", "shown"), [("nan", None), ("inf", None), ("-inf", None)])
def test_json_carries_a_number_json_cannot_hold_as_null(run: Run, number, shown):
    code, out, _ = run("--json", "probe", "fetch-all", f"--number={number}")
    data = json.loads(out, parse_constant=lambda word: pytest.fail(f"not JSON: {word}"))
    assert code == 0 and data["value"] == [{"c": "x", "f": shown}]


def test_the_batch_the_rows_run_out_in_is_the_last_page(run: Run, tty, monkeypatch):
    asked = answers(monkeypatch, "y", "y")
    code, out, _ = run("echo", "fetch-many", "--n", "8", "--size", "4", "--batch", "4")
    assert code == 0 and row_ids(out) == list(range(8))
    assert len(asked) == 1 and "(no rows)" not in out


def test_allow_classification_takes_one_level_and_says_it_is_for_the_target_to_writes(
    run: Run, capsys
):
    with pytest.raises(SystemExit):
        main(["echo", "fetch-all", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    line = out[out.rindex("--allow-classification") :][:200]  # its help, not the usage
    assert "repeat the flag" not in line and "to=" in line
    # given twice, the last one counts, as for any flag that takes one value
    code, _, err = run(
        "echo", "fetch-all", "--n", "3", "--to", "lake.t",
        "--allow-classification", "internal", "--allow-classification", "confidential",
    )  # fmt: skip
    assert code != 0 and "NEEDS_DATASET" in err and "INVALID_PARAMS" not in err


def test_ctrl_c_at_the_prompt_closes_the_cursor_as_closing_early_does(
    run: Run, tty, monkeypatch, stored_runs
):
    """The run is a success and its effects are applied: Ctrl-C there stops the paging, and
    the command's session closes the cursor on the way out."""
    monkeypatch.setattr(
        modules,
        "MODULES",
        (*(m for m in modules.MANAGING if m.name != RUNTIMES.name), toft_echo.MODULE, RUNTIMES),
    )

    def interrupt(prompt: str = "") -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", interrupt)
    code, out, err = run("echo", "fetch-many", "--n", "9", "--size", "2", "--register", "kept")
    assert code == 130 and "interrupted" in err
    assert row_ids(out) == [0, 1]
    runs = stored_runs.in_tenant("acme")
    (cursor,) = runs("echo.fetch_many")
    assert cursor["status"] == "success"
    assert len(runs.children(cursor["id"], "artifacts.register")) == 1
