"""A runtime's process: started so that main can stop it, and everything it started, from
this process or any other, and so that a job's worker outlives main while a cursor's ends
with it (the design, "Sessions": jobs outlive the kernel that started them).

On Windows a venv's `python.exe` is a launcher: it starts the base interpreter as a child
and waits for it, so the pid `subprocess.Popen` knows is the launcher's, not the real
Python's. `RuntimeProcess` creates the launcher inside a job object of its own
(`toft.storage.job_objects`), so the real Python and whatever it starts are in the job too:
`kill()` ends the whole job. `poll()` and `wait()` follow the launcher, which exits after the
real Python, with its exit code.

**A main that dies as it starts one leaves nothing.** On Windows the job ends every process in
it once its last handle closes, and main holds that handle before there is a process: killed
at any moment (Windows closes its handles then), main takes the process with it. That holds
until a job's worker has its own handle (below). From there on, and on POSIX from the fork,
the process ends itself: main's end of its stdin closes with main, and a worker that reads the
end of its stdin before a whole ticket exits (`toft.worker`), as soon as its Python runs. A
main that is only slow holds the pipe open, so its worker waits. So there is never a process
for a later session to look for, and none is ever ended by a guess at whose it is.

Chosen over killing the process tree (a pid can be reused between finding a child and
killing it, and a child started in between is missed) and over starting the base
interpreter that `pyvenv.cfg` names (that relies on how the launcher sets up `sys.path`,
which CPython does not document).

**A job's worker outlives main** (`outlive_main=True`). Windows: its job is named
(`toft-job-<id>`), and a handle to it is put in the process itself right after its creation,
so the job, and its name, last as long as the process does, whatever happens to main: any
process can then end it by name (`toft.core.processes.end`, which `toft runs cancel` uses).
What it started and left running ends with it, as main sees to when it is there.
It is started away from any job object main runs in (CREATE_BREAKAWAY_FROM_JOB), so a
launcher or kernel manager that ends main's job object does not end it. Where that job object
allows no breakaway, the worker starts inside it and `ends_with_main` says so: it ends when
main's job object does, which the caller tells the person at once. POSIX: it
leads a session of its own, out of main's process group, so a kernel restart that signals
the kernel's group does not reach it.

**A cursor's worker ends with main** (the default). Windows: main alone holds its job, so when
main's handle goes (this object is collected, or main dies, killed without warning) nothing
in it keeps running. POSIX has no job to close: the worker watches its stdin while a
cursor is open (`toft.worker`), and once main's end of the pipe closes it ends its group.

On POSIX `kill()` signals the whole group while the process is not yet reaped (after that,
the group's id may belong to another process).

Ctrl-C: on Windows the process is in a new process group, without a console window of its
own; on POSIX it is out of the terminal's foreground group. Either way Ctrl-C in main's
console reaches main only, and main decides what happens to the worker.

stdin and stdout are pipes. stderr goes to `log`, a file, when one is given (a job's: it
must outlive main, and main follows it), else to a pipe that the caller must read, or the
process blocks once it is full.
"""

from __future__ import annotations

import contextlib
import platform
import subprocess
import sys
import weakref
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import unbroken
from toft.core.paths import WIN_ACCESS_DENIED
from toft.core.processes import (
    CREATE_BREAKAWAY_FROM_JOB,
    ProcessIdentity,
    end,
    kernel32,
    kill_group,
    start_or_empty,
    started_by,
)

if sys.platform == "win32":
    from toft.storage import job_objects

JOB_PREFIX = "toft-job-"  # a job's worker's job object is named this and an id
STOPS_WITHIN_S = 5  # a program of a project that was asked to end, before it is made to
_ENDING_S = 1.0  # how long a process that takes no handle any more may take to be gone
# how CPython 3.12's `Popen` calls the method that creates the process on Windows, as far as
# `RuntimeProcess._execute_child`, which takes its place, reads what it is given
_CREATED_WITH = (
    *("self", "args", "executable", "preexec_fn", "close_fds", "pass_fds", "cwd", "env"),
    *("startupinfo", "creationflags", "shell"),
    *("p2cread", "p2cwrite", "c2pread", "c2pwrite", "errread", "errwrite"),
)


def start(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    log: Path | None = None,
    outlive_main: bool = False,
) -> RuntimeProcess:
    """Start `argv` in `cwd` with exactly `env`, stdin and stdout as pipes, stderr appended to
    `log` (else a pipe). `outlive_main` for a job's worker (see the module's docstring). OSError
    when it cannot start (nothing is left running then); PYTHON_NOT_SUPPORTED, before anything
    is made, where Python's own `Popen` is not the one this module knows (Windows)."""
    return RuntimeProcess(argv, cwd=cwd, env=env, log=log, outlive_main=outlive_main)


def start_options(*, outlive_main: bool = False) -> dict[str, Any]:
    """The `subprocess.Popen` options that keep Ctrl-C and console windows away from it."""
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        if outlive_main:
            flags |= CREATE_BREAKAWAY_FROM_JOB
        return {"creationflags": flags}
    return {"start_new_session": True}


class Together:
    """A program of a project, with what it starts, for whoever ends it: uv starts a project's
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


class RuntimeProcess(subprocess.Popen[bytes]):
    """A started runtime process. `kill()` ends it and every process it started; `identity()`
    names it for another process (`toft.core.processes`)."""

    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        log: Path | None = None,
        outlive_main: bool = False,
    ) -> None:
        # only Windows has job objects: elsewhere a job's worker is named by its pid and start
        self.job_object: str | None = (
            f"{JOB_PREFIX}{new_id()}" if outlive_main and sys.platform == "win32" else None
        )
        # whether it ends with main: it does not outlive it, or main's job object holds it
        self.ends_with_main = not outlive_main
        self._job: int | None = None
        if sys.platform == "win32":
            _refuse_another_popen()
            self._job = job_objects.create(self.job_object)
            let_go = weakref.finalize(self, kernel32().CloseHandle, self._job)
        try:
            with _stderr(log) as stderr:
                self._start(argv, cwd, env, stderr, start_options(outlive_main=outlive_main))
            if self.job_object is not None:
                self._hold_own_job()
        except BaseException:  # Ctrl-C too: nothing it started may stay
            if self._child_created:  # type: ignore[attr-defined]
                self.kill()
                self.wait()
                self.close_pipes()
            if sys.platform == "win32":
                let_go()  # its job ends with this handle, and whatever is in it
            raise

    def _start(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        stderr: IO[bytes] | int,
        options: dict[str, Any],
    ) -> None:
        try:
            self._popen(argv, cwd, env, stderr, options)
        except PermissionError as exc:  # main's job allows no breakaway: start it in it
            flags = options.get("creationflags", 0)
            if getattr(exc, "winerror", None) != WIN_ACCESS_DENIED or not flags & (
                CREATE_BREAKAWAY_FROM_JOB
            ):
                raise
            options["creationflags"] = flags & ~CREATE_BREAKAWAY_FROM_JOB
            self._popen(argv, cwd, env, stderr, options)
            self.ends_with_main = True

    def _popen(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        stderr: IO[bytes] | int,
        options: dict[str, Any],
    ) -> None:
        super().__init__(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            **options,
        )

    def identity(self) -> ProcessIdentity:
        """The process as another process finds it again: its pid, when it started and, on
        Windows, its job's name (None for a cursor's: only main holds that one)."""
        return ProcessIdentity(self.pid, start_or_empty(self.pid), self.job_object)

    def kill(self) -> None:
        """End the process and what it started (the real Python behind a venv launcher, a
        driver's helpers). Harmless once it has exited."""
        if self._job is not None:
            kernel32().TerminateJobObject(self._job, 1)  # ends every process in the job
        elif sys.platform != "win32" and self.returncode is None:  # not reaped: still its pid
            kill_group(self.pid)
        super().kill()

    def close_pipes(self) -> None:
        """Close main's ends of the pipes. Call it only when no thread reads them any more:
        closing a stream another thread is reading blocks until that read returns."""
        for stream in (self.stdin, self.stdout, self.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()

    def _hold_own_job(self) -> None:
        """Put a handle to its job in the process, which outlives main from here on. One that
        has ended by itself already has nothing to hold: its exit code says why."""
        assert self._job is not None
        try:
            job_objects.give(self._job, int(self._handle))  # type: ignore[attr-defined]
        except OSError:
            try:
                self.wait(timeout=_ENDING_S)
            except subprocess.TimeoutExpired:
                pass
            else:
                return
            raise

    if sys.platform == "win32":

        def _execute_child(
            self,
            args: list[str],
            executable: None,
            preexec_fn: None,
            close_fds: bool,
            pass_fds: tuple[int, ...],
            cwd: Path,
            env: dict[str, str],
            startupinfo: None,
            creationflags: int,
            shell: bool,
            *pipes_and_posix: Any,
        ) -> None:
            """Where `subprocess.Popen` creates the process: as CPython 3.12's own, but in the
            job, which its CreateProcess can't be told. The one private method replaced, so
            that the pipes, `poll` and `wait` stay Python's; `_refuse_another_popen` sees that
            it is still called as here."""
            pipes = pipes_and_posix[:6]  # each pipe's end to read and its end to write
            stdin, _, _, stdout, _, stderr = pipes
            assert self._job is not None
            try:
                handle, self.pid = job_objects.start_in(
                    self._job,
                    subprocess.list2cmdline(args),
                    cwd=str(cwd),
                    env=env,
                    flags=creationflags,
                    std=(int(stdin), int(stdout), int(stderr)),
                )
            finally:
                self._close_pipe_fds(*pipes)  # type: ignore[attr-defined]  # its ends are its own
            self._handle = subprocess.Handle(handle)
            self._child_created = True


def _refuse_another_popen() -> None:
    """PYTHON_NOT_SUPPORTED when the `Popen` that `RuntimeProcess` extends has no
    `_execute_child`, or one with other arguments: a process would then run outside its job, or
    get the wrong pipes."""
    replaced = getattr(RuntimeProcess.__base__, "_execute_child", None)
    code = getattr(replaced, "__code__", None)
    if code is not None and code.co_varnames[: len(_CREATED_WITH)] == _CREATED_WITH:
        return
    raise HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PYTHON_NOT_SUPPORTED",
        f"Python {platform.python_version()} creates processes in a way this toft doesn't know, "
        "so no runtime can start",
        "Update toft, or run it with an earlier Python 3.12.",
    )


@contextlib.contextmanager
def _stderr(log: Path | None) -> Any:
    """What the process's stderr is: `log`, opened to append (main's copy closes once the
    process has its own), else a pipe."""
    if log is None:
        yield subprocess.PIPE
        return
    with log.open("ab") as file:
        yield file
