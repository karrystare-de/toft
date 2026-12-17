"""The main CI (.github/workflows/ci.yml): its `test (<os>)` jobs are required checks, so they
run on every pull request; for a change that touches only the toolkit, which has its own
workflow (toolkit.yml), they skip their steps."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
SKIP = "if: steps.scope.outputs.skip != 'true'"


def _steps(text: str) -> list[str]:
    """The steps of the one job, each as its text."""
    body = text.split("\n    steps:\n", 1)[1]
    # Each step starts at its "- "; comment lines before it end the previous chunk.
    return [s for s in re.split(r"\n(?=      - )", body.strip("\n")) if s.startswith("      - ")]


def _toolkit_only() -> re.Pattern[str]:
    pattern = re.search(r"TOOLKIT_ONLY: '([^']+)'", CI)
    assert pattern, "the scope step names its pattern in TOOLKIT_ONLY"
    return re.compile(pattern.group(1))


def test_the_required_jobs_keep_their_names_and_always_run():
    assert re.search(r"^    name: test \(\$\{\{ matrix\.os \}\}\)$", CI, re.M)
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in CI
    # A path filter or a job-level `if` would leave a required check pending.
    assert "paths" not in CI.split("\njobs:\n")[0]
    assert not re.search(r"^    if:", CI, re.M)


def test_every_step_after_the_scope_check_skips_for_toolkit_only_changes():
    steps = _steps(CI)
    names = [re.search(r"name: (.+)", step).group(1) for step in steps if "name: " in step]
    assert names[:2] == ["Checkout (SHA-256 repository)", "Skip toolkit-only changes"]
    scope = next(i for i, step in enumerate(steps) if "id: scope" in step)
    assert scope == 1
    for step in steps[scope + 1 :]:
        assert SKIP in step, step.splitlines()[0]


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
    assert _toolkit_only().search(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/toft/cli.py",
        "pyproject.toml",
        "uv.lock",
        "AGENTS.md",
        "docs/agents/issue-tracker.md",
        ".github/workflows/ci.yml",
        "tests/toolkit/test_x.py",
        "plugins/toolkit/pyproject.toml",
        ".github/workflows/toolkit.yml.bak",
    ],
)
def test_other_paths_run_the_main_ci(path):
    assert not _toolkit_only().search(path)
