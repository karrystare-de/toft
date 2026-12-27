"""The workflow that runs the db plugin on a real Oracle and PostgreSQL
(.github/workflows/databases.yml): when it runs, on which servers, and that it can't pass without
them. And that each integration test in the repository runs somewhere, or stands here with why
not."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
TEXT = (WORKFLOWS / "databases.yml").read_text(encoding="utf-8")
CI = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
WHEN, JOBS = TEXT.split("\njobs:\n")


def test_it_runs_when_what_the_db_plugin_stands_on_changes_and_by_hand():
    paths = re.findall(r'^      - "(.+)"$', WHEN, re.M)
    assert paths == [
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
    ]
    for path in paths:  # one that is not there would never start it
        assert (ROOT / path.removesuffix("/**")).exists(), path
    assert "  workflow_dispatch:\n" in WHEN
    assert "  push:\n    branches: [main]\n    paths: &paths\n" in WHEN
    assert "  pull_request:\n    paths: *paths\n" in WHEN


def test_it_checks_out_and_sets_up_uv_as_the_main_ci_does():
    assert "uses: actions/checkout" not in TEXT
    checkout = re.compile(r"^ +git init --object-format=sha256.+?--detach FETCH_HEAD$", re.M | re.S)
    (ours,) = checkout.findall(TEXT)
    assert ours == checkout.findall(CI)[0]
    uv = re.compile(r"uses: astral-sh/setup-uv@[0-9a-f]{40}  # v\S+")
    assert set(uv.findall(TEXT)) == set(uv.findall(CI)) != set()
    assert re.findall(r"uses: (?!astral-sh/setup-uv@)", TEXT) == []
    assert "uv sync --locked --all-packages --extra all" in JOBS


def test_each_server_is_one_image_whose_password_says_that_it_is_none():
    images = re.findall(r"^        image: (\S+)$", JOBS, re.M)
    assert [image.split(":")[0] for image in images] == ["postgres", "gvenzl/oracle-free"]
    assert all(re.search(r":[\w.-]+@sha256:[0-9a-f]{64}$", image) for image in images)
    assert set(re.findall(r"PASSWORD: (\S+)", JOBS)) == {"throwaway"}
    assert "secrets." not in TEXT


def test_a_run_whose_tests_find_no_server_fails():
    """Each test skips itself without its server, and pytest calls that a success."""
    step = JOBS.split("- name: The db plugin on both servers\n")[1]
    asks = set(re.findall(r"^          (TOFT_TEST_\w+): \S", step, re.M))
    tests = (ROOT / "plugins/db/tests/test_integration.py").read_text(encoding="utf-8")
    names = re.findall(r"_env\(([^)]*)\)", tests)
    asked = {f"TOFT_TEST_{name}" for one in names for name in re.findall(r'"(\w+)"', one)}
    assert asks == asked and len(asked) == 7
    assert 'pytest plugins/db -m "integration and (oracle or postgres)" -v' in step
    assert re.search(r'if grep -q " SKIPPED" .+; then\n.+\n +exit 1\n', step)


def test_it_ends_soon_however_a_server_hangs():
    assert re.search(r"^    timeout-minutes: 10$", JOBS, re.M)


# The files whose integration tests need no server but the real uv and the package index: no
# workflow runs them, and they are run by hand (README, "Set up, lint and test").
BY_HAND = {
    "tests/integration/test_asked_plugin_uv.py",
    "tests/integration/test_env_ops.py",
    "tests/integration/test_project_packages.py",
    "tests/integration/test_project_template.py",
    "tests/integration/test_runtimes_uv.py",
}


def test_every_integration_test_that_needs_a_server_runs_in_a_workflow():
    """A new file of them is in no run until it is named in one, and nothing else says so."""
    ours = [p for top in ("tests", "plugins") for p in (ROOT / top).rglob("test_*.py")]
    marked = re.compile(r"pytest\.mark\.integration\b")
    found = {
        p.relative_to(ROOT).as_posix() for p in ours if marked.search(p.read_text(encoding="utf-8"))
    }
    runs = {folder for text in (TEXT, CI) for folder in _folders(text)}
    assert runs == {"plugins/db", "plugins/transfer", "plugins/mail"}
    left = {one for one in found if not one.startswith(tuple(f"{folder}/" for folder in runs))}
    assert left == BY_HAND


def _folders(workflow: str) -> list[str]:
    """The folders a workflow gives to pytest for their integration tests."""
    command = re.compile(r'uv run pytest ((?:plugins/\w+ )+)-m "integration and ')
    return [folder for said in command.findall(workflow) for folder in said.split()]
