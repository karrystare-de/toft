"""Deleting a tree: what toft can't serve (a name Windows refuses, one spelled decomposed) is
no use to anyone, and goes with the folder it is in. A job's temp scope would stay for good
otherwise."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from toft.core.scoped_paths import ScopedPath
from toft.storage.tree import Deadline, remove_tree

ODD = ["CON.txt", "cafe\u0301.txt", "ends in a dot.", "ends in a space ",
       *([] if os.name == "nt" else ["a:b"])]  # fmt: skip


def exactly(path: Path) -> str:
    """`path` for making it: Windows drops a dot or a space at a name's end from any other."""
    return f"\\\\?\\{path}" if os.name == "nt" else str(path)


def link(at: Path, to: Path) -> None:
    """A link to a folder: on Windows a junction, which needs no rights."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


def holder(tmp_path: Path) -> ScopedPath:
    return ScopedPath(scope="t", folder=tmp_path, writable=True)


@pytest.mark.parametrize("name", ODD)
def test_a_name_toft_cannot_serve_goes_with_its_folder(tmp_path, name):
    work = tmp_path / "work"
    os.makedirs(exactly(work / "deep" / name / name))
    for folder in (work, work / "deep" / name, work / "deep" / name / name):
        for file in (f"f {name}", "plain.txt"):
            with open(exactly(folder / file), "w", encoding="utf-8") as made:
                made.write("x")
    assert name in os.listdir(work / "deep")  # it is as it was meant

    remove_tree(holder(tmp_path), "work")
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("at", ["scandir", "unlink"])
def test_what_lies_past_the_limit_is_not_taken_for_gone(tmp_path, monkeypatch, at):
    """uv, which has no such limit, may write deeper than toft reaches while Windows' long paths
    are off. Then "directory not empty" was all that was said."""
    (tmp_path / "work/deep").mkdir(parents=True)
    (tmp_path / "work/deep/file.txt").write_bytes(b"x")
    real = getattr(os, at)

    def past(path, *args, **kwargs):
        if Path(path).name in ("deep", "file.txt"):
            raise FileNotFoundError(errno.ENAMETOOLONG, "File name too long", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, at, past)
    with pytest.raises(OSError) as refused:
        remove_tree(holder(tmp_path), "work")
    assert refused.value.errno == errno.ENAMETOOLONG


@pytest.mark.parametrize("letters", [240, 255, 258, 259, 260, 300])
def test_a_tree_goes_however_deep_it_lies(tmp_path, short_paths, letters):
    """What lies in a folder of that many letters: a scope's files lie deeper in the trash than
    they lay in the scope, so some that could be made there can't be named here in the plain way."""
    deep = tmp_path / "work"
    while len(str(deep)) < letters - 60:
        deep /= "d" * 40
    deep /= "e" * (letters - len(str(deep)) - 1)
    assert len(str(deep)) == letters
    os.makedirs(exactly(deep / "below"))
    for file, mode in ((deep / "f.txt", 0o600), (deep / "below/read-only.txt", 0o400)):
        with open(exactly(file), "w", encoding="utf-8") as made:
            made.write("x")
        os.chmod(exactly(file), mode)

    remove_tree(holder(tmp_path), "work")
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("beside", ["folder", "link"])
def test_what_has_the_name_without_its_space_is_not_taken_for_it(tmp_path, beside):
    """To Windows `x ` is `x`, which may be another folder, or lead out of the tree."""
    outside = tmp_path / "outside"
    (outside / "sub").mkdir(parents=True)
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    os.mkdir(exactly(work / "x "))
    with open(exactly(work / "x " / "keep.txt"), "w", encoding="utf-8") as made:
        made.write("mine")
    if beside == "folder":
        (work / "x" / "deep").mkdir(parents=True)
    else:
        link(work / "x", outside)

    remove_tree(holder(tmp_path), "work")
    assert os.listdir(tmp_path) == ["outside"]
    assert sorted(os.listdir(outside)) == ["keep.txt", "sub"]


def test_a_link_swapped_in_for_a_folder_is_removed_as_itself(tmp_path):
    """Between the look at a folder and the use of it someone makes it a link: the link goes,
    and what it leads to stays."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    work = tmp_path / "work"
    odd = work / "CON.txt"
    odd.mkdir(parents=True)
    (work / "A").write_text("x", encoding="utf-8")  # deleted first, once `work` was listed

    def clock() -> float:
        if (work / "A").exists():
            odd.rmdir()
            link(odd, outside)
        return 0.0

    remove_tree(holder(tmp_path), "work", Deadline(1.0, clock))
    assert os.listdir(tmp_path) == ["outside"] and os.listdir(outside) == ["keep.txt"]
