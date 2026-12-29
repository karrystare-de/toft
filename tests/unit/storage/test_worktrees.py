"""A project whose folder moved, and the git worktrees of its repository: neither finds the other
any more, and toft says what mends them. Real git, in a home of the test's own."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from toft.contracts import ExecutionResult, Issue
from toft.storage import projects

from .conftest import err, ok, remove_git

CODE = "GIT_WORKTREES_LEFT"
INSIDE = ".claude/worktrees/fix a"


def git(root: Path, *args: str) -> str:
    said = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8")
    assert said.returncode == 0, said.stderr
    return said.stdout


@pytest.fixture
def project(d, files, monkeypatch) -> Path:
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    ok(d.dispatch("storage.create", scope="g/p", kind="project"))
    return files / "g/p"


@pytest.fixture
def elsewhere(project, tmp_path) -> Path:
    """A worktree of the project's outside of it; one inside it is at `INSIDE`."""
    git(project, "worktree", "add", "-q", "-b", "fix-a", INSIDE)
    git(project, "worktree", "add", "-q", str(tmp_path / "out"))
    return tmp_path / "out"


def warned(result: ExecutionResult) -> tuple[Issue, ...]:
    ok(result)
    return result.warnings


def renamed(d) -> tuple[str, tuple[Issue, ...]]:
    return "g/q", warned(d.dispatch("storage.rename", scope="g/p", new="q"))


def moved(d) -> tuple[str, tuple[Issue, ...]]:
    return "deep/er/p", warned(d.dispatch("storage.move", scope="g/p", under="deep/er"))


def restored(d) -> tuple[str, tuple[Issue, ...]]:
    trash_id = ok(d.dispatch("storage.trash", scope="g/p"))["trash_id"]
    return "g/back", warned(d.dispatch("storage.restore", trash_id=trash_id, as_="back"))


@pytest.mark.parametrize("change", [renamed, moved, restored])
def test_what_the_line_names_mends_each_worktree(d, files, elsewhere, change):
    name, (said,) = change(d)
    assert said.code == CODE
    assert f"2 git worktrees of {name}" in said.message
    assert INSIDE in said.message and "1 outside it" in said.message
    inside = files / name / INSIDE
    for worktree in (inside, elsewhere):  # as git leaves them after a move
        assert subprocess.run(
            ["git", "-C", str(worktree), "status"], capture_output=True
        ).returncode

    command = said.hint.partition("toft storage git ")[2].partition(" , ")[0]
    scope, dashes, *args = shlex.split(command)
    assert (scope, dashes) == (name, "--")
    ok(d.dispatch("storage.git", scope=scope, args=args))
    assert git(inside, "status", "--short") == git(elsewhere, "status", "--short") == ""
    assert git(files / name, "worktree", "list").count("prunable") == 0


def test_a_worktree_that_is_a_project_is_told_what_is_wrong_and_not_to_look_at_a_config(
    d, project, files
):
    git(project, "worktree", "add", "-q", str(files / "g/w"))
    ok(d.dispatch("storage.create", scope="g/w", kind="project"))
    renamed(d)
    e = err(d.dispatch("storage.git", scope="g/w", args=("status",)), "GIT_FAILED")
    assert "a git worktree" in e.message and ".git/config" not in e.hint
    assert "git worktree repair" in e.hint
    git(project.parent / "q", "worktree", "repair")  # what the hint says, in the repository
    ok(d.dispatch("storage.git", scope="g/w", args=("status",)))


def test_a_worktree_outside_needs_no_path(d, project, tmp_path):
    git(project, "worktree", "add", "-q", str(tmp_path / "out"))
    _, (said,) = renamed(d)
    assert "1 git worktree of g/q" in said.message
    assert "toft storage git g/q -- worktree repair ," in said.hint
    assert str(tmp_path) not in str(said)  # a folder that is none of toft's: not in run history


def test_one_that_was_deleted_by_hand_is_not_named(d, project, elsewhere, tmp_path):
    shutil.rmtree(project / INSIDE)
    elsewhere.rename(tmp_path / "gone")
    assert renamed(d)[1] == ()


@pytest.mark.skipif(sys.platform != "win32", reason="a path on POSIX names no disk")
def test_one_on_a_disk_that_is_away_is_counted_and_not_looked_for(d, project, elsewhere):
    shutil.rmtree(project / INSIDE)
    (project / ".git/worktrees/out/gitdir").write_text("//away.invalid/x/out/.git\n")
    _, (said,) = renamed(d)
    assert "1 git worktree of g/q" in said.message and "1 outside it" in said.message


def test_back_where_it_was_nothing_is_wrong(d, project, elsewhere):
    trash_id = ok(d.dispatch("storage.trash", scope="g/p"))["trash_id"]
    assert warned(d.dispatch("storage.restore", trash_id=trash_id)) == ()
    assert git(elsewhere, "status", "--short") == ""


def test_one_that_finds_the_project_at_its_new_place_is_not_named(d, project):
    git(project, "worktree", "add", "-q", "-b", "fix-a", INSIDE)
    assert len(renamed(d)[1]) == 1
    # back at its first name, where the worktree still looks
    assert warned(d.dispatch("storage.rename", scope="g/q", new="p")) == ()


@pytest.mark.parametrize(
    "held", ["", "\0", "//nowhere.invalid/share/x/.git\n", "../../../../..", "/"]
)
def test_whatever_git_wrote_the_project_is_renamed(d, project, elsewhere, held):
    for file in (project / ".git/worktrees").glob("*/gitdir"):
        file.write_text(held, encoding="utf-8")
    renamed(d)
    assert (project.parent / "q/pyproject.toml").is_file()


def test_a_project_without_worktrees_or_without_git_has_no_line(d, project):
    assert renamed(d)[1] == ()
    ok(d.dispatch("storage.rename", scope="g/q", new="p"))
    remove_git(project)
    assert renamed(d)[1] == ()
