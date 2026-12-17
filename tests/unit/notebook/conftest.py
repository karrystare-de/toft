"""What the notebook tests share: the tenants acme and beta (and personal), a Dispatcher on
acme with storage and the notebook module, and `jupyter`, a stand-in for JupyterLab that
starts no process and listens nowhere.

The stand-in replaces `toft.core.jupyter`'s process runner and its two HTTP calls. A start
reads the config file toft wrote (its path is the one `--config=` word on the command
line), and writes the runtime file a real server writes, `jpserver-<pid>.json` with its
token, into the runtime folder the server was given (`JUPYTER_RUNTIME_DIR`). A stopped
server no longer answers. `ok(result)` gives a success's report; `err(result, code)` a
failure's first error, which must have a hint."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core import jupyter
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.notebook import MODULE as NOTEBOOK
from toft.notebook import handlers
from toft.storage import MODULE as STORAGE


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str):
    assert result.status is Status.FAILED, result.report
    assert result.errors[0].code == code, result.errors
    assert result.errors[0].hint
    return result.errors[0]


@dataclass
class Process:
    """What `popen` gives back: a process that runs until it is stopped."""

    pid: int
    returncode: int | None = None
    interrupt: bool = False  # its first wait() raises KeyboardInterrupt, as Ctrl-C does

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.interrupt:
            self.interrupt = False
            raise KeyboardInterrupt
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode


@dataclass
class FakeJupyter:
    """Every start (its command line, folder, variables and config), every stop, and what
    the next start does: answer (the default), or exit at once writing `log` first."""

    starts: list[dict[str, Any]] = field(default_factory=list)
    stopped: list[int] = field(default_factory=list)
    exit_code: int | None = None  # the next start exits with it instead of answering
    log: str = ""  # what the next start writes to its log
    interrupt: bool = False  # the next start's wait() is stopped by Ctrl-C
    next_pid: int = 77

    def popen(self, argv: list[str], *, cwd: Path, env: dict[str, str], log: Path | None):
        (config_word,) = [w for w in argv if w.startswith("--config=")]
        config = json.loads(Path(config_word.removeprefix("--config=")).read_text("utf-8"))
        server = config["ServerApp"]
        start = {"argv": argv, "cwd": Path(cwd), "env": env, "log": log, "config": config}
        self.starts.append(start)
        if log is not None and self.log:
            log.write_text(self.log, encoding="utf-8")
        pid, self.next_pid = self.next_pid, self.next_pid + 1
        if self.exit_code is not None:
            return Process(pid, returncode=self.exit_code)
        port = server.get("port", 8888)
        info = {
            "pid": pid,
            "port": port,
            "url": f"http://127.0.0.1:{port}/",
            "token": config["IdentityProvider"]["token"],
            "root_dir": server["root_dir"],
        }
        runtime = Path(env["JUPYTER_RUNTIME_DIR"])
        (runtime / f"jpserver-{pid}.json").write_text(json.dumps(info), encoding="utf-8")
        return Process(pid, interrupt=self.interrupt)

    def alive(self, server: jupyter.Server) -> bool:
        return server.pid not in self.stopped

    def shutdown(self, server: jupyter.Server) -> None:
        self.stopped.append(server.pid)


@pytest.fixture
def home(create) -> Path:
    """TOFT_HOME with the tenants acme and beta (and personal)."""
    return create("acme", "beta")


@pytest.fixture
def scope(home) -> Path:
    """Where acme's notebooks scope lives: files/notebooks."""
    return home / "tenants/acme/files/notebooks"


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    """A Dispatcher on acme, environment dev, with storage, artifacts and the notebook
    module."""
    with Dispatcher(TenantContext.at(home, "acme", "dev"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, NOTEBOOK):
            d.register(spec)
        yield d


@pytest.fixture
def lab(monkeypatch) -> FakeJupyter:
    """JupyterLab installed, and the stand-in in place of its process and its HTTP API."""
    fake = FakeJupyter()
    monkeypatch.setattr(jupyter, "popen", fake.popen)
    monkeypatch.setattr(jupyter, "alive", fake.alive)
    monkeypatch.setattr(jupyter, "shutdown", fake.shutdown)
    monkeypatch.setattr(handlers, "installed", lambda name: True)
    return fake


@dataclass
class FakeCode:
    """VS Code's `code` command, as `jupyter.find_code` finds it and `jupyter.launch` runs
    it: each launch's argv and folder; `path` None when it is not installed."""

    path: str | None = "/opt/vscode/bin/code"
    exit_code: int = 0
    launches: list[dict[str, Any]] = field(default_factory=list)

    def launch(self, argv: list[str], *, cwd: Path) -> int:
        self.launches.append({"argv": argv, "cwd": cwd})
        return self.exit_code


@pytest.fixture
def code(monkeypatch) -> FakeCode:
    """VS Code installed (and ipykernel, which main's kernel needs), with the stand-in in
    place of its `code` command."""
    fake = FakeCode()
    monkeypatch.setattr(jupyter, "find_code", lambda: fake.path)
    monkeypatch.setattr(jupyter, "launch", fake.launch)
    monkeypatch.setattr(handlers, "installed", lambda name: True)
    return fake
