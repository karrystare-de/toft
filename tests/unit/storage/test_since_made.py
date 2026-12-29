"""A project that another module makes under an id it chose before (`storage.create`), and what the
owner did in it since (`storage.since_made`): so that module can take back what is still as toft
made it, and never anything else."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.core.ids import new_id
from toft.dispatch import Dispatcher
from toft.storage import projects

from .conftest import as_, err, ok

KIND = {"kind": "project", "project": {"kind": "component"}}


@pytest.fixture
def id_() -> str:
    return new_id()


@pytest.fixture
def project(d, files, id_) -> Path:
    """The folder of a project that a module made under `id_`."""
    made = ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert made["id"] == id_
    return files / "orders"


def since(d: Dispatcher, id_: str) -> dict[str, Any]:
    return ok(as_(d, "notes", "storage.since_made", id=id_))


def yours(d: Dispatcher, id_: str) -> list[str]:
    found = since(d, id_)
    assert found["there"]
    return found["yours"]


def test_a_new_project_holds_nothing_of_the_owners(d, project, id_):
    found = since(d, id_)
    assert (found["there"], found["trashed"], found["name"]) == (True, False, "orders")
    assert (found["kind"], found["status"], found["yours"]) == ("project", "open", [])


def test_what_programs_leave_in_it_is_no_work_of_the_owners(d, project, id_):
    for path in (".venv/pyvenv.cfg", ".ruff_cache/x", "src/orders/__pycache__/a.pyc", "uv.lock"):
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text("made by a program")
    ok(d.dispatch("storage.context", scope="orders"))  # the package is toft's own
    assert yours(d, id_) == []


def test_a_file_of_the_owners_or_one_they_changed_is_theirs(d, project, id_):
    (project / "src/mine.py").write_text("x = 1")
    (project / "outputs/rows.csv").write_text("1")  # git ignores it
    (project / ".toft/docs/mine.md").write_text("mine")
    with (project / "README.md").open("a") as readme:
        readme.write("Mine.\n")
    (project / "CHANGELOG.md").unlink()  # nothing is lost with it
    assert yours(d, id_) == [
        ".toft/docs/mine.md", "README.md", "outputs/rows.csv", "src/mine.py",
    ]  # fmt: skip


def test_a_commit_of_the_owners_is_theirs(d, project, id_):
    git = ["git", "-C", str(project), "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "Mine"], check=True)
    assert yours(d, id_) == [".git"]


def test_a_link_is_theirs_and_not_followed(d, project, id_, tmp_path):
    away = tmp_path / "away"
    away.mkdir()
    (away / "far.txt").write_text("far")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(away), str(project / "data"))
    else:
        (project / "data").symlink_to(away)
    assert yours(d, id_) == ["data"]


def test_a_folder_that_was_there_before_holds_the_owners_files(d, files, id_):
    (files / "orders/src").mkdir(parents=True)
    (files / "orders/src/mine.py").write_text("x = 1")
    (files / "orders/README.md").write_text("Mine.")
    ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert yours(d, id_) == ["README.md", "src/mine.py"]


def test_it_is_known_by_its_id_whatever_it_is_called_by_now(d, project, id_):
    ok(d.dispatch("storage.rename", scope="orders", new="mine"))
    ok(d.dispatch("storage.create", scope="orders"))
    found = since(d, id_)
    assert (found["name"], found["yours"]) == ("mine", [])


def test_a_rename_makes_no_button_toft_s_that_the_owner_changed(d, project, id_):
    tasks = project / ".vscode/tasks.json"
    tasks.write_text(tasks.read_text("utf-8").replace("toft: lint", "Lint it"), "utf-8")
    ok(d.dispatch("storage.rename", scope="orders", new="mine"))
    assert yours(d, id_) == [".vscode/tasks.json"]


def test_one_that_is_gone_or_in_the_trash_says_so(d, project, id_):
    trashed = ok(d.dispatch("storage.trash", scope="orders"))
    ok(d.dispatch("storage.create", scope="orders"))
    found = since(d, id_)
    assert (found["there"], found["trashed"]) == (False, True)
    ok(d.dispatch("storage.gc", older_than="0s"))
    assert trashed and since(d, id_) == {
        "id": id_, "there": False, "trashed": False, "name": None, "kind": None, "status": None,
        "yours": [],
    }  # fmt: skip


def test_made_again_under_its_id_it_is_the_one_there_is(d, project, id_):
    """A caller that was killed before it could keep that it was made asks again."""
    ok(d.dispatch("storage.rename", scope="orders", new="mine"))
    again = ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert (again["id"], again["name"]) == (id_, "mine")
    assert [one["name"] for one in ok(d.dispatch("storage.list"))["scopes"]] == ["mine"]


def test_made_again_it_gets_the_artifact_it_was_killed_before(d, home, project, id_):
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/artifacts.sqlite")) as con, con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (id_,))
    ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert ok(d.dispatch("artifacts.get", id=id_))["name"] == "orders"


def test_only_a_module_gives_an_id(d, home):
    err(d.dispatch("storage.create", scope="orders", id=new_id()), "INVALID_PARAMS")
    err(as_(d, "notes", "storage.create", scope="orders", id="no id"), "INVALID_PARAMS")


# -- one whose making was killed ------------------------------------------------------------------


@pytest.fixture
def killed(d, home, files, id_, monkeypatch, tmp_path) -> Callable[[str], Path]:
    """Makes the home what a kill leaves of it, right before the file `last` is in its place, or
    after git's commit (`.git`); the folder of the project that was being made."""

    def at(last: str) -> Path:
        copy, real, commit = tmp_path / "killed", os.replace, projects.first_commit

        def keep() -> None:
            if not copy.exists():
                shutil.copytree(home, copy, ignore=shutil.ignore_patterns("*-shm"))

        def replacing(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
            if Path(str(target)).name == last:
                keep()
            real(source, target, *args, **kwargs)

        def committing(*args: Any) -> str:
            done = commit(*args)
            keep()
            return done

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", replacing)
            patch.setattr(projects, "first_commit", committing)
            ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
        home.rename(tmp_path / "was")  # git's files in it are read-only
        copy.rename(home)
        return files / "orders"

    return at


@pytest.mark.parametrize("last", ["CLAUDE.md", "launch.json", ".gitkeep", ".git"])
def test_one_that_was_killed_is_made_anew_by_the_same_id(d, killed, id_, last):
    folder = killed(last)
    assert folder.is_dir() and bool(staged(folder)) == (last != ".git")
    assert not since(d, id_)["there"]
    ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert not staged(folder) and list(folder.rglob(last))
    assert yours(d, id_) == [] and (folder / ".git/logs/HEAD").is_file()


def staged(folder: Path) -> list[Path]:
    return [p for p in folder.rglob(".*.tmp") if ".git" not in p.parts]


def test_or_taken_away_but_for_what_the_owner_put_there(d, killed, id_):
    folder = killed("launch.json")
    (folder / "src/mine.py").write_text("x = 1")
    with (folder / "README.md").open("a") as readme:
        readme.write("Mine.\n")
    assert clear(d, id_)["stays"]
    left = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert left == {"src/mine.py", "README.md"}
    assert not clear(d, id_)["stays"]  # it is known no more
    assert {p.name for p in folder.iterdir()} == {"src", "README.md"}


@pytest.mark.parametrize("last", [".gitkeep", ".git"])
def test_with_nothing_of_the_owners_the_folder_goes(d, killed, id_, last):
    folder = killed(last)
    assert not clear(d, id_)["stays"] and not folder.exists() and folder.parent.is_dir()


def test_a_project_that_was_made_is_not_taken_away(d, project, id_):
    before = sorted(project.rglob("*"))
    assert not clear(d, id_)["stays"] and sorted(project.rglob("*")) == before
    assert yours(d, id_) == []


def test_nor_what_is_the_owners_project_by_now(d, killed, id_):
    folder = killed("launch.json")
    ok(d.dispatch("storage.create", scope="orders", **KIND))
    before = sorted(folder.rglob("*"))
    assert not clear(d, id_)["stays"] and sorted(folder.rglob("*")) == before


def test_what_was_in_the_folder_before_stays_the_owners(d, files, id_):
    (files / "orders/src").mkdir(parents=True)
    (files / "orders/README.md").write_text("Mine.\n")
    ok(as_(d, "notes", "storage.create", scope="orders", id=id_, **KIND))
    assert yours(d, id_) == ["README.md"]


def test_nor_does_any_of_it_go_when_the_making_was_killed(d, home, files, killed, id_):
    """Even what is empty, or word for word the template's: a folder, git's own, a file."""
    ok(d.dispatch("storage.create", scope="other", **KIND))
    folder = files / "orders"
    (folder / "notebooks").mkdir(parents=True)
    shutil.copy(files / "other/.editorconfig", folder)
    (folder / ".git").mkdir()
    (folder / ".git/HEAD").write_text("ref: refs/heads/mine\n")
    before = sorted(folder.rglob("*"))
    killed("launch.json")
    assert (folder / "CLAUDE.md").is_file()
    assert not clear(d, id_)["stays"]  # which is of a folder that toft made
    assert sorted(folder.rglob("*")) == before


def clear(d: Dispatcher, id_: str) -> dict[str, Any]:
    return ok(as_(d, "notes", "storage.clear_begun", scope="orders", id=id_))
