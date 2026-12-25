"""`toft.core.programs.start_script`: a script of toft's own that goes on when toft has ended."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from toft.core import programs
from toft.core.processes import CREATE_BREAKAWAY_FROM_JOB
from toft.core.programs import start_script
from toft.storage import procs

TALKS = """
import json, os, sys, time
said = sys.stdin.buffer.readline().decode().strip()
print(json.dumps({"argv": sys.argv[1:], "said": said, "isolated": sys.flags.isolated,
                  "no_site": sys.flags.no_site, "cwd": os.getcwd()}), flush=True)
if len(sys.argv) > 1:
    time.sleep(1.0)
    with open(sys.argv[1], "w") as f:
        f.write("done")
"""


@pytest.fixture
def script(tmp_path: Path) -> str:
    path = tmp_path / "talks.py"
    path.write_text(TALKS, encoding="utf-8")
    return str(path)


def test_it_talks_over_its_pipes_and_takes_nothing_of_the_folder_it_is_started_in(
    script: str, tmp_path: Path, monkeypatch
):
    here = tmp_path / "somebody's folder"
    here.mkdir()
    (here / "json.py").write_text("raise SystemExit('the folder is in the way')", encoding="utf-8")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PYTHONPATH", str(here))
    process = start_script(script).process
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(b"hello\n")
    process.stdin.close()
    told = json.loads(process.stdout.readline())
    process.stdout.close()
    assert process.wait(timeout=20) == 0
    assert (told["said"], told["argv"]) == ("hello", [])
    assert (told["isolated"], told["no_site"]) == (1, 1)
    # nor does it keep that folder open: Windows can't remove a folder a process works in
    assert Path(told["cwd"]) != here


def test_it_goes_on_when_who_started_it_has_ended(script: str, tmp_path: Path):
    out = tmp_path / "out.txt"
    starts = (
        "import sys; from toft.core.programs import start_script;"
        " p = start_script(*sys.argv[1:]).process;"
        " p.stdin.write(b'hi\\n'); p.stdin.close(); print(p.stdout.readline().decode())"
    )
    began = time.monotonic()
    # its output is caught: a script that held on to it would keep `toft vault copy | cat` waiting
    done = subprocess.run(
        [sys.executable, "-c", starts, script, str(out)], capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["said"] == "hi"
    assert not out.exists(), "the script ended first: this test shows nothing"
    while not out.exists() and time.monotonic() - began < 30:
        time.sleep(0.05)
    assert out.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_it_starts_in_a_job_object_that_lets_none_out(monkeypatch):
    """A terminal or a kernel's manager may run toft in a job object that allows no breakaway:
    the script then starts in it, as nothing else can."""
    tried: list[int] = []

    class Popen:
        def __init__(self, argv: list[str], *, creationflags: int, **_: object) -> None:
            tried.append(creationflags)
            if creationflags & CREATE_BREAKAWAY_FROM_JOB:
                raise PermissionError(13, "Access is denied", None, 5)

    monkeypatch.setattr(programs.subprocess, "Popen", Popen)
    assert start_script("x.py").ends_with_main
    first, second = tried
    assert first == second | CREATE_BREAKAWAY_FROM_JOB
    assert second & subprocess.CREATE_NO_WINDOW


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_another_refusal_is_not_taken_for_a_job_objects(monkeypatch):
    """1260: a rule of the machine's (AppLocker) lets the program not run at all."""
    tried: list[int] = []

    def refuses(argv: list[str], *, creationflags: int, **_: object) -> None:
        tried.append(creationflags)
        raise PermissionError(13, "blocked by group policy", None, 1260)

    monkeypatch.setattr(programs.subprocess, "Popen", refuses)
    with pytest.raises(PermissionError, match="group policy"):
        start_script("x.py")
    assert len(tried) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_a_script_in_a_real_job_object_that_lets_none_out_ends_with_it(
    script: str, tmp_path: Path, process_watch
):
    """Who starts it is the base interpreter, in a cursor's job object (`toft.storage.procs`), as a
    launcher or an IDE runs a terminal: closing that ends all in it."""
    starts = (
        "import sys, time; from toft.core.programs import start_script;"
        " s = start_script(sys.argv[1]); print(s.process.pid, int(s.ends_with_main), flush=True);"
        " time.sleep(600)"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    base = getattr(sys, "_base_executable", sys.executable)
    main = procs.start([base, "-c", starts, script], cwd=tmp_path, env=env)
    try:
        assert main.stdout is not None
        pid, ends_with_main = main.stdout.readline().split()
        assert ends_with_main == b"1"
        watch = process_watch(int(pid))
        assert not watch.gone_within(0)  # it waits for a line on its stdin
        main.kill()
        assert watch.gone_within(20)
    finally:
        main.kill()
        main.wait(timeout=20)
        main.close_pipes()


def test_one_that_nothing_holds_does_not_end_with_who_started_it(monkeypatch):
    tried: list[dict[str, object]] = []
    monkeypatch.setattr(programs.subprocess, "Popen", lambda argv, **how: tried.append(how))
    assert start_script("x.py").ends_with_main is False
    (how,) = tried
    if sys.platform == "win32":
        assert how["creationflags"] & CREATE_BREAKAWAY_FROM_JOB
    else:
        assert how["start_new_session"] is True
