"""Nothing in a backup's files is trusted: a name in its manifest, a link in its folder, or what
it says of itself takes a restore nowhere but to the level as the backup has it."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core import level_backup

from .conftest import back_up, failed, held_by_another, level, ok, place, restore, tree, write


def edit(folder: Path, **changes) -> None:
    """Write `changes` into the manifest of the backup in `folder`."""
    path = folder / "backup.json"
    body = json.loads(path.read_bytes())
    path.write_text(json.dumps(body | changes), "utf-8")


def skips(**changes) -> dict[str, list]:
    return {"runtimes": [], "stores": [], "projects": [], "lakes": [], **changes}


@pytest.fixture
def outside(tmp_path) -> Path:
    """A folder of the owner's that no level has."""
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "mine.txt").write_bytes(b"mine")
    return folder


@pytest.fixture
def name(filled) -> str:
    """A backup of a level whose folder `raw` changed since."""
    made = back_up(filled)
    write("files/raw/one.txt", b"changed")
    write("files/raw/new.txt", b"new")
    return made


def unchanged() -> None:
    assert tree(level() / "files") == {
        "raw/one.txt": b"changed", "raw/deep/two.txt": b"two", "raw/new.txt": b"new",
    }  # fmt: skip
    assert not (level() / "restore/journal.json").exists()
    assert not list((level() / "replaced").glob("*"))


HOSTILE = [
    "", ".", "..", "../../..", "raw/../..", "raw//x", "/", "/etc", "/tmp/x", "raw/", "RAW", "nul",
    "C:\\x", "C:/x", "C:x", "\\\\host\\share", "//host/share", "\\\\?\\C:\\x", "raw\\..\\..",
    "raw:stream", "raw\0", "a/" * 9 + "a", 7, None, ["raw"],
]  # fmt: skip


def test_a_name_that_is_no_scope_s_is_refused_before_anything_changes(filled, name):
    for kind in ("stores", "runtimes", "projects", "made_again"):
        for bad in HOSTILE:
            edit(place() / name, skips=skips(**{kind: [bad]}))
            code = "BACKUP_DAMAGED" if isinstance(bad, str) else "BACKUP_UNREADABLE"
            failed(restore(filled, name), code)
    unchanged()
    failed(restore(filled, name, dry_run=True), "BACKUP_UNREADABLE")
    assert [w.code for w in filled.dispatch("backup.list").warnings] == ["BACKUP_UNREADABLE"]


def test_a_folder_outside_the_level_is_never_touched(filled, name, outside):
    """By its own path, and by the way to it from the stage and from the level."""
    for start in (level() / "restore/new/files", level() / "files"):
        climb = Path("/".join([".."] * len(start.parts[1:])), *outside.parts[1:])
        for path in (str(outside), outside.as_posix(), climb.as_posix(), str(climb)):
            edit(place() / name, skips=skips(stores=[path]))
            failed(restore(filled, name), "BACKUP_DAMAGED")
            assert tree(outside) == {"mine.txt": b"mine"}
    unchanged()


def test_a_scope_called_a_package_store_comes_back_as_the_backup_has_it(filled, name):
    """Only the level's own store is moved over, never what a backup calls one."""
    edit(place() / name, skips=skips(stores=["raw"], runtimes=["raw"], projects=["raw"]))
    ok(restore(filled, name))
    assert tree(level() / "files") == {"raw/one.txt": b"one", "raw/deep/two.txt": b"two"}


def test_the_first_of_many_left_out_are_named_and_the_others_counted(filled, name):
    left = [{"path": f"raw/{n:02}.txt", "why": "locked"} for n in range(25)]
    edit(place() / name, left_out=left, left_out_count=30)
    error = failed(restore(filled, name), "BACKUP_NOT_WHOLE")
    assert "raw/19.txt: locked; and 10 more" in error.message and "raw/20" not in error.message


# -- a level that a restore replaced -------------------------------------------------------------


def test_a_backup_that_says_it_is_a_replaced_level_is_refused(filled, name):
    """As one it would be restored by other rules. Where it lies says what it is."""
    edit(place() / name, replaced=True)
    (place() / name / "files/raw/one.txt").write_bytes(b"CHANGED")
    failed(restore(filled, name), "BACKUP_DAMAGED")
    unchanged()


def test_a_replaced_level_that_says_it_is_none_is_refused(filled, name):
    aside = ok(restore(filled, name))["replaced_level"]
    edit(level() / "replaced" / aside, replaced=False)
    failed(restore(filled, aside), "BACKUP_DAMAGED")


@pytest.mark.parametrize("hurt", ["files/raw/new.txt", "catalogs/lookups.sqlite", "files.jsonl"])
def test_a_replaced_level_that_changed_since_is_refused(filled, name, hurt):
    aside = ok(restore(filled, name))["replaced_level"]
    path = level() / "replaced" / aside / hurt
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)
    before = tree(level() / "files")
    failed(restore(filled, aside), "BACKUP_DAMAGED")
    assert tree(level() / "files") == before


def test_a_replaced_level_without_hashes_gets_them_at_its_first_restore(filled, name, monkeypatch):
    """The restore that set it aside was cut short before it had read it through."""
    with monkeypatch.context() as cut:
        cut.setattr(level_backup.Level, "seal", lambda *_: (_ for _ in ()).throw(OSError(5, "x")))
        first = restore(filled, name)
    assert first.status is Status.SUCCESS
    assert "BACKUP_UNCHECKED" in [w.code for w in first.warnings]
    aside = first.report["replaced_level"]
    folder = level() / "replaced" / aside
    dry = restore(filled, aside, dry_run=True)
    assert "BACKUP_UNCHECKED" in [w.code for w in dry.warnings]
    assert not (folder / "files.jsonl").exists()  # a dry run writes nothing
    done = restore(filled, aside)
    assert "BACKUP_UNCHECKED" in [w.code for w in done.warnings]
    assert (level() / "files/raw/new.txt").read_bytes() == b"new"
    assert (folder / "files.jsonl").exists()
    assert "BACKUP_UNCHECKED" not in [w.code for w in restore(filled, aside).warnings]


def test_one_that_then_turns_out_to_lack_a_file_is_restored_only_when_that_is_asked_for(
    filled, name, monkeypatch
):
    """It is known once its first restore has read it through, which is before anything is moved."""
    with monkeypatch.context() as cut:
        cut.setattr(level_backup.Level, "seal", lambda *_: (_ for _ in ()).throw(OSError(5, "x")))
        aside = restore(filled, name).report["replaced_level"]
    (level() / "replaced" / aside / "catalogs/lookups.sqlite").write_bytes(b"nonsense" * 100)
    before = tree(level() / "files")
    error = failed(restore(filled, aside), "BACKUP_NOT_WHOLE")
    assert "lookups.sqlite" in error.message and f"{aside} --incomplete" in error.hint
    assert tree(level() / "files") == before
    done = restore(filled, aside, incomplete=True)
    assert done.status is Status.PARTIAL and not done.errors
    assert (level() / "files/raw/new.txt").read_bytes() == b"new"


# -- held by another program ---------------------------------------------------------------------

SHARES = pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")


@SHARES
@pytest.mark.parametrize(
    "file",
    [
        "backup.json", "secrets.tftvault", "settings.json", "files.jsonl", "files/raw/one.txt",
        "catalogs/lookups.sqlite",
    ],
)  # fmt: skip
def test_a_backup_a_program_holds_a_file_of_is_in_use_and_not_called_damaged(filled, name, file):
    """Who is told that it is damaged gives a good backup up for an older one."""
    with held_by_another(place() / name / file):
        error = failed(restore(filled, name), "BACKUP_IN_USE")
    assert "another program holds" in error.message and Path(file).name in error.message
    unchanged()
    ok(restore(filled, name))  # once it is let go of
    assert tree(level() / "files") == {"raw/one.txt": b"one", "raw/deep/two.txt": b"two"}


@SHARES
@pytest.mark.parametrize(
    ("file", "code"),
    [("catalogs/lookups.sqlite", "CATALOG_UNAVAILABLE"), ("files/raw/new.txt", "BACKUP_IN_USE")],
)
def test_a_replaced_level_lacks_nothing_that_a_program_held_as_it_was_read_through(
    filled, name, monkeypatch, file, code
):
    """What it lacks is written into it for good."""
    with monkeypatch.context() as cut:
        cut.setattr(level_backup.Level, "seal", lambda *_: (_ for _ in ()).throw(OSError(5, "x")))
        aside = restore(filled, name).report["replaced_level"]
    with held_by_another(level() / "replaced" / aside / file):
        error = failed(restore(filled, aside), code)
    assert Path(file).name in error.message
    done = restore(filled, aside)
    assert (done.status, [w.code for w in done.warnings]) == (Status.SUCCESS, ["BACKUP_UNCHECKED"])
    assert (level() / "files/raw/new.txt").read_bytes() == b"new"


# -- links ---------------------------------------------------------------------------------------


def link_folder(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("folder", ["files", "files/raw", "files/raw/deep", "catalogs"])
def test_a_link_in_a_backup_is_never_followed(filled, name, tmp_path, folder):
    """Even to the very files that were backed up."""
    real = place() / name / folder
    real.rename(tmp_path / "moved")
    link_folder(real, tmp_path / "moved")
    failed(restore(filled, name), "BACKUP_DAMAGED")
    unchanged()


@pytest.mark.parametrize("file", ["backup.json", "files.jsonl", "secrets.tftvault"])
def test_a_file_of_a_backup_that_is_a_link_is_refused(filled, name, tmp_path, file):
    real = place() / name / file
    real.rename(tmp_path / file)
    try:
        real.symlink_to(tmp_path / file)
    except OSError:
        pytest.skip("this user may make no symbolic link")
    failed(
        restore(filled, name), "BACKUP_UNREADABLE" if file == "backup.json" else "BACKUP_DAMAGED"
    )
    unchanged()


def test_a_backup_s_folder_that_is_a_link_is_none(filled, name, tmp_path):
    (place() / name).rename(tmp_path / "moved")
    link_folder(place() / name, tmp_path / "moved")
    failed(restore(filled, name), "BACKUP_NOT_FOUND")
    unchanged()
