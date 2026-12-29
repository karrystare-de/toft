"""The workflows that run what needs something real: the db plugin on an Oracle and a PostgreSQL
(.github/workflows/databases.yml), projects and runtimes with uv and the package index (uv.yml).
When each runs, and that it can't pass by skipping its tests. And that each integration test in the
repository runs in a workflow."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
CI, DATABASES, UV = (
    (WORKFLOWS / name).read_text(encoding="utf-8") for name in ("ci.yml", "databases.yml", "uv.yml")
)
both = pytest.mark.parametrize("text", [DATABASES, UV], ids=["databases", "uv"])


@pytest.mark.parametrize(
    ("text", "changed"),
    [
        (
            DATABASES,
            [
                "plugins/db/**",
                "src/toft/dispatch/**",
                "src/toft/worker/**",
                "src/toft/runtimes/**",
                "src/toft/vault/**",
                "src/toft/core/sql_text.py",
                "src/toft/core/redact.py",
                "src/toft/core/catalog.py",
                "uv.lock",
                ".github/workflows/databases.yml",
            ],
        ),
        (
            UV,
            [
                "tests/integration/**",
                "tests/e2e/test_runtime_e2e.py",
                "src/toft/storage/**",
                "src/toft/runtimes/**",
                "src/toft/dispatch/**",
                "src/toft/worker/**",
                "src/toft/core/checkout.py",
                "src/toft/core/packages.py",
                "src/toft/core/processes.py",
                "src/toft/core/redact.py",
                "plugins/lookups/**",
                "plugins/echo/**",
                "pyproject.toml",
                "uv.lock",
                ".github/workflows/uv.yml",
            ],
        ),
    ],
    ids=["databases", "uv"],
)
def test_it_runs_when_what_its_tests_stand_on_changes_and_by_hand(text, changed):
    when = text.split("\njobs:\n")[0]
    assert re.findall(r'^      - "(.+)"$', when, re.M) == changed
    for path in changed:  # one that is not there would never start it
        assert (ROOT / path.removesuffix("/**")).exists(), path
    assert "  workflow_dispatch:\n" in when
    assert "  push:\n    branches: [main]\n" in when and "    paths: &paths\n" in when
    assert "  pull_request:\n    paths: *paths\n" in when


@both
def test_it_checks_out_and_sets_up_uv_as_the_main_ci_does(text):
    assert "uses: actions/checkout" not in text
    checkout = re.compile(r"^ +git init --object-format=sha256.+?--detach FETCH_HEAD$", re.M | re.S)
    (ours,) = checkout.findall(text)
    assert ours == checkout.findall(CI)[0]
    uv = re.compile(r"uses: astral-sh/setup-uv@[0-9a-f]{40}  # v\S+")
    assert set(uv.findall(text)) == set(uv.findall(CI)) != set()
    assert re.findall(r"uses: (?!astral-sh/setup-uv@)", text) == []
    assert "uv sync --locked --all-packages --extra all" in text


def test_each_server_is_one_image_whose_password_says_that_it_is_none():
    images = re.findall(r"^        image: (\S+)$", DATABASES, re.M)
    assert [image.split(":")[0] for image in images] == ["postgres", "gvenzl/oracle-free"]
    assert all(re.search(r":[\w.-]+@sha256:[0-9a-f]{64}$", image) for image in images)
    assert set(re.findall(r"PASSWORD: (\S+)", DATABASES)) == {"throwaway"}
    assert "secrets." not in DATABASES


def test_the_databases_run_names_every_server_that_a_test_asks_for():
    step = DATABASES.split("- name: The db plugin on both servers\n")[1]
    asks = set(re.findall(r"^          (TOFT_TEST_\w+): \S", step, re.M))
    tests = (ROOT / "plugins/db/tests/test_integration.py").read_text(encoding="utf-8")
    names = re.findall(r"_env\(([^)]*)\)", tests)
    asked = {f"TOFT_TEST_{name}" for one in names for name in re.findall(r'"(\w+)"', one)}
    assert asks == asked and len(asked) == 7


@both
def test_a_run_whose_tests_skip_themselves_fails(text):
    """Each does without its server or without uv, and pytest calls that a success. `-v` names
    each test with what became of it; a shell without `pipefail` would hear `tee` alone."""
    steps = text.split("uv run pytest ")[1:]
    for step in steps:
        assert re.search(r' -v\b[^|]*\| tee "\$RUNNER_TEMP/ran\.txt"\n', step)
        ends = r'if grep -q " SKIPPED" "\$RUNNER_TEMP/ran\.txt"; then\n.+\n +exit 1\n'
        assert re.search(ends, step)
    shell = "    defaults:\n      run:\n        shell: bash\n"  # GitHub's has pipefail
    assert text.count(shell) == len(steps)


@both
def test_it_ends_soon_however_a_server_hangs(text):
    assert text.count("\n    timeout-minutes: 10\n") == text.count("\n    runs-on: ") > 0


def test_windows_runs_a_renamed_project_and_a_runtime_for_real():
    """uv's programs hold their venv's folder there, and a worker runs in a job object. With the
    real uv on Linux alone, a renamed project that could not run its tests was seen by no run."""
    _, windows = UV.split("\n    runs-on: windows-latest\n")
    files = re.findall(r"tests/\w+/\w+\.py", windows)
    assert files == ["tests/integration/test_project_template.py", "tests/e2e/test_runtime_e2e.py"]
    template, runtime = ((ROOT / file).read_text(encoding="utf-8") for file in files)
    assert '-m "uv or e2e" -k "renamed or runtime_e2e"' in windows
    assert "\ndef test_a_renamed_project_passes_its_own_checks(" in template
    assert "\npytestmark = pytest.mark.e2e\n" in runtime


# the words of an integration test's marker beside `integration`: what it needs
NEEDS = {"oracle", "postgres", "sftp", "ews", "uv"}


def test_every_integration_test_runs_in_a_workflow():
    """A new file of them is in no run until a workflow names its folder and what it needs, and
    nothing else says so: 52 tests ran nowhere, and one had come to test nothing."""
    ours = [p for top in ("tests", "plugins") for p in (ROOT / top).rglob("test_*.py")]
    needs = {}
    for path in ours:
        marks = set(re.findall(r"pytest\.mark\.(\w+)", path.read_text(encoding="utf-8")))
        if "integration" in marks:
            needs[path.relative_to(ROOT).as_posix()] = marks & NEEDS
    runs = {folder: what for text in (CI, DATABASES, UV) for folder, what in _runs(text)}
    assert set(runs) == {"plugins/db", "plugins/transfer", "plugins/mail", "tests/integration"}
    assert len(needs) >= 8
    for file, its in sorted(needs.items()):
        given = [what for folder, what in runs.items() if file.startswith(f"{folder}/")]
        assert its and any(its <= what for what in given), (
            f"{file} ({its or 'no engine'}) runs in no workflow"
        )


def _runs(workflow: str) -> list[tuple[str, set[str]]]:
    """The folders that a workflow gives to pytest for their integration tests, each with what
    those tests may need."""
    command = re.compile(r'uv run pytest ((?:[\w/]+ )+)-m "integration and ([^"]+)"')
    return [
        (folder, set(re.findall(r"\w+", what)) - {"or"})
        for folders, what in command.findall(workflow)
        for folder in folders.split()
    ]
