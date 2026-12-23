"""Several processes on one document, as a page, a notebook and a job are: no text is lost, none is
torn, and nobody is told that a catalog is busy."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from toft.core.tenant import toft_home

from .conftest import new, ok, rows, show

PROCESSES = 3
ROUNDS = 25
WAIT = 180.0  # seconds: a loaded machine starts three interpreters slowly

# Each adds its own lines to the end of the text as it finds it, keeping what the others wrote: a
# draft that is stale is made again from the newest text. Every fifth one it cuts a version, and
# another document is made and put away.
WRITER = """
import json, sys

from toft.testing import inline_session

id_, me, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])
codes = []
with inline_session() as s:

    def call(operation, **params):
        result = s.dispatch(operation, **params)
        codes.extend(e.code for e in (*result.errors, *result.warnings))
        return result

    for n in range(rounds):
        while True:
            shown = call("docs.show", doc=id_).report
            text = f"{shown['text']}{me}-{n}\\n"
            sent = call("docs.draft", id=id_, text=text, base=shown["edit"],
                        writer=f"{me}-{n}-{shown['edit']}", number=1)
            if sent.ok:
                break
        if n % 5 == 0:
            call("docs.save", doc=id_)
            other = call("docs.new", title=f"{me} {n}").report["id"]
            call("docs.delete", doc=other)
            call("docs.restore", doc=other)
        call("docs.list")
print(json.dumps(sorted(set(codes))))
"""


def test_several_processes_write_one_document_and_lose_nothing(s):
    id_ = new(s, text="")
    env = {**os.environ, "TOFT_HOME": str(toft_home())}
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", WRITER, id_, me, str(ROUNDS)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        for me in "abc"[:PROCESSES]
    ]  # fmt: skip
    try:
        done = [(p.communicate(timeout=WAIT), p.returncode) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
    for (out, err), code in done:
        assert code == 0, err
        assert set(json.loads(out)) <= {"DRAFT_STALE"}
    lines = show(s, id_)["text"].splitlines()
    assert sorted(lines) == sorted(f"{me}-{n}" for me in "abc"[:PROCESSES] for n in range(ROUNDS))
    ok(s.dispatch("docs.save", doc=id_))
    texts = [t for (t,) in rows("SELECT text FROM versions WHERE document_id = ? "
                                "ORDER BY version", id_)]  # fmt: skip
    assert len(texts) > PROCESSES
    for before, after in zip(texts, texts[1:], strict=False):  # each is whole, and grows
        assert after.startswith(before) and after.endswith("\n") and after != before
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


SAME = """
import sys

from toft.testing import inline_session

with inline_session() as s:
    for n in range(8):
        result = s.dispatch("docs.new", title=f"Title {n}", text=f"{sys.argv[1]}")
        assert result.ok or result.errors[0].code == "DOCUMENT_EXISTS", result.errors
        print("made" if result.ok else "taken")
"""


def test_the_same_title_made_at_once_is_one_document_with_the_text_of_the_one_told_so(s):
    env = {**os.environ, "TOFT_HOME": str(toft_home())}
    procs = [
        subprocess.Popen([sys.executable, "-c", SAME, me], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8")
        for me in "abc"
    ]  # fmt: skip
    try:
        done = {me: p.communicate(timeout=WAIT) for me, p in zip("abc", procs, strict=True)}
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
    assert not any(p.returncode for p in procs), done
    said = {me: out.split() for me, (out, _) in done.items()}
    for n in range(8):
        (winner,) = [me for me, words in said.items() if words[n] == "made"]
        assert show(s, f"Title {n}")["text"] == winner
    assert ok(s.dispatch("docs.doctor"))["found"] == 0
