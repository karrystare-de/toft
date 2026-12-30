"""storage.project_update: an existing project gets the template's parts it lacks (the build
setting, the dev group, the ruff and pytest settings, the default tasks, tests/, .vscode/ and
the agent files), never a line it has changed, and nothing committed; `--dry-run` lists them.
storage.doctor lists the projects that lack parts, and notes a missing `code` command.

The project here is a new one made old: its pyproject.toml rewritten as one from before the
template, its tests, VS Code files and agent files removed, and that committed."""

from __future__ import annotations

import contextlib
import difflib
import json
import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import projects, template
from toft.testing import ctrl_c_at

from .conftest import err, ok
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
def home(made, create, uv) -> Path:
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


def older_vscode(root: Path) -> tuple[str, str]:
    """The project's launch.json and tasks.json as a project made before toft's debug run
    has them, with the owner's own entries and edits, in their own layout (4 spaces): no
    "Attach" configuration, no "toft: debug" button nor the input it asks with. Committed;
    their texts."""
    vscode = root / ".vscode"
    launch = json.loads((vscode / "launch.json").read_text("utf-8"))
    launch["configurations"] = [c for c in launch["configurations"] if c["request"] != "attach"]
    launch["configurations"].append({"name": "Mine", "type": "debugpy", "request": "launch"})
    tasks = json.loads((vscode / "tasks.json").read_text("utf-8"))
    tasks["tasks"] = [t for t in tasks["tasks"] if t["label"] != "toft: debug"]
    tasks["tasks"][0]["presentation"] = {"reveal": "silent"}  # the owner's edit
    tasks["tasks"].append({"label": "mine", "type": "shell", "command": "echo"})
    tasks["inputs"] = [i for i in tasks["inputs"] if i["id"] != "task"]
    texts = (json.dumps(launch, indent=4) + "\n", json.dumps(tasks, indent=4) + "\n")
    for name, text in zip(("launch.json", "tasks.json"), texts, strict=True):
        (vscode / name).write_bytes(text.encode())
    commit_all(root)
    return texts


def only_added(before: str, after: str) -> bool:
    """Whether `after` is `before` with lines added: a line before it may gain a comma."""
    removed = [ln[2:] for ln in difflib.ndiff(before.splitlines(), after.splitlines())
               if ln.startswith("- ")]  # fmt: skip
    gained = {ln.rstrip(",") for ln in after.splitlines()}
    return all(ln in gained and ln + "," in after.splitlines() for ln in removed)


def test_an_older_launch_and_tasks_json_get_the_debug_entries_and_keep_their_own(d, home):
    root = home / "tenants/acme/files/p"
    launch_before, tasks_before = older_vscode(root)
    gaps = ok(d.dispatch("storage.doctor"))["project_gaps"]
    assert gaps == [{"scope": "p", "parts": ["VS Code"]}]
    report = ok(d.dispatch("storage.project_update", scope="p"))
    assert added(report) == [("VS Code", ".vscode/launch.json"), ("VS Code", ".vscode/tasks.json")]
    launch_after = (root / ".vscode/launch.json").read_text("utf-8")
    tasks_after = (root / ".vscode/tasks.json").read_text("utf-8")
    assert only_added(launch_before, launch_after) and only_added(tasks_before, tasks_after)
    launch, tasks = json.loads(launch_after), json.loads(tasks_after)
    names = [c["name"] for c in launch["configurations"]]
    assert names == ["Debug the current test file", "Mine", template.ATTACH]
    labels = [t["label"] for t in tasks["tasks"]]
    assert labels[-2:] == ["mine", "toft: debug"]
    assert tasks["tasks"][0]["presentation"] == {"reveal": "silent"}
    assert [i["id"] for i in tasks["inputs"]] == ["package", "task"]
    assert ok(d.dispatch("storage.doctor"))["project_gaps"] == []
    again = ok(d.dispatch("storage.project_update", scope="p"))
    assert again["added"] == []


def test_a_tasks_json_without_inputs_gets_them(d, home):
    root = home / "tenants/acme/files/p"
    older_vscode(root)
    path = root / ".vscode/tasks.json"
    tasks = json.loads(path.read_text("utf-8"))
    del tasks["inputs"]
    before = json.dumps(tasks, indent=4) + "\n"
    path.write_bytes(before.encode())
    ok(d.dispatch("storage.project_update", scope="p"))
    after = path.read_text("utf-8")
    assert only_added(before, after)
    assert [i["id"] for i in json.loads(after)["inputs"]] == ["package", "task"]


@pytest.mark.parametrize("name", ["launch.json", "tasks.json"])
def test_a_vscode_file_toft_cannot_read_is_refused_and_the_doctor_lists_it(d, home, name):
    """VS Code allows comments in its files; toft reads plain JSON."""
    root = home / "tenants/acme/files/p"
    older_vscode(root)
    path = root / ".vscode" / name
    path.write_bytes(b"// the owner's note\n" + path.read_bytes())
    before = snapshot(root)
    for dry_run in (True, False):
        result = d.dispatch("storage.project_update", scope="p", dry_run=dry_run)
        e = err(result, "BAD_PROJECT")
        assert name in e.message and "comments" in e.hint and template.ATTACH in e.hint
    assert snapshot(root) == before
    (gap,) = ok(d.dispatch("storage.doctor"))["project_gaps"]
    assert gap == {"scope": "p", "parts": ["VS Code"]}


def test_ctrl_c_between_two_files_waits_for_the_last(d, project):
    """With tests/conftest.py there and no tests/test_p.py, no later update adds that one: tests/ is
    there, and what is in it is the owner's."""
    there, more = project / "tests/conftest.py", project / "tests/test_p.py"
    pressed = ctrl_c_at(lambda: there.is_file() and not more.exists())
    with pressed as got, contextlib.suppress(KeyboardInterrupt):
        d.dispatch("storage.project_update", scope="p")
    assert got.pressed and more.is_file()
    assert ok(d.dispatch("storage.project_update", scope="p"))["added"] == []


def test_update_refuses_a_scope_that_is_not_a_project(d, home):
    add_runtime_row(home, "py312")
    for scope in ("f", "py312"):
        e = err(d.dispatch("storage.project_update", scope=scope), "NOT_A_PROJECT")
        assert "toft storage create NAME --kind project" in e.hint


def test_update_is_s1():
    (handler,) = [h for h in STORAGE.handlers if h.name == "storage.project_update"]
    assert handler.safety_tier == "S1"


# -- storage.doctor ------------------------------------------------------------------------------


def test_doctor_lists_a_project_with_template_gaps_and_its_fix(d, project):
    before = snapshot(project)
    result = d.dispatch("storage.doctor")
    gaps = result.report["project_gaps"]
    assert gaps == [{"scope": "p", "parts": [
        "dev group", "build setting", "ruff settings", "pytest settings", "default tasks",
        "tests", "VS Code", "agent files"]}]  # fmt: skip
    (found,) = [w for w in result.warnings if w.code == "PROJECT_TEMPLATE_GAPS"]
    assert "p" in found.message and "toft storage project_update p" in found.hint
    assert snapshot(project) == before  # it only reads
    ok(d.dispatch("storage.project_update", scope="p"))
    fixed = d.dispatch("storage.doctor")
    assert fixed.report["project_gaps"] == [] and not fixed.warnings


def test_storage_doctor_leaves_a_missing_code_command_to_notebook_s_note(d, project):
    """`notebook.doctor`'s VSCODE_NOT_INSTALLED says it once for `toft doctor`."""
    from toft.core import jupyter

    with pytest.MonkeyPatch.context() as m:
        m.setattr(jupyter, "find_code", lambda: None)
        result = d.dispatch("storage.doctor")
    assert "notes" not in result.report
    assert not [w for w in result.warnings if "CODE" in w.code]


def test_toft_doctor_shows_the_gaps_and_one_vs_code_note_and_exits_5(
    project, capsys, monkeypatch, notebook_machine
):
    from toft.cli import main
    from toft.core import jupyter

    monkeypatch.setattr(jupyter, "find_code", lambda: None)
    notebook_machine.code.path = None
    capsys.readouterr()
    code = main(["doctor"])
    out = capsys.readouterr().out
    assert code == 5, out
    lines = out.splitlines()
    assert "storage.doctor: found" in lines
    assert any("warning PROJECT_TEMPLATE_GAPS: project p lacks parts" in ln for ln in lines)
    assert any("hint: Add them: toft storage project_update p" in ln for ln in lines)
    vs_code = [ln for ln in lines if "note" in ln and "CODE_NOT_INSTALLED" in ln]
    assert len(vs_code) == 1 and "VSCODE_NOT_INSTALLED" in vs_code[0], out  # never counted
    assert main(["storage", "project-update", "p"]) == 0
    capsys.readouterr()
    main(["doctor"])
    found = [ln for ln in capsys.readouterr().out.splitlines() if ln.endswith(": found")]
    assert found == ["backup.doctor: found"]  # of a level never backed up; a note alone is none
