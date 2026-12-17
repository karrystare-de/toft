"""The executor: what runs a `runs_in="runtime"` operation for main's Dispatcher.

One module provides it through `ModuleSpec.executor` (the `runtimes` module). The Dispatcher
builds it once, on the first runtime call, from that module's context, hands it every
runtime call as a `RuntimeCall`, and closes it with the Dispatcher.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from toft.core.config import ModuleConfig
from toft.dispatch.handler import Handler, Outcome, Request


@dataclass(frozen=True)
class RuntimeCall:
    """One runtime call: the parsed request, the handler class that runs it, and the module
    configs main was given (the executor sends a runtime those it needs)."""

    request: Request
    handler: type[Handler]
    configs: Mapping[str, ModuleConfig] = field(repr=False)


class Executor(Protocol):
    """Runs the runtime operations of one Dispatcher, each in a runtime."""

    def execute(self, call: RuntimeCall) -> Outcome:
        """Run the call in a runtime and return its outcome."""
        ...

    def close(self) -> None:
        """Release everything the executor holds (workers, temp space)."""
        ...
