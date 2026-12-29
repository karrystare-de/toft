"""How `toft` ends where a person or a program does something else by then: a pipe that nobody
reads any more, Ctrl-C while toft is still being read, a console that nobody sees, and the letters
that a pipe on Windows takes. Each in a process of its own, as those are of a process."""

from __future__ import annotations

import locale
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.testing import KERNEL_S, run_cli, start_kernel

WINDOWS = sys.platform == "win32"
only_windows = pytest.mark.skipif(not WINDOWS, reason="only Windows has consoles")
UNSEEN = subprocess.CREATE_NO_WINDOW if WINDOWS else 0  # a console, and no window of it
SOON = 60


@pytest.fixture
def start(tmp_path) -> Iterator[Callable[..., subprocess.Popen[bytes]]]:
    """`start(code, *words)`: `code`, then `toft` with `words`, in a Python of its own, which runs
    a folder's `__main__.py` as it does the one in toft.exe. What still runs as the test ends is
    ended."""
    started: list[subprocess.Popen[bytes]] = []

    def run(code: str, *words: str, **how) -> subprocess.Popen[bytes]:
        program = tmp_path / f"program{len(started)}"
        program.mkdir()
        (program / "__main__.py").write_text(
            f"import sys\nfrom toft.__main__ import main\n{code}\nsys.exit(main())",
            encoding="utf-8",
        )
        started.append(_started(program, words, how))
        return started[-1]

    yield run
    for one in started:
        one.kill()
        one.wait()
        for pipe in (one.stdout, one.stderr):
            if pipe is not None:
                pipe.close()


def _started(program: Path, words: tuple[str, ...], how: dict[str, Any]) -> subprocess.Popen[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    pipes = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    return subprocess.Popen(
        [sys.executable, str(program), *words], env=env, creationflags=UNSEEN, **(pipes | how)
    )


# -- a pipe that nobody reads any more -------------------------------------------------------------


@pytest.fixture
def many(capsys, monkeypatch):
    """A folder whose listing is longer than a pipe holds."""
    for words in (("tenant", "create", "acme"), ("storage", "create", "heads")):
        assert run_cli(words, capsys, monkeypatch, tty=False)[0] == 0
    for n in range(1500):
        (toft_home() / f"tenants/acme/files/heads/a_name_that_is_long_{n:04}.txt").touch()


@pytest.mark.parametrize("json_", [(), ("--json",)], ids=["plain", "json"])
@pytest.mark.parametrize(
    "words",
    [("storage", "search", "--name", "long", "--limit", "1500"), ("storage", "list")],
    ids=["long", "short"],
)
def test_a_pipe_closed_early_ends_it_quietly(start, many, words, json_):
    """`toft ... | head -1`, and `| less` that is left: the answer was given, as far as wanted."""
    ran = start("", *json_, *words)
    assert ran.stdout is not None and ran.stderr is not None
    ran.stdout.close()
    said = ran.stderr.read()
    assert (ran.wait(SOON), said) == (0, b"")


def test_an_error_that_nobody_reads_keeps_its_exit_code(start):
    """`toft ... 2>&1 | head -0`: whoever looks at the code still sees that it failed."""
    ran = start("", "tenant", "show", "nope", stderr=subprocess.STDOUT)
    assert ran.stdout is not None
    ran.stdout.close()
    assert ran.wait(SOON) == 3


@pytest.mark.parametrize("words", [("--help",), ("tenant", "--help"), ("tenant",)])
def test_help_that_nobody_reads_ends_quietly_too(start, words):
    """argparse prints it, and ends the process itself."""
    heard = start("", *words)
    heard.communicate(timeout=SOON)
    ran = start("", *words)
    assert ran.stdout is not None and ran.stderr is not None
    ran.stdout.close()
    said = ran.stderr.read()
    assert ran.wait(SOON) == heard.returncode and b"Exception ignored" not in said


def test_the_doctors_findings_that_nobody_reads_keep_their_exit_code(start, capsys, monkeypatch):
    assert run_cli(("tenant", "create", "acme"), capsys, monkeypatch, tty=False)[0] == 0
    (toft_home() / "tenants/acme/catalogs/storage.sqlite").write_bytes(b"no catalog")
    monkeypatch.setenv("PYTHONUNBUFFERED", "1")  # each print fails at once, not the last flush
    for as_json in ((), ("--json",)):
        ran = start("", *as_json, "doctor", stderr=subprocess.STDOUT)
        assert ran.stdout is not None
        ran.stdout.close()
        assert ran.wait(SOON) == 5


def test_a_call_whose_end_nobody_can_tell_any_more_did_not_go_well(start):
    """What prints elsewhere than `render.say`, and gets no further."""
    code = """
import toft.cli.main
sys.modules["toft.cli.main"].main = lambda words: print("a" * 20_000) or 5"""
    ran = start(code, "today")
    assert ran.stdout is not None and ran.stderr is not None
    ran.stdout.close()
    assert (ran.stderr.read(), ran.wait(SOON)) == (b"", 1)


@pytest.mark.parametrize("words", [("--version",), ("tenant", "list")], ids=["version", "a call"])
def test_another_error_of_the_output_is_still_one(start, words):
    """A full disk, for a file that takes the answer."""
    code = """
import io, os
class Full(io.TextIOWrapper):
    def write(self, text): raise OSError(28, "No space left on device")
sys.stdout = Full(open(os.devnull, "wb"))"""
    ran = start(code, *words)
    said = ran.communicate(timeout=SOON)[1]
    assert ran.returncode == 1 and b"No space left on device" in said


# -- Ctrl-C while toft is still being read ---------------------------------------------------------

# The press comes as the CLI is read: where a module makes a dataclass Python runs a text as code,
# and such a press changes the process's own exit code even when it is caught
PRESSED = """
class Press:
    def find_spec(self, name, path=None, target=None):
        if name == "toft.cli.main":
            {press}
sys.meta_path.insert(0, Press())"""


@pytest.mark.parametrize("press", ["raise KeyboardInterrupt", "exec('raise KeyboardInterrupt')"])
def test_ctrl_c_before_toft_is_read_is_interrupted_too(start, press):
    ran = start(PRESSED.format(press=press), "today")
    out, said = ran.communicate(timeout=SOON)
    assert (ran.returncode, out, said.split()) == (130, b"", [b"interrupted"])


def test_a_press_that_the_cli_caught_in_a_text_run_as_code_is_130_too(start):
    code = """
import toft.cli.main
cli = sys.modules["toft.cli.main"]  # the package has a function of that name
def stopped(words):
    try:
        exec("raise KeyboardInterrupt")
    except KeyboardInterrupt:
        return 130
cli.main = stopped"""
    ran = start(code, "today")
    ran.communicate(timeout=SOON)
    assert ran.returncode == 130


# -- a console that nobody sees --------------------------------------------------------------------


@only_windows
@pytest.mark.parametrize(
    ("words", "said"),
    [
        (("tenant", "create", "beta", "--display-name", "-"), None),
        (("backup", "create", "--passphrase", "-"), b"--passphrase - < "),
        (("docs", "new", "Plan", "--text", "-"), b"--text - < "),
    ],
    ids=["no secret", "a secret", "a text"],
)
def test_nothing_is_asked_where_nobody_sees_the_question(start, many, words, said):
    """A task that runs hidden has a console all the same, where `-` waited for ever."""
    hidden = "import os\nsys.stdin = open('CONIN$')"
    ran = start(hidden, *words)
    told = ran.communicate(timeout=SOON)[1]
    if said is None:
        assert b"NOBODY_TO_ASK" not in told
    else:
        assert ran.returncode == 2 and b"NOBODY_TO_ASK" in told and said in told


# -- the letters that a pipe on Windows takes ------------------------------------------------------

SAYS = """
import ctypes
ctypes.windll.kernel32.SetConsoleOutputCP({page})  # of its own hidden console alone
import toft.cli.main, toft.core.terminal
if {seen}:
    toft.core.terminal.is_seen = lambda: True  # as if that were a person's terminal
cli = sys.modules["toft.cli.main"]  # the package has a function of that name
def say(words, real=cli.main):
    code = real(["--version"])
    print("Gr\\u00fc\\u00dfe \\u2603")
    return code
cli.main = say"""


def letters(start, page: int, seen: bool = True, **how) -> bytes:
    ran = start(SAYS.format(page=page, seen=seen), "greet", **how)
    out = ran.communicate(timeout=SOON)[0] or b""
    assert ran.returncode == 0
    return out


@only_windows
@pytest.mark.parametrize(
    ("page", "read_as", "text"),
    [
        (437, "cp437", "Gr\u00fc\u00dfe \\u2603"),
        (850, "cp850", "Gr\u00fc\u00dfe \\u2603"),
        (65001, "utf-8", "Gr\u00fc\u00dfe \u2603"),
    ],
)
def test_a_pipe_gets_the_letters_of_the_console(start, page, read_as, text):
    """`more`, `findstr` and PowerShell read what a program writes in the console's code page."""
    assert text in letters(start, page).decode(read_as)


@only_windows
def test_a_program_reads_the_letters_that_python_writes(start, monkeypatch):
    """The console of a hidden task or a service, which nobody sees; a kernel's, which it may share
    with the terminal that Jupyter was started in; one whose code page Python does not know."""
    of_python = "Gr\u00fc\u00dfe".encode(locale.getencoding())
    assert of_python in letters(start, 437, seen=False)
    assert of_python in letters(start, 20127)
    monkeypatch.setenv("JPY_PARENT_PID", "1")
    assert of_python in letters(start, 437)


def test_a_cell_reads_toft_s_letters(capsys, monkeypatch):
    """`!toft ...` in a real kernel, and a program that a cell starts."""
    name = "Gr\u00fc\u00dfe \u2013 5 \u20ac.txt"  # the console's own code page lacks two of them
    for words in (("tenant", "create", "acme"), ("storage", "create", "heads")):
        assert run_cli(words, capsys, monkeypatch, tty=False)[0] == 0
    (toft_home() / "tenants/acme/files/heads" / name).touch()
    toft = [sys.executable, "-m", "toft", "--tenant", "acme", "storage", "search", "--name", "5"]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    manager, client = start_kernel(env=env)
    said: list[str] = []

    def hear(message) -> None:
        said.append(str(message["content"]))

    try:
        for cell in (
            "!" + subprocess.list2cmdline(toft),
            f"import subprocess\nsubprocess.run({toft}, capture_output=True, text=True).stdout",
        ):
            said.clear()
            client.execute_interactive(cell, timeout=KERNEL_S, output_hook=hear)
            assert name in "".join(said)
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


@only_windows
def test_a_file_and_a_said_encoding_stay_as_they_were(start, tmp_path):
    with (tmp_path / "out.txt").open("wb") as file:
        letters(start, 437, stdout=file)
    assert "Gr\u00fc\u00dfe" in (tmp_path / "out.txt").read_bytes().decode(locale.getencoding())
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    code = f"import sys\nfrom toft.__main__ import main\n{SAYS.format(page=437, seen=True)}\nmain()"
    for said in ({"PYTHONIOENCODING": "utf-8"}, {"PYTHONUTF8": "1"}):
        ran = subprocess.run(
            [sys.executable, "-c", code, "greet"], env=env | said, creationflags=UNSEEN,
            stdin=subprocess.DEVNULL, capture_output=True, timeout=SOON, check=True,
        )  # fmt: skip
        assert "Gr\u00fc\u00dfe \u2603" in ran.stdout.decode("utf-8")
