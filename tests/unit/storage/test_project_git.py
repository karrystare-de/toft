"""`storage.git` and a project's own `.git/config`: git runs no command that config names.
A project copied in can bring a `.git/config` whose keys run commands (`diff.external`, a
filter, `core.sshCommand`, ...); toft lists that config first (reading it runs nothing) and
refuses with GIT_CONFIG_RUNS_COMMAND. The owner's own global config stays trusted. Git is
real here; each case sets a command that would leave a marker file."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import halfway, projects
from toft.testing import act_as_looked_up

from .conftest import err, ok, remove_git


@pytest.fixture
def project(d, files, monkeypatch, tmp_path) -> Path:
    """Project `p`, with a file changed since its first commit."""
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    ok(d.dispatch("storage.create", scope="p", kind="project"))
    root = files / "p"
    (root / "README.md").write_text("changed\n", encoding="utf-8")
    return root


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def run_marker(marker: Path) -> str:
    """A shell command that leaves `marker`; what follows it is a comment."""
    return f"touch '{marker.as_posix()}' #"


# key, value (`{run}`: the marker command), what to run, and the remote (`{bare}`: a local
# repository): each would run the command
SSH = "ssh://example.invalid/x"
CASES = [
    ("diff.external", "{run}", ("diff",)),
    ("diff.x.textconv", "{run}", ("log", "-p")),
    ("diff.x.command", "{run}", ("diff",)),
    ("filter.x.clean", "{run}", ("diff",)),
    ("filter.x.smudge", "{run}", ("checkout", "--", "README.md")),
    ("filter.x.process", "{run}", ("diff",)),
    ("merge.x.driver", "{run}", ("merge", "main")),
    ("remote.origin.uploadpack", "{run}", ("fetch", "origin"), "{bare}"),
    ("remote.origin.receivepack", "{run}", ("push", "origin", "HEAD:x"), "{bare}"),
    ("core.sshCommand", "{run}", ("fetch", "origin")),
    ("core.pager", "{run}", ("log",)),
    ("core.editor", "{run}", ("commit",)),
    ("core.askPass", "{run}", ("fetch", "origin")),
    ("core.fsmonitor", "{run}", ("status",)),
    ("core.hooksPath", "hooks", ("commit", "-m", "x")),
    ("core.gitProxy", "{run}", ("fetch", "origin"), "git://example.invalid/x"),
    ("credential.helper", "!{run}", ("fetch", "origin")),
    ("credential.https://tok3n@example.invalid.helper", "!{run}", ("fetch", "origin")),
    ("gpg.program", "{run}", ("commit", "-S", "-m", "x")),
    ("gpg.ssh.program", "{run}", ("commit", "-S", "-m", "x")),
    ("sequence.editor", "{run}", ("rebase", "-i", "HEAD")),
    ("alias.hi", "!{run}", ("hi",)),
    ("pager.log", "{run}", ("log",)),
    ("difftool.x.cmd", "{run}", ("difftool",)),
    ("protocol.ext.allow", "always", ("fetch", "origin")),
    ("submodule.lib.update", "!{run}", ("submodule", "update")),
    ("trailer.x.cmd", "{run}", ("commit", "--trailer", "x=y", "-m", "x")),
    ("tar.x.command", "{run}", ("archive", "--format=x", "HEAD")),
    ("gc.recentObjectsHook", "{run}", ("gc",)),
    ("gpg.ssh.defaultKeyCommand", "{run}", ("commit", "-S", "-m", "x")),
    ("mergetool.x.path", "{run}", ("mergetool",)),
    ("hook.x.command", "{run}", ("commit", "-m", "x")),
    ("lfs.extension.x.clean", "{run}", ("add", ".")),
]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_a_repo_config_key_that_runs_a_command_is_refused(d, project, tmp_path, case):
    key, value, args, remote = (*case, SSH)[:4]
    marker = tmp_path / "ran"
    bare = tmp_path / "bare"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    (project / ".gitattributes").write_text("* filter=x diff=x merge=x\n", encoding="utf-8")
    git(project, "remote", "add", "origin", remote.format(bare=bare.as_posix()))
    git(project, "config", "--local", key, value.format(run=run_marker(marker)))
    e = err(d.dispatch("storage.git", scope="p", args=args), "GIT_CONFIG_RUNS_COMMAND")
    shown = key.replace("tok3n@", "")  # a URL's login is never repeated
    assert shown.lower() in e.message.lower() and "tok3n" not in e.message + e.hint
    assert "git config --local --unset" in e.hint and "toft storage show p" in e.hint
    assert not marker.exists()


def test_a_key_an_include_brings_in_is_refused_and_an_include_outside_too(d, project, tmp_path):
    marker = tmp_path / "ran"
    inside = project / ".git/more.cfg"
    inside.write_text(f'[filter "x"]\n\tclean = {run_marker(marker)}\n', encoding="utf-8")
    git(project, "config", "--local", "include.path", "more.cfg")
    e = err(d.dispatch("storage.git", scope="p", args=("diff",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "filter.x.clean" in e.message
    inside.write_text("[user]\n\tname = me\n", encoding="utf-8")  # now harmless
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    outside = tmp_path / "outside.cfg"
    outside.write_text("[user]\n\tname = me\n", encoding="utf-8")
    git(project, "config", "--local", "--add", "include.path", outside.as_posix())
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "include.path" in e.message
    git(project, "config", "--local", "--unset-all", "include.path")
    git(
        project,
        "config",
        "--local",
        f"includeIf.gitdir:{project.as_posix()}/.path",
        outside.as_posix(),
    )
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "includeif" in e.message.lower()


def test_a_worktrees_own_config_is_read_too(d, project, tmp_path):
    """`.git/config.worktree`: git reads it once `extensions.worktreeConfig` says so."""
    marker = tmp_path / "ran"
    git(project, "config", "--local", "extensions.worktreeConfig", "true")
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    (project / ".git/config.worktree").write_text(
        f'[filter "x"]\n\tclean = {run_marker(marker)}\n', encoding="utf-8"
    )
    (project / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "filter.x.clean" in e.message and ".git/config.worktree" in e.hint
    assert not marker.exists()


def add_submodule(project: Path, tmp_path: Path, name: str = "lib") -> Path:
    """A repository of its own in the project's folder `name`; its git folder."""
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "a.txt").write_text("a\n", encoding="utf-8")
    (kit / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    who = ("-c", "user.name=x", "-c", "user.email=x@example.invalid")
    git(kit, "init", "-q")
    git(kit, "add", "--all")
    git(kit, *who, "commit", "-q", "-m", "x")
    git(project, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add",
        kit.as_posix(), name)  # fmt: skip
    git(project, *who, "commit", "-q", "-m", "x")
    return project / ".git/modules" / name


@pytest.mark.parametrize("key", ["core.fsmonitor", "filter.x.clean"])
def test_a_submodules_own_config_runs_nothing(d, project, tmp_path, key):
    marker = tmp_path / "ran"
    folder = add_submodule(project, tmp_path)
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    git(project / "lib", "config", "--local", key, run_marker(marker))
    (project / "lib/a.txt").write_text("b\n", encoding="utf-8")
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "its submodule lib" in e.message and key.lower() in e.message.lower()
    assert "lib" in e.hint
    # one that no folder shows is there for a fetch all the same
    git(project, "submodule", "--quiet", "deinit", "--force", "lib")
    assert folder.is_dir()
    err(d.dispatch("storage.git", scope="p", args=("fetch",)), "GIT_CONFIG_RUNS_COMMAND")
    assert not marker.exists()


def test_a_submodule_inside_one_and_one_with_its_own_git_folder_are_read_too(d, project, tmp_path):
    marker = tmp_path / "ran"
    folder = add_submodule(project, tmp_path)
    inner = folder / "modules/deep/er"
    inner.parent.mkdir(parents=True)
    git(tmp_path, "init", "-q", "--bare", str(inner))
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    git(inner, "config", "core.sshCommand", run_marker(marker))
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "its submodule lib/deep/er" in e.message
    git(inner, "config", "--unset", "core.sshCommand")
    # an old one, or one added with `git add`, has its git folder in its own
    own = project / "vendor/kit"
    own.mkdir(parents=True)
    git(own, "init", "-q")
    git(own, "-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-q",
        "--allow-empty", "-m", "x")  # fmt: skip
    git(project, "add", "vendor/kit")
    git(own, "config", "core.fsmonitor", run_marker(marker))
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "GIT_CONFIG_RUNS_COMMAND")
    assert "its submodule vendor/kit" in e.message
    assert not marker.exists()


def test_harmless_keys_and_the_owners_global_config_are_fine(
    d, project, tmp_path, monkeypatch, capsys
):
    """The owner's own setup is trusted: their global config may set a pager or a helper."""
    git(project, "config", "--local", "core.fsmonitor", "false")
    git(project, "config", "--local", "user.name", "Owner")
    git(project, "config", "--local", "remote.origin.url", "ssh://example.invalid/x")
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git/config").write_text("[credential]\n\thelper = manager\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    ok(d.dispatch("storage.git", scope="p", args=("status", "--short")))
    assert "README.md" in capsys.readouterr().err


def test_diff_log_and_show_never_run_an_external_diff_or_textconv(d, project, monkeypatch):
    calls = []
    monkeypatch.setattr(projects, "spawn", lambda argv, **kw: calls.append(argv) or 0)
    for command in ("diff", "log", "show"):
        ok(d.dispatch("storage.git", scope="p", args=(command, "--stat")))
        words = calls[-1][calls[-1].index(command) :]
        assert words == [command, "--no-ext-diff", "--no-textconv", "--stat"]
    ok(d.dispatch("storage.git", scope="p", args=("status",)))
    assert calls[-1][-1] == "status"


def test_git_never_climbs_out_of_the_project_to_a_repo_above(monkeypatch, tmp_path, create):
    """A project with no .git of its own, in a home inside someone's repository: git stops
    at the project, and never reads or changes the repository above."""
    outer = tmp_path / "outer"
    outer.mkdir()
    git(outer, "init", "-q")
    who = ("-c", "user.name=x", "-c", "user.email=x@example.invalid")
    git(outer, *who, "commit", "-q", "--allow-empty", "-m", "outer commit")
    inner_home = outer / "home"
    monkeypatch.setenv("TOFT_HOME", str(inner_home))
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    create("acme")
    with Dispatcher(TenantContext.at(inner_home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        ok(d.dispatch("storage.create", scope="p", kind="project"))
        remove_git(inner_home / "tenants/acme/files/p")
        e = err(d.dispatch("storage.git", scope="p", args=("log",)), "GIT_FAILED")
    assert "log" in e.message  # not a repository: the outer one is never reached


# -- the locks of a git that was ended -------------------------------------------------------


@pytest.fixture
def ended_git(monkeypatch):
    """`storage.git` runs what the test gives in git's place, and that is ended part way."""

    def ends(does) -> None:
        def spawn(argv, **kwargs) -> int:
            does()
            raise KeyboardInterrupt

        monkeypatch.setattr(projects, "spawn", spawn)
        monkeypatch.setattr(halfway, "PASSING_S", 0.0)

    return ends


def test_a_git_that_is_ended_leaves_no_lock_of_its_own(d, project, ended_git, capsys):
    """Every later git would fail on it. One that was there before is another git's."""
    folder = project / ".git"
    (folder / "config.lock").touch()
    held = folder / "refs/remotes/origin/main.lock"
    held.parent.mkdir(parents=True)

    def makes() -> None:
        (folder / "index.lock").touch()
        held.touch()

    ended_git(makes)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.git", scope="p", args=("add", "."))
    assert sorted(p.name for p in folder.rglob("*.lock")) == ["config.lock"]
    said = capsys.readouterr().err
    assert ".git/index.lock" in said and "refs/remotes/origin/main.lock" in said


def test_a_lock_that_the_ended_git_never_takes_is_another_gits(d, project, ended_git):
    lock = project / ".git/index.lock"
    ended_git(lock.touch)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.git", scope="p", args=("fetch", "origin"))
    assert lock.is_file()


def test_a_lock_that_another_git_soon_lets_go_of_is_waited_for(d, project, ended_git, monkeypatch):
    lock = project / ".git/index.lock"
    looks = []

    def slept(seconds: float) -> None:
        looks.append(seconds)
        lock.unlink()

    ended_git(lock.touch)
    monkeypatch.setattr(halfway, "PASSING_S", 60.0)
    # its clock alone: whatever else sleeps in this process sleeps on
    clock = SimpleNamespace(monotonic=time.monotonic, sleep=slept)
    monkeypatch.setattr(halfway, "time", clock)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.git", scope="p", args=("add", "."))
    assert len(looks) == 1


@pytest.mark.parametrize("command", ["add", "fetch"])
def test_the_lock_of_gits_own_maintenance_is_not_the_ended_gits(d, project, ended_git, command):
    """A commit starts one that goes on by itself, and holds up no other git. On Windows a fetch
    waits for the one it starts, which then ended with it."""
    lock = project / ".git/objects/maintenance.lock"
    ended_git(lock.touch)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.git", scope="p", args=(command,))
    assert lock.is_file() is not (command == "fetch" and sys.platform == "win32")


def test_a_git_that_fails_while_its_maintenance_runs_blames_no_lock(d, project):
    (project / ".git/objects/maintenance.lock").touch()
    e = err(d.dispatch("storage.git", scope="p", args=("add", "none-such")), "GIT_FAILED")
    assert "lock" not in e.message and "delete" not in e.hint


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file can be deleted")
def test_a_lock_another_git_has_open_stays_and_is_said(d, project, ended_git, capsys):
    lock = project / ".git/index.lock"
    held = []
    ended_git(lambda: held.append(lock.open("wb")))
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.git", scope="p", args=("add", "."))
    held[0].close()
    assert lock.is_file() and "delete it by hand" in capsys.readouterr().err


def test_a_git_that_fails_on_a_lock_says_which_file_and_what_to_do(d, project):
    (project / ".git/index.lock").touch()
    e = err(d.dispatch("storage.git", scope="p", args=("add", ".")), "GIT_FAILED")
    assert ".git/index.lock was there already" in e.message
    assert "delete it" in e.hint and (project / ".git/index.lock").is_file()
    (project / ".git/index.lock").unlink()
    e = err(d.dispatch("storage.git", scope="p", args=("checkout", "no-such")), "GIT_FAILED")
    assert "fix what it says" in e.hint and "lock" not in e.message


@pytest.mark.parametrize(
    ("args", "goes_on"),
    [(("add", "."), False), (("fetch", "origin"), False), (("checkout", "main"), True),
     (("commit", "-m", "x"), True)],
)  # fmt: skip
def test_a_git_that_changes_the_files_goes_on_to_its_end(d, project, monkeypatch, args, goes_on):
    said = []

    def spawn(argv, *, waits_for, **kwargs) -> int:
        said.append(waits_for.keywords["keeps"])
        return 0

    monkeypatch.setattr(projects, "spawn", spawn)
    ok(d.dispatch("storage.git", scope="p", args=args))
    assert [why is not None for why in said] == [goes_on]


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_an_include_that_goes_as_toft_looks_is_still_one_of_the_project(
    tmp_path, monkeypatch, after
):
    """git writes its config by a rename; an include from outside is still refused."""
    git_folder = tmp_path / "p/.git"
    git_folder.mkdir(parents=True)
    more = git_folder / "more.cfg"
    more.write_text("[user]\n\tname = me\n", encoding="utf-8")
    act_as_looked_up(monkeypatch, more, lambda: more.rename(tmp_path / "gone.cfg"), after=after)
    assert not projects.runs_command("include.path", "more.cfg", tmp_path / "p", git_folder)
    assert not more.exists()
    assert projects.runs_command("include.path", "../../gone.cfg", tmp_path / "p", git_folder)


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_submodule_that_goes_as_toft_looks_is_listed_once(tmp_path, monkeypatch, after):
    top = tmp_path / "p/.git"
    kept = top / "modules/lib"
    kept.mkdir(parents=True)
    (kept / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (tmp_path / "p/lib").mkdir()
    (tmp_path / "p/lib/.git").write_text("gitdir: ../.git/modules/lib\n", encoding="utf-8")
    index = {tmp_path / "p": "160000 " + "0" * 40 + " 0\tlib\0"}
    monkeypatch.setattr(projects, "git_output", lambda _git, at, *_: index.get(at))
    act_as_looked_up(monkeypatch, kept, lambda: kept.rename(tmp_path / "gone"), after=after)
    listed = list(projects._submodules("git", {}, tmp_path / "p", top))
    assert [name for name, _ in listed] == ["lib"] and not kept.exists()
