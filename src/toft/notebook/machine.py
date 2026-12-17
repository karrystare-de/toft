"""What the notebook module uses of the machine it runs on, behind one interface (`Machine`):
the servers' processes, whether a package can be imported in main, VS Code's `code` command,
the browser, main's installed packages and the checkout's lock. Each handler takes the
current one when it starts (`current()`); the unit tests put a fake in its place, so no unit
test reads the real machine."""

from __future__ import annotations

import importlib.metadata
import importlib.util
from pathlib import Path
from typing import Any, Protocol

from toft.core import checkout, jupyter


class Machine(Protocol):
    """The machine, as the notebook module sees it."""

    @property
    def processes(self) -> jupyter.Processes: ...

    def importable(self, name: str) -> bool: ...

    def find_code(self) -> str | None: ...

    def launch(self, argv: list[str], *, cwd: Path) -> int: ...

    def open_browser(self, page: Path) -> None: ...

    def packages(self) -> dict[str, str]: ...

    def lock(self) -> dict[str, Any] | None: ...


class LocalMachine:
    """The machine toft runs on."""

    @property
    def processes(self) -> jupyter.Processes:
        return jupyter.LOCAL

    def importable(self, name: str) -> bool:
        """Whether package `name` can be imported in main (JupyterLab is the `notebook`
        extra)."""
        return importlib.util.find_spec(name) is not None

    def find_code(self) -> str | None:
        return jupyter.find_code()

    def launch(self, argv: list[str], *, cwd: Path) -> int:
        return jupyter.launch(argv, cwd=cwd)

    def open_browser(self, page: Path) -> None:
        jupyter.open_browser(page)

    def packages(self) -> dict[str, str]:
        """Main's installed packages, by name as the distribution gives it, to version."""
        found = {}
        for dist in importlib.metadata.distributions():
            name = dist.metadata["Name"]
            if name:
                found[name] = dist.version
        return found

    def lock(self) -> dict[str, Any] | None:
        return checkout.lock()


_CURRENT: list[Machine] = [LocalMachine()]


def current() -> Machine:
    """The machine handlers use: the real one, or the fake a test put in its place."""
    return _CURRENT[0]


def use(machine: Machine) -> Machine:
    """Put `machine` in the real one's place (tests); gives the one it replaced."""
    replaced, _CURRENT[0] = _CURRENT[0], machine
    return replaced
