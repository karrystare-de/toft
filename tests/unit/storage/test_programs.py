"""The computer's programs as storage finds and runs them (`toft.dispatch.running`), and a test's in
their place (`toft.testing.FakePrograms`): what toft does with what one prints is toft's own code
with either. Ctrl-C at each moment of a real one's start is `test_procs.py`'s."""

from __future__ import annotations

import ast
import contextlib
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher
from toft.dispatch import running as seam
from toft.storage import MODULE as STORAGE
from toft.storage import projects
from toft.testing import FakePrograms, FakeRun

from .conftest import Store, as_, err, ok

SECRET = "Kork-Ulme-77"
PRINTS = f"first \u2192 line\nlogin {SECRET}\n"  # the arrow: Windows' own encoding lacks it


# -- what stands above the seam ------------------------------------------------------------------


@pytest.fixture
def stored(home, uv) -> Iterator[tuple[Dispatcher, Store]]:
    """A Dispatcher on acme, which has project `p`, and the store of its runs and their logs."""
    store = Store(max_log_bytes=10_000)
    with Dispatcher(TenantContext.at(home, "acme"), {}, store) as d:
        for spec in (STORAGE, ARTIFACTS):
            d.register(spec)
        ok(d.dispatch("storage.create", scope="p", kind="project"))
        yield d, store


def test_a_secret_that_uv_prints_shows_nowhere(stored, programs, monkeypatch, capsys):
    """The fake prints it as uv would, and takes nothing out."""
    d, store = stored
    monkeypatch.setenv("UV_INDEX_URL", f"https://me:{SECRET}@host.example/simple")
    programs.runs = lambda run: run.says(PRINTS) or 3
    capsys.readouterr()
    result = d.dispatch("storage.sync", scope="p")
    e, shown, log = err(result, "SYNC_FAILED"), capsys.readouterr().err, store.logs[-1]
    assert "first \u2192 line\nlogin <redacted>\n" in shown and "login <redacted>\n" in log.text
    assert "login <redacted>" in e.message  # of the last lines that are kept
    everything = shown + log.text + json.dumps(result.to_dict()) + repr(store.results)
    assert SECRET not in everything + repr(store.started_runs)


@pytest.mark.parametrize("real", [False, True], ids=["a test's", "a real one"])
def test_what_it_prints_is_shown_and_what_it_writes_to_a_file_is_not(tmp_path, programs, real):
    """toft reads uv's answer from the file: what uv says beside it goes to the terminal. With no
    file, all does."""
    code = f"import sys; print('data'); print({PRINTS!r}, end='', file=sys.stderr); sys.exit(3)"

    def fake(run: FakeRun) -> int:
        (run.stdout or run.printed).write(b"data\n")
        run.says(PRINTS)
        return 3

    programs.runs = (lambda run: [sys.executable, "-c", code]) if real else fake
    env, said = projects.clean_variables(tmp_path), []
    with tempfile.TemporaryFile() as out:
        given = {"cwd": tmp_path, "env": env, "hide": (SECRET,), "show": said.append}
        assert projects.spawn(["uv", "version"], stdout=out, **given) == 3
        out.seek(0)
        assert out.read().split() == [b"data"]
    assert said == (shown := ["first \u2192 line\n", "login <redacted>\n"])
    said.clear()
    assert projects.spawn(["uv", "version"], **given) == 3
    assert sorted(said) == ["data\n", *shown]


def test_one_that_is_gone_since_it_was_found_is_not_installed(d, files, programs, uv):
    ok(d.dispatch("storage.create", scope="p", kind="project"))
    uv.unlink()  # and no fake runs in its place
    e = err(d.dispatch("storage.sync", scope="p"), "NOT_INSTALLED")
    assert "uv" in e.message and "still installed" in e.hint


@pytest.mark.parametrize("who", ["show", "waits_for"])
def test_a_file_that_something_else_misses_is_no_program_that_is_gone(tmp_path, who):
    """The program is there, and runs: whoever shows its lines, say, can't open a file."""
    argv, env = [sys.executable, "-I", "-c", "print('up')"], dict(os.environ)
    fails = {who: lambda _: (tmp_path / "notes.txt").read_text("utf-8")}
    with pytest.raises(FileNotFoundError, match="notes.txt"):
        projects.spawn(argv, cwd=tmp_path, env=env, **fails)


# -- the computer's own --------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["uv", "git", "code"])
def test_a_program_is_the_one_on_path_or_none(tmp_path, monkeypatch, name):
    program = tmp_path / (name + (".cmd" if os.name == "nt" else ""))
    program.touch(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    found = seam.current().find(name)
    assert found is not None and Path(found).samefile(program)
    monkeypatch.setenv("PATH", "")
    assert seam.current().find(name) is None


def test_an_end_that_comes_before_the_program_started_ends_it(tmp_path):
    """A cancel may come at any moment: whoever waits is told how to end it first."""

    @contextlib.contextmanager
    def cancelled(end: Callable[[], None]) -> Iterator[None]:
        end()
        yield

    waits = [sys.executable, "-I", "-c", "import time; time.sleep(30)"]
    given = {"cwd": tmp_path, "env": dict(os.environ), "read": lambda stream: stream.read()}
    assert seam.current().run(waits, **given, waits_for=cancelled) != 0


def test_a_question_is_answered_as_it_was_printed_or_takes_too_long():
    """Byte for byte: a file's text is not toft's to change. Nothing given is the end at once."""
    asks = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read() + b'.'); sys.exit(4)"
    argv, env = [sys.executable, "-I", "-c", asks], dict(os.environ)
    for given in (b"", b"a\r\nb\xff\n"):
        done = seam.current().ask(argv, env=env, given=given, timeout=60)
        assert (done.returncode, done.stdout) == (4, given + b".")
    with pytest.raises(subprocess.TimeoutExpired):
        waits = [sys.executable, "-I", "-c", "import time; time.sleep(30)"]
        seam.current().ask(waits, env=env, timeout=0.2)


@pytest.mark.parametrize(
    ("said", "answer"),
    [(b"a\r\nb\rc\xff\n", "a\nb\nc\ufffd\n"), ("fails", None), ("too slow", None)],
)
def test_git_s_answer_is_text_with_line_feeds_alone_or_none(tmp_path, programs, said, answer):
    def asks(argv, *, env, timeout, **_) -> subprocess.CompletedProcess[bytes]:
        assert env == {"GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"}  # it changes nothing
        assert timeout == 60  # a page waits for it
        if said == "too slow":
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, said == "fails", said if answer else b"")

    programs.asks = asks
    assert projects.git_output("git", tmp_path, {}, "log") == answer


@pytest.mark.parametrize(
    ("who", "operation", "question", "says"),
    [
        ("main", "storage.project_files", "check-ignore", "which files of p it leaves out"),
        ("notes", "storage.source", "ls-tree", "the project's last commit"),
        ("notes", "storage.source", "cat-file", "the project's last commit"),
    ],
)
def test_a_git_that_is_too_slow_is_git_failed(d, programs, uv, who, operation, question, says):
    ok(d.dispatch("storage.create", scope="p", kind="project"))

    def asks(argv, *, timeout, **how) -> subprocess.CompletedProcess[bytes]:
        if question in argv:
            raise subprocess.TimeoutExpired(argv, timeout)
        return programs.real.ask(argv, timeout=timeout, **how)

    programs.asks = asks
    result = (d.read if who == "main" else functools.partial(as_, d, who))(operation, scope="p")
    (said,) = (*result.errors, *result.warnings)  # the files of a folder show without git's word
    assert said.code == "GIT_FAILED" and says in said.message


# -- a test's ------------------------------------------------------------------------------------


def test_what_a_test_says_nothing_of_fails_it_when_no_real_ones_were_given(tmp_path):
    fake = FakePrograms(uv="C:/uv.exe", git=None)
    assert fake.find("uv") == "C:/uv.exe" and fake.find("git") is None
    with pytest.raises(AssertionError, match="code"):
        fake.find("code")
    with pytest.raises(AssertionError, match="uv"):
        fake.run(["uv", "sync"], cwd=tmp_path, env={}, read=lambda stream: None)
    with pytest.raises(AssertionError, match="git"):
        fake.ask(["git", "status"], env={}, timeout=1)


def test_a_wait_that_does_not_say_what_a_cancel_may_end_fails_the_test(tmp_path):
    """Else `keeps` would be None, as for a program that can be ended."""
    fake = FakePrograms()
    fake.runs = lambda run: 0
    given = {"cwd": tmp_path, "env": {}, "read": lambda stream: None}
    with pytest.raises(AttributeError, match="keywords"):
        fake.run(["uv"], **given, waits_for=lambda end: contextlib.nullcontext())


def test_no_program_of_a_project_is_the_owners_vs_code(d, programs, uv, tmp_path):
    """The root `conftest.py` fails a test that would start it, this way too."""
    code = str(tmp_path / "code.cmd")  # not there: without the guard nothing could start
    ok(d.dispatch("storage.create", scope="p", kind="project"))
    programs.found["code"] = code
    given = {"cwd": tmp_path, "env": {}, "read": lambda stream: None}
    for start in (
        lambda: d.dispatch("storage.open", scope="p"),
        lambda: programs.run([code, "."], **given),
        lambda: programs.ask([code, "."], env={}, timeout=1),
    ):
        with pytest.raises(pytest.fail.Exception, match="real VS Code"):
            start()


# -- who asks for one ----------------------------------------------------------------------------

FINDS = {"find_program", "find_code"}
RUNS = {"run", "call", "check_call", "check_output", "Popen"}  # of `subprocess`
STARTS = re.compile(r"system|popen|startfile|exec\w*|(posix_)?spawn\w*")  # of `os`
HAVE = {"subprocess", "os", "toft.dispatch.running"}  # asked by their own names alone


def named(code: str) -> set[str]:
    """What `code` has that finds a program or starts one. Not a parser of every way to one."""
    nodes = [*ast.walk(ast.parse(code))]
    found = {getattr(node, key, None) for node in nodes for key in ("id", "attr", "name")} & FINDS
    chained = [n.value.func for n in nodes if isinstance(n, ast.Attribute)
               and isinstance(n.value, ast.Call)]  # fmt: skip
    for node in nodes:
        match node:
            case ast.Attribute(value=ast.Name(id="subprocess"), attr=name) if name in RUNS:
                found.add(f"subprocess.{name}")
            case ast.Attribute(value=ast.Name(id="os"), attr=name) if STARTS.fullmatch(name):
                found.add(f"os.{name}")
            case ast.Attribute(value=ast.Name(id="running"), attr="current"):
                if node not in chained:  # `test_reads_programs.py` would not see its use
                    found.add("running.current() in a name of its own")
            case ast.Import(names=names) | ast.ImportFrom(names=names):
                of = getattr(node, "module", None)
                whole = {f"{of}.{n.name}" if of else n.name for n in names if n.asname}
                found |= {f"{module}, by another name" for module in {of, *whole} & HAVE}
    return found


def test_nothing_else_in_storage_finds_or_starts_one():
    """But a runtime's worker, whose start is `procs`' too, and `envhandlers` names its type."""
    folder = Path(projects.__file__).parent
    found = {p.relative_to(folder).as_posix(): names for p in folder.rglob("*.py")
             if (names := named(p.read_text("utf-8")))}  # fmt: skip
    assert found.pop("procs.py") == found.pop("envhandlers.py") == {"subprocess.Popen"}
    assert found == {}
    assert named(Path(seam.__file__).read_text("utf-8")) == {
        *FINDS, "subprocess.run", "subprocess.Popen",
    }  # fmt: skip


@pytest.mark.parametrize(
    "code",
    [
        "find_program('git')",
        "subprocess.run(argv)",
        "import subprocess as sp",
        "from subprocess import run",
        "os.system('git status')",
        "os.popen('git status')",
        "os.spawnv(os.P_WAIT, git, argv)",
        "from os import system",
        "own = running.current()",
        "tell(running.current)",
        "from toft.dispatch.running import current",
        "from toft.dispatch import running as own",
    ],
)
def test_another_way_to_one_is_seen(code):
    assert named(code)
    assert named("import os, subprocess\nrunning.current().ask(argv, timeout=os.getpid())") == set()


PAST = {"spawn", "find_uv", "find_git", "find_code", "git_output"}


def replaced(code: str) -> set[str]:
    """The names of toft's own that `code` puts something else in the place of."""
    return {
        arg.value.rpartition(".")[2]
        for node in ast.walk(ast.parse(code))
        if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "setattr"
        for arg in node.args[:2]
        if isinstance(arg, ast.Constant)
    }


def test_no_test_of_storage_puts_a_stand_in_past_the_seam():
    tests = Path(__file__).parent.glob("*.py")
    assert {p.name: past for p in tests if (past := replaced(p.read_text("utf-8")) & PAST)} == {}


@pytest.mark.parametrize("what", ["projects, 'spawn'", "'toft.storage.projects.spawn'"])
@pytest.mark.parametrize("how", ["setattr", "monkeypatch.setattr"])
def test_a_stand_in_past_the_seam_is_seen(how, what):
    assert replaced(f"{how}({what}, fake)") == {"spawn"}
