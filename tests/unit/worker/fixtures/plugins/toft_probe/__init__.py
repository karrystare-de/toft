"""toft-probe: a plugin that exists only for the worker's tests (on the worker's PYTHONPATH,
never installed). Each runtime operation is a fixture for one part of running a ticket in a
worker: an output value, an input value, how the call was planned, a secret, a plugin that
prints, starts a process or exits, and a cursor's source (`fetch_*`, over `Drip`)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import (
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Request,
)

if TYPE_CHECKING:
    import pyarrow as pa

# How long `then="wait"` and probe.job wait for the test to kill the worker, stop it or say go:
# longer than any test waits for a worker (the worker tests' TIMEOUT_S, plus a grace), so a
# test never passes because the probe gave up and the worker ended on its own.
WAIT_S = 600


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
class TextParams(Params):
    text: str = field(metadata={"help": "What to say."})


@dataclass(frozen=True, kw_only=True)
class DripParams(Params):
    n: int = field(default=6, metadata={"help": "How many rows: ids 0 to n-1, one per batch."})
    keep: str | None = field(
        default=None, metadata={"help": "Defer probe.keep(name=keep) on opening."}
    )
    say: str | None = field(
        default=None, metadata={"help": "Run the child probe.say(text=say) on opening."}
    )
    at: int | None = field(
        default=None, metadata={"help": "The row (from 0) where `then` happens."}
    )
    mark: bool = field(default=False, metadata={"help": "Mark `say` secret at row `at`, first."})
    then: (
        Literal["sneak", "fail", "interrupt", "exit", "wait", "print", "cleanup-interrupt"] | None
    ) = field(
        default=None,
        metadata={
            "help": "What happens at row `at`: 'sneak' defers a write the ticket never "
            "granted, 'fail' raises a source error, 'interrupt' KeyboardInterrupt, 'exit' "
            "calls sys.exit(3), 'wait' writes `waiting` into the temp scope and waits, "
            "'print' prints to stdout and file descriptor 1. 'cleanup-interrupt' raises "
            "KeyboardInterrupt when the source is closed instead, after it says so."
        },
    )


@dataclass(frozen=True, kw_only=True)
class JobParams(Params):
    say: str = field(default="job says hi", metadata={"help": "What it prints on stderr first."})
    wait: bool = field(default=True, metadata={"help": "Wait for `go` in the temp scope first."})
    token: str = field(default="", metadata={"help": "A secret it prints too.", "secret": True})
    leak: bool = field(
        default=False,
        metadata={
            "help": "Write `token` every raw way too: os.write to descriptors 1 and 2 (to 2 in "
            "two writes, a pause between), and from a child process."
        },
    )
    filler: int = field(default=0, metadata={"help": "Then print this many bytes of x lines."})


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


class Job(_Runtime):
    """A job: says `say` (and its secret `token`, which its log must not keep) on stderr,
    writes `waiting` into the temp scope, waits (in short sleeps, so a stop is felt at once;
    WAIT_S at most) until `go` is there, then defers probe.keep. Interrupted, it says so on
    stderr."""

    name = "probe.job"
    params_cls = JobParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobParams = request.params
        print(p.say, file=sys.stderr, flush=True)
        if p.token:
            print(f"probe token {p.token}", flush=True)  # stdout: stderr here
        if p.leak:
            _leak(p.token)
        for _ in range(p.filler // 64):
            sys.stderr.write("x" * 63 + "\n")
        sys.stderr.flush()
        temp = self.context.tenant.temp
        (temp / "waiting").touch()
        deadline = time.monotonic() + WAIT_S
        try:
            while request.params.wait and not (temp / "go").exists():
                if time.monotonic() > deadline:
                    raise HandlerError(
                        ErrorCategory.EXTERNAL, "PROBE_NO_GO", "no go came", "A test fixture."
                    )
                time.sleep(0.05)
        except KeyboardInterrupt:
            print("probe job interrupted", file=sys.stderr, flush=True)
            raise
        self.context.dispatch("probe.keep")
        return Outcome(report={"done": True})


def _leak(token: str) -> None:
    """Write `token` past Python's streams: as C code or a child process would."""
    os.write(1, f"fd1-write {token}\n".encode())
    half = len(token) // 2
    os.write(2, f"split-write {token[:half]}".encode())
    time.sleep(0.3)  # the halves reach the log's reader apart
    os.write(2, f"{token[half:]} end\n".encode())
    code = "import os; print('child-write', os.environ['PROBE_TOKEN'], flush=True)"
    env = {**os.environ, "PROBE_TOKEN": token}
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    for page in ("cp1252", "cp437", "utf-16-le", "ascii"):  # as programs that write no UTF-8 do
        data = f"{page} {token} end\n".encode(page, "replace")
        os.write(1, data[: len(data) // 2])
        time.sleep(0.05)
        os.write(2, data[len(data) // 2 :])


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


class Say(_Runtime):
    """Say the text back (a child a source runs)."""

    name = "probe.say"
    params_cls = TextParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"text": request.params.text})


class Drip(FetchHandler):
    """Rows 0 to n-1, one per batch it yields, with `then` at row `at`; it says on stderr when
    it is closed, and when the handler shuts down (a fixture for a cursor the worker serves)."""

    module = "probe"
    source_cls = DripParams

    def __init__(self) -> None:
        super().__init__()
        self.said: str | None = None

    def batches(self, params: DripParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        import pyarrow as pa

        schema = pa.schema([("id", pa.int64())])
        try:
            if params.keep is not None:
                context.dispatch("probe.keep", name=params.keep)
            if params.say is not None:
                self.said = context.dispatch("probe.say", text=params.say).report["text"]
            if not params.n:  # no rows: one empty batch with the schema
                yield pa.RecordBatch.from_pylist([], schema=schema)
            for row in range(params.n):
                if row == params.at:
                    _then(params, context)
                yield pa.RecordBatch.from_pydict({"id": [row]}, schema=schema)
        finally:
            print("probe source closed", file=sys.stderr, flush=True)
            if params.then == "cleanup-interrupt":
                raise KeyboardInterrupt  # noqa: B012 - the fixture: cleanup that is interrupted

    def source_report(self) -> Mapping[str, Any]:
        return {} if self.said is None else {"said": self.said}

    def on_shutdown(self) -> None:
        print("probe shut down", file=sys.stderr, flush=True)


def _then(params: DripParams, context: HandlerContext) -> None:
    if params.mark and params.say is not None:
        context.mark_secret(params.say)
    if params.then == "sneak":
        context.dispatch("probe.keep", name="sneak")  # a write the ticket never granted
    elif params.then == "fail":
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "DRIP_FAILED",
            "the drip source failed on purpose",
            "A test fixture: it fails where `at` says.",
        )
    elif params.then == "interrupt":
        raise KeyboardInterrupt
    elif params.then == "exit":
        sys.exit(3)
    elif params.then == "wait":  # in the middle of a batch, until the test kills the worker
        (context.tenant.temp / "waiting").touch()
        time.sleep(WAIT_S)
    elif params.then == "print":
        print("drip print", flush=True)
        os.write(1, b"drip fd 1\n")


class Keep(Handler):
    """A main-side write the probe defers: it never runs in a runtime."""

    name = "probe.keep"
    module = "probe"
    params_cls = KeepParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - runs in main only
        return Outcome(report={"kept": request.params.name})


class WritePath(_Runtime):
    """Write a file through the path main's storage.path answered while planning (scope
    `work`, `out`, to write), as a lake write does."""

    name = "probe.write_path"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("storage.path", scope="work", relative="out", write=True)
        path = res.raise_for_error().value
        (path / "a.txt").write_text("from the worker", encoding="utf-8")
        return Outcome(report={"written": str(path / "a.txt")})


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
    FetchConfig,  # a ModuleConfig, as the fetch verbs need
    (
        *(Table, Job, NotArrow, Big, Count, When, Inner, Leak, LeakChild, LeakError, LeakBug),
        *(Exit, ExitSaying, Escape, Noisy, Say, Keep, Secret, WritePath, *Drip.verbs()),
    ),
)
