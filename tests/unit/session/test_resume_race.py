"""Three kernels start at once in one notebook, round after round, while that notebook's old
session lies dead: exactly one of them resumes it, and none resumes a live sibling. Each
kernel is a process of its own that stays up for every round, so a round costs a
`toft.init()`, not an interpreter's start."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE

ROUNDS = 12
KERNELS = 3
WAIT = 120.0  # seconds: a loaded machine starts three interpreters slowly

KERNEL = """
import json, os, sys, time
from pathlib import Path
import toft

folder, name, rounds = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])


def wait(path):
    deadline = time.monotonic() + 120
    while not path.exists():
        if time.monotonic() > deadline:
            sys.exit(3)
        time.sleep(0.002)


staged = folder / f"up-{name}.part"
staged.write_text("up", encoding="utf-8")
os.replace(staged, folder / f"up-{name}")
for i in range(rounds):
    wait(folder / f"go-{i}")
    os.environ["JPY_SESSION_NAME"] = f"race{i}.ipynb"
    s = None
    try:
        s = toft.init()
        out = {"token": s.token, "resumed": s.resumed}
    except Exception as exc:
        out = {"error": f"{type(exc).__name__}: {exc}"}
    staged = folder / f"r-{i}-{name}.part"
    staged.write_text(json.dumps(out), encoding="utf-8")
    os.replace(staged, folder / f"r-{i}-{name}")
    wait(folder / f"done-{i}")
    if s is not None:
        s.close()
"""


class Scratch(Handler):
    """Makes a temp scope for its session, as a call that needs one does."""

    name = "scratch.make"
    module = "scratch"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        session = self.context.dispatcher.session_id
        made = self.context.dispatch("storage.temp_create", purpose="p", session=session)
        return Outcome(report=made.report)


def dead_kernel(home: Path, notebook: str) -> str:
    """A session of `notebook` that made a temp scope and whose process went without closing
    it: its record stays open and its lock is free."""
    d = Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore(), session_id=new_id())
    for spec in (SESSIONS, STORAGE, ModuleSpec("scratch", ModuleConfig, (Scratch,))):
        d.register(spec)
    d.session_call("sessions.open", notebook=notebook).raise_for_error()
    d.dispatch("scratch.make").raise_for_error()
    d.close()
    return str(d.session_id)


def read(path: Path) -> dict[str, str | None]:
    """A kernel's answer; Windows may refuse a file just renamed into place for a moment."""
    deadline = time.monotonic() + WAIT
    while True:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            assert time.monotonic() < deadline, f"{path.name} stayed locked"
            time.sleep(0.01)


def wait_for(paths: list[Path], procs: list[subprocess.Popen[str]]) -> None:
    deadline = time.monotonic() + WAIT
    while not all(p.exists() for p in paths):
        for proc in procs:
            assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
        assert time.monotonic() < deadline, "a kernel did not answer"
        time.sleep(0.01)


def test_three_kernels_starting_at_once_resume_the_dead_session_once(create, tmp_path):
    home = create("acme")
    folder = tmp_path / "race"
    folder.mkdir()
    env = {**os.environ, "TOFT_HOME": str(home)}
    env.pop("TOFT_TENANT", None)
    names = [f"k{n}" for n in range(KERNELS)]
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", KERNEL, str(folder), name, str(ROUNDS)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        for name in names
    ]
    try:
        wait_for([folder / f"up-{name}" for name in names], procs)
        for i in range(ROUNDS):
            dead = dead_kernel(home, f"race{i}.ipynb")
            (folder / f"go-{i}").write_text("go", encoding="utf-8")
            answers = [folder / f"r-{i}-{name}" for name in names]
            wait_for(answers, procs)
            found = [read(a) for a in answers]
            assert not [f for f in found if "error" in f], found
            resumed = [f["resumed"] for f in found if f["resumed"] is not None]
            assert resumed == [dead], (i, dead, found)  # once, and never a live sibling
            (folder / f"done-{i}").write_text("done", encoding="utf-8")
        assert [proc.wait(timeout=WAIT) for proc in procs] == [0] * KERNELS
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
