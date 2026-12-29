"""A backup that another system made, or that lost a file on its way: a name that this system can't
hold, and a file that is gone, are no damage. They are named, and the rest comes back when that is
asked for; a file that changed is refused as ever."""

from __future__ import annotations

import hashlib
import json
import os
import sys

import pytest

from toft.contracts import Status
from toft.core import level_backup
from toft.core.level_copy import Shortfall

from .conftest import back_up, failed, level, ok, place, restore, tree, write
from .test_not_trusted import edit, link_folder

WINDOWS = sys.platform == "win32"
FOLDS = sys.platform in ("win32", "darwin")  # `A` and `a` are one name there
# names that another system holds and this one can't: Linux counts bytes, a Mac letters
FOREIGN = {
    "win32": ["raw/run_10:28.log", "raw/what?.txt", "raw/a\\b.txt", "raw/tab\t.txt"],
    "linux": [f"raw/{'\u3042' * 100}.txt", "raw/half \ud83d.txt"],
}.get(sys.platform, ["raw/half \ud83d.txt"])
FOREIGN_FOLDER = "raw/10:28" if WINDOWS else "raw/half \ud83d"
HALF = "\ud83d"  # of a letter: Windows holds it in a name
HERE, ELSEWHERE = "NAMES_NOT_HELD_HERE", "NAMES_NOT_HELD_ELSEWHERE"


def listed(path: str, data: bytes | None = b"x") -> dict[str, object]:
    if data is None:
        return {"path": path, "folder": True}
    digest = hashlib.sha256(data).hexdigest()
    return {"path": path, "bytes": len(data), "sha256": digest, "modified_ns": 1, "mode": 0o644}


def as_made_elsewhere(name: str, *lines: dict[str, object]) -> None:
    """Backup `name` with `lines` in its list of files too, as another system wrote it. The files
    themselves are not there: no copy could bring them here."""
    folder = place() / name
    path = folder / "files.jsonl"
    every = [json.loads(line) for line in path.read_text("ascii").splitlines()] + list(lines)
    every.sort(key=lambda line: line["path"])
    path.write_bytes("".join(json.dumps(line) + "\n" for line in every).encode("ascii"))
    body = json.loads((folder / "backup.json").read_bytes())
    body["files"] += sum("sha256" in line for line in lines)
    body["listing_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (folder / "backup.json").write_text(json.dumps(body), "utf-8")


@pytest.fixture
def name(filled) -> str:
    """A backup of a level that changed since."""
    made = back_up(filled)
    write("files/raw/one.txt", b"changed")
    return made


RESTORED = {"raw/one.txt": b"one", "raw/deep/two.txt": b"two"}


def is_as_it_was() -> bool:
    now = {"raw/one.txt": b"changed", "raw/deep/two.txt": b"two"}
    return tree(level() / "files") == now and not list((level() / "replaced").glob("*"))


# -- a name that this system can't hold -----------------------------------------------------------


@pytest.mark.parametrize("path", FOREIGN)
def test_a_name_that_can_t_be_here_is_named_and_the_rest_comes_back(filled, name, path):
    as_made_elsewhere(name, listed(path))
    shown = path.encode("utf-8", "replace").decode("utf-8").split("/")[1][:5]

    dry = restore(filled, name, dry_run=True)
    assert dry.status is Status.SUCCESS
    (said,) = [w for w in dry.warnings if w.code == HERE]
    assert shown in said.message and "1 file" in said.message

    error = failed(restore(filled, name), HERE)
    assert shown in error.message and "damaged" not in error.message
    assert f"toft backup restore {name} --incomplete --passphrase -" in error.hint
    assert is_as_it_was()

    done = restore(filled, name, incomplete=True)
    assert done.status is Status.PARTIAL and done.errors == ()
    assert [w.code for w in done.warnings if w.code == HERE] == [HERE]
    assert tree(level() / "files") == RESTORED
    for report in (dry.report, done.report):  # nothing is lost, and yet it is not whole
        assert (report["whole"], report["left_out"], report["gone"]) == (False, 1, None)


def test_the_report_has_each_name_that_stayed_out(filled, name):
    """The message names the first 20 of them; what reads the report acts on them all."""
    kind = FOREIGN[-1].removesuffix(".txt")
    odd = [f"{kind}{n:02}.txt" for n in range(30)]
    as_made_elsewhere(name, *map(listed, odd), listed("raw/lost.txt"))
    dry, back = restore(filled, name, dry_run=True), restore(filled, name, incomplete=True)
    for result in (dry, back):
        report = result.report
        assert (report["whole"], report["left_out"]) == (False, 31)
        out = {one["path"]: one["why"] for one in report["not_restored"]}
        assert set(out) == {*(p.encode("utf-8", "replace").decode() for p in odd), "raw/lost.txt"}
        assert "no longer in the backup" in out["raw/lost.txt"] and all(out.values())
        (said,) = [w for w in result.warnings if w.code == HERE]
        assert said.message.endswith("and 10 more")
    run = ok(filled.dispatch("runs.show", run_id=back.run_id))["result"]["report"]
    assert (run["whole"], run["left_out"]) == (False, 31) and "not_restored" not in run


def test_the_report_has_what_the_backup_lacked_from_the_start_too(filled, name):
    lacks = {"path": "raw/book.xlsx", "why": "it can't be read"}
    edit(place() / name, left_out=[lacks], left_out_count=1)
    for given in ({"dry_run": True}, {"incomplete": True}):
        report = restore(filled, name, **given).report
        assert (report["whole"], report["left_out"], report["gone"]) == (False, 1, None)
        assert report["not_restored"] == [lacks]


def test_a_restore_of_all_that_was_there_says_so(filled, name):
    report = ok(restore(filled, name))
    assert (report["whole"], report["left_out"], report["not_restored"]) == (True, 0, [])


def test_a_folder_that_can_t_be_here_is_named_once_for_all_that_is_in_it(filled, name):
    inside = [listed(f"{FOREIGN_FOLDER}/{n}.txt") for n in range(3)]
    deeper = [listed(f"{FOREIGN_FOLDER}/deep", None), listed(f"{FOREIGN_FOLDER}/deep/1.txt")]
    as_made_elsewhere(name, listed(FOREIGN_FOLDER, None), *inside, *deeper)
    done = restore(filled, name, incomplete=True)
    (said,) = [w for w in done.warnings if w.code == HERE]
    assert "1 file(s) or folder(s)" in said.message and "/1.txt" not in said.message
    assert tree(level() / "files") == RESTORED


@pytest.mark.skipif(not FOLDS, reason="this system tells two names apart that differ by case")
def test_of_two_names_that_differ_by_case_one_comes_back(filled, name):
    as_made_elsewhere(
        name,
        listed("raw/ONE.txt"), listed("raw/one.TXT"),
        listed("raw/deeP", None), listed("raw/deeP/three.txt"),
        listed("raw/deep/er", None), listed("raw/deep/er/four.txt"),
    )  # fmt: skip
    raw = place() / name / "files/raw"  # as a copy to a disk of this system has it
    (raw / "one.txt").write_bytes(b"x")
    (raw / "deep/three.txt").write_bytes(b"x")
    error = failed(restore(filled, name), HERE)
    assert "raw/one.TXT" in error.message and "ONE.txt" in error.message
    assert "3 file(s) or folder(s)" in error.message  # two of the three, and one of the folders
    assert is_as_it_was()
    done = restore(filled, name, incomplete=True)
    assert done.status is Status.PARTIAL
    came = sorted(path.lower() for path in tree(level() / "files"))
    assert came == ["raw/deep/three.txt", "raw/one.txt"]


@pytest.mark.skipif(not WINDOWS, reason="only a program of Windows can't open these")
def test_what_only_windows_programs_can_t_open_comes_back(filled):
    """A device's name, or a dot at the end: the disk holds them, and toft can delete them."""
    folder = level() / "files/raw"
    for odd in ("con", "aux.txt", "a.", "b "):
        with open(f"\\\\?\\{folder}\\{odd}", "wb") as made:
            made.write(odd.encode())
    made = filled.dispatch("backup.create", passphrase="p-9 long enough")
    before = sorted(os.listdir(f"\\\\?\\{folder}"))
    ok(restore(filled, ok(made)["name"], "p-9 long enough"))
    assert sorted(os.listdir(f"\\\\?\\{folder}")) == before


def test_a_path_that_leads_out_is_damage_still(filled, name):
    as_made_elsewhere(name, listed("../../../evil.txt"))
    for given in ({}, {"incomplete": True}):
        failed(restore(filled, name, **given), "BACKUP_DAMAGED")
    assert is_as_it_was()


@pytest.mark.skipif(not WINDOWS, reason="elsewhere these are names")
@pytest.mark.parametrize(
    "path", ["..\\..\\evil.txt", "{here}/evil.txt", "{here}\\evil.txt", "raw/x:y"]
)
def test_nothing_is_made_by_a_name_that_is_a_path_here(filled, name, path, tmp_path):
    as_made_elsewhere(name, listed(path.format(here=tmp_path.as_posix())))
    done = restore(filled, name, incomplete=True)
    assert done.status is Status.PARTIAL and HERE in [w.code for w in done.warnings]
    assert tree(level() / "files") == RESTORED
    assert not list(tmp_path.rglob("evil.txt"))
    assert os.listdir(level() / "files/raw") == ["deep", "one.txt"]


# -- a file that is gone from the backup ----------------------------------------------------------


@pytest.mark.parametrize("lost", ["raw/one.txt", "raw/deep/two.txt"])
def test_a_file_that_the_backup_lost_is_named_and_the_rest_comes_back(filled, name, lost):
    (place() / name / "files" / lost).unlink()
    dry = restore(filled, name, dry_run=True)
    assert dry.report["whole"] is False and dry.report["gone"] == f"files/{lost}"
    assert lost in "".join(w.message for w in dry.warnings if w.code == "BACKUP_LEFT_OUT")

    error = failed(restore(filled, name), "BACKUP_NOT_WHOLE")
    assert lost in error.message and "--incomplete" in error.hint and is_as_it_was()

    done = restore(filled, name, incomplete=True)
    assert done.status is Status.PARTIAL and done.report["whole"] is False
    assert lost in "".join(w.message for w in done.warnings if w.code == "BACKUP_LEFT_OUT")
    assert tree(level() / "files") == {p: d for p, d in RESTORED.items() if p != lost}


def test_a_folder_that_the_backup_lost_too(filled, name):
    (place() / name / "files/raw/deep/two.txt").unlink()
    (place() / name / "files/raw/deep").rmdir()
    assert restore(filled, name, dry_run=True).report["gone"] == "files/raw/deep/two.txt"
    error = failed(restore(filled, name), "BACKUP_NOT_WHOLE")
    assert "raw/deep/two.txt" in error.message
    ok_ = restore(filled, name, incomplete=True)
    assert ok_.status is Status.PARTIAL and tree(level() / "files") == {"raw/one.txt": b"one"}


def test_one_that_lost_all_its_files_is_no_backup(filled, name):
    (place() / name / "files").rename(place() / "elsewhere")
    assert restore(filled, name, dry_run=True).report["gone"] == "files"
    for given in ({}, {"incomplete": True}):
        failed(restore(filled, name, **given), "BACKUP_DAMAGED")
    assert is_as_it_was()


def test_one_that_lost_its_list_of_files_is_no_backup_either(filled, name):
    (place() / name / "files.jsonl").unlink()
    assert ok(restore(filled, name, dry_run=True))["gone"] == "files.jsonl"
    failed(restore(filled, name, incomplete=True), "BACKUP_DAMAGED")
    assert is_as_it_was()


def test_a_backup_that_lacks_a_file_says_so_before_it_asks_for_the_passphrase(filled, name):
    (place() / name / "files/raw/one.txt").unlink()
    failed(restore(filled, name, "another one"), "BACKUP_NOT_WHOLE")
    failed(restore(filled, name, "another one", incomplete=True), "EXPORT_NOT_DECRYPTED")


def test_a_file_that_goes_from_the_backup_as_it_is_restored(filled, name, monkeypatch):
    """After the look through its names: a scanner takes it, or its disk fails."""
    monkeypatch.setattr(level_backup, "look_through", lambda *_: Shortfall())
    (place() / name / "files/raw/one.txt").unlink()
    error = failed(restore(filled, name), "BACKUP_NOT_WHOLE")
    assert "raw/one.txt" in error.message and is_as_it_was()
    done = restore(filled, name, incomplete=True)
    assert done.status is Status.PARTIAL and done.report["gone"] == "files/raw/one.txt"


def test_a_link_in_the_backup_s_place_is_not_looked_through(filled, name, tmp_path):
    """What lies where it leads says nothing of the backup."""
    (tmp_path / "empty").mkdir()
    (place() / name / "files/raw/deep").rename(tmp_path / "moved")
    link_folder(place() / name / "files/raw/deep", tmp_path / "empty")
    assert restore(filled, name, dry_run=True).report["gone"] is None
    failed(restore(filled, name, incomplete=True), "BACKUP_DAMAGED")


def test_what_changed_is_refused_also_beside_what_is_gone(filled, name):
    (place() / name / "files/raw/one.txt").write_bytes(b"two")
    (place() / name / "files/raw/deep/two.txt").unlink()
    error = failed(restore(filled, name, incomplete=True), "BACKUP_DAMAGED")
    assert "raw/one.txt" in error.message and is_as_it_was()


def test_a_refusal_names_what_is_gone_and_what_can_t_be_here(filled, name):
    """Who then says --incomplete has seen all that stays out."""
    as_made_elsewhere(name, listed(FOREIGN[0]))
    (place() / name / "files/raw/one.txt").unlink()
    error = failed(restore(filled, name), "BACKUP_NOT_WHOLE")
    assert "raw/one.txt" in error.message and "this system can't hold" in error.message
    assert "rename them there" in error.hint
    done = restore(filled, name, incomplete=True)
    assert {HERE, "BACKUP_LEFT_OUT"} <= {w.code for w in done.warnings}
    assert tree(level() / "files") == {"raw/deep/two.txt": b"two"}


# -- a backup of names that only this system holds ------------------------------------------------


def test_create_says_which_names_another_system_can_t_hold(filled):
    ok(filled.dispatch("backup.create", passphrase="p-9 long enough"))  # none
    folder = level() / "files/raw"
    odd = (
        ["aux.log", "ends in a dot.", f"half {HALF}.txt"]
        if WINDOWS
        else ["aux.log", "run_10:28.log", "ONE.txt"]
    )
    if sys.platform == "darwin":
        odd.pop()  # there it is `one.txt`
    for one in odd:
        with open(f"\\\\?\\{folder}\\{one}" if WINDOWS else folder / one, "wb") as made:
            made.write(b"x")
    odd.append("aux.d")  # a folder: once, for all that is in it
    write("files/raw/aux.d/one.txt", b"x")
    for given in ({"dry_run": True}, {"passphrase": "p-9 long enough"}):
        made = filled.dispatch("backup.create", **given)
        assert ok(made)["whole"] is True  # it has them all
        (said,) = [w for w in made.warnings if w.code == ELSEWHERE]
        assert f"{len(odd)} " in said.message
        assert all(f"raw/{one.replace(HALF, '?')}" in said.message for one in odd)
        said.message.encode("utf-8")  # it may be written, whatever is in the name
        assert "rename" in said.hint.lower() and "aux.d/" not in said.message
