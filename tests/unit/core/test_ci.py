"""The main CI (.github/workflows/ci.yml): its `test (<os>)` jobs are required checks, so they
run on every pull request; for a change that touches only the toolkit, which has its own
workflow (toolkit.yml), they skip their steps. .github/scripts/ci_changes.py decides, with
real git here."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
SCRIPT = ROOT / ".github" / "scripts" / "ci_changes.py"
SKIP = "if: steps.scope.outputs.skip != 'true'"
# What the script reads from a CI run; a test sets them itself.
CI_VARS = {"EVENT", "BASE", "TOKEN", "GITHUB_OUTPUT"}

_spec = importlib.util.spec_from_file_location("ci_changes", SCRIPT)
ci_changes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_changes)


def _steps(text: str) -> list[str]:
    """The steps of the one job, each as its text."""
    body = text.split("\n    steps:\n", 1)[1]
    # Each step starts at its "- "; comment lines before it end the previous chunk.
    return [s for s in re.split(r"\n(?=      - )", body.strip("\n")) if s.startswith("      - ")]


def test_the_required_jobs_keep_their_names_and_always_run():
    assert re.search(r"^    name: test \(\$\{\{ matrix\.os \}\}\)$", CI, re.M)
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in CI
    # A path filter or a job-level `if` would leave a required check pending.
    assert "paths" not in CI.split("\njobs:\n")[0]
    assert not re.search(r"^    if:", CI, re.M)


def test_every_step_after_the_scope_check_skips_for_toolkit_only_changes():
    steps = _steps(CI)
    scope = next(i for i, step in enumerate(steps) if "id: scope" in step)
    assert "name: Skip toolkit-only changes" in steps[scope]
    assert "ci_changes.py base" in steps[scope] and "ci_changes.py toolkit-only" in steps[scope]
    # Before it: only the checkout and uv, which runs the script.
    assert ["Checkout (SHA-256 repository)" in steps[0], "setup-uv" in steps[1]] == [True, True]
    assert scope == 2
    for step in steps[scope + 1 :]:
        assert SKIP in step, step.splitlines()[0]


# -- .github/scripts/ci_changes.py, with real git -------------------------------------------


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout.strip()


def _commit(repo: Path, changes: dict[str, str | None], moves: dict[str, str] | None = None):
    """Write (or with None, delete) files, move files, commit; return the commit."""
    for old, new in (moves or {}).items():
        (repo / new).parent.mkdir(parents=True, exist_ok=True)
        _git(repo, "mv", old, new)
    for name, text in changes.items():
        path = repo / name
        if text is None:
            _git(repo, "rm", "-q", name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        _git(repo, "add", name)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "change")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "--object-format=sha256")
    files = {
        "src/toft/cli.py": "print('toft')\n",
        "toolkit/README.md": "# toolkit\n",
        "toolkit/tools/demo/demo.py": "print('demo')\n",
        ".github/workflows/toolkit-live.yml": "name: live\n",
    }
    _commit(path, files)
    return path


def _run(repo: Path, *args: str, env: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**{k: v for k, v in os.environ.items() if k not in CI_VARS}, **(env or {})},
    )


def _skip(repo: Path, base: str, tmp_path: Path) -> str:
    output = tmp_path / f"github_output_{base[:8]}"
    result = _run(repo, "toolkit-only", base, "--github-output", str(output))
    assert result.returncode == 0, result.stderr
    assert output.read_text(encoding="utf-8") == result.stdout
    return result.stdout.strip()


def test_a_toolkit_only_change_skips(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/tools/demo/demo.py": "print('demo 2')\n", "toolkit/NEW.md": "x\n"})
    _commit(repo, {".github/workflows/toolkit-live.yml": "name: live 2\n"})
    assert _skip(repo, base, tmp_path) == "skip=true"


def test_a_base_read_back_on_windows_still_compares(repo, tmp_path):
    """On Windows, `base=$(python ... base)` keeps the \\r of Python's \\r\\n."""
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/README.md": "# toolkit 2\n"})
    assert _skip(repo, base + "\r", tmp_path) == "skip=true"
    assert b"\r" not in (tmp_path / f"github_output_{base[:8]}").read_bytes()


def test_a_mixed_change_runs(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/README.md": "# toolkit 2\n", "src/toft/cli.py": "print(2)\n"})
    assert _skip(repo, base, tmp_path) == "skip=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [("src/toft/cli.py", "toolkit/cli.py"), ("toolkit/README.md", "docs/toolkit.md")],
)
def test_a_rename_counts_both_its_paths(repo, tmp_path, old, new):
    """git diff folds a rename into its new path; the old one changed too."""
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {}, moves={old: new})
    assert _skip(repo, base, tmp_path) == "skip=false"
    assert ci_changes.changed_paths(base, "HEAD", cwd=repo) == sorted([old, new])


def test_a_deleted_file_counts(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"src/toft/cli.py": None})
    assert _skip(repo, base, tmp_path) == "skip=false"


def test_no_change_or_an_unknown_base_runs_everything(repo, tmp_path):
    head = _git(repo, "rev-parse", "HEAD")
    assert _skip(repo, head, tmp_path) == "skip=false"
    assert _skip(repo, "f" * 64, tmp_path) == "skip=false"


@pytest.mark.parametrize(
    "path",
    [
        "toolkit/README.md",
        "toolkit/src/toft_kit/cli.py",
        "toolkit/tools/oracle/oracle.py",
        ".github/workflows/toolkit.yml",
        ".github/workflows/toolkit-live.yml",
    ],
)
def test_toolkit_paths_count_as_toolkit_only(path):
    assert ci_changes.is_toolkit_only(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/toft/cli.py",
        "pyproject.toml",
        "uv.lock",
        "AGENTS.md",
        "docs/agents/issue-tracker.md",
        ".github/workflows/ci.yml",
        ".github/scripts/ci_changes.py",
        "tests/toolkit/test_x.py",
        "plugins/toolkit/pyproject.toml",
        ".github/workflows/toolkit.yml.bak",
        "toolkitx/a.py",
    ],
)
def test_other_paths_run_the_main_ci(path):
    assert not ci_changes.is_toolkit_only(path)


# -- the base a run compares with -------------------------------------------------------------


@pytest.fixture
def clone(tmp_path):
    """An origin with two commits, and a shallow checkout of the second, as CI makes."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "--object-format=sha256")
    first = _commit(origin, {"a.txt": "1\n"})
    second = _commit(origin, {"a.txt": "2\n"})
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "--object-format=sha256")
    _git(work, "remote", "add", "origin", origin.as_posix())
    _git(work, "fetch", "-q", "--depth=1", "--no-tags", "origin", second)
    _git(work, "checkout", "-q", "--detach", "FETCH_HEAD")
    return work, first


def test_base_fetches_the_commit_to_compare_with(clone):
    work, first = clone
    result = _run(work, "base", env={"EVENT": "pull_request", "BASE": first, "TOKEN": "t"})
    assert (result.returncode, result.stdout) == (0, f"{first}\n")
    _git(work, "cat-file", "-e", first)  # now here: the diff can use it
    assert "t" not in result.stderr.split()


@pytest.mark.parametrize(
    "env",
    [
        {"EVENT": "workflow_dispatch", "BASE": "KEEP"},
        {"EVENT": "push", "BASE": ""},
        {"EVENT": "push", "BASE": "0" * 64},  # the first push of a branch
        {"EVENT": "pull_request", "BASE": "f" * 64},  # the fetch fails
    ],
)
def test_base_prints_nothing_when_there_is_nothing_to_compare_with(clone, env):
    work, first = clone
    env = {**env, "BASE": first if env["BASE"] == "KEEP" else env["BASE"], "TOKEN": "t"}
    result = _run(work, "base", env=env)
    assert (result.returncode, result.stdout) == (0, "")
