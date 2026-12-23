"""Deleting an outside file only while it still holds what was read of it: `unlink_if` moves it
aside first, so words another program saves meanwhile are never deleted with it."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft.core.scoped_paths import Outside, OutsidePath


@pytest.fixture
def file(tmp_path) -> Path:
    path = tmp_path / "theirs" / "Đà Nẵng plan.md"
    path.parent.mkdir()
    path.write_bytes(b"as read")
    return path


def bound(path: Path, use: Outside | None = None) -> OutsidePath:
    home = path.parent.parent / "home"
    home.mkdir(exist_ok=True)
    return OutsidePath(path).bound(home, "t", "file", use or Outside(write=True))


def names(file: Path) -> list[str]:
    return sorted(os.listdir(file.parent))


def test_a_file_that_holds_what_was_read_is_deleted(file):
    assert bound(file).unlink_if(lambda held: held.read() == b"as read") is None
    assert names(file) == []


def test_a_file_that_holds_something_else_is_left_as_it_was(file):
    assert bound(file).unlink_if(lambda held: held.read() == b"other") == file.name
    assert names(file) == [file.name] and file.read_bytes() == b"as read"


def test_what_is_saved_under_its_name_while_it_is_looked_at_is_never_deleted(file):
    def looked(held) -> bool:
        file.write_bytes(b"saved just now")
        return held.read() == b"as read"

    assert bound(file).unlink_if(looked) is None
    assert names(file) == [file.name] and file.read_bytes() == b"saved just now"


def test_a_file_that_can_not_go_back_to_its_name_stays_beside_it(file):
    def looked(held) -> bool:
        file.write_bytes(b"saved just now")
        return False

    beside = bound(file).unlink_if(looked)
    assert beside is not None and names(file) == sorted([file.name, beside])
    assert (file.parent / beside).read_bytes() == b"as read"
    assert file.read_bytes() == b"saved just now"


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_a_look_that_fails_leaves_the_file(file, error):
    def looked(held) -> bool:
        raise error

    with pytest.raises(error):
        bound(file).unlink_if(looked)
    assert names(file) == [file.name] and file.read_bytes() == b"as read"


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX deletes a read-only file")
def test_a_file_the_system_will_not_delete_is_left_under_its_name(file):
    file.chmod(stat.S_IREAD)
    with pytest.raises(PermissionError):
        bound(file).unlink_if(lambda held: True)
    assert names(file) == [file.name]
    file.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_a_long_name_and_a_path_given_to_read(file):
    long = file.with_name("é" * 120 + ".md")
    file.rename(long)
    assert bound(long).unlink_if(lambda held: False) == long.name
    with pytest.raises(HandlerError) as refused:
        bound(long, Outside()).unlink_if(lambda held: True)
    assert refused.value.code == "PATH_READ_ONLY" and long.exists()
