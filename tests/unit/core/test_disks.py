"""`paths.disks_of`: which physical disks a folder is on, as the system tells anybody, with no right
of an administrator and no program started; None where it doesn't tell."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from toft.core.paths import disks_of

posix = pytest.mark.skipif(sys.platform != "linux", reason="Linux tells it in /sys and /proc")


@pytest.mark.skipif(sys.platform == "linux", reason="a container's file system names no disk")
def test_a_folder_is_on_the_disk_that_its_neighbour_is_on(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    found = disks_of(tmp_path / "a")
    assert found and found == disks_of(tmp_path / "b") == disks_of(tmp_path)


def test_what_is_not_there_is_on_no_disk_that_can_be_told(tmp_path):
    assert disks_of(tmp_path / "gone" / "x\0y") is None


@pytest.mark.skipif(sys.platform != "win32", reason="a share is a path of its own on Windows only")
@pytest.mark.parametrize("share", [r"\\nosuch.invalid\share\x", r"\\?\UNC\nosuch.invalid\share\x"])
def test_a_share_is_not_asked_for(share):
    """What a server keeps on which disk it does not say; and one that is gone takes seconds."""
    assert disks_of(share) is None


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
