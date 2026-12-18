"""toft-probe: a plugin that exists only for the worker's tests (on the worker's PYTHONPATH,
never installed). Each runtime operation is a fixture for one part of running a ticket in a
worker: an output value, an input value, how the call was planned, a secret, a plugin that
prints, starts a process or exits."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field

from toft.contracts import Issue
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request


@dataclass(frozen=True, kw_only=True)
class TableParams(Params):
    n: int = field(default=3, metadata={"help": "How many rows: ids 0 to n-1."})


@dataclass(frozen=True, kw_only=True)
class BigParams(Params):
    size: int = field(metadata={"help": "How many characters the report holds."})


@dataclass(frozen=True, kw_only=True)
class KeepParams(Params):
    name: str = field(default="kept", metadata={"help": "What to keep."})


@dataclass(frozen=True, kw_only=True)
class ExitParams(Params):
    code: int = field(metadata={"help": "The exit code."})
    hard: bool = field(default=False, metadata={"help": "os._exit instead of sys.exit."})


@dataclass(frozen=True, kw_only=True)
class EscapeParams(Params):
    kind: str = field(metadata={"help": "interrupt (KeyboardInterrupt) or base (ProbeEscape)."})


class ProbeEscape(BaseException):
    """A plugin's own BaseException: not an Exception, so `except Exception` lets it by."""


class _Runtime(Handler):
    module = "probe"
    safety_tier = "S0"
    runs_in = "runtime"


class Table(_Runtime):
    """Give rows as the call's value, after deferring a write."""

    name = "probe.table"
    params_cls = TableParams

    def on_handle(self, request: Request) -> Outcome:
        import pyarrow as pa

        self.context.dispatch("probe.keep")
        n = request.params.n
        value = pa.table({"id": list(range(n)), "name": [f"row {i}" for i in range(n)]})
        return Outcome(report={"rows": n}, value=value)


class NotArrow(_Runtime):
    """Give a value that is not Arrow, after deferring a write."""

    name = "probe.not_arrow"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("probe.keep")
        return Outcome(report={"rows": 1}, value={"rows": [1]})


class Big(_Runtime):
    """Give a report of `size` characters, after deferring a write."""

    name = "probe.big"
    params_cls = BigParams

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("probe.keep")
        return Outcome(report={"text": "x" * request.params.size})


class Count(_Runtime):
    """Count the rows of the call's input value."""

    name = "probe.count"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"rows": request.value.num_rows})


class When(_Runtime):
    """Report how the call was planned and who called it, and the same of a child."""

    name = "probe.when"

    def on_handle(self, request: Request) -> Outcome:
        inner = self.context.dispatch("probe.inner").report
        return Outcome(report={"outer": _seen(request), "inner": dict(inner)})


class Inner(_Runtime):
    """Report how the call was planned and who called it."""

    name = "probe.inner"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=_seen(request))


class Leak(_Runtime):
    """Run a child that leaks, read a secret, then put it everywhere a result has room for
    it: a report's value and key, a metric's name, a warning's code, message and hint, and a
    deferred write's params."""

    name = "probe.leak"

    def on_handle(self, request: Request) -> Outcome:
        import pyarrow as pa

        self.context.dispatch("probe.leak_child")
        secret = self.context.dispatch("probe.secret").report["secret"]
        self.context.dispatch("probe.keep", name=secret)
        return Outcome(
            report={"said": f"the secret is {secret}", secret: "as a key"},
            metrics={secret: 1},
            warnings=(Issue(f"SAID_{secret}", f"the secret is {secret}", f"hint {secret}"),),
            value=pa.table({"length": [len(secret)]}),
        )


class LeakChild(_Runtime):
    """Read a secret, then put it in a metric's name and a warning's code."""

    name = "probe.leak_child"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("probe.secret").report["secret"]
        return Outcome(metrics={secret: 1}, warnings=(Issue(f"SAW_{secret}", "saw it"),))


class LeakError(_Runtime):
    """Read a secret, then fail with it in the error."""

    name = "probe.leak_error"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("probe.secret").report["secret"]
        raise HandlerError(
            ErrorCategory.EXTERNAL, f"LEAKED_{secret}", f"failed with {secret}", f"hint {secret}"
        )


class LeakBug(_Runtime):
    """Read a secret, then fail with a bug whose message holds it."""

    name = "probe.leak_bug"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("probe.secret").report["secret"]
        raise RuntimeError(f"password={secret}")


class Exit(_Runtime):
    """End the worker's process, as a plugin that calls sys.exit or os._exit does."""

    name = "probe.exit"
    params_cls = ExitParams

    def on_handle(self, request: Request) -> Outcome:
        if request.params.hard:
            os._exit(request.params.code)
        sys.exit(request.params.code)


class ExitSaying(_Runtime):
    """Read a secret, then end the worker with sys.exit and a message that holds it."""

    name = "probe.exit_saying"

    def on_handle(self, request: Request) -> Outcome:
        secret = self.context.dispatch("probe.secret").report["secret"]
        sys.exit(f"pw={secret}")


class Escape(_Runtime):
    """Defer a write, run a child and read a secret, then raise a BaseException that holds
    the secret and is not an Exception."""

    name = "probe.escape"
    params_cls = EscapeParams

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("probe.keep")
        self.context.dispatch("probe.inner")
        secret = self.context.dispatch("probe.secret").report["secret"]
        if request.params.kind == "interrupt":
            raise KeyboardInterrupt(f"pw={secret}")
        raise ProbeEscape(f"pw={secret}")


class Noisy(_Runtime):
    """Write to every output there is, and start a process that prints and reads stdin."""

    name = "probe.noisy"

    def on_handle(self, request: Request) -> Outcome:
        print("noisy print", flush=True)
        sys.stderr.write("noisy stderr\n")
        sys.stderr.flush()
        os.write(1, b"noisy fd 1\n")
        os.write(2, b"noisy fd 2\n")
        child = subprocess.run(
            [sys.executable, "-c", "import sys; print('noisy child', flush=True); "
             "sys.stderr.write(repr(sys.stdin.read()))"],
            check=True,
        )  # fmt: skip
        return Outcome(report={"child": child.returncode})


class Keep(Handler):
    """A main-side write the probe defers: it never runs in a runtime."""

    name = "probe.keep"
    module = "probe"
    params_cls = KeepParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in main only
        return Outcome(report={"kept": request.params.name})


class Secret(Handler):
    """A main-side read that answers with a secret: it never runs in a runtime."""

    name = "probe.secret"
    module = "probe"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in main only
        return Outcome(report={"secret": None})


def _seen(request: Request) -> dict:
    planned = request.planned
    return {
        "run_id": request.run_id,
        "caller": request.caller,
        "planned": None if planned is None else [planned.run_id, planned.at.isoformat()],
    }


MODULE = ModuleSpec(
    "probe",
    ModuleConfig,
    (
        *(Table, NotArrow, Big, Count, When, Inner, Leak, LeakChild, LeakError, LeakBug),
        *(Exit, ExitSaying, Escape, Noisy, Keep, Secret),
    ),
)
