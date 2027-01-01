from __future__ import annotations

import argparse
import atexit
import functools
import gc
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zlib
from collections.abc import Iterable, Iterator, Mapping
from http.server import HTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Any

import pytest

from toft.core import catalog, paths

pytest_plugins = ["pytester"]  # the suite's own setup is tested by running a suite inside it

# What this process has where no test set its own (`_toft_env`): never the owner's real home nor
# the OS keyring. It is set here, not by a fixture, as `monkeypatch.undo()` in a test takes the
# fixture's back: the test, and each program it starts, would then open the owner's home, which
# the first read of a newer toft migrates. The user's folder is the test run's own too, as toft's
# home is in it when no TOFT_HOME says so. Out of reach stays a program that a test starts with
# neither: POSIX then has the user's folder from the system's list of users.
_NO_TESTS_HOME = tempfile.mkdtemp(prefix="toft-tests-")
atexit.register(shutil.rmtree, _NO_TESTS_HOME, ignore_errors=True)
FAIL_KEYRING = "keyring.backends.fail.Keyring"
if os.name == "posix":  # where uv has its cache and its Pythons: a test's uv finds them there
    os.environ.setdefault("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
    os.environ.setdefault("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
for _name in ("HOME", "USERPROFILE"):
    os.environ[_name] = _NO_TESTS_HOME
os.environ["TOFT_HOME"] = os.path.join(_NO_TESTS_HOME, "toft_home")
os.environ["PYTHON_KEYRING_BACKEND"] = FAIL_KEYRING

# How long each test file took on each system (`sys.platform`), for `--part`.
# scripts/refresh_durations.py brings it up to date.
DURATIONS = "tests/durations.json"
# What part 1's runner does besides (lint, the import checks, the CLI's smoke test), as a share of
# all the tests' time: about 15 s on it, against 4,300 s that its workers and the others' share.
CHECKS = 0.01
# The same of the SFTP and Exchange integration tests, which Linux's last part runs besides: about
# 18 s of its four workers' time, against 3,200 s.
INTEGRATION = 0.02


def pytest_collection_finish() -> None:
    """What is there before the first test (toft, the drivers, the tests themselves) stays until
    the last, so no garbage collection goes through it again: that was 7% of the tests' time.
    What a test makes is collected as ever, a suite that it runs in this process too."""
    if "PYTEST_CURRENT_TEST" not in os.environ:
        gc.collect()
        gc.freeze()


@pytest.fixture(autouse=True, scope="session")
def _no_fsync() -> Iterator[None]:
    """Catalogs in the test process skip fsync: no test needs a commit to survive a power
    cut, and the flushes were most of the suite's time. Child processes keep FULL."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(catalog, "SYNCHRONOUS", "OFF")
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_name_lookup() -> Iterator[None]:
    """A test's own `http.server` on 127.0.0.1 keeps its address as its name. It looks the name
    up otherwise, for CGI scripts alone, and that takes 35 seconds on CI's macOS runners, once in
    each process that starts one."""

    def bind(server: HTTPServer) -> None:
        TCPServer.server_bind(server)
        server.server_name, server.server_port = server.server_address[:2]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(HTTPServer, "server_bind", bind)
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
    """Every test gets its own TOFT_HOME and backup folder and no inherited tenant or
    environment (a test run from a notebook's kernel has both), so no test reads or writes the
    owner's real home or backups, and no test sees another's state; and keyring's fail
    backend, so none reaches the OS keyring."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "toft_home"))
    monkeypatch.setenv("TOFT_BACKUP_DIR", str(tmp_path / "toft_backups"))
    monkeypatch.delenv("TOFT_TENANT", raising=False)
    monkeypatch.delenv("TOFT_ENVIRONMENT", raising=False)
    # keyring's fail backend: a test that reaches the OS keyring by mistake fails, never
    # reading or writing the owner's real secrets (a test gives the vault a MemorySecrets)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", FAIL_KEYRING)


class CoarseDisk:
    """A disk that keeps a file's time in steps of two seconds, as FAT does, under a clock that
    stands still unless `toft.core.paths` waits (`waited`: how long, each time)."""

    STEP = 2_000_000_000  # ns

    def __init__(self) -> None:
        self.now = time.time_ns() // self.STEP * self.STEP + self.STEP // 4
        self.waited: list[float] = []

    def save(self, file: Path, data: bytes) -> None:
        """Write `data` to `file`, in its place when it is there, as another program would."""
        with file.open("r+b" if file.exists() else "wb") as out:
            out.write(data)
            out.truncate()
        self.keep_time(file)

    def keep_time(self, file: Path) -> None:
        """Give `file`, which was just written, the time that this disk has for now."""
        os.utime(file, ns=(self.now, self.now // self.STEP * self.STEP))

    def time_ns(self) -> int:
        return self.now

    def monotonic(self) -> float:
        return self.now / 1e9

    def sleep(self, seconds: float) -> None:
        self.waited.append(seconds)
        self.now += round(seconds * 1e9)


@pytest.fixture
def coarse_disk(monkeypatch) -> CoarseDisk:
    disk = CoarseDisk()
    monkeypatch.setattr(paths, "time", disk)
    return disk


@pytest.fixture(autouse=True, scope="session")
def _somebody_sees_the_terminal() -> Iterator[None]:
    """A test that makes stdin a terminal means one that a person looks at. Windows' answer would be
    that of the console the tests run in, which CI's runners show to nobody."""
    from toft.core import terminal

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(terminal, "_console_window", lambda: (terminal._BEHIND_A_TERMINAL, False))
        yield


@pytest.fixture(autouse=True)
def _no_disk_is_told(monkeypatch) -> None:
    """Every test's level and its backups are on one disk of this computer, which `backup.doctor`
    would say in each test that asks it, but not where the tests run in a container. A test says
    itself which folder is on which disk (`plugins/backup/tests/test_old.py`)."""
    from toft.core import level_backup

    monkeypatch.setattr(level_backup, "disks_of", lambda path: None)


@pytest.fixture(autouse=True)
def _no_real_backups(monkeypatch) -> None:
    """A test that reaches for `~/.toft-backups` (`BackupConfig`'s default) or `~/.toft` fails, as
    it binds the path and before anything is looked at. Here `~` is the test run's own folder;
    in toft it is the owner's."""
    from toft.core.scoped_paths import OutsidePath

    defaults = [Path(os.path.expanduser(f"~/{name}")) for name in (".toft", ".toft-backups")]
    real = OutsidePath.bound

    @functools.wraps(real)
    def bound(self: OutsidePath, *args: Any, **kwargs: Any) -> OutsidePath:
        place = Path(os.path.abspath(os.path.expanduser(self.given)))
        if any(place.is_relative_to(default) for default in defaults):
            pytest.fail(f"a test reached for the owner's own folder, {self.given}: give it another")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(OutsidePath, "bound", bound)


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


NO_CLIPBOARD = (
    "a test reached for the owner's real clipboard: give the vault another, "
    "VaultConfig(clipboard=toft.testing.MemoryClipboard())"
)


def _is_clipboard(args: object) -> bool:
    """Whether `args` runs the program that puts a secret on this machine's clipboard, or the one
    of macOS that it asks."""
    given = args if isinstance(args, list | tuple) else [args]
    paths = [Path(a) for a in given if isinstance(a, str | os.PathLike)]
    return any(p.parts[-2:] == ("clipboard", "holder.py") for p in paths) or any(
        p.name == "osascript" for p in paths[:1]
    )


@pytest.fixture(autouse=True)
def _no_vs_code_nor_clipboard(monkeypatch) -> None:
    """No test starts the owner's real VS Code: the real `toft.core.jupyter.launch`, or any
    process whose program is a `code` command, fails the test. A test that monkeypatches
    `jupyter.launch` with its own fake replaces this one. Nor does one reach the owner's
    clipboard: the program that holds a secret on it is never started, and none of its parts
    (`WindowsBoard()`, ...) works in a test's own process without a stand-in for the system."""
    import subprocess

    from toft.core import jupyter
    from toft.vault.types.clipboard import holder

    def launch(argv: list[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> int:
        pytest.fail(NO_VS_CODE.format(what=f"toft.core.jupyter.launch({argv!r})"))

    class Popen(subprocess.Popen):  # type: ignore[type-arg]
        def __init__(self, args: Any, *rest: Any, **kwargs: Any) -> None:
            if _is_code(args):
                pytest.fail(NO_VS_CODE.format(what=f"a process running {args!r}"))
            if _is_clipboard(args):
                pytest.fail(NO_CLIPBOARD)
            super().__init__(args, *rest, **kwargs)

    user32, fill, connect, open_window = (
        holder.Win32, holder.WindowsBoard.__init__, holder.tk_window, holder.LinuxBoard.open,
    )  # fmt: skip

    def windows(self: Any, win: Any = None, *rest: Any, **kwargs: Any) -> None:
        if win is None and holder.Win32 is user32:
            pytest.fail(NO_CLIPBOARD)
        fill(self, win, *rest, **kwargs)

    def linux(self: Any) -> None:
        if self.connect is connect:
            pytest.fail(NO_CLIPBOARD)
        open_window(self)

    monkeypatch.setattr(holder.WindowsBoard, "__init__", windows)
    monkeypatch.setattr(holder.LinuxBoard, "open", linux)
    monkeypatch.setattr(jupyter, "launch", launch)
    monkeypatch.setattr(subprocess, "Popen", Popen)


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch) -> None:
    """No test opens the owner's browser: `webbrowser.open` (its `open_new` and `open_new_tab`
    call it) raises here. A test of what opens one gives it a stand-in of its own."""
    import webbrowser

    def refuse(url: str, *args: object, **kwargs: object) -> bool:
        raise AssertionError(
            "a test opened the owner's real browser: monkeypatch.setattr(webbrowser, 'open', fake)"
        )

    monkeypatch.setattr(webbrowser, "open", refuse)


# a command in a fix: toft, a module, and a word that its operation should be
_NAMED = re.compile(r"(?<![\w./-])toft (?:--tenant \S+ )?([a-z]+) ([a-z][a-z_-]*)")
# ENGINE stands for one of a few words, so no form can be filled in with it; git's own words are
# several, and nobody can tell where they end and the sentence goes on
_NOT_OPENED = {
    "REVISION_NOT_LISTED": "query.save",
    "ENV_FILE_IN_GIT": "storage.git",
    "ENV_FILE_OPEN": "storage.git",
    "BAD_PROJECT": "storage.git",
}


def not_opened(code: str, hint: str) -> list[str]:
    """The commands in a doctor's fix that the console can't show with a Copy and a Run: each
    names one of toft's modules, and then no operation of it, or params that it refuses."""
    from toft.console.screens.fixes import fixes_in
    from toft.session import operations

    infos = operations()
    modules = {info.name.split(".")[0] for info in infos}
    bad = []
    for at in _NAMED.finditer(hint):
        operation = f"{at[1]}.{at[2].replace('-', '_')}"
        if at[1] not in modules or _NOT_OPENED.get(code) == operation:
            continue
        first = next(iter(fixes_in(hint[at.start() :], infos, "acme", None)), None)
        if first is None or first.operation != operation:
            bad.append(hint[at.start() :])
    return bad


@pytest.fixture(autouse=True)
def _doctors_fixes_open(monkeypatch) -> Iterator[None]:
    """Whatever a doctor finds in a test, the console's Doctor page can open the commands of its
    fix: so the doctors' own tests say when a hint is written so that it can't."""
    from toft.dispatch import Dispatcher

    hints: set[tuple[str, str]] = set()
    real = Dispatcher.dispatch

    @functools.wraps(real)
    def dispatch(self: Dispatcher, operation: str, /, *args: Any, **params: Any) -> Any:
        result = real(self, operation, *args, **params)
        if str(operation).endswith(".doctor"):
            notes = result.report.get("notes") if isinstance(result.report, dict) else None
            found = [*result.errors, *result.warnings]
            hints.update((issue.code, issue.hint) for issue in found if issue.hint)
            hints.update((n["code"], n["hint"]) for n in notes or () if n.get("hint"))
        return result

    monkeypatch.setattr(Dispatcher, "dispatch", dispatch)
    yield
    bad = {code: found for code, hint in sorted(hints) if (found := not_opened(code, hint))}
    assert not bad, f"the console can't open these commands of a doctor's fix: {bad}"


def _sessions_open() -> int:
    """How many sessions of this process are open and keep logs: each holds the tee on stderr."""
    runlog = sys.modules.get("toft.dispatch.runlog")  # never imported: no session was opened
    return 0 if runlog is None else runlog._STDERR._holders


@pytest.fixture(autouse=True)
def _no_session_stays_open() -> Iterator[None]:
    """A test that leaves a session open fails, by its own name: that session keeps toft's tee on
    `sys.stderr`, and a later test of this process that looks at it would fail in its place, when
    the two happen to run in one process."""
    before = _sessions_open()
    yield
    left = _sessions_open() - before
    assert left <= 0, (
        f"this test leaves {left} of its sessions open (close each: Session.close), or of its "
        "calls half ended by a press of Ctrl-C"
    )


@pytest.fixture(autouse=True)
def _no_current_session(_no_session_stays_open) -> Iterator[None]:  # it looks after this
    """Every test starts without a current session (`toft.init()`) and with no tenant fixed
    for the process: the session it opened is closed after it, so no test inherits another's
    tenant or token."""
    yield
    session = sys.modules.get("toft.session")  # never imported: no session was opened
    if session is not None:
        session.reset_process()  # a test is a process of its own


# The CI split: `--part I/N` runs only the test files of part I, so N runners share one run
# (.github/workflows/ci.yml). A file's part depends on its path and the system alone (and the
# committed DURATIONS), never on what else a run collects, so every part, and every xdist worker
# in it, puts each file in the same one part. A file longer than a part's share is SPREAD: its
# tests are dealt one by one, each by its id, over every part.

_SPLIT = pytest.StashKey[tuple[int, int, dict[str, int]]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("toft", "splitting the run over CI runners")
    group.addoption(
        "--part",
        type=_part,
        metavar="I/N",
        help="run only part I of N: test files dealt whole over N parts by their stored times on "
        f"this system ({DURATIONS}), for example --part 2/3",
    )
    group.addoption(
        "--store-durations",
        action="store_true",
        help=f"record how long each test file took on this system in {DURATIONS} (run the whole "
        "suite: a part records only its own share of a file it shares); "
        "scripts/refresh_durations.py takes them from CI's runs instead",
    )


def _part(value: str) -> tuple[int, int]:
    index, _, count = value.partition("/")
    if index.isdigit() and count.isdigit() and 1 <= int(index) <= int(count):
        return int(index), int(count)
    raise argparse.ArgumentTypeError(
        f"expected I/N with 1 <= I <= N, for example 2/3, not {value!r}"
    )


def read_durations(root: Path, system: str) -> dict[str, float]:
    """The stored time of each test file on `system` (`sys.platform`), by its path from `root`; none
    for a system that has no times yet. Each has its own: what waits on the disk takes Windows
    longest, and some files run on one system alone."""
    path = root / DURATIONS
    if not path.is_file():
        return {}
    stored = json.loads(path.read_text(encoding="utf-8")).get(system, {})
    return {str(f): float(s) for f, s in stored.items()}


def file_sizes(root: Path, testpaths: Iterable[str]) -> dict[str, int]:
    """The size in bytes of each test file under `testpaths`, by its path from `root`."""
    return {
        path.relative_to(root).as_posix(): path.stat().st_size
        for top in testpaths
        for path in sorted((root / top).rglob("test_*.py"))
    }


def with_new(stored: Mapping[str, float], sizes: Mapping[str, int]) -> dict[str, float]:
    """The time of each file in `sizes`: its stored one or, for a new file, an estimate from
    its size, at the pace of the files that have a time. It is rough (an integration test's
    file counts too, and never runs in a part), but it deals new files out with the others;
    a hash of their paths piled them into a few parts. Every part of a run sees the same
    files, so each works out the same times."""
    timed = {f: s for f, s in stored.items() if f in sizes}
    seconds, size = sum(timed.values()), sum(sizes[f] for f in timed)
    pace = seconds / size if seconds and size else 1.0
    return {f: timed[f] if f in timed else sizes[f] * pace for f in sizes}


# The part of a file whose tests are dealt one by one over every part.
SPREAD = 0


def beside(system: str) -> tuple[float, float]:
    """What part 1 and the last part do besides their tests on `system` (`sys.platform`), as shares
    of all the tests' time (.github/workflows/ci.yml): `deal`'s `checks` and `last`."""
    return CHECKS, INTEGRATION if system == "linux" else 0.0


def deal(
    seconds: Mapping[str, float], count: int, checks: float = 0.0, last: float = 0.0
) -> dict[str, int]:
    """The part, 1 to `count`, of each file, so the parts take about as long: the longest file
    first, each to the part with the least time so far. A file longer than a part's share (the
    total over `count`) is SPREAD instead, since no part holding it whole could take less, and
    every part starts with its share of those files. Part 1 starts with `checks` too, a share of
    the total: it runs what is no test, so it gets less, and never the longest file. So does the
    last part with `last`."""
    share = sum(seconds.values()) / count
    spread = {f for f, s in seconds.items() if count > 1 and s > share}
    parts = dict.fromkeys(spread, SPREAD)
    totals = [sum(seconds[f] for f in spread) / count] * count
    totals[0] += checks * sum(seconds.values())
    totals[-1] += last * sum(seconds.values())
    for f in sorted(seconds.keys() - spread, key=lambda f: (-seconds[f], f)):
        lightest = totals.index(min(totals))
        parts[f] = lightest + 1
        totals[lightest] += seconds[f]
    return parts


def _hashed(text: str, count: int) -> int:
    return zlib.crc32(text.encode()) % count + 1


def part_of(file: str, dealt: Mapping[str, int], count: int) -> int:
    """A file's part (or SPREAD): the one it was dealt to or, for a file outside `testpaths`,
    picked by a hash of its path, which every part computes the same."""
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
        root = config.rootpath
        sizes = file_sizes(root, config.getini("testpaths") or ["."])
        times = with_new(read_durations(root, sys.platform), sizes)
        config.stash[_SPLIT] = (index, count, deal(times, count, *beside(sys.platform)))
    # Under xdist only the controller records: it receives every worker's reports.
    if hasattr(config, "workerinput"):
        return
    if config.getoption("store_durations"):
        config.pluginmanager.register(_DurationRecorder(config.rootpath), "toft-durations")
    if config.getoption("part") is not None and os.environ.get("GITHUB_ACTIONS") == "true":
        config.pluginmanager.register(_TimesInTheLog(), "toft-times")


def time_lines(seconds: Mapping[str, float]) -> list[str]:
    """How a CI part says how long its files took, the slowest first."""
    slowest = sorted(seconds, key=lambda f: (-seconds[f], f))
    return [f"file time {seconds[f]:8.2f} s  {f}" for f in slowest]


class _FileTimes:
    """Sums each file's setup, call and teardown times."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        f = report.nodeid.split("::", 1)[0]
        self.seconds[f] = self.seconds.get(f, 0.0) + report.duration


class _TimesInTheLog(_FileTimes):
    """Prints them at the end of a CI part, folded: whoever looks why it was slow finds them
    there, and scripts/refresh_durations.py reads them for DURATIONS."""

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        if not self.seconds:  # --collect-only
            return
        for line in ("::group::Time of each test file", *time_lines(self.seconds), "::endgroup::"):
            terminalreporter.write_line(line)


class _DurationRecorder(_FileTimes):
    """Merges them into this system's times in DURATIONS: a file that ran gets its new time, one
    that did not keeps its old one, a deleted file is dropped."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    def pytest_sessionfinish(self) -> None:
        path, system = self.root / DURATIONS, sys.platform
        stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        old = read_durations(self.root, system).items()
        times = {f: s for f, s in old if (self.root / f).is_file()}
        stored[system] = times | {f: round(s, 2) for f, s in self.seconds.items()}
        path.parent.mkdir(parents=True, exist_ok=True)
        stage = path.with_name(f"{path.name}.tmp")
        text = json.dumps(stored, indent=1, sort_keys=True) + "\n"
        stage.write_text(text, encoding="utf-8", newline="\n")  # LF on Windows too
        os.replace(stage, path)
