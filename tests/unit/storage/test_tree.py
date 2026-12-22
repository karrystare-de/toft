"""Deleting a tree: what toft can't serve (a name Windows refuses, one spelled decomposed) is
no use to anyone, and goes with the folder it is in. A job's temp scope would stay for good
otherwise."""

from __future__ import annotations

import os

import pytest

from toft.core.scoped_paths import ScopedPath
from toft.storage.tree import remove_tree

ODD = ["CON.txt", "cafe\u0301.txt", *([] if os.name == "nt" else ["a:b", "ends in a dot."])]


@pytest.mark.parametrize("name", ODD)
def test_a_name_toft_cannot_serve_goes_with_its_folder(tmp_path, name):
    work = tmp_path / "work"
    (work / "deep" / f"in {name}").mkdir(parents=True)
    for folder in (work, work / "deep" / f"in {name}"):
        (folder / name).write_text("x", encoding="utf-8")
        (folder / "plain.txt").write_text("x", encoding="utf-8")

    remove_tree(ScopedPath(scope="t", folder=tmp_path, writable=True), "work")
    assert os.listdir(tmp_path) == []
