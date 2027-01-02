"""A process that is killed at each step of an export, a take, an undo and a repair, and what the
next command finds: no parcel under its name that isn't whole, and no thing that is half here."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.testing import failed, ok

from . import kill_at
from .conftest import PASSWORD, Computer, export, file, note, take, warned

ELSEWHERE = ("runs.sqlite", "sessions.sqlite", "parcel.sqlite")  # what ran, not what there is
# what a catalog makes of its rows again, and the last number it gave
MADE = re.compile(r'"(sqlite_sequence|\w+_(words|marks)(_\w+)?)"')
# what came out of the trash is there again, since now: the time, and its mark of a change
SINCE = re.compile(r"'[^']{19}\.\d{9}\+00:00'|'[0-9A-Z]{26}'(?=\);$)")


def killed(
    computer: Computer, clock, operation: str, step: str, time: int = 1, *, password: str = "",
    cwd: Path | None = None, **params: Any,
) -> None:  # fmt: skip
    now = clock().isoformat()
    done = subprocess.run(
        [sys.executable, kill_at.__file__, operation, json.dumps(params), step, str(time), now],
        env=os.environ | {"TOFT_HOME": str(computer.home), "TEST_PASSWORD": password},
        capture_output=True,
        cwd=cwd,
        timeout=300,
        check=False,
    )
    assert done.returncode == kill_at.DIED, done.stderr.decode("utf-8", "replace")


def holds(computer: Computer, name: str = "crm") -> dict[str, Any]:
    """What the level holds: each row of its catalogs, each file, and what lies in its temp."""
    level, found = computer.home / "tenants" / name, dict[str, Any]()
    for path in sorted(p for p in level.rglob("*") if p.is_file()):
        its = path.relative_to(level).as_posix()
        if path.name in ELSEWHERE or path.suffix in (".lock", ".sqlite-wal", ".sqlite-shm"):
            continue
        if path.suffix != ".sqlite":
            found[its] = path.read_bytes()
            continue
        with closing(sqlite3.connect(path)) as db:
            rows = [row for row in db.iterdump() if row.startswith("INSERT")]
        found[its] = sorted(SINCE.sub("SINCE", row) for row in rows if not MADE.search(row[:60]))
    return found


@pytest.fixture
def parcel(work, home, out) -> tuple[Path, list[str]]:
    """A document with two versions that shows a picture, and another document, in a parcel; `home`
    has the other one in its trash, and a document of its own."""
    with work.level() as s:
        shown, other = file(s, "logo.png"), note(s, "Other", "of work")
        plan = note(s, "Plan", "one\n\n![[logo.png]]\n\n[[Other]]")
        ok(s.dispatch("docs.save", doc=plan, text="two\n\n![[logo.png]]\n\n[[Other]]"))
        path = export(s, out, plan, other, password=None)
        alone = export(s, out, other, password=None, name="alone")
    with home.level() as s:
        note(s, "Mine", "of home")
        file(s, "mine.png")
        ok(take(s, alone))
        ok(s.dispatch("docs.delete", doc=other))
    return path, [shown, plan, other]


# -- an export ---------------------------------------------------------------------------------


@pytest.mark.parametrize("password", ["", PASSWORD], ids=["a zip", "encrypted"])
@pytest.mark.parametrize("step", kill_at.EXPORTS)
def test_a_killed_export_leaves_no_half_parcel_that_looks_like_one(
    work, out, clock, step, password
):
    with work.level() as s:
        doc = note(s, "Plan", "the text")
    killed(
        work, clock, "parcel.export", step,
        things=[doc], for_whom="me", to=str(out), password=password,
    )  # fmt: skip
    whole = step in ("in its place", "done")
    there = [one.name for one in out.iterdir()]
    assert all(one.endswith(".toft-part") for one in there) is not whole or not there
    with work.level() as s:
        found = warned(s.dispatch("parcel.doctor"))
        assert found == ([] if whole or not there else ["PARCEL_HALF_WRITTEN"])
        ok(s.dispatch("parcel.doctor", repair=True))
        left = list(out.iterdir())
        assert len(left) == whole
        for one in left:
            said = s.dispatch("parcel.look", file=str(one), password=password or None)
            assert ok(said).report["count"] == 1
        assert warned(s.dispatch("parcel.doctor")) == []
        assert export(s, out, doc).is_file()  # and the next one is not in its way


@pytest.mark.parametrize("to", [".", "sent", "~", "~/sent"])
def test_the_half_of_one_is_found_from_any_working_folder(work, clock, tmp_path, monkeypatch, to):
    its_home, other = tmp_path / "its home", tmp_path / "another folder"
    for folder in (its_home / "sent", other / "sent"):
        folder.mkdir(parents=True)
    for name in ("HOME", "USERPROFILE"):  # never the home of whoever runs this
        monkeypatch.setenv(name, str(its_home))
    with work.level() as s:
        doc = note(s, "Plan", "the text")
    killed(
        work, clock, "parcel.export", "on the disk",
        things=[doc], for_whom="me", to=to, cwd=its_home,
    )  # fmt: skip
    (half,) = its_home.rglob("*.toft-part")

    monkeypatch.chdir(other)
    with work.level() as s:
        assert warned(s.dispatch("parcel.doctor")) == ["PARCEL_HALF_WRITTEN"]
        ok(s.dispatch("parcel.doctor", repair=True))
        assert not half.exists() and warned(s.dispatch("parcel.doctor")) == []


# -- a take ------------------------------------------------------------------------------------

# an artifact's second time: one thing is whole then, and the other one half. All things' first time
# is the dry run that a take begins with
SECOND = {"all things": 2}
STEPS = [(step, SECOND.get(step, 1)) for step in kill_at.TAKES] + [("an artifact", 2)]


@pytest.mark.parametrize(("step", "time"), STEPS)
def test_a_killed_take_leaves_nothing_half_taken(home, parcel, clock, tmp_path, step, time):
    path, ids = parcel
    before = holds(home)
    killed(home, clock, "parcel.take", step, time, file=str(path))
    twin = Computer(tmp_path / "twin", home.monkeypatch)
    shutil.copytree(home.home, twin.home)

    with home.level() as s:  # the doctor takes it back
        found = warned(s.dispatch("parcel.doctor"))
        assert found == ([] if step == "done" else ["PARCEL_HALF_TAKEN"])
        if step != "done":
            ok(s.dispatch("parcel.doctor", repair=True))
            assert warned(s.dispatch("parcel.doctor")) == []
    if step != "done":
        assert holds(home) == before

    with twin.level() as s:  # and so does the same take again, which then brings it all
        again = ok(take(s, path)).report
        assert [again["new"], again["back"], again["here"]] == (
            [0, 0, 3] if step == "done" else [2, 1, 0]
        )
        assert warned(s.dispatch("parcel.doctor")) == []
        assert [ok(s.dispatch("artifacts.get", id=one)).report["status"] for one in ids] == [
            "active"
        ] * 3
        assert "two" in ok(s.dispatch("docs.show", doc="Plan")).report["text"]


def test_one_that_was_here_has_its_place_still_after_a_take_that_was_killed(work, home, out, clock):
    with work.level() as s:
        old, new = note(s, "Old way"), note(s, "New way")
        ok(s.dispatch("artifacts.link", source=new, target=old, type="supersedes"))
        alone = export(s, out, old, name="alone")
        both = export(s, out, old, new, password=None)
    with home.level() as s:
        ok(take(s, alone))
    before = holds(home)
    killed(home, clock, "parcel.take", "its links", file=str(both))
    with home.level() as s:
        assert ok(s.dispatch("artifacts.get", id=old)).report["status"] == "archived"
        ok(s.dispatch("parcel.doctor", repair=True))
    assert holds(home) == before


@pytest.mark.parametrize("step", kill_at.REPAIRS)
def test_a_killed_repair_goes_on_where_it_stopped(home, parcel, clock, step):
    path, _ = parcel
    before = holds(home)
    killed(home, clock, "parcel.take", "its links", file=str(path))
    killed(home, clock, "parcel.doctor", step, repair=True)
    with home.level() as s:
        ok(s.dispatch("parcel.doctor", repair=True))
        assert warned(s.dispatch("parcel.doctor")) == []
    assert holds(home) == before


@pytest.mark.parametrize("step", kill_at.UNDOES)
def test_a_killed_undo_can_be_given_again_until_all_is_in_the_trash(home, parcel, clock, step):
    path, ids = parcel
    with home.level() as s:
        run = ok(take(s, path)).report["undo"]
    killed(home, clock, "parcel.undo", step, run_id=run)
    with home.level() as s:
        again = s.dispatch("parcel.undo", run_id=run)
        if step == "done":
            failed(again, "CHANGE_NOT_FOUND")
        else:
            ok(again)
        for one in ids:
            kind = "library" if one == ids[0] else "docs"
            listed = ok(s.dispatch(f"{kind}.list" if kind == "docs" else "docs.library_list",
                                   status="trashed")).report  # fmt: skip
            rows = listed["documents" if kind == "docs" else "files"]
            assert one in [row["id"] for row in rows]
            assert ok(s.dispatch("artifacts.get", id=one)).report["status"] == "archived"
        assert ok(s.dispatch("docs.show", doc="Mine")).report["text"] == "of home"
        assert warned(s.dispatch("parcel.doctor")) == []
