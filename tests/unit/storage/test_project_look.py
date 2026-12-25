"""What the console's Projects screen reads (ticket 50): the level's projects (`storage.
projects`), where git stands in each (`storage.projects_git`), one project (`storage.
project_look`) and one folder of its files (`storage.project_files`). Each only reads: no
network, no run, and nothing written, `.git/index` included."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import looking, projects

from .conftest import err, ok
from .test_project_lifecycle import LOCK, synced
from .test_project_uv import OUTDATED, FakeUv

TASKS = {"load": "python -m p --all"}
WHO = ("-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c", "core.autocrlf=false",
       "-c", "commit.gpgsign=false")  # fmt: skip


@pytest.fixture
def home(made, create, uv) -> Path:
    """TOFT_HOME with tenant acme, its project `p`, an experiment `work/fx`, and folder `f`."""

    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="p", kind="project", project={"tasks": TASKS}))
            fx = {"kind": "experiment", "python": "3.13"}
            ok(d.dispatch("storage.create", scope="work/fx", kind="project", project=fx,
                          purpose="Which model fits?", classification="internal"))  # fmt: skip
            ok(d.dispatch("storage.create", scope="f"))

    return made.copy("acme-two-projects", make)


@pytest.fixture
def project(home) -> Path:
    return home / "tenants/acme/files/p"


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened


def git(root: Path, *args: str, fails: bool = False) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *WHO, *args], capture_output=True, text=True, encoding="utf-8"
    )
    assert fails or done.returncode == 0, done.stderr
    return done.stdout.strip()


def put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def look(d: Dispatcher, scope: str = "p", **params: Any):
    result = d.read("storage.project_look", scope=scope, **params)
    return ok(result), {w.code: w for w in result.warnings}


# -- the list ------------------------------------------------------------------------------------


def test_the_list_says_what_each_project_is_and_how_its_last_lint_and_test_ended(d, project, fake):
    fake.exits["sync"] = 1
    err(d.dispatch("storage.lint", scope="p"), "SYNC_FAILED")  # it never ran, so it has no result
    fake.exits = {"run": 1}
    err(d.dispatch("storage.test", scope="p"), "TASK_FAILED")
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert (p["scope"], p["kind"], p["purpose"], p["python"]) == ("p", "library", None, "3.12")
    assert p["last"]["lint"] is None and p["last"]["test"]["passed"] is False
    assert (fx["scope"], fx["kind"], fx["python"]) == ("work/fx", "experiment", "3.13")
    assert (fx["purpose"], fx["classification"]) == ("Which model fits?", "internal")
    assert fx["last"] == {"lint": None, "test": None}
    assert p["missing"] == fx["missing"] == [] and p["problem"] is None
    assert len(p["id"]) == 26


def test_the_list_says_which_parts_of_the_template_a_project_lacks_and_why_one_cant_be_read(
    d, project, home
):
    (project / "AGENTS.md").unlink()
    put(home / "tenants/acme/files/work/fx/pyproject.toml", "[tool")
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert p["missing"] == ["agent files"]
    assert fx["kind"] is None and fx["problem"]["code"] == "BAD_PROJECT" and fx["problem"]["hint"]


def test_the_list_says_that_a_projects_folder_is_gone_and_shows_the_others(d, project):
    project.rename(project.with_name("elsewhere"))
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert p["problem"]["code"] == "SCOPE_FOLDER_MISSING" and fx["problem"] is None


UTF16 = b"\xff\xfe" + "xé\n".encode("utf-16-le")  # what `>` writes in Windows PowerShell 5


@pytest.mark.parametrize(
    ("name", "why"),
    [("pyproject.toml", "UTF-8"), (".python-version", "UTF-8"), (".gitignore", None),
     (".venv/pyvenv.cfg", None), ("README.md", None), ("uv.lock", None)],
)  # fmt: skip
def test_a_file_that_is_no_utf8_is_said_of_its_project_alone(d, project, name, why):
    path = project / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(UTF16)
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert fx["problem"] is None and fx["kind"] == "experiment"
    report, warnings = look(d)
    assert (p["problem"] is None) == (why is None)
    if why is not None:
        assert name in p["problem"]["message"] and why in p["problem"]["message"]
        assert "PowerShell" in p["problem"]["hint"]
        assert name in warnings["BAD_PROJECT"].message
    if name == "uv.lock":
        assert "uv.lock is not UTF-8" in warnings["BAD_PROJECT"].message
        assert report["packages"] is None and "NOT_LOCKED" not in warnings


@pytest.mark.parametrize("name", ["pyproject.toml", ".python-version", ".gitignore", "README.md"])
def test_a_folder_where_a_file_belongs_is_said_of_its_project_alone(d, project, name):
    (project / name).unlink()
    (project / name).mkdir()
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert fx["problem"] is None and p["scope"] == "p"
    report, warnings = look(d)
    assert report["git"] is not None
    if name in ("pyproject.toml", ".python-version"):
        assert name in p["problem"]["message"] and name in warnings["BAD_PROJECT"].message


def test_a_folder_that_toft_may_not_read_is_said_of_its_project_alone(d, monkeypatch):
    real = looking.template_gaps

    def refuses(tenant, row, *port):
        if row.name == "p":
            raise PermissionError(13, "Access is denied", "D:/somewhere/else")
        return real(tenant, row, *port)

    monkeypatch.setattr(looking, "template_gaps", refuses)
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert p["problem"]["code"] == "FOLDER_UNREADABLE" and "somewhere" not in str(p["problem"])
    assert fx["problem"] is None and look(d)[1]["FOLDER_UNREADABLE"]


def test_a_venvs_python_shows_though_its_config_is_in_the_computers_own_code_page(d, project):
    config = "home = D:\\Người\nversion = 3.12.1\n".encode("cp1258", "replace")
    (project / ".venv").mkdir()
    (project / ".venv/pyvenv.cfg").write_bytes(config)
    report, warnings = look(d)
    assert report["python"] == {"pinned": "3.12", "venv": "3.12.1"}
    assert set(warnings) == {"NOT_LOCKED"}


def test_a_brief_list_reads_no_file_of_a_project(d, project, fake, monkeypatch):
    fake.exits = {"run": 1}
    err(d.dispatch("storage.test", scope="p"), "TASK_FAILED")
    monkeypatch.setattr(looking.scopes, "scoped", lambda *a, **k: pytest.fail("it read a file"))
    p, fx = ok(d.read("storage.projects", brief=True))["projects"]
    assert p["last"]["test"]["passed"] is False and fx["last"]["test"] is None


def test_the_list_asks_no_git_and_git_is_asked_for_beside_it(d, project, monkeypatch):
    put(project / "new.py")
    (project / "README.md").unlink()
    states = {one["scope"]: one for one in ok(d.read("storage.projects_git"))["projects"]}
    branch = git(project, "branch", "--show-current")
    assert (states["p"]["branch"], states["p"]["changed"]) == (branch, 2)
    assert states["work/fx"]["changed"] == 0 and states["work/fx"]["problem"] is None
    monkeypatch.setattr(looking, "git_command", lambda: pytest.fail("the list asked git"))
    ok(d.read("storage.projects"))


def test_a_level_without_projects_has_none(home):
    with Dispatcher(TenantContext.at(home, "personal"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert ok(d.read("storage.projects")) == {"projects": []}
        assert ok(d.read("storage.projects_git")) == {"projects": []}


# -- one project ---------------------------------------------------------------------------------


def test_a_look_shows_what_status_shows_but_asks_no_network(d, project, monkeypatch):
    synced(project)
    monkeypatch.setattr(projects, "spawn", lambda *a, **k: pytest.fail("a look started uv"))
    shown, warned = look(d)
    assert shown["python"] == {"pinned": "3.12", "venv": "3.12.4"}
    assert shown["packages"] == [{"name": "six", "version": "1.16.0"}]
    assert shown["last"] == {"lint": None, "test": None} and shown["outdated"] is None
    assert shown["kind"] == "library" and shown["port"] in projects.DEBUG_PORTS
    assert {t["name"] for t in shown["tasks"]} == {"load", "lint", "format", "test"}
    assert shown["readme"]["name"] == "README.md" and shown["readme"]["text"].startswith("# ")
    assert not warned


def test_git_says_the_branch_what_changed_and_the_last_commit(d, project):
    put(project / "dữ liệu.txt")
    put(project / "a b.py")
    (project / "README.md").unlink()
    git(project, "add", "a b.py")
    state = look(d)[0]["git"]
    assert state["branch"] == git(project, "branch", "--show-current")
    assert {c["path"]: c["what"] for c in state["changes"]} == {
        "README.md": "deleted", "a b.py": "new", "dữ liệu.txt": "new",
    }  # fmt: skip
    assert state["changed"] == 3 and state["doing"] is None
    assert state["last"]["subject"] == projects.FIRST_COMMIT and state["last"]["at"]
    assert git(project, "rev-parse", "HEAD").startswith(state["last"]["id"])


def test_a_renamed_file_is_one_change_under_its_new_name(d, project):
    git(project, "mv", "README.md", "READ ME.md")
    put(project / "z.py")
    assert look(d)[0]["git"]["changes"] == [
        {"path": "READ ME.md", "what": "renamed"},
        {"path": "z.py", "what": "new"},
    ]


def test_a_merge_that_waits_says_so_and_names_what_conflicts(d, project):
    first = git(project, "branch", "--show-current")
    for branch in ("other", first):
        git(project, "checkout", "-q", *(["-b"] if branch == "other" else []), branch)
        put(project / "README.md", f"# {branch}\n")
        git(project, "commit", "-q", "-am", branch)
    git(project, "merge", "other", fails=True)
    state = look(d)[0]["git"]
    assert state["doing"] == "merge" and state["branch"] == first
    assert state["changes"] == [{"path": "README.md", "what": "conflict"}]


def test_a_file_that_was_deleted_is_no_changed_one(d, project):
    (project / "README.md").unlink()
    put(project / "AGENTS.md", "other")
    git(project, "add", "AGENTS.md")
    (project / "AGENTS.md").unlink()  # staged as changed, and gone since
    assert look(d)[0]["git"]["changes"] == [
        {"path": "AGENTS.md", "what": "deleted"},
        {"path": "README.md", "what": "deleted"},
    ]


def test_a_repository_around_the_project_is_not_its_own(d, project):
    """git goes up from a folder whose `.git` is none, to whatever repository is above it."""
    files = project.parent
    git(files, "init", "-q", "-b", "of-the-files")
    (project / ".git").rename(project.with_name("was-git"))
    (project / ".git").mkdir()
    shown, warned = look(d)
    assert shown["git"] is None and shown["readme"]
    assert len(warned) == 2 and "NOT_LOCKED" in warned  # the other: why git was not asked
    assert "of-the-files" not in str(ok(d.read("storage.projects_git")))


def test_a_repository_without_a_commit_and_one_on_no_branch_are_told_apart(d, project):
    git(project, "checkout", "-q", "--detach")
    state = look(d)[0]["git"]
    assert state["branch"] is None and state["last"] is not None
    git(project, "checkout", "-q", "--orphan", "fresh")
    state = look(d)[0]["git"]
    assert (state["branch"], state["last"]) == ("fresh", None) and state["changed"] > 5


def test_without_git_and_without_a_repository_the_rest_still_shows(d, project, monkeypatch):
    (project / ".git").rename(project / "was-git")
    shown, warned = look(d)
    assert shown["git"] is None and "git" in warned["NOT_A_REPOSITORY"].hint
    assert shown["tasks"]
    monkeypatch.setattr(projects, "find_git", lambda: None)
    shown, warned = look(d)
    assert shown["git"] is None and warned["NOT_INSTALLED"].hint and shown["readme"]


def with_submodule(project: Path) -> Path:
    """A repository of its own in the project, which the project's git holds as a submodule."""
    own = project / "vendor/kit"
    put(own / "a.txt")
    git(own, "init", "-q")
    git(own, "add", "--all")
    git(own, "commit", "-q", "-m", "x")
    git(project, "add", "--all")
    git(project, "commit", "-q", "-m", "x")
    return own


def test_a_changed_file_in_a_submodule_is_a_change(d, project):
    own = with_submodule(project)
    states = lambda: {s["scope"]: s for s in ok(d.read("storage.projects_git"))["projects"]}  # noqa: E731
    assert (states()["p"]["changed"], states()["p"]["unseen"]) == (0, None)
    put(own / "a.txt", "b\n")
    assert states()["p"]["changed"] == 1
    assert look(d)[0]["git"]["changes"] == [{"path": "vendor/kit", "what": "changed"}]


def test_a_submodule_whose_config_runs_a_command_is_not_looked_into_and_that_is_said(
    d, project, tmp_path
):
    own, ran = with_submodule(project), tmp_path / "ran"
    git(own, "config", "--local", "core.fsmonitor", f"touch '{ran.as_posix()}' #")
    put(own / "a.txt", "b\n")
    p = {s["scope"]: s for s in ok(d.read("storage.projects_git"))["projects"]}["p"]
    assert p["changed"] == 0 and p["problem"] is None
    assert p["unseen"]["code"] == "GIT_CONFIG_RUNS_COMMAND"
    assert "vendor/kit" in p["unseen"]["message"]
    report, warnings = look(d)
    assert report["git"]["changed"] == 0 and "vendor/kit" in warnings[p["unseen"]["code"]].message
    assert not ran.exists()


def test_a_project_without_a_submodule_starts_no_git_more(d, project, monkeypatch):
    asked = []
    real = looking.refuse_config_commands

    def refuse(*args: Any, submodules: bool = True) -> None:
        asked.append(submodules)
        real(*args, submodules=submodules)

    monkeypatch.setattr(looking, "refuse_config_commands", refuse)
    look(d)
    assert asked == [False]


def test_a_look_runs_nothing_a_projects_git_config_names(d, project, tmp_path):
    marker = tmp_path / "ran"
    git(project, "config", "--local", "core.fsmonitor", f"touch '{marker.as_posix()}' #")
    shown, warned = look(d)
    assert shown["git"] is None and "GIT_CONFIG_RUNS_COMMAND" in warned and not marker.exists()


def test_a_broken_pyproject_is_said_once_with_its_fix_and_the_rest_shows(d, project):
    put(project / "pyproject.toml", "[tool.toft")
    result = d.read("storage.project_look", scope="p")
    shown = ok(result)
    (bad,) = [w for w in result.warnings if w.code == "BAD_PROJECT"]
    assert bad.hint
    assert shown["tasks"] is None and shown["secrets"] is None and shown["missing"] is None
    assert shown["git"]["changed"] == 1 and shown["readme"]


def test_a_look_names_the_secrets_a_project_asks_for_and_whether_each_is_approved(d, project):
    with (project / "pyproject.toml").open("a", encoding="utf-8", newline="\n") as file:
        file.write('[tool.toft.secrets]\nAPP = "app-dev"\nDWH = "dwh"\n')
    text = (project / "pyproject.toml").read_text("utf-8")
    put(project / "pyproject.toml", text.replace('DWH = "dwh"\n', ""))
    ok(d.dispatch("storage.approve_secrets", scope="p", confirm=True))
    put(project / "pyproject.toml", text)
    assert look(d)[0]["secrets"] == [
        {"name": "APP", "profile": "app-dev", "approved": True},
        {"name": "DWH", "profile": "dwh", "approved": False},
    ]


def test_a_look_writes_nothing_though_git_would_refresh_its_index(d, project, home):
    index = project / ".git/index"
    os.utime(project / "README.md", (1, 1))  # its content is the same: git looks, and notes it
    before = index.read_bytes()
    temp = {p.name for p in (home / "tenants/acme/temp").rglob("*")}
    look(d)
    ok(d.read("storage.projects_git"))
    assert index.read_bytes() == before
    assert {p.name for p in (home / "tenants/acme/temp").rglob("*")} == temp


def test_a_long_readme_is_cut_and_says_so(d, project, monkeypatch):
    monkeypatch.setattr(looking, "README_MAX", 10)
    put(project / "README.md", "# é" + "x" * 20)
    readme = look(d)[0]["readme"]
    assert readme["more"] is True and readme["text"] == "# éxxxxxx"
    (project / "README.md").unlink()
    assert look(d)[0]["readme"] is None


def test_a_readme_that_leads_out_of_the_project_is_not_read(d, project, tmp_path):
    outside = put(tmp_path / "secret.md", "zq-marker")
    (project / "README.md").unlink()
    try:
        (project / "README.md").symlink_to(outside)
    except OSError:
        pytest.skip("this system makes no file symlinks")
    shown, warned = look(d)
    assert shown["readme"] is None and "zq-marker" not in str((shown, warned))


def test_a_scope_that_is_no_project_is_refused(d):
    for operation in ("project_look", "project_files"):
        err(d.read(f"storage.{operation}", scope="f"), "NOT_A_PROJECT")
        err(d.read(f"storage.{operation}", scope="none"), "SCOPE_NOT_FOUND")


# -- its files ------------------------------------------------------------------------------------


def names(report: dict[str, Any]) -> list[str]:
    return [e["name"] + ("/" if e["kind"] == "folder" else "") for e in report["entries"]]


def test_a_folder_lists_what_git_would_keep_folders_first(d, project):
    put(project / "big/one.csv")
    put(project / ".venv/pyvenv.cfg")
    put(project / "src/p/__pycache__/a.pyc")
    put(project / "dữ liệu.txt")
    put(project / "ignored.log")
    put(project / ".gitignore", "*.log\nbig/\n.venv/\n")
    top = ok(d.read("storage.project_files", scope="p"))
    shown = names(top)
    assert (
        "src/" in shown
        and "dữ liệu.txt" in shown
        and shown.index("src/") < shown.index("README.md")
    )
    assert not {".git/", ".venv/", "big/", "ignored.log"} & set(shown)
    assert top["left_out"] and top["more"] is False and top["total"] == len(shown)
    assert names(ok(d.read("storage.project_files", scope="p", dir="src/p"))) == [
        "__init__.py",
        "py.typed",
    ]


def test_a_file_git_keeps_though_it_ignores_its_name_is_listed(d, project):
    put(project / ".gitignore", "*.log\n")
    put(project / "kept.log")
    git(project, "add", "-f", "kept.log")
    assert "kept.log" in names(ok(d.read("storage.project_files", scope="p")))


def test_without_git_the_files_show_and_a_warning_says_that_ignored_ones_may(
    d, project, monkeypatch
):
    put(project / "ignored.log")
    put(project / ".gitignore", "*.log\n")
    monkeypatch.setattr(projects, "find_git", lambda: None)
    result = d.read("storage.project_files", scope="p")
    assert "ignored.log" in names(ok(result)) and ".git/" not in names(ok(result))
    assert result.warnings[0].code == "NOT_INSTALLED"


def test_where_git_cant_say_what_is_ignored_the_files_show_and_a_warning_says_so(d, project):
    (project / ".git/index").write_bytes(b"no index")
    result = d.read("storage.project_files", scope="p")
    assert "README.md" in names(ok(result))
    assert [w.code for w in result.warnings] == ["GIT_FAILED"]


def test_a_long_folder_shows_its_first_and_how_many_there_are(d, project):
    for n in range(12):
        put(project / f"many/{n:02}.txt")
    listed = ok(d.read("storage.project_files", scope="p", dir="many", limit=10))
    assert (len(listed["entries"]), listed["total"], listed["more"]) == (10, 12, True)
    err(d.read("storage.project_files", scope="p", limit=0), "INVALID_PARAMS")


def test_a_place_outside_the_project_is_refused_and_a_link_is_listed_but_not_followed(
    d, project, tmp_path
):
    for outside in ("..", "../f", "C:/", ".git", "src/../.venv"):
        assert not d.read("storage.project_files", scope="p", dir=outside).ok
    target = tmp_path / "secret"
    put(target / "zq-marker.txt")
    link = project / "away"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True,
                       capture_output=True)  # fmt: skip
    else:
        link.symlink_to(target, target_is_directory=True)
    listed = ok(d.read("storage.project_files", scope="p"))
    (away,) = [e for e in listed["entries"] if e["name"] == "away"]
    assert away["kind"] == "link"
    result = d.read("storage.project_files", scope="p", dir="away")
    assert not result.ok and "zq-marker" not in str(result.errors)


def test_the_lock_is_read_as_status_reads_it(d, project):
    assert look(d)[0]["packages"] is None  # with NOT_LOCKED, and how to lock
    put(project / "uv.lock", LOCK)
    assert look(d)[0]["packages"] == [{"name": "six", "version": "1.16.0"}]


# -- which packages are outdated -------------------------------------------------------------------


@pytest.fixture
def fake(monkeypatch) -> FakeUv:
    recorder = FakeUv()
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


def test_a_look_says_which_packages_were_outdated_when_it_was_last_asked(d, project, fake):
    synced(project)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    assert look(d)[0]["outdated"] is None
    asked = d.dispatch("storage.outdated", scope="p")
    then = look(d)[0]["outdated"]
    assert then["packages"] == [{"name": "six", "installed": "1.16.0", "newest": "1.17.0"}]
    assert then["run_id"] == asked.run_id and then["asked_at"]
    assert ok(d.read("storage.projects"))["projects"][0]["outdated"]["packages"]


def test_a_package_that_was_upgraded_since_is_no_longer_outdated(d, project, fake):
    synced(project)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    ok(d.dispatch("storage.project_status", scope="p"))  # it asks the index too
    put(project / "uv.lock", LOCK.replace("1.16.0", "1.17.0"))
    then = look(d)[0]["outdated"]
    assert then["packages"] == [] and then["asked_at"]


def test_one_that_failed_keeps_what_was_known(d, project, fake):
    synced(project)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    ok(d.dispatch("storage.outdated", scope="p"))
    fake.exits["pip list"] = 2
    assert not d.dispatch("storage.outdated", scope="p").ok
    assert len(look(d)[0]["outdated"]["packages"]) == 1


def test_in_an_archived_tenant_it_is_asked_for_and_not_kept(home, project, fake):
    synced(project)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    closed = dataclasses.replace(TenantContext.at(home, "acme"), archived=True)
    with Dispatcher(closed, {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert ok(d.dispatch("storage.outdated", scope="p"))["packages"]
        assert look(d)[0]["outdated"] is None


# -- a place for a new one -------------------------------------------------------------------------


def test_the_place_of_a_new_project_says_what_is_there_already(d, project):
    place = lambda name: d.read("storage.project_place", scope=name)  # noqa: E731
    nothing = {"there": False, "holds": 0, "git": False}
    assert ok(place("fy")) == {"scope": "fy", **nothing}
    mine = project.with_name("mine")
    put(mine / "a.txt")
    put(mine / "b/c.txt")
    assert ok(place("mine")) == {"scope": "mine", "there": True, "holds": 2, "git": False}
    git(mine, "init", "-q")
    assert ok(place("mine"))["git"] is True
    assert sorted(p.name for p in mine.iterdir()) == [".git", "a.txt", "b"]  # and nothing is made
    ok(d.dispatch("storage.create", scope="mine", kind="project"))  # it takes the folder over
    assert (mine / "a.txt").read_text() == "x" and (mine / "pyproject.toml").exists()
    assert git(mine, "log", fails=True) == ""  # with no commit in the owner's repository


@pytest.mark.parametrize(
    ("name", "code"),
    [("p", "SCOPE_EXISTS"), ("p/in", "SCOPE_NESTED"), ("..", "INVALID_NAME")],
)
def test_a_name_that_no_new_project_can_have_is_refused_as_create_refuses_it(d, name, code):
    said = err(d.read("storage.project_place", scope=name), code)
    assert said.hint == err(d.dispatch("storage.create", scope=name, kind="project"), code).hint


def test_the_place_in_a_level_without_a_scope_is_free(home):
    with Dispatcher(TenantContext.at(home, "personal"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        assert ok(d.read("storage.project_place", scope="fx"))["there"] is False
