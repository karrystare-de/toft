"""Saving from several processes at once, and a save whose process dies half way. Each process
is a real one with a session of its own, as two notebooks have."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pytest

from toft.contracts import Status
from toft.core.tenant import toft_home

from .conftest import ORDERS, files, ok, refused, save

ROUNDS = 6
PROCESSES = 3
WAIT = 180.0  # seconds: a loaded machine starts three interpreters slowly

# In each round every process waits for the others, then saves the same text under a new name,
# and then one of its own.
SAVER = """
import json, sys, time
from pathlib import Path

from toft.testing import inline_session

folder, me, names, rounds = Path(sys.argv[1]), sys.argv[2], sys.argv[3].split(), int(sys.argv[4])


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
        for sql in ("SELECT 1", f"SELECT {100 + int(me)}"):
            result = s.dispatch("query.save", name=f"q{i}", sql=sql, engine="sqlite")
            kept.append(dict(result.raise_for_error().report))
print(json.dumps(kept))
"""

# Its process ends right after what `sys.argv[1]` names: a power cut in the middle of a save.
DIES = """
import dataclasses, os, sys

from toft import modules
from toft.testing import inline_session

specs = modules.MODULES
if sys.argv[1] == "register":
    artifacts = next(m for m in specs if m.name == "artifacts")
    real = next(h for h in artifacts.handlers if h.name == "artifacts.register")

    class Register(real):
        def on_handle(self, request):
            outcome = super().on_handle(request)
            if request.params.type == "query":
                os._exit(9)
            return outcome

    handlers = tuple(Register if h is real else h for h in artifacts.handlers)
    broken = dataclasses.replace(artifacts, handlers=handlers)
    specs = tuple(broken if m is artifacts else m for m in specs)
else:
    from toft_query.catalog import QueryCatalog

    QueryCatalog.keep = lambda *args, **kwargs: os._exit(9)  # the file is written, no row is
with inline_session(specs=specs) as s:
    s.dispatch("query.save", name="orders", sql="SELECT 'lost'", engine="oracle")
"""


def start(code: str, *args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", code, *args],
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


def test_saves_at_once_give_each_text_one_revision_and_its_file(s, tmp_path):
    names = [str(n) for n in range(PROCESSES)]
    done = finish([start(SAVER, str(tmp_path), me, " ".join(names), str(ROUNDS)) for me in names])
    failed = {me: (code, err) for me, (code, _, err) in zip(names, done, strict=True) if code}
    assert not failed, "\n".join(f"process {me}: exit {c}\n{e}" for me, (c, e) in failed.items())
    kept: list[dict[str, Any]] = [one for _, out, _ in done for one in json.loads(out)]
    lines = {q["name"]: q for q in ok(s.dispatch("query.list"))["queries"]}
    assert sorted(lines) == sorted(f"q{i}" for i in range(ROUNDS))
    on_disk = files()
    for name, line in lines.items():
        saves = [k for k in kept if k["name"] == name]
        assert {k["id"] for k in saves} == {line["id"]}  # one query, whoever was first
        shared = [k for k in saves if k["rev"] == 1]
        assert len(shared) == PROCESSES and [k["new"] for k in shared].count(True) == 1
        own = sorted(k["rev"] for k in saves if k["rev"] != 1)
        assert own == list(range(2, PROCESSES + 2)), "a revision was lost or skipped"
        for rev in range(1, PROCESSES + 2):  # each file holds the text its row says
            shown = ok(s.dispatch("query.show", name=name, rev=rev))
            assert on_disk.pop(f"{line['id']}/{rev}.sql").decode() == shown["sql"]
    assert on_disk == {}


@pytest.mark.parametrize("where", ["register", "row"])
def test_a_first_save_that_dies_is_listed_and_the_next_one_completes_it(s, where):
    ((code, _, err),) = finish([start(DIES, where)])
    assert code == 9, err
    listed = s.dispatch("query.list")
    assert listed.status is Status.SUCCESS
    (row,) = listed.report["queries"]
    assert (row["name"], row["rev"], row["engine"]) == ("orders", None, None)
    (warning,) = listed.warnings
    assert "its first save has not finished" in warning.message
    e = refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    assert "Save it again as `orders`" in e.hint
    refused(s.dispatch("query.fetch_one", name="orders", profile="x"), "QUERY_NOT_FOUND")
    # the next save completes it, for any engine: it never had one
    res = s.dispatch("query.save", name="orders", sql=ORDERS, engine="sqlite")
    dead = {f"{row['id']}/1.sql": b"SELECT 'lost'"} if where == "row" else {}
    rev = len(dead) + 1
    assert (res.report["id"], res.report["rev"], res.report["new"]) == (row["id"], rev, True)
    assert files() == {**dead, f"{row['id']}/{rev}.sql": ORDERS.encode()}
    assert [w.code for w in res.warnings] == ["REVISION_NOT_LISTED"] * len(dead)


def test_a_first_save_that_dies_and_is_made_again_is_the_same_revision(s):
    ((code, _, err),) = finish([start(DIES, "row")])
    assert code == 9, err
    made = save(s, sql="SELECT 'lost'", engine="oracle")
    assert (made["rev"], made["new"]) == (1, True)
    assert files() == {f"{made['id']}/1.sql": b"SELECT 'lost'"}


def test_a_later_save_that_dies_leaves_the_query_as_it_was(s):
    made = save(s, sql=ORDERS, engine="oracle")
    ((code, _, err),) = finish([start(DIES, "row")])
    assert code == 9, err
    dead = f"{made['id']}/2.sql"
    assert files()[dead] == b"SELECT 'lost'"  # a file no row names
    shown = ok(s.dispatch("query.show", name="orders"))
    assert (shown["rev"], shown["sql"], shown["count"]) == (1, ORDERS, 1)
    res = s.dispatch("query.save", name="orders", sql="SELECT 2", engine="oracle")
    assert res.report["rev"] == 3 and res.warnings[0].message.endswith("as they are: 2")
    assert files()[dead] == b"SELECT 'lost'"  # what the dead one was saving is not lost


# Its process renames a query while another saves under the new name.
RENAMER = """
import sys, time
from pathlib import Path

from toft.testing import inline_session

folder, me, rounds = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
with inline_session() as s:
    for i in range(rounds):
        (folder / f"{i}-{me}").touch()
        while not (folder / f"{i}-{'save' if me == 'rename' else 'rename'}").exists():
            time.sleep(0.001)
        if me == "rename":
            res = s.dispatch("query.rename", name=f"old{i}", to=f"new{i}")
        else:
            res = s.dispatch("query.save", name=f"new{i}", sql="SELECT 2", engine="sqlite")
        print(*[e.code for e in res.errors])
"""


def test_a_rename_and_a_save_of_the_new_name_at_once_each_get_their_turn(s, tmp_path):
    for i in range(ROUNDS):
        save(s, name=f"old{i}", sql="SELECT 1")
    done = finish([start(RENAMER, str(tmp_path), me, str(ROUNDS)) for me in ("rename", "save")])
    assert [code for code, _, _ in done] == [0, 0], done
    renamed, saved = (out.splitlines() for _, out, _ in done)
    assert saved == [""] * ROUNDS  # a save never fails for a rename that came first
    assert set(renamed) <= {"", "QUERY_EXISTS"}
    for i, code in enumerate(renamed):
        count = ok(s.dispatch("query.show", name=f"new{i}"))["count"]
        assert count == (1 if code else 2)
