"""`paths.disks_of`: which physical disks a folder is on, as the system tells anybody, with no right
of an administrator and no program started; None where it doesn't tell."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.core import paths
from toft.core.paths import disks_of

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows tells it of a volume")
posix = pytest.mark.skipif(sys.platform != "linux", reason="Linux tells it in /sys and /proc")


def test_this_system_tells_the_disk_of_a_folder_and_the_same_of_its_neighbour(tmp_path):
    """The real one, on each system that the tests run on."""
    found = disks_of(tmp_path)
    if found is None and sys.platform == "linux":
        pytest.skip("a container's file system, or one in memory, names no disk")
    assert found and all(found)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert disks_of(tmp_path / "a") == disks_of(tmp_path / "b") == found


def test_what_is_not_there_is_on_no_disk_that_can_be_told(tmp_path):
    assert disks_of(tmp_path / "gone" / "x\0y") is None


# -- Windows: a volume, and what its system answers ------------------------------------------------


class Volume:
    """The system's own library, but for what it answers of a volume: the disks that its parts are
    on. `closed`: the handles that were given back."""

    def __init__(self, *disks: int) -> None:
        import ctypes

        self.disks, self.opened, self.closed = disks, [], []
        self.real = ctypes.WinDLL("kernel32")

    def __call__(self, _name: str, **_how: object) -> SimpleNamespace:
        names = ("GetVolumePathNameW", "GetVolumeNameForVolumeMountPointW")
        asked = {name: getattr(self.real, name) for name in names}
        return SimpleNamespace(
            **asked, CreateFileW=lambda *a: self._open(*a), CloseHandle=lambda h: self._close(h),
            DeviceIoControl=lambda *a: self._answer(*a),
        )  # fmt: skip

    def _open(self, volume: str, *_how: object) -> int:
        assert volume.startswith("\\\\?\\Volume{")
        self.opened.append(77)
        return 77

    def _close(self, handle: int) -> int:
        self.closed.append(handle)
        return 1

    def _answer(self, handle: int, _what: int, _in: None, _size: int, out, *_rest: object) -> int:
        assert handle == 77 and not self.closed
        parts = out._obj
        parts.count = len(self.disks)
        for at, disk in enumerate(self.disks):
            parts.each[at].disk = disk
        return len(self.disks)


@windows
def test_a_volume_is_on_every_disk_that_has_a_part_of_it(tmp_path, monkeypatch):
    volume = Volume(3, 5, 3)
    monkeypatch.setattr("ctypes.WinDLL", volume)
    assert disks_of(tmp_path) == {"3", "5"}
    assert volume.opened == volume.closed == [77]


@windows
def test_a_volume_that_does_not_say_is_on_no_disk_that_can_be_told(tmp_path, monkeypatch):
    volume = Volume()
    monkeypatch.setattr("ctypes.WinDLL", volume)
    assert disks_of(tmp_path) is None
    assert volume.closed == [77]


def _never(*_given: object, **_how: object) -> None:
    raise AssertionError("the system was asked")


@windows
@pytest.mark.parametrize("share", [r"\\nosuch.invalid\share\x", r"\\?\UNC\nosuch.invalid\share\x"])
def test_a_share_is_not_asked_for(share, monkeypatch):
    """What a server keeps on which disk it does not say; and one that is gone takes seconds."""
    with monkeypatch.context() as asked:
        asked.setattr(paths.os, "stat", _never)
        assert disks_of(share) is None


@windows
def test_nor_is_a_letter_that_stands_for_one(tmp_path, monkeypatch):
    with monkeypatch.context() as asked:
        asked.setattr(paths, "real_path", lambda _path: r"\\server\share\x")
        asked.setattr("ctypes.WinDLL", _never)
        assert disks_of(tmp_path) is None


# -- Linux: a tree as its kernel has it ------------------------------------------------------------


class System:
    """`/sys`, `/proc` and `/dev` made up, for the device that this folder is really on."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "sys/dev/block").mkdir(parents=True)
        (root / "proc/self").mkdir(parents=True)
        device = os.stat(root).st_dev
        self.here = f"{os.major(device)}:{os.minor(device)}"

    def block(self, path: str, number: str | None = None, *, partition: bool = False) -> Path:
        """A block device, at `path` of the kernel's own tree, and its number."""
        node = self.root / "sys/devices" / path
        node.mkdir(parents=True)
        if partition:
            (node / "partition").write_text("1\n", encoding="ascii")
        if number is not None:
            (self.root / "sys/dev/block" / number).symlink_to(node)
        return node

    def lies_on(self, node: Path, *under: Path) -> None:
        (node / "slaves").mkdir()
        for one in under:
            (node / "slaves" / one.name).symlink_to(one)

    def mounts(self, *lines: str) -> None:
        (self.root / "proc/self/mountinfo").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def disks(self) -> frozenset[str] | None:
        return disks_of(self.root, root=self.root)


@pytest.fixture
def system(tmp_path) -> System:
    return System(tmp_path)


@posix
def test_a_partition_is_on_its_disk(system):
    system.block("pci0/ata1/block/sda/sda3", system.here, partition=True)
    assert system.disks() == {"sda"}


@posix
def test_a_disk_without_partitions_is_itself(system):
    system.block("pci0/nvme0/nvme0n1", system.here)
    assert system.disks() == {"nvme0n1"}


@posix
def test_an_encrypted_volume_of_a_group_is_on_the_disks_under_it(system):
    """LVM on LUKS on a partition, and on a second disk that has none."""
    first = system.block("block/sda/sda3", partition=True)
    second = system.block("block/sdb")
    crypt = system.block("virtual/block/dm-0")
    system.lies_on(crypt, first)
    volume = system.block("virtual/block/dm-1", system.here)
    system.lies_on(volume, crypt, second)
    assert system.disks() == {"sda", "sdb"}


@posix
def test_btrfs_is_on_the_disk_that_its_mount_names(system):
    """Its files have a device number that no device has."""
    (system.root / "dev").mkdir()
    (system.root / "dev/sdc2").touch()  # a file's own number is 0:0
    system.block("block/sdc/sdc2", "0:0", partition=True)
    where = str(system.root).replace(" ", "\\040")
    system.mounts(
        "22 1 8:1 / / rw - ext4 /dev/sda1 rw",
        f"30 22 0:38 /@ {where} rw,noatime shared:1 - btrfs /dev/sdc2 rw",
        f"31 22 0:39 / {where}-other rw - btrfs /dev/sda1 rw",
    )
    assert system.disks() == {"sdc"}


@posix
@pytest.mark.parametrize("source", ["tmpfs", "server:/share", "overlay", "/dev/gone", "rpool/x"])
def test_memory_a_share_and_a_container_say_nothing(system, source):
    system.mounts(f"22 1 0:44 / / rw - what {source} rw")
    assert system.disks() is None


@posix
def test_a_system_that_shows_nothing_says_nothing(system):
    assert system.disks() is None
