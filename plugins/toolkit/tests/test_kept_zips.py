"""How a kit's zip is kept and goes: what it is the zip of, what somebody else put beside it, and a
program that has it, or its folder, open."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from toft.core import paths
from toft.session import Session
from toft.testing import clock_at, inline_session

from .toolkit_helpers import error, folder, ok, temp_scopes, with_kits
from .zip_helpers import MONDAY, kept

on_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="elsewhere a file that is open can go"
)


@pytest.fixture
def s(demo, uv, start, monkeypatch) -> Session:
    monkeypatch.setattr(paths, "DENIED_S", 0.05)  # what Windows refuses stays refused here
    return start()


def slim(s: Session, name: str = "demo") -> dict[str, object]:
    return ok(s.dispatch("toolkit.zip", name=name, size="slim")).report


def listed(s: Session) -> list[object]:
    return [zip_["id"] for zip_ in ok(s.dispatch("toolkit.zips")).report["zips"]]


def digest(path: object) -> str:
    return hashlib.sha256(Path(str(path)).read_bytes()).hexdigest()


def test_a_kit_that_was_copied_or_renamed_has_a_zip_of_its_own(kits, demo, s):
    first = slim(s)
    shutil.copytree(demo, demo.with_name("demotwo"))
    demo.rename(demo.with_name("renamed"))
    with inline_session(specs=with_kits(kits)) as later:
        for name in ("demotwo", "renamed"):
            made = slim(later, name)
            assert (made["kit"], made["file"], made["already"]) == (name, f"{name}-slim.zip", False)
            with zipfile.ZipFile(str(made["path"])) as z:
                assert {n.split("/")[0] for n in z.namelist()} == {name}
            (row,) = ok(later.dispatch("toolkit.zips", kit=name)).report["zips"]
            assert row["id"] == made["id"] != first["id"]


# -- what somebody else put beside it -------------------------------------------------------------


@pytest.mark.parametrize("by", ["toolkit.gc", "toolkit.zip_delete", "runs.gc", "toolkit.zip"])
def test_what_the_owner_put_beside_one_stays_and_its_folder_is_named(s, by):
    with clock_at(MONDAY) as clock:
        made = slim(s)
        place = Path(str(made["path"])).parent
        with zipfile.ZipFile(str(made["path"])) as z:
            z.extractall(place)
        (place / "result.csv").write_text("a,b\n", encoding="utf-8")
        given = {
            "toolkit.zip_delete": {"zip": made["id"]},
            "toolkit.zip": {"name": "demo", "size": "slim"},
        }
        if by != "toolkit.zip_delete":
            clock.move(days=8)
        done = ok(s.dispatch(by, **given.get(by, {})))
        (told,) = done.warnings
        assert told.code == "ZIP_FOLDER_STAYS" and f"toolkit:zips/{made['id']}" in told.message
        assert "2 files or folders" in told.message and "toft storage show toolkit" in told.hint
        assert sorted(p.name for p in place.iterdir()) == ["demo", "result.csv"]
        again = ok(s.dispatch("toolkit.gc"))  # it is the owner's now, and named once
        assert again.warnings == () and again.report["deleted"] == 0
    assert (place / "demo" / "demo.py").is_file() and made["id"] not in listed(s)


# -- a program has it open ------------------------------------------------------------------------


@on_windows
def test_one_that_is_damaged_and_open_is_not_given_again(s):
    made = slim(s)
    with open(str(made["path"]), "r+b") as holds:
        holds.seek(100)
        byte = holds.read(1)
        holds.seek(100)
        holds.write(bytes([byte[0] ^ 1]))
        holds.flush()
        again = slim(s)
        assert again["already"] is False and digest(again["path"]) == again["sha256"]
        assert listed(s) == [again["id"]] and again["path"] != made["path"]
        assert slim(s) == {**again, "already": True}
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 1 and len(kept(s)) == 3


@on_windows
def test_one_that_is_damaged_is_not_given_though_its_record_is_open_too(s):
    made = slim(s)
    place = Path(str(made["path"]))
    place.write_bytes(place.read_bytes()[:-1] + b"!")
    with open(place, "rb"), open(place.with_name("zip.json"), "rb"):  # toft can't mark it
        for already in (False, True):
            given = slim(s)
            assert given["already"] is already and digest(given["path"]) == given["sha256"]


@on_windows
def test_an_old_one_that_is_still_open_is_in_nobodys_way(s):
    with clock_at(MONDAY) as clock:
        made = slim(s)
        clock.move(days=8)
        with open(str(made["path"]), "rb"):
            again = slim(s)
            assert again["already"] is False and again["last_day"] == "2027-01-19"
            assert listed(s) == [again["id"]] and len(kept(s)) == 6
            (told,) = ok(s.dispatch("toolkit.gc")).warnings
            assert told.code == "ZIP_IN_USE" and len(kept(s)) == 6
        assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 1
        assert len(kept(s)) == 3 and slim(s)["id"] == again["id"]


@on_windows
def test_a_terminal_that_stands_in_its_folder_keeps_the_folder_alone(s):
    made = slim(s)
    place = Path(str(made["path"])).parent
    stands = subprocess.Popen(
        [sys.executable, "-c", "print(1, flush=True); input()"],
        cwd=place, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    try:
        assert stands.stdout is not None and stands.stdout.readline()
        done = ok(s.dispatch("toolkit.zip_delete", zip=made["id"]))
        (told,) = done.warnings
        assert told.code == "ZIP_FOLDER_STAYS" and "terminal" in told.message
        assert kept(s) == [] and place.is_dir() and listed(s) == []
    finally:
        stands.communicate(b"\n", timeout=60)
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0
    assert not place.exists() and temp_scopes(s) == []


# -- odd places and clocks ------------------------------------------------------------------------


def test_a_file_in_the_place_of_the_folder_is_said(s):
    ok(s.dispatch("toolkit.bundle", names=["demo"]))  # it makes the toolkit's own scope
    (folder(s, "toolkit") / "zips").write_text("x", encoding="utf-8")
    for operation, given in (
        ("toolkit.zips", {}),
        ("toolkit.zip", {"name": "demo", "size": "slim"}),
        ("toolkit.zip_sizes", {"name": "demo"}),
        ("toolkit.zip_delete", {"zip": "demo-slim.zip"}),
        ("toolkit.gc", {}),
    ):
        said = error(s.dispatch(operation, **given), "NOT_A_FOLDER")
        assert "toolkit:zips is a file" in said.message


def test_one_from_a_later_time_counts_from_the_first_time_it_is_seen(s):
    """The clock was put back since. The console looks first, as it starts, and changes nothing
    where nothing waits."""
    with clock_at(MONDAY.replace(year=2031)):
        slim(s)
    with clock_at(MONDAY) as clock:
        assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["anew"] == 1
        assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["anew"] == 1
        assert ok(s.dispatch("toolkit.gc")).report == {
            "deleted": 0, "anew": 1, "halves": False, "dry_run": False,
        }  # fmt: skip
        clock.move(days=3)
        assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["anew"] == 0
        (row,) = ok(s.dispatch("toolkit.zips")).report["zips"]
        assert row["last_day"] == "2027-01-11"
