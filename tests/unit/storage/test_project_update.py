"""storage.project_update: an existing project gets the template's parts it lacks (the build
setting, the dev group, the ruff and pytest settings, the default tasks, tests/, .vscode/ and
the agent files), never a line it has changed, and nothing committed; `--dry-run` lists them.
storage.doctor lists the projects that lack parts, and notes a missing `code` command.

The project here is a new one made old: its pyproject.toml rewritten as one from before the
template, its tests, VS Code files and agent files removed, and that committed."""

from __future__ import annotations

import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import lifecycle, projects, template

from .conftest import err, ok
from .test_project_lifecycle import uv  # noqa: F401  (the stand-in uv, a fixture)
from .test_project_runs import Recorder, add_runtime_row

OLD = """\
[project]
name = "p"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["polars>=1"]

[tool.toft]
kind = "library"

[tool.toft.tasks]
load = "python -m p"   # the owner's own
"""
REMOVED = ("tests", ".vscode", "AGENTS.md", "CLAUDE.md")
VSCODE = [".vscode/extensions.json", ".vscode/launch.json", ".vscode/settings.json",
          ".vscode/tasks.json"]  # fmt: skip
PYPROJECT_PARTS = ["dev group", "build setting", "ruff settings", "pytest settings",
                   "default tasks"]  # fmt: skip


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit_all(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "old")


def make_old(root: Path, pyproject: str = OLD, ignore: str | None = None) -> None:
    import shutil

    (root / "pyproject.toml").write_bytes(pyproject.encode())
    for name in REMOVED:
        path = root / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    gitignore = root / ".gitignore"
    text = gitignore.read_text("utf-8")
    if ignore is None:  # the old template's: no line for tasks.json
        text = "\n".join(ln for ln in text.splitlines() if "tasks.json" not in ln and
                         "names the tenant" not in ln) + "\n"  # fmt: skip
    gitignore.write_bytes(text.encode())
    commit_all(root)


@pytest.fixture
def home(made, create, uv) -> Path:  # noqa: F811
    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="p", kind="project"))
            ok(d.dispatch("storage.create", scope="f"))

    return made.copy("acme-p-update", make)


@pytest.fixture
def project(home) -> Path:
    root = home / "tenants/acme/files/p"
    make_old(root)
    return root


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def added(report) -> list[tuple[str, str]]:
    return [(a["part"], a["file"]) for a in report["added"]]


EXPECTED = [
    *((part, "pyproject.toml") for part in PYPROJECT_PARTS),
    ("tests", "tests/conftest.py"),
    ("tests", "tests/test_p.py"),
    *(("VS Code", rel) for rel in VSCODE),
    ("agent files", "AGENTS.md"),
    ("agent files", "CLAUDE.md"),
    ("VS Code", ".gitignore"),  # tasks.json names this machine's home: git ignores it
]


def test_dry_run_lists_the_missing_parts_and_writes_nothing(d, project):
    before = snapshot(project)
    report = ok(d.dispatch("storage.project_update", scope="p", dry_run=True))
    assert report["dry_run"] is True and report["by_hand"] == []
    assert added(report) == EXPECTED
    assert snapshot(project) == before


def test_update_adds_what_is_missing_and_never_changes_a_line(d, project):
    head = git(project, "rev-parse", "HEAD")
    old_lines = OLD.splitlines()
    report = ok(d.dispatch("storage.project_update", scope="p"))
    assert added(report) == EXPECTED and report["dry_run"] is False
    assert "toft storage git p -- diff" in report["review"]
    text = (project / "pyproject.toml").read_text("utf-8")
    new_lines = text.splitlines()
    kept = iter(new_lines)
    assert all(line in kept for line in old_lines)  # every old line, in its order
    meta = tomllib.loads(text)
    assert meta["dependency-groups"]["dev"] == list(template.DEV_GROUP)
    assert meta["build-system"]["build-backend"] == "hatchling.build"
    assert meta["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/p"]
    assert meta["tool"]["ruff"]["lint"]["select"] == list(template.RUFF_RULES)
    assert meta["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
    assert meta["tool"]["toft"]["tasks"] == {"load": "python -m p", **template.DEFAULT_TASKS}
    assert text.count("[tool.toft.tasks]") == 1  # added to its table, not a second one
    for rel in ("tests/conftest.py", "tests/test_p.py", *VSCODE, "AGENTS.md", "CLAUDE.md"):
        assert (project / rel).is_file(), rel
    launch = (project / ".vscode/launch.json").read_text("utf-8")
    assert template.ATTACH in launch
    assert ".vscode/tasks.json" in (project / ".gitignore").read_text("utf-8").splitlines()
    assert git(project, "rev-parse", "HEAD") == head  # it commits nothing
    assert "pyproject.toml" in git(project, "status", "--porcelain")
    again = ok(d.dispatch("storage.project_update", scope="p"))
    assert again["added"] == [] and "review" not in again


def test_what_the_project_has_stays_as_it_is(d, home):
    root = home / "tenants/acme/files/p"
    own = OLD.replace(
        "[tool.toft]",
        '[dependency-groups]\nlint = ["flake8"]\n\n[tool.ruff]\nline-length = 88\n\n[tool.toft]',
    ).replace('load = "python -m p"', 'lint = "flake8 ."\nload = "python -m p"')
    make_old(root, own)
    (root / "AGENTS.md").write_text("# mine\n", encoding="utf-8")
    report = ok(d.dispatch("storage.project_update", scope="p"))
    parts = added(report)
    assert ("ruff settings", "pyproject.toml") not in parts
    assert ("agent files", "AGENTS.md") not in parts
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["ruff"] == {"line-length": 88}
    assert meta["dependency-groups"] == {"lint": ["flake8"], "dev": list(template.DEV_GROUP)}
    assert meta["tool"]["toft"]["tasks"]["lint"] == "flake8 ."
    assert set(meta["tool"]["toft"]["tasks"]) == {"lint", "load", "format", "test"}
    assert (root / "AGENTS.md").read_text("utf-8") == "# mine\n"


def test_a_part_toft_cannot_add_without_changing_a_line_is_left_by_hand(d, home):
    root = home / "tenants/acme/files/p"
    inline = OLD.replace(
        '[tool.toft.tasks]\nload = "python -m p"   # the owner\'s own\n',
        "",
    ).replace('kind = "library"', 'kind = "library"\ntasks = { load = "python -m p" }')
    make_old(root, inline)
    before = (root / "pyproject.toml").read_text("utf-8")
    report = ok(d.dispatch("storage.project_update", scope="p"))
    assert report["by_hand"] == [{"part": "default tasks", "file": "pyproject.toml"}]
    assert ("default tasks", "pyproject.toml") not in added(report)
    text = (root / "pyproject.toml").read_text("utf-8")
    assert text.startswith(before)  # the rest is added after its last line
    assert tomllib.loads(text)["tool"]["toft"]["tasks"] == {"load": "python -m p"}


def test_a_pyproject_with_crlf_lines_keeps_them(d, home):
    root = home / "tenants/acme/files/p"
    make_old(root, OLD.replace("\n", "\r\n"))
    ok(d.dispatch("storage.project_update", scope="p"))
    data = (root / "pyproject.toml").read_bytes()
    assert data.startswith(OLD.replace("\n", "\r\n").encode())
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_a_project_without_its_package_gets_no_test_that_would_fail(d, home):
    root = home / "tenants/acme/files/p"
    make_old(root)
    import shutil

    shutil.rmtree(root / "src")
    report = ok(d.dispatch("storage.project_update", scope="p", dry_run=True))
    assert ("tests", "tests/test_p.py") not in added(report)
    assert ("tests", "tests/conftest.py") in added(report)
    text = "\n".join(str(a) for a in report["added"])
    assert "tests/test_p.py" not in text


def test_a_missing_task_names_project_update(d, project, monkeypatch):
    monkeypatch.setattr(projects, "spawn", Recorder())
    e = err(d.dispatch("storage.lint", scope="p"), "TASK_NOT_FOUND")
    assert "toft storage project_update p" in e.hint


def test_update_refuses_a_scope_that_is_not_a_project(d, home):
    add_runtime_row(home, "py312")
    for scope in ("f", "py312"):
        e = err(d.dispatch("storage.project_update", scope=scope), "NOT_A_PROJECT")
        assert "toft storage create NAME --kind project" in e.hint


def test_update_is_s1():
    (handler,) = [h for h in STORAGE.handlers if h.name == "storage.project_update"]
    assert handler.safety_tier == "S1"


# -- storage.doctor ------------------------------------------------------------------------------


def test_doctor_lists_a_project_with_template_gaps_and_its_fix(d, project, monkeypatch):
    monkeypatch.setattr(lifecycle, "find_code", lambda: "code")
    before = snapshot(project)
    result = d.dispatch("storage.doctor")
    gaps = result.report["project_gaps"]
    assert gaps == [{"scope": "p", "parts": [
        "dev group", "build setting", "ruff settings", "pytest settings", "default tasks",
        "tests", "VS Code", "agent files"]}]  # fmt: skip
    (found,) = [w for w in result.warnings if w.code == "PROJECT_TEMPLATE_GAPS"]
    assert "p" in found.message and "toft storage project_update p" in found.hint
    assert result.report["notes"] == []
    assert snapshot(project) == before  # it only reads
    ok(d.dispatch("storage.project_update", scope="p"))
    fixed = d.dispatch("storage.doctor")
    assert fixed.report["project_gaps"] == [] and not fixed.warnings


def test_doctor_notes_a_missing_code_command_and_does_not_count_it(d, home, monkeypatch):
    monkeypatch.setattr(lifecycle, "find_code", lambda: None)
    result = d.dispatch("storage.doctor")
    (note,) = result.report["notes"]
    assert note["code"] == "CODE_NOT_INSTALLED" and "storage.open" in note["message"]
    assert "Install 'code' command in PATH" in note["hint"]
    assert not result.warnings  # a new project lacks nothing; a note is no finding


def test_toft_doctor_shows_the_gaps_and_their_fix_and_exits_5(project, capsys, monkeypatch):
    from toft import modules
    from toft.cli import main

    monkeypatch.setattr(modules, "MODULES", (STORAGE, ARTIFACTS), raising=False)
    monkeypatch.setattr(lifecycle, "find_code", lambda: None)
    capsys.readouterr()
    code = main(["doctor"])
    out = capsys.readouterr().out
    assert code == 5, out
    lines = out.splitlines()
    assert "storage.doctor: found" in lines
    assert any("warning PROJECT_TEMPLATE_GAPS: project p lacks parts" in ln for ln in lines)
    assert any("hint: Add them: toft storage project_update p" in ln for ln in lines)
    assert any("note CODE_NOT_INSTALLED" in ln for ln in lines)  # shown, never counted
    assert main(["storage", "project-update", "p"]) == 0
    capsys.readouterr()
    assert main(["doctor"]) == 0, capsys.readouterr().out  # a note alone finds nothing
