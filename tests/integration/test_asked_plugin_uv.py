"""A job whose plan only asks a plugin's operation runs in a runtime built from its plan's
features, by the real uv, offline, in the real worker (ticket 73's review). `reader` is a test
plugin, found through PYTHONPATH, whose runtime operation asks `lookups.get` and names no
feature: the planner adds `lookups`, which the worker loads to answer from the ticket. In a
runtime with toft alone the same call is PLUGIN_NOT_INSTALLED.

Each runtime is a virtual environment `uv venv` makes, with this checkout's toft and the
plugin of each feature installed by `uv pip install --offline --no-deps -e` (no dependency: a
lookups job imports none). Building them takes the hatchling wheel from uv's cache, which
`uv sync` put there. Only `InlineExecutor.send` changes: it hands the ticket to a worker
process. Planning, the ticket and applying its result are toft's own.

Run it on its own: uv run pytest -m "integration and uv" tests/integration"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

import toft_lookups
from toft.contracts import RuntimeResult, Status, Ticket
from toft.core.checkout import checkout
from toft.dispatch._inline import InlineExecutor
from toft.dispatch.channel import WorkerChannel
from toft.testing import inline_session

pytestmark = [
    pytest.mark.integration,
    pytest.mark.uv,
    pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH"),
]

TIMEOUT_S = 120  # a hung uv or worker is killed, so the test fails instead of hanging
CURRENCY = {"704": "VND", "840": "USD"}

READER = '''"""A test plugin: a runtime operation that reads a lookup, planned with an ask only."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    name: str = field(metadata={"help": "The lookup to read."})


class Read(Handler):
    """Read a lookup in a job."""

    name = "reader.read"
    module = "reader"
    params_cls = ReadParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params, planner):
        planner.ask("lookups.get", name=params.name)  # and no planner.feature

    def on_handle(self, request):
        got = self.context.dispatch("lookups.get", name=request.params.name)
        return Outcome(report={"value": got.report["value"]})


MODULE = ModuleSpec("reader", ModuleConfig, (Read,))
'''


def run(argv: Sequence[str]) -> None:
    env = {**os.environ, "UV_NO_CONFIG": "1"}  # a user's uv.toml changes nothing
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=TIMEOUT_S)
    assert done.returncode == 0, f"{argv[:3]} failed (run `uv sync` once):\n{done.stderr}"


def build_runtime(folder: Path, features: Sequence[str]) -> Path:
    """A runtime's Python: toft, and the checkout's plugin of each of `features`."""
    uv, root = shutil.which("uv") or "uv", checkout()
    assert root is not None, "run the tests from the checkout"
    run([uv, "venv", "--offline", "--no-python-downloads", "--python", sys.executable, folder])
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    plugins = [root / "plugins" / f for f in features if (root / "plugins" / f).is_dir()]
    editable = [word for path in (root, *plugins) for word in ("-e", str(path))]
    run([uv, "pip", "install", "--offline", "--no-deps", "--python", str(python), *editable])
    return python


@pytest.fixture(scope="module")
def runtimes(tmp_path_factory) -> dict[str, Path]:
    """Two runtimes, each built once: toft alone, and toft with the lookups plugin."""
    root = tmp_path_factory.mktemp("runtimes")
    return {
        "toft": build_runtime(root / "toft", ()),
        "lookups": build_runtime(root / "lookups", ("lookups",)),
    }


@pytest.fixture
def plugins(tmp_path, monkeypatch) -> Iterator[Path]:
    """The folder `toft_reader` is imported from, here and in the worker. It is forgotten
    after the test, so no later test imports this copy."""
    folder = tmp_path / "plugins"
    (folder / "toft_reader").mkdir(parents=True)
    (folder / "toft_reader" / "__init__.py").write_text(READER, encoding="utf-8")
    monkeypatch.syspath_prepend(str(folder))
    yield folder
    sys.modules.pop("toft_reader", None)


def in_worker(python: Path, ticket: Ticket, plugins: Path, err: Path) -> RuntimeResult:
    """`ticket`'s result from a worker started as a runtime starts one: no TOFT_* variable,
    the temp variables at the ticket's temp scope, the test plugin on PYTHONPATH."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
    env.update(TEMP=ticket.temp, TMP=ticket.temp, TMPDIR=ticket.temp, PYTHONPATH=str(plugins))
    with err.open("wb") as stderr:
        process = subprocess.Popen(
            [str(python), "-m", "toft.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            env=env,
            cwd=ticket.temp,
        )
        timer = threading.Timer(TIMEOUT_S, process.kill)
        timer.start()
        try:
            channel = WorkerChannel(process, runtime=ticket.runtime)
            channel.send_ticket(ticket)
            result = channel.receive()
            assert process.wait(timeout=TIMEOUT_S) == 0, err.read_text(errors="replace")
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()
    assert isinstance(result, RuntimeResult)
    return result


def sending_to(
    python: Callable[[Ticket], Path], plugins: Path, err: Path, sent: list[Ticket]
) -> Callable[..., tuple[RuntimeResult, Any]]:
    """`InlineExecutor.send`, handing each ticket to a worker in the runtime `python` picks."""

    def send(self: InlineExecutor, ticket: Ticket, value: Any) -> tuple[RuntimeResult, Any]:
        sent.append(ticket)
        return in_worker(python(ticket), ticket, plugins, err), None

    return send


def read_currency(python: Callable[[Ticket], Path], plugins: Path, tmp_path, monkeypatch):
    """`reader.read(name="currency")` in a session, its ticket sent to a real worker; the
    result, and the ticket main made."""
    sent: list[Ticket] = []
    send = sending_to(python, plugins, tmp_path / "worker.err", sent)
    monkeypatch.setattr(InlineExecutor, "send", send)
    reader = importlib.import_module("toft_reader")
    with inline_session(modules=(toft_lookups.MODULE, reader.MODULE)) as s:
        assert s.dispatch("lookups.set", name="currency", data=CURRENCY).ok
        res = s.dispatch("reader.read", name="currency")
    (ticket,) = sent
    return res, ticket


def test_an_ask_alone_gives_the_job_a_runtime_with_the_plugin_it_asks(
    runtimes, plugins, tmp_path, monkeypatch
):
    def python(ticket: Ticket) -> Path:  # the runtime the plan's features make
        return runtimes["lookups" if "lookups" in ticket.features else "toft"]

    res, ticket = read_currency(python, plugins, tmp_path, monkeypatch)
    assert res.status is Status.SUCCESS, res.errors
    assert res.report == {"value": CURRENCY}  # from the ticket's answer, in the worker
    assert ticket.features == ("reader", "lookups")
    assert set(ticket.plugin_versions) == {"lookups"}


def test_a_runtime_without_the_plugin_cannot_answer_the_ask(
    runtimes, plugins, tmp_path, monkeypatch
):
    """What the features prevent: the same call in a runtime with toft alone."""
    res, _ = read_currency(lambda ticket: runtimes["toft"], plugins, tmp_path, monkeypatch)
    assert res.status is Status.FAILED
    (error,) = res.errors
    assert error.code == "PLUGIN_NOT_INSTALLED" and "toft-lookups" in error.message
