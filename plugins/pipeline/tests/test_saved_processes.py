"""Saving from several processes at once, and a save whose process dies halfway. Each process
is a real one with a session of its own, as two notebooks have."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from toft.core.tenant import toft_home

from .conftest import ok, refused, save
from .operations import document

ROUNDS = 8
PROCESSES = 3
WAIT = 180.0  # seconds: a loaded machine starts three interpreters slowly

# What each process starts with: the tests' operations and fake ops, and a session in tenant t.
SESSION = """
import json, os, sys, time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import fakes, operations
from operations import document
from toft import modules
from toft.testing import inline_session
from toft_pipeline.ops import register

modules.MODULES = operations.specs()
for op in fakes.FAKES:
    register(op)
"""

# In each round every process waits for the others, then saves the same document of a new
# name, and then one of its own.
SAVER = (
    SESSION
    + """
folder, me, names, rounds = Path(sys.argv[2]), sys.argv[3], sys.argv[4].split(), int(sys.argv[5])


def together(point):
    (folder / f"{point}-{me}").touch()
    deadline = time.monotonic() + 120
    while missing := [n for n in names if not (folder / f"{point}-{n}").exists()]:
        if time.monotonic() > deadline:
            sys.exit(f"waited 120 s at round {point} for process {', '.join(missing)}")
        time.sleep(0.001)


kept = []
with inline_session() as s:
    for i in range(rounds):
        together(i)
        for expr in ("amount > 1", f"amount > {100 + int(me)}"):
            result = s.dispatch("pipeline.save", document=document(f"p{i}", expr))
            kept.append(dict(result.raise_for_error().report))
print(json.dumps(kept))
"""
)

# Its process ends as soon as the artifact is registered: a power cut between the two catalogs.
DIES = (
    SESSION
    + """
import dataclasses

artifacts = next(m for m in modules.MODULES if m.name == "artifacts")
real = next(h for h in artifacts.handlers if h.name == "artifacts.register")


class Register(real):
    def on_handle(self, request):
        super().on_handle(request)
        os._exit(9)


handlers = tuple(Register if h is real else h for h in artifacts.handlers)
broken = dataclasses.replace(artifacts, handlers=handlers)
modules.MODULES = tuple(broken if m is artifacts else m for m in modules.MODULES)
with inline_session() as s:
    s.dispatch("pipeline.save", document=document("orders", "amount > 1"))
"""
)


def start(code: str, *args: str) -> subprocess.Popen[str]:
    here = str(Path(__file__).parent)
    return subprocess.Popen(
        [sys.executable, "-c", code, here, *args],
        env={**os.environ, "TOFT_HOME": str(toft_home())},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


def finish(procs: list[subprocess.Popen[str]]) -> list[tuple[int, str, str]]:
    """Each process's exit code and output; every one has ended when this returns."""
    try:
        done = [(p, *p.communicate(timeout=WAIT)) for p in procs]
        return [(p.returncode, out, err) for p, out, err in done]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()


def test_saves_at_once_give_each_document_one_revision_with_no_gap(s, tmp_path):
    names = [str(n) for n in range(PROCESSES)]
    procs = [start(SAVER, str(tmp_path), me, " ".join(names), str(ROUNDS)) for me in names]
    done = finish(procs)
    # every one that failed: the first may only have waited for the one with the fault
    failed = {me: (code, err) for me, (code, _, err) in zip(names, done, strict=True) if code}
    assert not failed, "\n".join(f"process {me}: exit {c}\n{e}" for me, (c, e) in failed.items())
    kept: list[dict[str, Any]] = [save for _, out, _ in done for save in json.loads(out)]
    lines = {p["name"]: p for p in ok(s.dispatch("pipeline.list"))["pipelines"]}
    assert sorted(lines) == sorted(f"p{i}" for i in range(ROUNDS))
    for name, line in lines.items():
        saves = [k for k in kept if k["name"] == name]
        assert {k["id"] for k in saves} == {line["id"]}  # one pipeline, whoever was first
        shared = [k for k in saves if k["rev"] == 1]
        assert len(shared) == PROCESSES and [k["new"] for k in shared].count(True) == 1
        assert len({k["sha256"] for k in shared}) == 1
        own = sorted(k["rev"] for k in saves if k["rev"] != 1)
        assert own == list(range(2, PROCESSES + 2)), "a revision was lost or skipped"
        shown = ok(s.dispatch("pipeline.show", name=name))
        assert [r["rev"] for r in shown["revisions"]] == list(range(PROCESSES + 1, 0, -1))
        assert [r["problem"] for r in shown["revisions"]] == [None] * (PROCESSES + 1)
        assert shown["latest"] in own


def test_a_save_that_dies_before_its_revision_is_listed_and_the_next_one_completes_it(s):
    save(s, "customers")
    ((code, _, err),) = finish([start(DIES)])
    assert code == 9, err
    lines = {p["name"]: p for p in ok(s.dispatch("pipeline.list"))["pipelines"]}
    assert lines["customers"]["problem"] is None
    half = lines["orders"]
    assert half["rev"] is None and half["problem"]["code"] == "PIPELINE_NOT_FOUND"
    assert "its first save has not finished" in half["problem"]["message"]
    assert "Save it again" in half["problem"]["hint"]
    for operation, more in (("load", {}), ("show", {}), ("diff", {"a": 1, "b": 1})):
        result = s.dispatch(f"pipeline.{operation}", name="orders", **more)
        error = refused(result, "PIPELINE_NOT_FOUND")
        assert "Save it again" in error.hint and half["id"] in error.hint
    kept = ok(s.dispatch("pipeline.save", document=document("orders")))
    assert (kept["id"], kept["rev"], kept["new"]) == (half["id"], 1, True)
    assert ok(s.dispatch("pipeline.load", name="orders"))["rev"] == 1


def test_a_first_save_that_died_is_shown_where_nothing_else_was_ever_saved(s):
    ((code, _, err),) = finish([start(DIES)])
    assert code == 9, err
    (line,) = ok(s.dispatch("pipeline.list"))["pipelines"]
    assert (line["name"], line["rev"]) == ("orders", None)
    refused(s.dispatch("pipeline.load", name="orders"), "PIPELINE_NOT_FOUND")
