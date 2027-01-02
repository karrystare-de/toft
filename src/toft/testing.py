"""Helpers for tests of toft and its plugins.

`inline_session` is how a plugin's unit tests run its operations: through the Dispatcher and
the whole ticket path (planner, ticket, stand-ins, grants, effects, run history), in this
process, with no runtime to build. See plugins/README.md, "Tests".

What it can't prove: the job runs in the test's process, so a handler that keeps a context
in a global, or finds main's Dispatcher through `gc`, can reach main's Dispatcher here and
call past its ticket. A real runtime runs the job in a worker process where main's
Dispatcher does not exist, so only there is that path closed. A green inline test shows the
operation keeps to its ticket when it asks through its own context.

Its vault keeps secrets in a `MemorySecrets`, never the OS keyring; `add_profile` adds a
profile through `vault.add`, as a person would. `folder_link` and `remove_folder_link` make
and remove a link to a folder, as a test of a planted link needs, on every system. `run_cli`
runs the CLI in the test's process, as a terminal or not; `answer_prompts` types a terminal's
answers, and `row_ids` reads a printed table's ids. `tenant_cli` gives a plugin's CLI tests a
tenant and commands that run in inline sessions. `ok` and `failed` assert a call's result.
`RemoteBox` is a plugin with files somewhere else, for tests of a download and a shortcut, and
the smallest example of one. `refused_imports` makes packages missing for a block, as a runtime
without a plugin's driver has them. `on_each_move` acts just before each file is moved into
place, to fail a move or to make what came meanwhile, and `act_before` just before a method is
called, as another process may; `act_as_looked_up` acts as Windows is asked where a path
really is. `killed_in_a_move` is TOFT_HOME as a process leaves it that is killed while storage
moves something, and `end_before_commit` ends a real process there. `killed_mid_job` and
`finish_left_jobs` are the two halves of a job that outlives its kernel, for a call whose job
writes files, and `finish_dead_sessions` ends the sessions of the processes a test killed.
`ArrowHeld` says how much Arrow held while a block ran, for a test that rows are never all in
memory; `ctrl_c` presses Ctrl-C while one runs, and `ctrl_c_at` at each step of one that a test
asks for. `SlowDisk` makes each flush of a catalog take long, and counts those one lock is held
for; `wait_for_all` lets a test's processes start at once. `clock_at` gives a test one clock for
all of toft, which stands still until the test moves it.
`read_all` reads every file of a folder that others work in. `start_kernel` starts a real kernel.
`FakeServer` answers a plugin's HTTP requests (`toft.dispatch.http`) with `http_answer`s, and
keeps what was sent; a server a test really runs on 127.0.0.1 takes its certificate from
`server_certificate`. `Made` makes a home once for a test worker and gives each test a copy, for
one that takes long to make. `FakePrograms` is uv, git and VS Code's `code` as storage asks for
them, for its own tests.

What writes here in a TOFT_HOME or to the backups refuses the user's own, which toft takes when
TOFT_HOME or TOFT_BACKUP_DIR is not set (THE_USERS_OWN_FOLDER): a script, and a plugin's tests in a
repository of their own, set both first, as toft's root conftest.py does for each of its tests.
"""

from __future__ import annotations

import _thread
import contextlib
import errno
import functools
import io
import ipaddress
import json
import os
import re
import shutil
import signal
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from pathlib import Path
from types import CodeType, ModuleType
from typing import IO, TYPE_CHECKING, Any, ClassVar, Literal, Protocol, Self
from urllib.parse import parse_qsl

from toft import modules as known_modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import use_clock  # noqa: TID251  # for `clock_at`
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import UnbrokenEvent, unbroken
from toft.core.level_backup import Level
from toft.core.names import validate_tenant_name
from toft.core.params import Params
from toft.core.paths import is_within, long_form, resolved, same_name_key, same_path
from toft.core.scoped_paths import ScopedPath, final_path
from toft.core.tenant import HOME_VARIABLE, read_tenants, toft_home
from toft.dispatch import (
    Delivery,
    Dispatcher,
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    NullRunStore,
    OpenedBy,
    Outcome,
    Plan,
    Planner,
    RemoteFile,
    Request,
    RunStart,
    RunStore,
    RuntimeCall,
    ahead,
)
from toft.dispatch._inline import InlineExecutor
from toft.dispatch.calls import make_temp, plan_call, ticket_for
from toft.dispatch.channel import result_payload
from toft.dispatch.downloads import DownloadInto, would_write
from toft.dispatch.explain import Explain
from toft.dispatch.fetch import Ask
from toft.dispatch.files import ReadOptions
from toft.dispatch.http import Failure, Sent, TransportFailed
from toft.dispatch.jobs import grants_for, write_result
from toft.session import Session, TenantCommands, reset_process
from toft.tenants import MODULE as TENANTS

if TYPE_CHECKING:
    from jupyter_client.blocking import BlockingKernelClient
    from jupyter_client.manager import KernelManager

EXECUTOR_MODULE = "runtimes"
VAULT_MODULE = "vault"
# the links to a folder this system makes (`folder_link`): a planted one of each must be caught
LINK_KINDS: tuple[Literal["symlink", "junction"], ...] = (
    ("symlink", "junction") if sys.platform == "win32" else ("symlink",)
)

# Where toft keeps a person's own things, in the user's folder, when the variable is not set:
# `toft_home` and the backup plugin's `default_dir` say so
BACKUP_VARIABLE = "TOFT_BACKUP_DIR"
_THE_USERS_OWN = {HOME_VARIABLE: ".toft", BACKUP_VARIABLE: ".toft-backups"}


def _refuse_the_users_own(place: str | Path | None, variable: str = HOME_VARIABLE) -> None:
    """THE_USERS_OWN_FOLDER when a helper would write at `place` and that is the folder toft takes
    when `variable` is not set, or lies in it, whatever it is called there (another spelling, a
    link); None: it is not set. Each helper that writes asks here, before it makes anything."""
    name = _THE_USERS_OWN[variable]
    try:
        own = Path.home() / name
    except RuntimeError:
        return  # this process has no user
    if place and not is_within(*(same_name_key(str(resolved(one))) for one in (place, own))):
        return
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "THE_USERS_OWN_FOLDER",
        f"a test needs a {variable} of its own: here it would write into ~/{name}, the user's",
        f"Set {variable} to a folder that is the test's alone, before anything else. In a test: "
        f'monkeypatch.setenv("{variable}", str(tmp_path / "{variable.lower()}")). In a script: '
        f'os.environ["{variable}"] = tempfile.mkdtemp().',
    )


def _but_the_users_own(writes: Callable[..., Any]) -> Callable[..., Any]:
    """`writes`, a method of `Level` that changes the folder backups go to, but not the user's."""

    @functools.wraps(writes)
    def write(self: Level, *args: Any, **kwargs: Any) -> Any:
        _refuse_the_users_own(self.place, BACKUP_VARIABLE)
        return writes(self, *args, **kwargs)

    return write


# Each operation that changes that folder begins with one of these two. They ask in each process
# that imports this module, and not when a session opens: a test that makes no backup needs no
# TOFT_BACKUP_DIR, and any may list them
Level.using = _but_the_users_own(Level.using)  # type: ignore[method-assign]
Level.clear_leftovers = _but_the_users_own(Level.clear_leftovers)  # type: ignore[method-assign]


def folder_link(path: Path, target: Path, kind: Literal["symlink", "junction"] = "symlink") -> None:
    """A link at `path` to the folder `target`: a symlink, or on Windows a junction (also what
    a symlink falls back to on Windows without the right to make one)."""
    if kind == "symlink":
        try:
            path.symlink_to(target, target_is_directory=True)
            return
        except OSError:
            if sys.platform != "win32":
                raise
    import _winapi

    _winapi.CreateJunction(str(target), str(path))


def remove_folder_link(path: Path) -> None:
    """Remove the link at `path`, never what it leads to: on Windows a folder link (a junction
    or a symlink) goes with rmdir, elsewhere a symlink with unlink."""
    if sys.platform == "win32":
        os.rmdir(path)
    else:
        os.unlink(path)


class _RefusedImports:
    """A meta-path finder that fails every import of the top-level packages it names."""

    def __init__(self, names: frozenset[str]) -> None:
        self.names = names

    def find_spec(self, name: str, path: Any = None, target: Any = None) -> None:
        if name.split(".")[0] in self.names:
            raise ModuleNotFoundError(f"No module named {name!r} (refused by the test)", name=name)
        return None


@contextlib.contextmanager
def refused_imports(names: Iterable[str]) -> Iterator[None]:
    """Inside the block, the packages `names` (top-level import names, such as a plugin's
    drivers) are not installed: each import of one fails, and those imported already are
    forgotten. Afterwards `sys.modules` holds them again.

        with refused_imports(["oracledb"]):
            s.dispatch("db.probe", profile="erp")  # DRIVER_MISSING
    """
    refused = frozenset(names)
    gone = {n: m for n, m in sys.modules.items() if n.split(".")[0] in refused}
    for name in gone:
        del sys.modules[name]
    finder = _RefusedImports(refused)
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)
        sys.modules.update(gone)


def without_runtimes(specs: Iterable[ModuleSpec]) -> tuple[ModuleSpec, ...]:
    """`specs` but the runtimes module, so a stand-in with an executor of its own (a
    `ModuleSpec` named EXECUTOR_MODULE) can take its place."""
    return tuple(m for m in specs if m.name != EXECUTOR_MODULE)


class Secrets(Protocol):
    """Where the vault keeps secrets: `toft.vault.store.SecretStore`, restated because
    toft.testing reaches the vault only through its MODULE."""

    def get(self, service: str, key: str) -> str | None: ...

    def set(self, service: str, key: str, value: str) -> None: ...

    def delete(self, service: str, key: str) -> None: ...

    def unusable(self) -> str | None: ...


class MemorySecrets:
    """A vault `SecretStore` in memory: `entries` maps (service, key) to the secret, for a
    test to look at. Share one between sessions to keep their secrets."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def __repr__(self) -> str:  # never a value
        return f"MemorySecrets({len(self.entries)} entries)"

    def get(self, service: str, key: str) -> str | None:
        return self.entries.get((service, key))

    def set(self, service: str, key: str, value: str) -> None:
        self.entries[(service, key)] = value

    def delete(self, service: str, key: str) -> None:
        self.entries.pop((service, key), None)

    def unusable(self) -> str | None:
        return None  # memory always keeps


class MemoryClipboard:
    """The vault's `Clipboard` in memory, for a test to look at: its `text`, whether it is
    `kept_from_histories`, and a clock that stands still until `pass_time(seconds)`. Someone
    else copies with `someone_copies(text)`. Not `sure`: it takes a text, and can't tell. With
    `ends_with_main`, what takes it off ends with the terminal. Share one between sessions, as a
    machine does."""

    sure = True
    ends_with_main = False

    def __init__(self) -> None:
        self.text: str | None = None
        self.kept_from_histories = False
        self.now = 0.0
        self._on: _MemoryHeld | None = None

    def __repr__(self) -> str:  # never what is on it
        return "MemoryClipboard()"

    def hold(self, read: Callable[[], str], seconds: float) -> _MemoryHeld:
        text = read()
        until = self.now + seconds
        self._put(text, _MemoryHeld(self, until, self.sure, self.ends_with_main))
        self.kept_from_histories = True
        assert self._on is not None
        return self._on

    def someone_copies(self, text: str) -> None:
        self._put(text, None)
        self.kept_from_histories = False

    def _put(self, text: str, held: _MemoryHeld | None) -> None:
        if self._on is not None:
            self._on.ended = "changed"
        self.text, self._on = text, held

    def pass_time(self, seconds: float) -> None:
        self.now += seconds
        if self._on is not None and self.now >= self._on.until:
            self._on.ended, self._on, self.text = "cleared", None, None


@dataclass
class _MemoryHeld:
    """What `MemoryClipboard` holds for `vault.copy`."""

    board: MemoryClipboard
    until: float
    sure: bool
    ends_with_main: bool
    ended: str | None = None

    def state(self) -> str:
        return self.ended or ("on" if self.sure else "unknown")

    def left_s(self) -> float:
        return max(0.0, self.until - self.board.now)


def run_cli(
    argv: Sequence[str],
    capsys: Any,
    monkeypatch: Any,
    *,
    tty: bool | None = None,
    specs: Sequence[ModuleSpec] | None = None,
) -> tuple[int, str, str]:
    """`toft ARGV...` run in this process: its exit code, stdout and stderr (pytest's `capsys`
    reads them). `specs` are the modules it has, toft's own by default. With `tty`, stdin and
    stdout are a terminal or not for it; it is set at each call, as pytest swaps its own stdout
    in after the fixtures. None leaves them as they are."""
    from toft.cli import main  # the CLI imports every module's: only a CLI test needs it

    _refuse_the_users_own(toft_home())
    if tty is not None:
        monkeypatch.setattr(sys.stdin, "isatty", lambda: tty)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
    code = main(list(argv), specs)
    out, err = capsys.readouterr()
    return code, out, err


def inline_commands(monkeypatch: Any, *modules: ModuleSpec, clipboard: Any = None) -> MemorySecrets:
    """Run each of the CLI's commands on a tenant in an inline session with the modules the command
    has (`run_cli`'s `specs`) and `modules`. The sessions share the memory store returned, as a
    person's commands share the OS keyring, and `clipboard` (default a new `MemoryClipboard`), as
    they share the machine's."""
    import importlib

    _refuse_the_users_own(toft_home())
    store = MemorySecrets()
    board = clipboard or MemoryClipboard()
    commands = importlib.import_module("toft.cli.main")  # the module: the package's main is
    real = commands.runner_for  # the function

    def runner_for(needs_tenant: bool, args: Any, specs: Sequence[ModuleSpec]) -> Any:
        if not needs_tenant:
            return real(needs_tenant, args, specs)
        configs = _with_memory_store({}, specs, store, board)
        return inline_session(
            args.tenant or "acme",
            modules=modules,
            specs=specs,
            environment=args.environment,
            **configs,
        )

    monkeypatch.setattr(commands, "runner_for", runner_for)
    return store


type TenantCli = Callable[..., tuple[int, str, str]]


def tenant_cli(
    capsys: Any, monkeypatch: Any, *modules: ModuleSpec, specs: Sequence[ModuleSpec] | None = None
) -> TenantCli:
    """`cli(*argv, tty=False)` on a new tenant acme, for a plugin's `cli` fixture: the exit
    code, stdout and stderr of a command that runs with `modules` (`inline_commands`), stdin and
    stdout a terminal when `tty`. `specs` are the modules it has, as for `run_cli`."""
    code, out, err = run_cli(("tenant", "create", "acme"), capsys, monkeypatch, specs=specs)
    assert code == 0, out + err
    inline_commands(monkeypatch, *modules)

    def cli(*argv: str, tty: bool = False) -> tuple[int, str, str]:
        whole = argv if argv[:1] == ("_complete",) else ("--tenant", "acme", *argv)
        return run_cli(whole, capsys, monkeypatch, tty=tty, specs=specs)

    return cli


def ok(result: ExecutionResult) -> ExecutionResult:
    """`result`, which is a success."""
    assert result.status is Status.SUCCESS, result.errors
    return result


def finish_dead_sessions(s: Any) -> list[Issue]:
    """Finish the open sessions of every process but this one, which a test killed: what that
    warns of. `s` is a session or a Dispatcher."""
    _refuse_the_users_own((s.tenant if isinstance(s, Dispatcher) else s.context).root)
    warned: list[Issue] = []
    for held in ok(s.dispatch("sessions.list")).report["sessions"]:
        if held["pid"] != os.getpid():
            warned += ok(s.dispatch("sessions.finish", token=held["token"])).warnings
    return warned


def failed(result: ExecutionResult, code: str) -> Issue:
    """The one error of `result`, which failed with `code` and a hint."""
    assert result.status is Status.FAILED, result
    (error,) = result.errors
    assert error.code == code and error.hint, error
    return error


def answer_prompts(monkeypatch: Any, *typed: str) -> list[str]:
    """Answer each `input` prompt from `typed`, then end of input (as Ctrl-D would); the
    list of what was asked, filled as the prompts come."""
    import builtins

    asked: list[str] = []
    left = list(typed)

    def answer(prompt: str = "") -> str:
        asked.append(prompt)
        if not left:
            raise EOFError
        return left.pop(0)

    monkeypatch.setattr(builtins, "input", answer)
    return asked


def on_each_move(
    monkeypatch: Any,
    act: Callable[[str, str], None],
    calls: Sequence[str] = ("replace", "rename", "link"),
) -> None:
    """Run `act(source, target)`, their names, just before each file or folder is moved into
    place, whichever call of the system moves it: `os.replace`, or for a move that never
    replaces what is there `os.rename` on Windows and `os.link` elsewhere. What `act` raises
    fails that move; what it makes at the target is what came at the last moment. `calls`: of
    these alone."""
    for call in calls:
        real = getattr(os, call)

        def move(source: Any, target: Any, *args: Any, _real: Any = real, **kwargs: Any) -> None:
            act(Path(source).name, Path(target).name)
            _real(source, target, *args, **kwargs)

        monkeypatch.setattr(os, call, move)


@contextlib.contextmanager
def killed_in_a_move(monkeypatch: Any, *, before: Literal["rename", "commit"]) -> Iterator[Path]:
    """Gives the folder that has TOFT_HOME, when the block is over, as a process leaves it that
    is killed while storage moves something: right before the block's first rename, or right before
    the storage catalog commits the rows that go with it. The block's own call goes on and ends
    in TOFT_HOME as it is."""
    from toft.core import catalog

    home = toft_home()
    _refuse_the_users_own(home)
    left = Path(tempfile.mkdtemp(prefix="killed-", dir=home.parent)) / "toft_home"
    moves: list[str] = []

    def leave(at: str) -> None:
        if at == before and not left.exists():
            # what a process has locked can't be read on Windows: SQLite makes the first again,
            # and nobody holds the other once the process is gone
            unread = shutil.ignore_patterns("*.sqlite-shm", "*.lock")
            shutil.copytree(home, left, symlinks=True, ignore=unread)

    def moving(_source: str, _target: str) -> None:
        moves.append("rename")
        leave("rename")

    real = catalog._Transaction._run

    def run(self: Any, statement: str) -> None:
        if statement == "COMMIT" and self._catalog.NAME == "storage" and moves:
            leave("commit")
        real(self, statement)

    with monkeypatch.context() as patched:
        on_each_move(patched, moving, calls=("rename", "link"))
        patched.setattr(catalog._Transaction, "_run", run)
        yield left
    assert left.exists(), f"nothing was moved: {moves}"


def end_before_commit() -> None:
    """For a process of a test's own: it is killed, as by the system, when storage has moved
    something and is to commit the rows that go with it. `ENDED` is what it returns then."""
    from toft.core import catalog

    moved: list[str] = []
    real = catalog._Transaction._run

    def noted(call: Callable[..., None]) -> Callable[..., None]:
        def move(*args: Any, **kwargs: Any) -> None:
            call(*args, **kwargs)
            moved.append(call.__name__)

        return move

    def run(self: Any, statement: str) -> None:
        if statement == "COMMIT" and self._catalog.NAME == "storage" and moved:
            os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
        real(self, statement)

    os.rename, os.link = noted(os.rename), noted(os.link)  # type: ignore[assignment]
    catalog._Transaction._run = run  # type: ignore[method-assign]


ENDED = 15 if sys.platform == "win32" else -9  # Windows ends a process at once with SIGTERM too


def act_before(monkeypatch: Any, cls: type, method: str, act: Callable[[], Any]) -> None:
    """Run `act` once, right before the next call of `cls`'s `method`: what another process may
    do between two steps of the call under test."""
    real, waiting = getattr(cls, method), [act]

    def acting(self: Any, *args: Any, **kwargs: Any) -> Any:
        if waiting:
            waiting.pop()()  # taken off first: `act` may call the method itself
        return real(self, *args, **kwargs)

    monkeypatch.setattr(cls, method, acting)


def scope_not_registered(monkeypatch: Any) -> Callable[[ExecutionResult, str], None]:
    """The next artifact that is registered is refused once: that of a module's own scope, when the
    call under test is its first use. What comes back says that a result tells it, once."""
    register = next(
        handler
        for module in known_modules.MODULES
        for handler in module.handlers
        if handler.name == "artifacts.register"
    )

    def busy() -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")

    act_before(monkeypatch, register, "on_handle", busy)

    def told(result: ExecutionResult, scope: str) -> None:
        said = [one for one in result.warnings if one.code == "ARTIFACT_MISSING"]
        assert len(said) == 1, result.warnings
        assert f"scope {scope}'s artifact" in said[0].message and "CATALOG_BUSY" in said[0].message
        assert "toft artifacts doctor --repair" in (said[0].hint or "")

    return told


def act_as_looked_up(
    monkeypatch: Any, path: Path, act: Callable[[], Any], *, after: bool = False
) -> None:
    """Run `act` once as Windows is asked where `path` really is, which takes it two steps: it
    opens what is there, then says where that is by now. `act` runs between the two, or with
    `after` once it has answered: what another program that renames or deletes the file does
    by chance. The answer is Windows' own. Windows only."""
    import _winapi
    import ntpath

    real, waiting = ntpath._getfinalpathname, [act]  # type: ignore[attr-defined]

    def change() -> None:
        try:
            waiting.pop()()
        except OSError as exc:  # it would pass for Windows' answer
            raise AssertionError(f"the change itself failed: {exc}") from exc

    share_all, folders_too = 0x1 | 0x2 | 0x4, 0x02000000

    def looked(asked: str) -> str:
        if not waiting or not same_path(asked, path):
            return real(asked)
        if after:
            found = real(asked)
            change()
            return found
        handle = _winapi.CreateFile(asked, 0, share_all, 0, _winapi.OPEN_EXISTING, folders_too, 0)
        try:
            change()
            return str(long_form(Path(final_path(handle))))
        finally:
            _winapi.CloseHandle(handle)

    monkeypatch.setattr(ntpath, "_getfinalpathname", looked)


def wait_for_all(folder: Path, me: str, count: int) -> None:
    """Wait in process `me` until each of `count` processes of a test is here: a file of each
    one's name is in `folder`."""
    (folder / me).touch()
    deadline = time.monotonic() + 120  # seconds: a loaded machine starts Python slowly
    while len(list(folder.iterdir())) < count:
        if time.monotonic() > deadline:
            raise TimeoutError(f"waited 120 s for the {count} processes of the test")
        time.sleep(0.001)


class StillClock:
    """The clock that `clock_at` gives: it stands at `at` until `move`, or until `at` is set.
    Any thread may look at it meanwhile, and none of this is lost."""

    def __init__(self, at: datetime) -> None:
        self._lock = threading.RLock()
        self._at = at

    @property
    def at(self) -> datetime:
        return self._at

    @at.setter
    def at(self, at: datetime) -> None:
        with self._lock:
            self._at = at

    def __call__(self) -> datetime:
        return self._at

    def move(self, **by: float) -> datetime:
        """So much later, as `timedelta` takes it (`days=31`), or earlier; the time it is then."""
        with self._lock:
            # in UTC: a zone's own hours are not as long where summer time begins or ends
            moved = self._at.astimezone(UTC) + timedelta(**by)
            self._at = moved.astimezone(self._at.tzinfo)
            return self._at


@contextlib.contextmanager
def clock_at(at: datetime | StillClock) -> Iterator[StillClock]:
    """While the block runs it is `at` for all of toft in this process, in every thread, and it
    stays so until the block moves the clock it is given:

        with clock_at(datetime(2026, 12, 23, 9, tzinfo=UTC)) as clock:
            ...
            clock.move(days=31)

    `at` may be a clock of the test's own too (a `StillClock` with more to it).

    **What it does not reach** stays on the computer's clock: new ids, waits, files' own times, what
    a library asks by itself (the time of a version in a lake table's log, and `now()` and
    `current_date` in the SQL that DuckDB runs), and every other process: a worker, a job, a program
    that toft starts. But what main plans for a worker or a job has the test's day there too: the
    call's `called_at`, and the names and the words for a day that are filled from it.

    Where toft compares its own time with one of these, a test that sets the clock mixes two, and
    has to put the other one right itself:

    - a worker's: history keeps the times of its runs within those of the call (`toft.dispatch`),
      so they have the test's day, and say nothing of how long the runs took;
    - DuckDB's: a rule's `freshness` goes by toft's clock, and its `sql` by DuckDB's own: for a row
      of a test's day in 2031 `seen > now()` holds (`toft_dataset.quality`);
    - a file's own time: `storage.search` by age (`toft.storage.reading`), a wheel of the package
      store that no record names (`toft.storage.envgc`), and a file that an adding to the library
      left (`toft_docs.library_doctor`);
    - the time in an id: whether a run that is not there was deleted (`toft.runs.reading`), when a
      task or an initiative was made that nothing moved since (`toft_work.moved`), and the day a
      document or a task was made (`Span.made_on`: `toft_docs.tally`, `toft_work.tally`);
    - a lake table's own log: whether a table is newer than a pipeline's last run
      (`toft_pipeline.inputs`), and how large a lake was on a day (`toft_dataset.tally`);
    - another program's: when somebody last worked in a level, which the browser says
      (`toft.console.worked`), how long a server asks to wait (`retry_after` of
      `toft.dispatch.http`), and when it received a message, for `since` (`toft_mail`)."""
    clock = at if isinstance(at, StillClock) else StillClock(at)
    replaced = use_clock(clock)
    try:
        yield clock
    finally:
        use_clock(replaced)


class Stopped:
    """What `ctrl_c` gives: `after`, the seconds from the first press to the end of the block."""

    after: float


@contextlib.contextmanager
def ctrl_c(
    when: Callable[[], bool], presses: int = 1, apart: float = 0.02, *, for_s: float = 60
) -> Iterator[Stopped]:
    """Press Ctrl-C once `when()` is true while the block runs on the main thread: `presses`
    times, `apart` seconds from one to the next, as a person who is not answered does. The
    block must end in KeyboardInterrupt; a press that comes after its end is taken here.

    A block that nothing else ends would hang the test. So when `when()` is not true within
    `for_s` seconds, or fails, the block is stopped all the same and the test fails. It fails too
    when the block has not ended `for_s` seconds after the presses: it is pressed again each
    second then, and one that has not ended after `for_s` more ends its process: pytest
    prints where each thread was then."""
    got, first, over = Stopped(), [], UnbrokenEvent()
    begun, ended, wrong = threading.Event(), UnbrokenEvent(), []

    def press() -> None:
        try:
            begun.wait()
            began = time.monotonic()
            while not ended.wait(0.01) and not when():  # so that the block has begun, too
                if time.monotonic() - began > for_s:
                    wrong.append(f"what Ctrl-C was to come after never came in {for_s} s")
                    break
        except Exception as exc:
            wrong.append(f"what Ctrl-C was to come after failed: {type(exc).__name__}: {exc}")
        first.append(time.monotonic())
        for _ in range(presses):
            _thread.interrupt_main()
            time.sleep(apart)
        if not ended.wait(for_s):
            wrong.append(f"Ctrl-C did not stop the block in {for_s} s: it was at {_main_is_at()}")
            _abort_unless_ctrl_c_ends_it(ended, for_s)
        over.set()

    threading.Thread(target=press, daemon=True).start()
    stopped = False
    begun.set()
    try:
        yield got
    except KeyboardInterrupt:
        stopped, got.after = True, time.monotonic() - first[0]
    finally:
        with contextlib.suppress(KeyboardInterrupt):
            _until_over(ended, over)
    assert not wrong, wrong[0]
    assert stopped, "Ctrl-C did not stop the block"


def _main_is_at() -> str:
    """Where the main thread is at the moment: its innermost calls, the last one first."""
    stack = traceback.extract_stack(sys._current_frames()[threading.main_thread().ident])
    return ", in ".join(_place(at.filename, at.lineno, at.name) for at in stack[:-6:-1])


def _place(file: str, line: int | None, function: str) -> str:
    return f"{Path(file).name}:{line} in {function}"


def _abort_unless_ctrl_c_ends_it(ended: threading.Event, for_s: float) -> None:
    """Press Ctrl-C each second until the block has `ended`; after `for_s` end the process, which
    is all that is left to do about a main thread that hears none. SIGABRT, as pytest's
    `faulthandler` then writes where each thread is, this name among them, to the real stderr:
    what is printed here goes to the one that pytest captures, and is lost."""
    until = time.monotonic() + for_s
    while time.monotonic() < until:
        _thread.interrupt_main()
        if ended.wait(1):
            return
    signal.raise_signal(signal.SIGABRT)


@unbroken
def _until_over(ended: UnbrokenEvent, over: UnbrokenEvent) -> None:
    """Say that the block of `ctrl_c` has `ended`, and wait until its presses are `over`."""
    ended.set()
    while not over.wait(0.05):
        pass


class Steps:
    """What `ctrl_c_at` gives: where it pressed (a file, a line and a function, for a failing
    test to show), and whether the block ended in KeyboardInterrupt."""

    def __init__(self) -> None:
        self.pressed: list[str] = []
        self.stopped = False


@contextlib.contextmanager
def ctrl_c_at(at: Callable[[], bool], *also: ModuleType) -> Iterator[Steps]:
    """Press Ctrl-C at each step of the block for which `at()` is true: it is asked at every
    one, in order. A step is a place in toft's own code, or in that of the modules `also`, run on
    the main thread, where Python answers a signal: as a function begins, as a generator goes on,
    and after a call of a function in C. So a test tries each such moment, and needs no luck:

        for step in itertools.count():
            left = itertools.count()
            with ctrl_c_at(lambda: next(left) == step) as got:
                ...
            if not got.pressed:
                break  # it has no more steps

    Python answers one at a loop's jump back too, which is left out: what `sys.monitoring`
    raises there stays `sys.exception()` for good (3.12), and changes the tests after it.
    """
    got, on, main = Steps(), sys.monitoring, threading.main_thread()
    events, tool = on.events, next(n for n in (3, 4) if on.get_tool(n) is None)
    here, others = str(Path(__file__).parent), {module.__file__ for module in also}

    def of_toft(code: CodeType) -> bool:
        name = code.co_filename
        return name in others or (name.startswith(here) and name != __file__)

    def step(code: CodeType, offset: int) -> None:
        if threading.current_thread() is main and at():
            line = next((n for start, end, n in code.co_lines() if start <= offset < end), 0)
            got.pressed.append(_place(code.co_filename, line, code.co_name))
            signal.raise_signal(signal.SIGINT)

    def begins(code: CodeType, offset: int) -> Any:
        return step(code, offset) if of_toft(code) else on.DISABLE

    def calls(code: CodeType, _offset: int, _called: Any, _first: Any) -> Any:
        return None if of_toft(code) else on.DISABLE  # it is asked for with what C returns

    def returned(code: CodeType, offset: int, _called: Any, _first: Any) -> None:
        if of_toft(code):
            step(code, offset)

    on.use_tool_id(tool, "toft.testing.ctrl_c_at")
    try:
        on.register_callback(tool, events.PY_START, begins)
        on.register_callback(tool, events.PY_RESUME, begins)
        on.register_callback(tool, events.CALL, calls)
        on.register_callback(tool, events.C_RETURN, returned)
        on.set_events(tool, events.PY_START | events.PY_RESUME | events.CALL)
        yield got
    except KeyboardInterrupt:
        got.stopped = True
    finally:
        on.set_events(tool, 0)
        on.free_tool_id(tool)
        on.restart_events()


def read_all(folder: Path, wait_s: float = 10.0) -> dict[Path, bytes]:
    """What each file under `folder` holds, for a test that looks for what no file may hold while
    a job or a session still works there. But for a lock and SQLite's `-shm`: they hold no text,
    and Windows lets nobody read one that is in use.

    SQLite takes a catalog's `-wal` away once its rows are in the catalog itself, and Windows
    refuses it meanwhile. Who had read the catalog before that would miss those rows. So when a
    file can't be read, all are read again: until each could be, for `wait_s` at most."""
    until = time.monotonic() + wait_s
    while True:
        try:
            files = [path for path in folder.rglob("*") if path.is_file()]
            return {p: p.read_bytes() for p in files if not p.name.endswith((".lock", "-shm"))}
        except (FileNotFoundError, PermissionError):
            if time.monotonic() > until:
                raise
        time.sleep(0.01)


class ArrowHeld:
    """How many bytes Arrow holds of its own while a `with` block runs: `most`, over what it
    held before. It looks every millisecond, so it can miss a short peak and never adds one."""

    def __enter__(self) -> ArrowHeld:
        import pyarrow as pa

        self._held = pa.total_allocated_bytes
        self._before, self.most = self._held(), 0
        self._over = threading.Event()
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._over.set()
        self._watcher.join()

    def _watch(self) -> None:
        while not self._over.wait(0.001):
            self.most = max(self.most, self._held() - self._before)


def damage_page(catalog: Path, table: str | None) -> None:
    """Overwrite the first page of `table` in a catalog that nobody has open, as a disk that fails
    does; None: the first of its list of empty pages, without which SQLite can't write much."""
    _refuse_the_users_own(catalog)
    with contextlib.closing(sqlite3.connect(catalog)) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        ((size,),) = con.execute("PRAGMA page_size")
        roots = dict(con.execute("SELECT name, rootpage FROM sqlite_master"))
    with open(catalog, "r+b") as file:
        file.seek(32)  # where SQLite's header names it
        empty = int.from_bytes(file.read(4))
        file.seek(((empty if table is None else roots[table]) - 1) * size)
        file.write(b"\xa5" * size)


def fill_disk(monkeypatch: Any, ends: str = "") -> None:
    """From now on every write to a file toft opened to write, and whose name ends in `ends`,
    fails as on a full disk (ENOSPC)."""

    class Full:
        def __init__(self, real: Any) -> None:
            self.real = real

        def write(self, data: Any) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, name: str) -> Any:
            return getattr(self.real, name)

        def __enter__(self) -> Any:
            self.real.__enter__()
            return self

        def __exit__(self, *exc: Any) -> Any:
            return self.real.__exit__(*exc)

    real_open = ScopedPath.open

    def full(self: ScopedPath, mode: str = "r", **more: Any) -> Any:
        file = real_open(self, mode, **more)
        return Full(file) if "w" in mode and self.name.endswith(ends) else file

    monkeypatch.setattr(ScopedPath, "open", full)


class SlowDisk:
    """From now on each flush to disk takes `seconds` in this process, where a catalog is changed
    or made. They are the flushes SQLite makes: one for a commit, a second one for the first
    commit in a new `-wal` file, two when the last connection to a catalog closes (it folds the
    `-wal` file in), and one `os.fsync` for a new catalog. A commit's come while the catalog's
    write lock is held, so other processes wait for them too.

    `flushes` counts them. `most_under("runs.sqlite")` is the most of them, to whichever file,
    that this process waited for in one transaction of that catalog: how long it holds others up
    grows with it. `patch` is a test's `monkeypatch.setattr`, as it changes `sqlite3` and `os` for
    the whole process; a process of the test's own gives `setattr`. A catalog that flushes nothing
    (`toft.core.catalog.SYNCHRONOUS` is OFF, as the root conftest.py sets it) counts none."""

    def __init__(self, patch: Callable[[Any, str, Any], None], seconds: float = 0.0) -> None:
        self.seconds, self.flushes = seconds, 0
        self._open: list[tuple[str, int]] = []  # the transactions in progress, each numbered
        self._begun = 0
        self._under: Counter[tuple[str, int]] = Counter()
        real_fsync = os.fsync

        def fsync(fd: int) -> None:
            self.flush(1)
            real_fsync(fd)

        connection = functools.partial(_SlowConnection, self)
        patch(sqlite3, "connect", functools.partial(sqlite3.connect, factory=connection))
        patch(os, "fsync", fsync)

    def most_under(self, catalog: str) -> int:
        return max((n for (name, _), n in self._under.items() if name == catalog), default=0)

    def flush(self, times: int) -> None:
        self.flushes += times
        for _ in range(times):
            self._under.update(self._open)
        time.sleep(self.seconds * times)

    def began(self, catalog: str) -> None:
        self._begun += 1
        self._open.append((catalog, self._begun))

    def ended(self, catalog: str) -> None:
        self._open.remove(next(held for held in self._open if held[0] == catalog))


class _SlowConnection(sqlite3.Connection):
    """A catalog's connection, which waits for a `SlowDisk` where SQLite flushes."""

    def __init__(self, disk: SlowDisk, database: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__(database, *args, **kwargs)
        self._disk, self._name = disk, Path(str(database)).name
        self._wal = Path(f"{database}-wal")
        self._before = 0  # `total_changes` when the transaction began

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        alone = not self.in_transaction and sql.split()[0] in ("INSERT", "UPDATE", "DELETE")
        if alone and "RETURNING" not in sql:
            self._run("BEGIN IMMEDIATE")
            try:
                done = self._run(sql, *args)
                self._flush_commit()
                self._run("COMMIT")
            except BaseException:
                if self.in_transaction:
                    self._run("ROLLBACK")
                raise
            return done
        if sql == "COMMIT":
            self._flush_commit()
        done = self._run(sql, *args)
        if alone:  # it can't be committed before its rows are read: the wait comes after it
            self._flush_commit()
        return done

    def executescript(self, sql: str) -> sqlite3.Cursor:
        self._before = -1  # a migration: one that changes no row is flushed too
        return super().executescript(sql)

    def close(self) -> None:
        held = self._flushes() and self._in_wal()
        super().close()
        if held and not self._wal.exists():  # it was the last one
            self._disk.flush(2)

    def _run(self, sql: str, *args: Any) -> sqlite3.Cursor:
        within, before = self.in_transaction, self.total_changes
        try:
            return super().execute(sql, *args)
        finally:
            if self.in_transaction and not within:
                self._disk.began(self._name)
            elif within and not self.in_transaction:
                self._disk.ended(self._name)
            if not within:
                self._before = before

    def _flush_commit(self) -> None:
        if self.total_changes != self._before and self._flushes():
            self._disk.flush(1 if self._in_wal() else 2)

    def _flushes(self) -> bool:
        return bool(super().execute("PRAGMA synchronous").fetchone()[0])

    def _in_wal(self) -> bool:
        return self._wal.exists() and self._wal.stat().st_size > 0


def python_examples(readme: Path) -> list[str]:
    """The Python a README shows in its text: each code span that calls a session (`s.`) or
    `toft.init`. A plugin's tests run each one as it is written, so none can go wrong unseen."""
    text = readme.read_text(encoding="utf-8")
    return [" ".join(code.split()) for code in re.findall(r"`((?:s\.|toft\.init\()[^`]+)`", text)]


def held_open() -> PermissionError:
    """What Windows raises for a file another program holds open."""
    exc = PermissionError(13, "in use")
    exc.winerror = 32  # type: ignore[attr-defined]
    return exc


@contextlib.contextmanager
def closed(path: Path) -> Iterator[bool]:
    """`path` as one that is another account's: this one may not read it, nor what is in it. Gives
    whether that is so: root, and some of GitHub's own accounts on Windows, may read anything."""
    may_list = "(OI)(CI)" if path.is_dir() else ""

    def rights(*words: str) -> None:
        subprocess.run(["icacls", str(path), *words], check=True, capture_output=True)

    if sys.platform == "win32":
        rights("/deny", f"*S-1-1-0:{may_list}(RD,RA)")
    else:
        before = path.stat().st_mode
        path.chmod(0)
    try:
        yield not _readable(path)
    finally:
        rights("/remove:d", "*S-1-1-0") if sys.platform == "win32" else path.chmod(before)


def _readable(path: Path) -> bool:
    try:
        os.listdir(path) if path.is_dir() else path.open("rb").close()
    except PermissionError:
        return False
    return True


def row_ids(out: str) -> list[int]:
    """The ids of the rows a plain table printed, read from its first column (the `id`
    header line left out)."""
    return [int(line.split()[0]) for line in out.splitlines() if line.split()[:1] != ["id"]]


class InlineExplain(Explain):
    """Show what a call would need and be allowed, by name, without running it.

    The stand-in for `runtimes explain`: calls run inline here, so it names no runtime and
    nothing to install. Never values; nothing is made or fetched."""

    name = f"{EXECUTOR_MODULE}.explain"
    module = EXECUTOR_MODULE


class InlineConflicts(ahead.Conflicts):
    """Refuse a job whose features can't be installed together, as `runtimes.conflicts` does."""

    name = f"{EXECUTOR_MODULE}.conflicts"
    module = EXECUTOR_MODULE


class InlineRefusals(ahead.Refusals):
    """Tell what would refuse a call, as `runtimes.refusals` does, but for its runtime."""

    name = f"{EXECUTOR_MODULE}.refusals"
    module = EXECUTOR_MODULE


class InlineEnsure(ahead.Ensure):
    """The stand-in for `runtimes.ensure`: calls run inline here, so it makes no runtime."""

    name = f"{EXECUTOR_MODULE}.ensure"
    module = EXECUTOR_MODULE


_INLINE_HANDLERS = (InlineExplain, InlineConflicts, InlineRefusals, InlineEnsure)


def _inline_executor(context: HandlerContext) -> InlineExecutor:
    return InlineExecutor(context)


# the runtimes module's stand-in for the CLI's own session (a command is given it in place of the
# real one: `specs=(*without_runtimes(modules.MODULES), INLINE_RUNTIMES)`): runtime calls run
# inline, and `runtimes explain` plans them, as in `inline_session`
INLINE_RUNTIMES = ModuleSpec(
    EXECUTOR_MODULE, ModuleConfig, _INLINE_HANDLERS, executor=_inline_executor
)


def inline_session(
    tenant: str = "t",
    *,
    modules: Sequence[ModuleSpec] = (),
    specs: Sequence[ModuleSpec] | None = None,
    environment: str | None = None,
    opened_by: OpenedBy | None = None,
    **configs: ModuleConfig,
) -> Session:
    """A session for `tenant` (created in TOFT_HOME if missing) with every module
    `toft.modules` lists, `modules`, and a stand-in `runtimes` module whose executor runs
    every runtime call inline (`InlineExecutor`, toft's own: no module may import it), and
    whose `runtimes.explain` plans a call as `toft runtimes explain` does, without the
    runtime part, as its `runtimes.ensure` and `runtimes.conflicts` do. A module in both (a
    first-party plugin's MODULE) is registered once; another module with a listed name is
    MODULE_EXISTS. `configs` are per-module configs, as for `toft.init()`.
    `specs` take the place of what `toft.modules` lists: a test's own list.
    `opened_by="console"` makes it a session of the console's, whose own calls may ask what only a
    page may (`refuse_unless_console`).
    The vault keeps its secrets where its config says (`vault=VaultConfig(secret_store=...)`,
    a `MemorySecrets` to share one between sessions); with no vault config, in a new
    `MemorySecrets`, never the OS keyring, and copies them to a new `MemoryClipboard`.
    A script sets TOFT_HOME to a folder of its own first: in the user's own, which toft takes when
    none is set, this is THE_USERS_OWN_FOLDER.

        with inline_session(modules=(toft_echo.MODULE,)) as s:
            assert s.dispatch("echo.say", text="hi").report["text"] == "hi"
    """
    _refuse_the_users_own(toft_home())
    validate_tenant_name(tenant)
    if environment is not None:
        validate_tenant_name(environment, "environment name")
    # the stand-in replaces the real runtimes module, which is never registered here
    managing = without_runtimes(known_modules.given(specs))
    specs = _with_modules(managing, modules)  # before the tenant: a refusal leaves none
    configs = _with_memory_store(dict(configs), specs)
    if tenant not in {r.name for r in read_tenants(toft_home())}:
        make_tenants(tenant)

    def executor(context: HandlerContext) -> InlineExecutor:
        return InlineExecutor(context, specs)

    real = next(spec for spec in known_modules.MANAGING if spec.name == EXECUTOR_MODULE)
    runtimes = ModuleSpec(
        EXECUTOR_MODULE,
        ModuleConfig,
        _INLINE_HANDLERS,
        artifact_types=real.artifact_types,
        executor=executor,
        names={"runtime": real.names["runtime"]},  # asked of the artifacts, as with the real one
    )
    specs = (*specs, runtimes)
    return Session(tenant, environment, configs=configs, specs=specs, opened_by=opened_by)


def make_tenants(*names: str) -> None:
    """Create tenants (personal with the first), as `toft tenant create` does, but for the run it
    leaves in the new tenant's history: a test then finds there the runs of its own calls alone."""
    _refuse_the_users_own(toft_home())
    with Dispatcher(None, {}, NullRunStore()) as commands:
        commands.register(TENANTS)
        for name in names:
            commands.dispatch("tenant.create", name=name).raise_for_error()


@dataclass
class Made:
    """The homes made once for the worker, by name: each test that asks for one gets a copy
    of it as its own TOFT_HOME, so no test sees another's changes."""

    root: Path
    homes: dict[str, Path] = field(default_factory=dict)
    # the files of each home that name it (VS Code's buttons): a copy names itself instead
    naming: dict[str, list[Path]] = field(default_factory=dict)

    def copy(self, name: str, make: Callable[[], object]) -> Path:
        """This test's TOFT_HOME, a copy of home `name`; `make()` makes it the first time,
        run with TOFT_HOME set to a folder of its own."""
        import pytest  # only a test makes a home: toft installs no pytest

        _refuse_the_users_own(toft_home())
        if name not in self.homes:  # in a new folder each time: a failed try leaves its own
            made = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=self.root)) / "toft_home"
            try:
                with pytest.MonkeyPatch.context() as mp:
                    mp.setenv("TOFT_HOME", str(made))
                    make()
            finally:
                reset_process()  # as a test leaves none for the next (root conftest.py)
            self.homes[name] = made
            self.naming[name] = _files_naming(made)
        made, home = self.homes[name], toft_home()
        shutil.copytree(made, home, symlinks=True)
        for relative in self.naming[name]:
            text = (home / relative).read_bytes()
            for spelled, respelled in zip(_spellings(made), _spellings(home), strict=True):
                text = text.replace(spelled, respelled)
            (home / relative).write_bytes(text)
        return home


def _spellings(home: Path) -> list[bytes]:
    """How a file names `home`: as it is, and inside a JSON string (backslashes doubled)."""
    plain = str(home)
    return [plain.encode(), json.dumps(plain, ensure_ascii=False)[1:-1].encode()]


def _files_naming(home: Path) -> list[Path]:
    """The files under `home` that name it, from it. Only text: a catalog that named its
    home could not be copied by rewriting its bytes."""
    naming = [
        path.relative_to(home)
        for path in home.rglob("*")
        if path.is_file() and any(s in path.read_bytes() for s in _spellings(home))
    ]
    assert not [p for p in naming if p.suffix == ".sqlite"], naming
    return naming


def tenant_command(
    operation: str, /, *, warns: Sequence[str] = (), **params: Any
) -> ExecutionResult:
    """Run a tenant command (`tenant.archive`) as `toft tenant ...` does, in the history of the
    tenant it names, and assert that it succeeds, and that it warns of `warns` alone, besides what
    archiving always says (`SECRETS_STAY`)."""
    _refuse_the_users_own(toft_home())
    with TenantCommands() as commands:
        done = commands.dispatch(operation, **params)
    assert done.status is Status.SUCCESS, done.errors
    always = ["SECRETS_STAY"] if operation == "tenant.archive" else []
    assert [warning.code for warning in done.warnings] == [*warns, *always]
    return done


def plan_of(
    session: Session,
    operation: str,
    given: Mapping[str, Any] | None = None,
    /,
    *,
    dry_run: bool = False,
    **params: Any,
) -> Plan:
    """The plan main makes of runtime call `operation` with `params` in `session` (an
    `inline_session`), as its executor plans one: its answers, children and deferred writes,
    granted as the call would be. A call of main's that is a job (`Plan.as_job`) gives the plan
    of that job. `dry_run` is the planner's; `given` is for a param of the call by that name:
    `plan_of(s, "pipeline.run", {"dry_run": True}, dry_run=True, name="p")`. Nothing runs. A
    plugin's tests read a plan here, never through the session's Dispatcher."""
    dispatcher = session._own  # toft's own seam: the executor's module plans, and only it
    handler = dispatcher.handler_for(operation)
    planner = dispatcher.planner_for(
        dispatcher._context(EXECUTOR_MODULE), handler.module, run_id="R", dry_run=dry_run
    )
    call = dispatcher.bound(handler.params_cls(**(given or {}), **params))
    plan = planner.plan(handler, call)
    return planner.for_job(tempfile.gettempdir()).plan(handler, call) if plan.as_job else plan


# -- a job that outlives its kernel ------------------------------------------------------------

_GONE = "the start of a process long gone"  # its pid is another process's now


class _LeftJobs(InlineExecutor):
    """Runs each call as a job whose kernel dies meanwhile: its grant record is written, and
    its worker keeps its result in the call's temp scope, where both stay. The worker of a job
    that ends with main keeps none."""

    def execute(self, call: RuntimeCall) -> Outcome:
        temp = make_temp(self.context, call)
        ticket = ticket_for(self.context, call, plan_call(self.context, call, temp))
        granted = grants_for(self.context, ticket, call)
        self.context.dispatch(
            "sessions.job_started",
            ticket_id=ticket.ticket_id,
            run_id=ticket.run_id,
            operation=ticket.operation,
            runtime="",
            temp_scope=temp.scope,
            temp_folder=str(temp.path),
            grants=granted.text,
            ends_with_main=granted.ends_with_main,
            pid=os.getpid(),
            process_started=_GONE,
            main_started=_GONE,
        )
        self.context.dispatch(  # its run is its worker's, which is gone
            "runs.job_running", check=False, run_id=ticket.run_id, pid=os.getpid(),
            process_started=_GONE, runtime=None,
        )  # fmt: skip
        result, _ = self.send(ticket, call.request.value)
        if not granted.ends_with_main:
            write_result(temp.scoped(writable=True), result_payload(result))
        return Outcome()  # for a kernel that is no longer there


class _KilledHistory:
    """Run history as a killed kernel leaves it: its call's own run never ends."""

    def __init__(self, store: RunStore) -> None:
        self._store = store
        self.max_log_bytes = store.max_log_bytes
        self.run_id = ""

    def started(self, run: RunStart) -> None:
        self.run_id = self.run_id or run.run_id  # the first one is the call's
        self._store.started(run)

    def finished(self, result: ExecutionResult, **how: Any) -> None:
        if result.run_id != self.run_id:
            self._store.finished(result, **how)

    def cancelled(self, run_id: str, reason: str, **how: Any) -> None:
        if run_id != self.run_id:
            self._store.cancelled(run_id, reason, **how)


def tally_of(
    session: Session, module: str, since: str, until: str, *, sizes: bool = False
) -> Mapping[str, Any]:
    """What `module` tells the global view of `session`'s level (`ModuleSpec.tally`) from day to
    day, both as 2026-12-01: its `held`, its `daily` and its `last_active`. As the tenants module
    asks for it, which alone may."""
    asked = {"since": since, "until": until, "sizes": sizes}
    (result,) = (told.result for told in session._own.tallies(asked) if told.module == module)
    return ok(result).report


def busy_of(session: Session, module: str, since: str, until: str) -> Mapping[str, Any]:
    """When the owner of `session`'s level is busy from day to day, as `module` tells the global
    view: its `times`, its `days` and how many are `left_out`."""
    asked = {"since": since, "until": until, "busy": True}
    (result,) = (told.result for told in session._own.tallies(asked) if told.module == module)
    return ok(result).report


def killed_mid_job(session: Session, operation: str, /, **params: Any) -> str:
    """Run `operation` as a job of a kernel that is killed while the job runs: the job ends by
    itself, and its result and what it staged stay in its temp scope. Its run's id. It is
    another session's than `session` (an `inline_session`), of its tenant and environment,
    whose profiles and secrets it uses. `finish_left_jobs` then does what the next session
    does."""
    executor = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (), executor=_LeftJobs)
    history = _KilledHistory(session._store)
    with _another_session(session, history, executor) as kernel:
        kernel.dispatch(operation, **params).raise_for_error()
    return history.run_id  # its Dispatcher is closed, so its session's lock is free


def finish_left_jobs(session: Session) -> list[Mapping[str, Any]]:
    """Finish the jobs killed kernels left in `session`'s tenant, as the next session to open
    does (`runtimes.collect`, in a session of its own): each run finished, its operation,
    how it ended and the `files` it wrote."""
    real = next(s for s in known_modules.MANAGING if s.name == EXECUTOR_MODULE)
    collect = next(h for h in real.handlers if h.name == f"{EXECUTOR_MODULE}.collect")
    runtimes = ModuleSpec(EXECUTOR_MODULE, ModuleConfig, (collect,), executor=_inline_executor)
    with _another_session(session, session._store, runtimes) as d:
        done = d.session_call(collect.name).raise_for_error()
        return list(done.report["collected"])


def _another_session(session: Session, store: RunStore, runtimes: ModuleSpec) -> Dispatcher:
    """Another session's Dispatcher in `session`'s tenant, with its modules and configs, but
    for the stand-in `runtimes`."""
    _refuse_the_users_own(session.context.root)
    dispatcher = Dispatcher(session.context, session._configs, store, session_id=new_id())
    for spec in (*without_runtimes(session._specs), runtimes):
        dispatcher.register(spec)
    return dispatcher


def _with_modules(
    listed: Sequence[ModuleSpec], modules: Sequence[ModuleSpec]
) -> tuple[ModuleSpec, ...]:
    """`listed`, then each of `modules` not in it yet. The same spec again is skipped (a
    plugin's tests pass its MODULE, which toft.modules lists too); a different spec with a
    name already taken would replace a real module, so it is refused."""
    specs = list(listed)
    for spec in modules:
        taken = next((s for s in specs if s.name == spec.name), None)
        if taken is None:
            specs.append(spec)
        elif taken is not spec:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "MODULE_EXISTS",
                f"inline_session already has a module {spec.name!r}, and this is another one",
                f"toft.modules lists {spec.name!r}: pass its own MODULE or leave it out, and "
                f"set its config with inline_session({spec.name}=...). A test module needs a "
                "name of its own.",
            )
    return tuple(specs)


def _with_memory_store(
    configs: dict[str, ModuleConfig],
    specs: Sequence[ModuleSpec],
    store: Secrets | None = None,
    clipboard: Any = None,
) -> dict[str, ModuleConfig]:
    """`configs`, with a vault config that keeps its secrets in `store` (a new `MemorySecrets`)
    and copies to `clipboard` (a new `MemoryClipboard`) when none is given. A vault config given
    is the caller's: its store, or the OS keyring when it names none; and so for its clipboard."""
    vault = next((s for s in specs if s.name == VAULT_MODULE), None)
    if vault is not None and VAULT_MODULE not in configs:
        configs[VAULT_MODULE] = vault.config_cls(
            secret_store=MemorySecrets() if store is None else store,
            clipboard=clipboard or MemoryClipboard(),
        )  # type: ignore[call-arg]
    return configs


def add_profile(
    session: Session,
    name: str,
    platform: str,
    *,
    secret: str | None = None,
    settings: Mapping[str, Any] | None = None,
    connector: Mapping[str, Any] | None = None,
    environment: str | None = None,
    classification: str | None = None,
) -> Mapping[str, Any]:
    """Add profile `name` on `platform` through `vault.add`; its report (never the secret). A
    platform is owned by a registered module (`ModuleSpec.connector_configs`). `environment`
    is `vault.add`'s `tag`: the one session environment it resolves in."""
    _refuse_the_users_own(session.context.root)
    return (
        session.dispatch(
            "vault.add",
            name=name,
            platform=platform,
            secret=secret,
            settings=dict(settings or {}),
            connector=dict(connector or {}),
            tag=environment,
            classification=classification,
        )
        .raise_for_error()
        .report
    )


def older_settings(session: Session, name: str, settings: Mapping[str, Any]) -> None:
    """Give profile `name` just `settings`, as `vault.add` took them until 2026-12-29: also one that
    its platform has not, which a call that uses the profile refuses."""
    _refuse_the_users_own(session.context.root)
    kept = json.dumps({k: v for k, v in settings.items() if v is not None})
    path = session.context.catalog_path("vault")
    with contextlib.closing(sqlite3.connect(path)) as con, con:
        given = (kept, name)
        assert con.execute("UPDATE profiles SET settings = ? WHERE name = ?", given).rowcount == 1


# -- a plugin with files somewhere else --------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BoxParams(Params):
    name: str = field(metadata={"help": "The file in the box, or a pattern."})


@dataclass(frozen=True, kw_only=True)
class BoxDownloadParams(BoxParams, DownloadInto):
    pass


@dataclass(frozen=True, kw_only=True)
class BoxFetchParams(BoxParams, ReadOptions):
    pass


class RemoteBox:
    """A plugin, `remote`, whose files are in a box: `remote.download` puts them into a scope,
    and `remote.fetch_*` reads one as rows, a shortcut that only names its download. A test
    fills `files` (name to bytes), sets their `level`, and reads which were `downloaded`.
    `module` is what a session registers. `refused` is a name the download's plan refuses."""

    refused = "refused.csv"

    def __init__(self, level: Classification = Classification.INTERNAL) -> None:
        self.files: dict[str, bytes] = {}
        self.level = level
        self.downloaded: list[str] = []
        mine = {"box": self}
        download = type("BoxDownload", (_BoxDownload,), mine)
        fetch = type("BoxFetch", (_BoxFetch,), {"__doc__": _BoxFetch.__doc__, **mine})
        self.module = ModuleSpec("remote", FetchConfig, (download, *fetch.verbs()))

    def matches(self, name: str) -> list[str]:
        """The files `name` is or matches; REMOTE_NOT_FOUND for none."""
        found = [name] if name in self.files else [n for n in self.files if fnmatchcase(n, name)]
        if not found:
            raise HandlerError(ErrorCategory.NOT_FOUND, "REMOTE_NOT_FOUND", "no", "Another name.")
        return found


class _BoxDownload(Handler):
    """Download the files `name` matches."""

    name = "remote.download"
    module = "remote"
    params_cls = BoxDownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    box: ClassVar[RemoteBox]

    @classmethod
    def plan(cls, params: BoxDownloadParams, planner: Planner) -> None:
        if params.name == cls.box.refused:
            raise HandlerError(ErrorCategory.INVALID_INPUT, "REMOTE_REFUSED", "no", "Another.")
        planner.download_targets(params, classification=cls.box.level, level_from="the remote box")

    def on_handle(self, request: Request) -> Outcome:
        names = self.box.matches(request.params.name)
        if request.params.dry_run:
            return Outcome(report={"dry_run": True, "would_write": would_write(request, names)})
        delivery = Delivery(self.context, request, classification=self.box.level)
        delivery.refuse_many(names)  # before the first byte
        for name in sorted(set(names) - delivery.already_there(names)):
            self.box.downloaded.append(name)
            staged = delivery.staging()
            with staged.open("wb") as sink:
                sink.write(self.box.files[name])
            delivery.put(staged, name)
        return Outcome(report={"files_read": len(names), "dry_run": False}, metrics={"sent": 7})


class _BoxFetch(FetchHandler):
    """Read one of the box's files as rows."""

    module = "remote"
    source_cls = BoxFetchParams
    box: ClassVar[RemoteBox]

    @classmethod
    def remote_file(cls, params: BoxFetchParams) -> RemoteFile:
        return RemoteFile(
            download="remote.download",
            source={"name": params.name},
            name=params.name,
            options=params,
        )

    @classmethod
    def planned_classification(cls, params: BoxFetchParams, ask: Ask) -> Classification:
        return cls.box.level

    @classmethod
    def classification_origin(cls, params: BoxFetchParams, ask: Ask) -> str:
        return "the remote box"


# -- an HTTP server ---------------------------------------------------------------------------


@dataclass
class FakeAnswer:
    """An answer: `chunks` is its body as the network gives it, one read each. An exception
    among them is raised by the read that reaches it."""

    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict)
    chunks: Any = ()
    closed: bool = False
    read_bytes: int = 0

    def __post_init__(self) -> None:
        self._left = iter(self.chunks)
        self._rest = b""

    def header(self, name: str) -> str | None:
        return {k.lower(): v for k, v in self.headers.items()}.get(name.lower())

    def read(self, most: int) -> bytes:
        if not self._rest:
            data = next(self._left, b"")
            if isinstance(data, BaseException):
                raise data
            self._rest = data
        out, self._rest = self._rest[:most], self._rest[most:]
        self.read_bytes += len(out)
        return out

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def http_answer(body: Any = b"", status: int = 200, **headers: str) -> FakeAnswer:
    """An answer with `body` (bytes as they are, anything else as JSON), its Content-Length
    right, and `headers` (`content_disposition="..."`)."""
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    named = {k.replace("_", "-"): v for k, v in headers.items()}
    return FakeAnswer(status, {"Content-Length": str(len(data)), **named}, (data,) if data else ())


def http_broken(kind: Failure = Failure.UNREACHABLE, error: str = "ConnectionRefusedError") -> Any:
    return TransportFailed(kind, error)


type Reply = FakeAnswer | TransportFailed | Callable[[Sent], Any]


class FakeServer:
    """What a job's HTTP requests reach: a `toft.dispatch.http.Transport` with no network, no
    socket and no waiting. `on(path, *replies)`: what a path answers, one reply a request, the
    last again and again. It keeps every request that reached it (`sent`) and every wait asked
    for (`pauses`)."""

    def __init__(self) -> None:
        self.sent: list[Sent] = []
        self.answers: list[FakeAnswer] = []
        self.pauses: list[float] = []
        self.now = 0.0
        self._replies: dict[str, list[Reply]] = {}

    def on(self, path: str, *replies: Reply) -> None:
        self._replies[path] = list(replies)

    # -- the transport ----------------------------------------------------------------------

    def send(self, request: Sent, timeout_s: float) -> FakeAnswer:
        self.sent.append(request)
        path = request.target.partition("?")[0]
        replies = self._replies.get(path)
        if replies is None:
            reply: Any = http_answer({"error": "no such path"}, 404)
        else:
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, BaseException):
            raise reply
        # a reply given again starts anew
        fresh = FakeAnswer(reply.status, reply.headers, reply.chunks)
        self.answers.append(fresh)
        return fresh

    def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now

    # -- what a test asks ----------------------------------------------------------------------

    @property
    def targets(self) -> list[str]:
        return [r.target for r in self.sent]

    @property
    def hosts(self) -> set[str]:
        return {r.site.origin for r in self.sent}

    def query(self, index: int = -1) -> list[tuple[str, str]]:
        return parse_qsl(self.sent[index].target.partition("?")[2], keep_blank_values=True)

    def headers(self, index: int = -1) -> dict[str, str]:
        return {name.lower(): value for name, value in self.sent[index].headers}


# -- the computer's programs -------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class FakeRun:
    """A program that `FakePrograms` runs: what it was started with, and what it has `printed`.
    `stdout`: the file that its stdout goes to, when toft reads that as data; what it `says` is
    shown either way."""

    argv: list[str]
    cwd: Path
    env: dict[str, str]
    keeps: str | None  # why a cancel can't end it (`HandlerContext.waits_for`)
    stdout: IO[bytes] | None
    printed: io.BytesIO = field(default_factory=io.BytesIO)

    def says(self, text: str) -> None:
        self.printed.write(text.encode())


class FakePrograms:
    """uv, git and VS Code's `code`, as toft asks for them (`toft.dispatch.outside_programs`'
    `Programs`), put in the computer's place with its `use`. `found` has where a program is, or
    None for one that is not installed. `runs(run)` is what one does that is run to its end: it
    gives its exit code, or the argv of a real program to run for it. `asks` answers a question, as
    `ask` does. What a test says nothing of is `real`'s; with none, it fails the test.

    What a program `says` is given on as it is: a secret in it is toft's own code's to take out."""

    def __init__(self, real: Any = None, **found: str | None) -> None:
        self.real, self.found = real, found
        self.runs: Callable[[FakeRun], int | list[str]] | None = None
        self.asks: Callable[..., subprocess.CompletedProcess[bytes]] | None = None

    def find(self, name: str) -> str | None:
        return self.found[name] if name in self.found else self._real(name).find(name)

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        read: Callable[[IO[bytes]], None],
        stdout: IO[bytes] | None = None,
        waits_for: Any = contextlib.nullcontext,
    ) -> int:
        does: int | list[str] = list(argv)
        if self.runs is not None:
            alone = waits_for is contextlib.nullcontext  # no call waits, as in a test of `spawn`
            keeps = None if alone else waits_for.keywords["keeps"]
            run = FakeRun(list(argv), Path(cwd), dict(env), keeps, stdout)
            with waits_for(lambda: None):
                does = self.runs(run)
                if isinstance(does, int):
                    run.printed.seek(0)
                    read(run.printed)
                    return does
        given: dict[str, Any] = {"read": read, "stdout": stdout, "waits_for": waits_for}
        return self._real(argv[0]).run(does, cwd=cwd, env=env, **given)

    def ask(self, argv: Sequence[str], **how: Any) -> subprocess.CompletedProcess[bytes]:
        return (self.asks or self._real(argv[0]).ask)(list(argv), **how)

    def _real(self, name: str) -> Any:
        assert self.real is not None, f"the test says nothing of what {name} does"
        return self.real


KERNEL_S = 60.0  # how long a real kernel has to answer
BEAT_S = 5  # and its heartbeat, once it has answered
STARTS = 3  # how many times one is started at most, while others take its ports


class _PortTaken(RuntimeError):
    """A kernel did not get a port that was picked for it."""


def start_kernel(**how: Any) -> tuple[KernelManager, BlockingKernelClient]:
    """A real kernel that answers, as `start_new_kernel` of jupyter_client gives one (`how`: its
    `cwd`, its `env`). That picks the ports before the kernel has them. Where another program took
    one meanwhile the kernel says so, and ends, or hangs, or lacks a part: then, and only then, it
    is started again, with other ports, up to three times in all."""
    variables = os.environ if how.get("env") is None else how["env"]
    _refuse_the_users_own(variables.get(HOME_VARIABLE))
    for _ in range(STARTS - 1):
        with contextlib.suppress(_PortTaken):
            return _kernel(how)
    return _kernel(how)


def _kernel(how: Mapping[str, Any]) -> tuple[KernelManager, BlockingKernelClient]:
    from jupyter_client.manager import KernelManager

    manager = KernelManager()
    manager.start_kernel(stderr=subprocess.PIPE, **how)
    client, said = manager.client(), []
    hears = threading.Thread(
        target=_hear, args=(manager.provisioner.process.stderr, said), daemon=True
    )
    hears.start()
    client.start_channels()
    ends = time.monotonic() + KERNEL_S
    while silent := _is_silent(client):
        if _port_taken(said) or not manager.is_alive() or time.monotonic() > ends:
            break
    if not silent and not _port_taken(said) and _beats(client):
        return manager, client
    client.stop_channels()
    manager.shutdown_kernel(now=True)
    hears.join(5)  # to its last word
    why = RuntimeError if silent and not _port_taken(said) else _PortTaken
    raise why(f"the kernel {'did not answer' if silent else 'lacks a port'}:\n{''.join(said)}")


def _is_silent(client: BlockingKernelClient) -> bool:
    try:
        client.wait_for_ready(timeout=3)
    except RuntimeError:
        return True
    return False


def _beats(client: BlockingKernelClient) -> bool:
    """Its heartbeat is a thread of its own: without its port that ends, and the kernel answers all
    the same. What the thread says of it may never come to stderr, which the kernel takes over for
    its cells at about that time."""
    with client.connect_hb() as heart:
        heart.linger = 0
        heart.send(b"ping")
        return bool(heart.poll(BEAT_S * 1000))


def _port_taken(said: Sequence[str]) -> bool:
    return any("ZMQError: Address" in line and "in use" in line for line in said)


def _hear(stream: IO[bytes], said: list[str]) -> None:
    with stream:
        for line in stream:
            said.append(line.decode("utf-8", errors="replace"))


def server_certificate(folder: Path, name: str, ip: str) -> tuple[Path, ssl.SSLContext]:
    """A certificate for `ip` that signs itself, made in `folder`: its file (what SSL_CERT_FILE
    names for a client that is to trust it), and the context of a server with it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(UTC)  # noqa: TID251  # TLS looks at the real day
    names = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))])
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(names, critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    cert_file, key_file = folder / f"{name}.pem", folder / f"{name}.key"
    cert_file.write_bytes(made.public_bytes(pem))
    key_file.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return cert_file, context
