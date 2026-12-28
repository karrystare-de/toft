"""Each operation in a notebook: typed in a cell of a real kernel, which has an event loop, a
display of its own and no terminal. What the cell shows, and what `to_arrow()` makes of it."""

from __future__ import annotations

import os
import pickle
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from jupyter_client.manager import start_new_kernel

from .calls import PASSPHRASE, shown
from .in_a_kernel import MORE
from .level import PLANTED

ROOT = Path(__file__).parents[3]
OURS = [*MORE, *(o.name for o in shown() if o.needs_tenant)]
IN_A_TERMINAL = {o.name for o in shown() if o.needs_terminal}  # it opens an editor there
PARTS = 3  # one kernel each, so that three workers share them

type Cell = Callable[..., dict[str, Any]]


@pytest.fixture
def cell(level, tmp_path, monkeypatch) -> Iterator[Cell]:
    """`cell(source)`: what a cell of one kernel shows, by its kind: `text`, `html`, `said` (what
    it printed) and `error`."""
    for name in ("IPYTHONDIR", "JUPYTER_CONFIG_DIR", "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")]))
    (tmp_path / "level").write_bytes(pickle.dumps(level))
    manager, client = start_new_kernel(cwd=str(tmp_path))

    def run(source: str) -> dict[str, Any]:
        seen: dict[str, Any] = {"said": ""}

        def shows(message: dict[str, Any]) -> None:
            content = message["content"]
            match message["msg_type"]:
                case "stream":
                    seen["said"] += content["text"]
                case "execute_result":
                    data = content["data"]
                    seen["text"], seen["html"] = data["text/plain"], data.get("text/html")
                case "error":
                    seen["error"] = f"{content['ename']}: {content['evalue']}"

        client.execute_interactive(source, timeout=120, output_hook=shows)
        return seen

    try:
        yield run
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


@pytest.mark.parametrize("part", range(PARTS))
def test_each_call_in_a_cell_shows_its_answer_and_gives_it_to_arrow(cell, tmp_path, part):
    ready = cell(
        "from tests.unit.sweep.in_a_kernel import Notebook, as_arrow\nimport toft\n"
        f"notebook = Notebook({str(tmp_path / 'level')!r})"
    )
    assert "error" not in ready, ready
    wrong: list[str] = []
    for operation in OURS[part::PARTS]:
        source = cell(f"print(notebook.call({operation!r}))\nvalue = notebook.value()")["said"]
        cell("s = toft.init(tenant='acme')")
        shows = cell(source)
        if operation in IN_A_TERMINAL:
            refused = "NO_TERMINAL: " in shows.get("error", "") and "hint: " in shows["error"]
            wrong += [] if refused else [f"{operation}: {shows}"]
            cell("notebook.done()")
            continue
        if "error" in shows or not shows.get("html"):
            wrong.append(f"{operation}: {shows}")
        arrow = cell("as_arrow(_)")
        if "error" in arrow:
            wrong.append(f"{operation}.to_arrow(): {arrow['error']}")
        kept = str(shows) + str(arrow)
        if PLANTED in kept or PASSPHRASE in kept:
            wrong.append(f"{operation}: shows a secret")
        ended = cell("notebook.done()")
        assert "error" not in ended, (operation, ended)
    assert not wrong, "\n".join(wrong)
