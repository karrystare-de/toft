"""What toft uses of the computer's programs (uv, git, VS Code's `code`), behind one interface
(`Programs`): where one is, one run to its end, and one that is asked a short question. Whoever
needs one asks `current()`; a test puts a `toft.testing.FakePrograms` in its place (`use`).

What comes of a program's words is the caller's: `projects.spawn` takes the secrets out of them and
keeps the last lines. Two starts don't come through here: a runtime's worker, which main talks to
while it runs (`procs.start`), and VS Code, which goes on by itself (`toft.core.jupyter.launch`)."""

from __future__ import annotations

import contextlib
import subprocess
import sys
import weakref
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import IO, Any, Protocol

from toft.core import jupyter
from toft.core.interrupts import unbroken
from toft.core.processes import end, kernel32, started_by
from toft.core.programs import find_program

if sys.platform == "win32":
    from toft.dispatch import job_objects

STOPS_WITHIN_S = 5  # a program that was asked to end, before it is made to
# told how to end the program, it is the block that the program runs in: `HandlerContext.waits_for`
type WaitsFor = Callable[[Callable[[], None]], AbstractContextManager[None]]


class NotThere(FileNotFoundError):
    """There is no such program to start: nothing that a program's run opens or reads is meant."""


class Programs(Protocol):
    """The computer's programs, as toft sees them."""

    def find(self, name: str) -> str | None:
        """The program `name` (`uv`, `git`, `code`), or None when it is not installed."""
        ...

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        read: Callable[[IO[bytes]], None],
        stdout: IO[bytes] | None = None,
        waits_for: WaitsFor = contextlib.nullcontext,
    ) -> int:
        """Run `argv` in `cwd` with exactly `env` and no input, and give its exit code. `read`
        gets what it prints, stdout and stderr together, as it comes, and reads it to its end;
        with `stdout` (a file) its stdout goes there, and `read` gets its stderr alone. It ends
        with all that it started when `waits_for`, which is told how before it starts, says so,
        and when `read` or a Ctrl-C raises. OSError when it can't start: `NotThere` when there is
        no such program."""
        ...

    def ask(
        self, argv: Sequence[str], *, env: Mapping[str, str], given: bytes = b"", timeout: float
    ) -> subprocess.CompletedProcess[bytes]:
        """Run `argv` with exactly `env` and `given` as its input; what it printed, byte for byte,
        and its exit code. OSError when it can't start, `subprocess.TimeoutExpired` when it takes
        longer than `timeout` seconds: it is ended then."""
        ...


class Together:
    """An outside program, with what it starts, for whoever ends it: uv, say, starts a project's
    command as a program of its own, which on Windows goes on without uv, and still writes to the
    pipe that toft reads. There the program runs nothing before it is in a job object, so whatever
    it starts is in it too, and ends with a toft that is killed. Once toft is through with it, what
    it left running goes on."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[Any] | None = None
        self._job: int | None = None
        self._ended = False

    @unbroken  # `Popen` drops what it made as a press comes, and nobody else knows of that
    def start(self, argv: Sequence[str], **options: Any) -> subprocess.Popen[Any]:
        """Start it, as `subprocess.Popen` does with `options`. One that `end` came for before is
        ended at once. A Ctrl-C is raised as this returns: the caller ends it then."""
        if sys.platform == "win32":
            options["creationflags"] = options.get("creationflags", 0) | job_objects.SUSPENDED
        process = subprocess.Popen(list(argv), **options)
        try:
            if sys.platform == "win32":
                handle = int(process._handle)  # type: ignore[attr-defined]
                with contextlib.suppress(OSError):  # a job with limits may take no other in it
                    self._job = job_objects.around(handle)
                    weakref.finalize(self, job_objects.leave, self._job)
                job_objects.run(handle)
            self._process = process
        except BaseException:  # it would wait for good
            process.kill()
            raise
        if self._ended:
            self.end()
        return process

    def end(self) -> None:
        """End them. They are asked first, as uv passes that on to the command; Windows has no
        asking. Harmless before it started and once they have ended, and from any thread."""
        self._ended = True  # first: `start` looks at it once there is a process to end
        if self._process is None:
            return
        if self._job is not None:
            kernel32().TerminateJobObject(self._job, 1)
            return
        started = [] if sys.platform == "win32" else started_by(self._process.pid)
        self._process.terminate()
        try:
            self._process.wait(STOPS_WITHIN_S)
        except subprocess.TimeoutExpired:
            self._process.kill()
        for one in started:
            end(one)

    def close(self) -> None:
        """Wait until it is over, and close its pipes. Harmless before it started."""
        if self._process is not None:
            with self._process:
                pass


class LocalPrograms:
    """The programs of the computer that toft runs on."""

    def find(self, name: str) -> str | None:
        return jupyter.find_code() if name == "code" else find_program(name)

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        read: Callable[[IO[bytes]], None],
        stdout: IO[bytes] | None = None,
        waits_for: WaitsFor = contextlib.nullcontext,
    ) -> int:
        program = Together()
        with waits_for(program.end):  # before it starts, as an end may come first
            try:
                try:
                    process = program.start(
                        argv,
                        cwd=cwd,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE if stdout is None else stdout,
                        stderr=subprocess.STDOUT if stdout is None else subprocess.PIPE,
                    )
                except FileNotFoundError as gone:
                    raise NotThere(*gone.args) from gone
                shown = process.stdout if stdout is None else process.stderr
                assert shown is not None
                read(shown)
                return process.wait()
            except BaseException:  # Ctrl-C too, from the moment there is a program
                program.end()
                raise
            finally:
                program.close()

    def ask(
        self, argv: Sequence[str], *, env: Mapping[str, str], given: bytes = b"", timeout: float
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            list(argv), env=env, input=given, capture_output=True, timeout=timeout, check=False
        )


_CURRENT: list[Programs] = [LocalPrograms()]


def current() -> Programs:
    """The programs that toft uses: the computer's, or those a test put in their place."""
    return _CURRENT[0]


def use(programs: Programs) -> Programs:
    """Put `programs` in the place of the computer's (tests); gives those it replaced."""
    replaced, _CURRENT[0] = _CURRENT[0], programs
    return replaced
