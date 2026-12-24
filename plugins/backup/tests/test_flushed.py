"""What a power cut may not take: the files that say what a backup and a restore are on the disk
before the rename that counts on them. (No test cuts the power: each flush and each rename is
written down, in their order.)"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.core import catalog

from .conftest import back_up, level, ok, place, restore


class Disk:
    """Each `os.fsync` and each rename there was. A file is known by its number on the disk, which
    a rename leaves it."""

    def __init__(self, monkeypatch) -> None:
        self.events: list[tuple[str, object]] = []
        fsync = os.fsync

        def flushed(fd: int) -> None:
            fsync(fd)
            self.events.append(("flushed", os.fstat(fd).st_ino))

        monkeypatch.setattr(os, "fsync", flushed)
        for name in ("replace", "rename"):
            monkeypatch.setattr(os, name, self.moving(getattr(os, name)))

    def moving(self, real):
        def move(source, target, **kwargs) -> None:
            number = os.stat(source).st_ino
            real(source, target, **kwargs)
            self.events.append(("moved", (Path(target).name, number)))

        return move

    def flushed(self, file: Path) -> int:
        """When `file` was flushed last; -1 for never."""
        event = ("flushed", file.stat().st_ino)
        return max((at for at, one in enumerate(self.events) if one == event), default=-1)

    def moved(self, name: str) -> int:
        """When something was first renamed to `name`."""
        return next(
            at for at, (what, of) in enumerate(self.events) if what == "moved" and of[0] == name
        )


@pytest.fixture
def disk(filled, monkeypatch) -> Disk:
    monkeypatch.setattr(catalog, "SYNCHRONOUS", "FULL")  # tests go without, for speed
    return Disk(monkeypatch)


def test_a_backup_is_on_the_disk_before_it_has_its_name(filled, disk):
    folder = place() / (name := back_up(filled))
    named, manifest = disk.moved(name), disk.flushed(folder / "backup.json")
    kept = [*folder.glob("catalogs/*"), *(p for p in folder.iterdir() if p.is_file())]
    assert {"files.jsonl", "secrets.tftvault", "runs.sqlite"} <= {p.name for p in kept}
    for file in kept:
        assert -1 < disk.flushed(file) <= manifest < named, file.name


def test_a_restored_level_is_on_the_disk_before_it_takes_its_place(filled, disk):
    name = back_up(filled)
    disk.events.clear()
    aside = ok(restore(filled, name))["replaced_level"]
    moves = [
        at for at, (what, of) in enumerate(disk.events) if what == "moved" and of[0] == "catalogs"
    ]
    first = moves[0]  # today's, to replaced/: from here on there is no way back but the journal
    for file in (level() / "catalogs").glob("*.sqlite"):
        if file.name != "runs.sqlite":  # the restore's own run is written since
            assert -1 < disk.flushed(file) < first, file.name
    replaced = level() / "replaced" / aside
    assert disk.flushed(replaced / "secrets.tftvault") < first
    listing, manifest = replaced / "files.jsonl", replaced / "backup.json"
    assert first < disk.flushed(listing) < disk.flushed(manifest)  # read through since
    assert disk.flushed(listing) < disk.moved("files.jsonl")


def test_each_state_of_the_journal_is_flushed_before_it_counts(filled, disk):
    name = back_up(filled)
    disk.events.clear()
    ok(restore(filled, name))
    written = 0
    for at, (what, of) in enumerate(disk.events):
        if what == "moved" and of[0] == "journal.json":
            assert ("flushed", of[1]) in disk.events[:at]
            written += 1
    # closed, then with the replaced level's name, the copy in the stage, moving, moved
    assert written == 5
