from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
import zlib
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from toft.core import catalog

pytest_plugins = ["pytester"]  # the suite's own setup is tested by running a suite inside it

# How long each test file took, for `--part`. Refresh it with --store-durations (README.md).
DURATIONS = "tests/durations.json"


@pytest.fixture(autouse=True, scope="session")
def _no_fsync() -> Iterator[None]:
    """Catalogs in the test process skip fsync: no test needs a commit to survive a power
    cut, and the flushes were most of the suite's time. Child processes keep FULL."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(catalog, "SYNCHRONOUS", "OFF")
        yield


@pytest.fixture(autouse=True, scope="session")
def _sweeps_finish() -> Iterator[None]:
    """The sweep when a session opens stops after about a second; on a busy test machine
    that would leave temp scopes for the next sweep at random. So the clock it reads stands
    still here; the test of that limit moves it (`tests/unit/storage/test_temp.py`)."""
    from toft.storage import temp_sweep

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(temp_sweep, "clock", lambda: 0.0)
        yield


@pytest.fixture(autouse=True)
def _toft_env(tmp_path, monkeypatch):
    """Every test gets its own TOFT_HOME and no inherited tenant or environment (a test run
    from a notebook's kernel has both), so no test reads or writes the owner's real home,
    and no test sees another's state; and keyring's fail backend, so none reaches the OS
    keyring."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "toft_home"))
    monkeypatch.delenv("TOFT_TENANT", raising=False)
    monkeypatch.delenv("TOFT_ENVIRONMENT", raising=False)
    # keyring's fail backend: a test that reaches the OS keyring by mistake fails, never
    # reading or writing the owner's real secrets (a test gives the vault a MemorySecrets)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")


NO_VS_CODE = (
    "a test started the owner's real VS Code ({what}): give it a fake instead, "
    "monkeypatch.setattr(toft.core.jupyter, 'launch', fake) (the notebook module's machine "
    "is a fake already)"
)


def _is_code(args: object) -> bool:
    """Whether `args` (Popen's first argument) runs a `code` command: `code`, `code.cmd`."""
    first = args.split()[0] if isinstance(args, str) and args.strip() else args
    if isinstance(first, list | tuple) and first:
        first = first[0]
    return isinstance(first, str | os.PathLike) and Path(first).stem.lower() == "code"


@pytest.fixture(autouse=True)
def _no_vs_code(monkeypatch) -> None:
    """No test starts the owner's real VS Code: the real `toft.core.jupyter.launch`, or any
    process whose program is a `code` command, fails the test. A test that monkeypatches
    `jupyter.launch` with its own fake replaces this one."""
    import subprocess

    from toft.core import jupyter

    def launch(argv: list[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> int:
        pytest.fail(NO_VS_CODE.format(what=f"toft.core.jupyter.launch({argv!r})"))

    class Popen(subprocess.Popen):  # type: ignore[type-arg]
        def __init__(self, args: Any, *rest: Any, **kwargs: Any) -> None:
            if _is_code(args):
                pytest.fail(NO_VS_CODE.format(what=f"a process running {args!r}"))
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(jupyter, "launch", launch)
    monkeypatch.setattr(subprocess, "Popen", Popen)


@pytest.fixture(autouse=True)
def _no_current_session() -> Iterator[None]:
    """Every test starts without a current session (`toft.init()`) and with no tenant fixed
    for the process: the session it opened is closed after it, so no test inherits another's
    tenant or token."""
    yield
    session = sys.modules.get("toft.session")  # never imported: no session was opened
    if session is not None:
        session.reset_process()  # a test is a process of its own


class ProcessWatch:
    """Says when process `pid` is gone, by a handle opened while it runs (Windows: a pid can
    be reused at once) or by its pid (POSIX: a dead process left as a zombie counts as gone).
    `end()` kills it if it is still there, so a failed test leaves nothing running."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._handle: int | None = None
        if sys.platform == "win32":
            self._handle = _k32().OpenProcess(0x00100000 | 0x0001, False, pid)  # SYNCHRONIZE
            assert self._handle, "the process to watch is already gone"  # and TERMINATE

    def gone_within(self, seconds: float) -> bool:
        if self._handle is not None:
            import ctypes

            waited = _k32().WaitForSingleObject(ctypes.c_void_p(self._handle), int(seconds * 1000))
            return waited == 0
        deadline = time.monotonic() + seconds
        while not _gone(self.pid):
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True

    def end(self) -> None:
        if self._handle is not None:
            import ctypes

            k32 = _k32()
            if k32.WaitForSingleObject(ctypes.c_void_p(self._handle), 0) != 0:
                k32.TerminateProcess(ctypes.c_void_p(self._handle), 1)
            k32.CloseHandle(ctypes.c_void_p(self._handle))
            self._handle = None
        elif not _gone(self.pid):
            import signal

            with contextlib.suppress(OSError):  # gone meanwhile
                os.kill(self.pid, signal.SIGKILL)


def _k32() -> Any:
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k32.OpenProcess.restype = ctypes.c_void_p
    return k32


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:  # another user's process now holds the pid: ours is gone
        return True
    stat = Path(f"/proc/{pid}/stat")
    try:
        return stat.read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return False


@pytest.fixture
def process_watch() -> Iterator[Callable[[int], ProcessWatch]]:
    """`process_watch(pid)`: a `ProcessWatch` on a process a test started (a worker, a
    stand-in for main); each one still running after the test is killed."""
    made: list[ProcessWatch] = []

    def watch(pid: int) -> ProcessWatch:
        made.append(ProcessWatch(pid))
        return made[-1]

    yield watch
    for w in made:
        w.end()


# The CI split: `--part I/N` runs only the test files of part I, so N runners share one run
# (.github/workflows/ci.yml). A file's part depends on its path alone (and the committed
# DURATIONS), never on what else a run collects, so every part, and every xdist worker in it,
# puts each file in the same one part. A file longer than a part's share is SPREAD: its tests
# are dealt one by one, each by its id, over every part.

_SPLIT = pytest.StashKey[tuple[int, int, dict[str, int]]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("toft", "splitting the run over CI runners")
    group.addoption(
        "--part",
        type=_part,
        metavar="I/N",
        help="run only part I of N: test files dealt whole over N parts by their stored times "
        f"({DURATIONS}), for example --part 2/3",
    )
    group.addoption(
        "--store-durations",
        action="store_true",
        help=f"record how long each test file took in {DURATIONS} (run the whole suite: a "
        "part records only its own share of a file it shares)",
    )


def _part(value: str) -> tuple[int, int]:
    index, _, count = value.partition("/")
    if index.isdigit() and count.isdigit() and 1 <= int(index) <= int(count):
        return int(index), int(count)
    raise argparse.ArgumentTypeError(
        f"expected I/N with 1 <= I <= N, for example 2/3, not {value!r}"
    )


def read_durations(root: Path) -> dict[str, float]:
    """The stored time of each test file, by its path from `root`; none without the file."""
    path = root / DURATIONS
    if not path.is_file():
        return {}
    return {str(f): float(s) for f, s in json.loads(path.read_text(encoding="utf-8")).items()}


# The part of a file whose tests are dealt one by one over every part.
SPREAD = 0


def deal(seconds: Mapping[str, float], count: int) -> dict[str, int]:
    """The part, 1 to `count`, of each file with a stored time, so the parts take about as
    long: the longest file first, each to the part with the least time so far. A file longer
    than a part's share (the total over `count`) is SPREAD instead, since no part holding it
    whole could take less, and every part starts with its share of those files."""
    share = sum(seconds.values()) / count
    spread = {f for f, s in seconds.items() if count > 1 and s > share}
    parts = dict.fromkeys(spread, SPREAD)
    totals = [sum(seconds[f] for f in spread) / count] * count
    for f in sorted(seconds.keys() - spread, key=lambda f: (-seconds[f], f)):
        lightest = totals.index(min(totals))
        parts[f] = lightest + 1
        totals[lightest] += seconds[f]
    return parts


def _hashed(text: str, count: int) -> int:
    return zlib.crc32(text.encode()) % count + 1


def part_of(file: str, dealt: Mapping[str, int], count: int) -> int:
    """A file's part (or SPREAD): dealt by its stored time or, for a file without one (a new
    file), picked by a hash of its path, which every part computes the same."""
    return dealt[file] if file in dealt else _hashed(file, count)


def part_of_test(nodeid: str, dealt: Mapping[str, int], count: int) -> int:
    """A test's part: its file's, or for a SPREAD file one picked by a hash of the test's id."""
    part = part_of(nodeid.split("::", 1)[0], dealt, count)
    return _hashed(nodeid, count) if part == SPREAD else part


def _split(config: pytest.Config) -> tuple[int, int, dict[str, int]] | None:
    return config.stash.get(_SPLIT, None)


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Skips another part's test files before they are imported: a part then pays only for
    collecting its own."""
    if collection_path.suffix != ".py" or collection_path.name in {"__init__.py", "conftest.py"}:
        return None
    if (split := _split(config)) is None:
        return None
    try:
        file = collection_path.relative_to(config.rootpath).as_posix()
    except ValueError:
        return None
    index, count, dealt = split
    # None: no opinion, collect as usual (a SPREAD file has tests in every part)
    return True if part_of(file, dealt, count) not in {index, SPREAD} else None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Drops another part's tests: a SPREAD file's, and those collected anyway (a file named
    on the command line is collected without asking pytest_ignore_collect)."""
    if (split := _split(config)) is None:
        return
    index, count, dealt = split
    mine: list[pytest.Item] = []
    others: list[pytest.Item] = []
    for item in items:
        (mine if part_of_test(item.nodeid, dealt, count) == index else others).append(item)
    if others:
        config.hook.pytest_deselected(items=others)
        items[:] = mine


def pytest_configure(config: pytest.Config) -> None:
    if (part := config.getoption("part")) is not None:
        index, count = part
        root = config.rootpath  # a deleted file's stored time must not weigh on its old part
        stored = {f: s for f, s in read_durations(root).items() if (root / f).is_file()}
        config.stash[_SPLIT] = (index, count, deal(stored, count))
    # Under xdist only the controller records: it receives every worker's reports.
    if config.getoption("store_durations") and not hasattr(config, "workerinput"):
        config.pluginmanager.register(_DurationRecorder(config.rootpath), "toft-durations")


class _DurationRecorder:
    """Sums each file's setup, call and teardown times and merges them into DURATIONS: a file
    that ran gets its new time, one that did not keeps its old one, a deleted file is dropped."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.seconds: dict[str, float] = {}

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        f = report.nodeid.split("::", 1)[0]
        self.seconds[f] = self.seconds.get(f, 0.0) + report.duration

    def pytest_sessionfinish(self) -> None:
        stored = {f: s for f, s in read_durations(self.root).items() if (self.root / f).is_file()}
        stored |= {f: round(s, 2) for f, s in self.seconds.items()}
        path = self.root / DURATIONS
        path.parent.mkdir(parents=True, exist_ok=True)
        stage = path.with_name(f"{path.name}.tmp")
        text = json.dumps(dict(sorted(stored.items())), indent=1) + "\n"
        stage.write_text(text, encoding="utf-8", newline="\n")  # LF on Windows too
        os.replace(stage, path)
