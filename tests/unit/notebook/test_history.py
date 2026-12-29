"""What is typed in a notebook's cells: IPython keeps it, and for a level's kernels in the level,
not in the one file of your user folder that every kernel of yours shares. Real kernels, with an
IPython folder of the test's own."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from jupyter_client.manager import KernelManager, start_new_kernel

from .conftest import ok

SECRET = "hunter2-quibble"


@pytest.fixture
def own(tmp_path, monkeypatch) -> Path:
    """The person's IPython folder: a startup file of theirs is in its profile."""
    folder = tmp_path / "ipython"
    startup = folder / "profile_default" / "startup" / "00-mine.py"
    startup.parent.mkdir(parents=True)
    startup.write_text("mine = 'from my startup file'\n", encoding="utf-8")
    monkeypatch.setenv("IPYTHONDIR", str(folder))
    for name in ("JUPYTER_CONFIG_DIR", "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    return folder


def typed(cells: list[str], variables: dict[str, str], answer: str = "") -> str:
    """What the cells print in one real kernel that gets `variables`; one that asks for something
    gets `answer`."""
    said: list[str] = []

    def shows(message: dict) -> None:
        said.append(message["content"].get("text", ""))

    manager: KernelManager
    manager, client = start_new_kernel(env={**os.environ, **variables})

    def answers(question: dict) -> None:
        client.input(answer)

    try:
        for cell in cells:
            client.execute_interactive(
                cell, timeout=60, output_hook=shows, allow_stdin=True, stdin_hook=answers
            )
    finally:
        client.stop_channels()
        manager.shutdown_kernel()
    return "".join(said)


def kept(file: Path) -> list[str]:
    """The cells in an IPython history."""
    if not file.exists():
        return []
    with contextlib.closing(sqlite3.connect(file)) as con:
        return [row[0] for row in con.execute("SELECT source_raw FROM history")]


def jupyterlabs(d, lab, scope) -> dict[str, str]:
    """What a kernel of JupyterLab gets: the server's variables, and its kernel spec's."""
    ok(d.dispatch("notebook.start"))
    env = lab.starts[0]["env"]
    spec = Path(env["JUPYTER_DATA_DIR"]) / "kernels/python3/kernel.json"
    return {**env, **json.loads(spec.read_text(encoding="utf-8"))["env"]}


def vscodes(d, lab, scope) -> dict[str, str]:
    """What a kernel of VS Code gets: the env file that its settings name."""
    ok(d.dispatch("notebook.open", vscode=True))
    lines = (scope / ".vscode/toft.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


@pytest.fixture(params=[jupyterlabs, vscodes], ids=["JupyterLab", "VS Code"])
def variables(request, own, d, lab, code, scope) -> Iterator[dict[str, str]]:
    kernels: Callable[..., dict[str, str]] = request.param
    jupyter = {"IPYTHONDIR": str(own)}
    yield {
        k: v for k, v in kernels(d, lab, scope).items() if not k.startswith("JUPYTER_")
    } | jupyter


def test_a_kernel_of_a_level_keeps_its_cells_in_the_level(variables, own, home):
    said = typed([f"secret = '{SECRET}'", "print(mine)"], variables)
    assert said.strip() == "from my startup file"  # the person's own profile is in use
    history = home / "tenants/acme/temp/ipython.sqlite"
    assert any(SECRET in cell for cell in kept(history))
    assert not kept(own / "profile_default/history.sqlite")


def test_any_other_kernel_of_mains_python_is_left_as_it_is(own, home):
    typed(["x = 1"], {})
    assert kept(own / "profile_default/history.sqlite") == ["x = 1"]


def test_a_secret_that_a_cell_asks_for_is_kept_nowhere(own, home, d, lab, code, scope):
    """The way the vault's README names: what is typed in the box is in no cell and no history."""
    ask = "import getpass\nsecret = getpass.getpass()\nprint(len(secret))"
    said = typed([ask], jupyterlabs(d, lab, scope) | {"IPYTHONDIR": str(own)}, answer=SECRET)
    assert str(len(SECRET)) in said and SECRET not in said
    history = home / "tenants/acme/temp/ipython.sqlite"
    assert kept(history) == [ask] and SECRET.encode() not in history.read_bytes()


def test_what_the_persons_own_profile_says_of_the_history_counts(own, home, d, lab, code, scope):
    mine = own / "mine.sqlite"
    setting = f"c.HistoryManager.hist_file = {str(mine)!r}\n"
    (own / "profile_default/ipython_kernel_config.py").write_text(setting, encoding="utf-8")
    typed(["x = 1"], jupyterlabs(d, lab, scope) | {"IPYTHONDIR": str(own)})
    assert kept(mine) == ["x = 1"] and not kept(home / "tenants/acme/temp/ipython.sqlite")


def test_a_kernel_of_a_level_without_its_temp_folder_starts(own, home, d, lab, code, scope):
    """A level that was just restored, opened in VS Code before any call of toft."""
    variables = jupyterlabs(d, lab, scope) | {"IPYTHONDIR": str(own)}
    temp = home / "tenants/acme/temp"
    shutil.rmtree(temp)
    assert "1" in typed(["x = 1", "print(x)"], variables)
    assert kept(temp / "ipython.sqlite") == ["x = 1", "print(x)"]


def test_a_history_that_cannot_be_opened_stops_no_kernel(own, home, d, lab, code, scope):
    variables = jupyterlabs(d, lab, scope) | {"IPYTHONDIR": str(own)}
    at = home / "tenants/acme/temp/ipython.sqlite"
    at.mkdir(parents=True)  # a folder in its place
    assert "1" in typed(["x = 1", "print(x)"], variables)
    shutil.rmtree(at.parent)
    at.parent.write_bytes(b"")  # nor can its folder be made
    assert "1" in typed(["x = 1", "print(x)"], variables)
