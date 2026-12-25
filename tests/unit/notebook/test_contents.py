"""JupyterLab's contents manager for a tenant's server (`InsideContentsManager`): a link or
junction in the notebooks folder that leads out of it is outside, for every verb, and a
listing leaves it out, so one tenant's JupyterLab never reads or writes another's
notebooks. Driven directly, with no server."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from tornado.web import HTTPError

from toft.notebook.types.jupyterlab.contents import InsideContentsManager
from toft.testing import act_as_looked_up

NOTEBOOK = json.dumps({"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5})
TEXT = {"type": "file", "format": "text", "content": "mine"}


@pytest.fixture
def folders(tmp_path, link, link_kind) -> tuple[InsideContentsManager, Path]:
    """The notebooks folder, with q3/one.ipynb and a link `elsewhere` to another tenant's
    folder, which holds x.ipynb; the manager rooted at the notebooks folder."""
    root, theirs = tmp_path / "notebooks", tmp_path / "theirs"
    (root / "q3").mkdir(parents=True)
    theirs.mkdir()
    (root / "q3/one.ipynb").write_text(NOTEBOOK, encoding="utf-8")
    (theirs / "x.ipynb").write_text(NOTEBOOK, encoding="utf-8")
    link(root / "elsewhere", theirs, link_kind)
    return InsideContentsManager(root_dir=str(root)), theirs


def refused(call) -> None:
    with pytest.raises(HTTPError) as e:
        asyncio.run(call)
    assert e.value.status_code == 403


VERBS = {
    "get a notebook": lambda cm: cm.get("elsewhere/x.ipynb"),
    "get the folder": lambda cm: cm.get("elsewhere"),
    "save": lambda cm: cm.save(TEXT, "elsewhere/new.txt"),
    "rename out of it": lambda cm: cm.rename("elsewhere/x.ipynb", "x.ipynb"),
    "rename into it": lambda cm: cm.rename("q3/one.ipynb", "elsewhere/one.ipynb"),
    "copy out of it": lambda cm: cm.copy("elsewhere/x.ipynb", "q3"),
    "copy into it": lambda cm: cm.copy("q3/one.ipynb", "elsewhere"),
    "delete": lambda cm: cm.delete("elsewhere/x.ipynb"),
    "new": lambda cm: cm.new_untitled("elsewhere", type="notebook"),
    "create a checkpoint": lambda cm: cm.create_checkpoint("elsewhere/x.ipynb"),
    "list checkpoints": lambda cm: cm.list_checkpoints("elsewhere/x.ipynb"),
    "restore a checkpoint": lambda cm: cm.restore_checkpoint("checkpoint", "elsewhere/x.ipynb"),
}


@pytest.mark.parametrize("verb", VERBS)
def test_every_verb_through_a_link_out_of_the_folder_is_refused(folders, verb):
    cm, theirs = folders
    refused(VERBS[verb](cm))
    assert sorted(p.name for p in theirs.iterdir()) == ["x.ipynb"]  # untouched
    assert (theirs / "x.ipynb").read_text(encoding="utf-8") == NOTEBOOK


def test_a_listing_leaves_the_link_out_and_the_folder_works(folders):
    cm, _ = folders
    listed = asyncio.run(cm.get(""))
    assert [entry["name"] for entry in listed["content"]] == ["q3"]
    assert asyncio.run(cm.get("q3/one.ipynb"))["type"] == "notebook"
    checkpoint = asyncio.run(cm.create_checkpoint("q3/one.ipynb"))
    assert asyncio.run(cm.list_checkpoints("q3/one.ipynb")) == [checkpoint]
    asyncio.run(cm.save(TEXT, "q3/new.txt"))
    assert asyncio.run(cm.get("q3/new.txt"))["content"] == "mine"


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_notebook_that_goes_as_the_server_looks_is_not_found(
    folders, tmp_path, monkeypatch, after
):
    """JupyterLab saves by a rename: a notebook of the folder was refused as out of it."""
    cm, _ = folders
    one = tmp_path / "notebooks/q3/one.ipynb"
    act_as_looked_up(monkeypatch, one, one.unlink, after=after)
    with pytest.raises(HTTPError) as e:
        asyncio.run(cm.get("q3/one.ipynb"))
    assert e.value.status_code == 404 and not one.exists()
