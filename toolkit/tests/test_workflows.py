"""The toolkit's CI: .github/workflows/toolkit.yml (lint, checks, tests and bundles of what a
change touches) and toolkit-live.yml (kits run as a user would, against real services), with
the helper the live jobs run kits through, template/live.sh."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from kit_samples import write_sample_tool
from tool_harness import TOOLKIT_DIR, load_path

WORKFLOWS = TOOLKIT_DIR.parent / ".github" / "workflows"
TOOLKIT_YML = WORKFLOWS / "toolkit.yml"
LIVE_YML = WORKFLOWS / "toolkit-live.yml"
CI_YML = WORKFLOWS / "ci.yml"
# The script all three workflows start from: the base to compare with, and what is
# toolkit-only.
SCOPE_SCRIPT = ".github/scripts/ci_changes.py"
ci = load_path("kit_workflows_changed_items", TOOLKIT_DIR / "template" / "changed_items.py")
scope = load_path("kit_workflows_ci_changes", TOOLKIT_DIR.parent / SCOPE_SCRIPT)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _trigger_paths(text: str, event: str) -> list[str]:
    block = re.search(rf"^  {event}:\n(?:    .*\n)*?    paths:\n((?:      - .*\n)+)", text, re.M)
    assert block, f"no {event} paths"
    return re.findall(r'- "([^"]+)"', block.group(1))


def _run_blocks(text: str) -> list[str]:
    """The shell of every step's `run:`, inline or as a block."""
    blocks, lines, in_steps = [], text.splitlines(), False
    for number, line in enumerate(lines):
        if line.strip():
            indent = len(line) - len(line.lstrip())
            in_steps = line == "    steps:" or (in_steps and indent > 4)
        key = re.match(r"^(\s*)(?:- )?run: ?(.*)$", line)
        if not (in_steps and key):
            continue
        indent, inline = len(key.group(1)), key.group(2)
        body = [] if inline in ("|", ">") else [inline]
        for following in lines[number + 1 :]:
            if following.strip() and len(following) - len(following.lstrip()) <= indent:
                break
            body.append(following)
        blocks.append("\n".join(body))
    return blocks


def _matches(patterns: list[str], path: str) -> bool:
    """GitHub's path filter, for the patterns these workflows use (`dir/**` and exact)."""
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def _setup_uv(path: Path) -> set[str]:
    return set(re.findall(r"uses: (astral-sh/setup-uv@\S+)", _text(path)))


@pytest.mark.parametrize("path", [TOOLKIT_YML, LIVE_YML])
def test_checkout_is_plain_git_for_the_sha256_repository(path):
    text = _text(path)
    assert "uses: actions/checkout" not in text
    assert "git init --object-format=sha256" in text


@pytest.mark.parametrize("path", [TOOLKIT_YML, LIVE_YML])
def test_every_action_is_pinned_to_a_commit(path):
    uses = re.findall(r"uses: (\S+)", _text(path))
    assert [u for u in uses if not re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u)] == []


@pytest.mark.parametrize("path", [TOOLKIT_YML, LIVE_YML])
def test_setup_uv_is_pinned_like_the_main_ci(path):
    pinned = _setup_uv(WORKFLOWS / "ci.yml")
    assert len(pinned) == 1 and re.fullmatch(r"astral-sh/setup-uv@[0-9a-f]{40}", next(iter(pinned)))
    assert _setup_uv(path) <= pinned
    assert 'python-version: "3.12"' in _text(path) or not _setup_uv(path)


def test_a_toolkit_only_change_is_tested_as_toft_runs_the_kits():
    """The main CI skips such a change, and toft reads the kits: the extra of each in its
    toolkit plugin, and every kit's operation. Linux alone does it, once."""
    text = _text(TOOLKIT_YML)
    (step,) = re.findall(r"      - name: toft runs the kits\n((?:        .*\n)+)", text)
    assert "if: matrix.os == 'ubuntu-latest'" in step and "working-directory: ." in step
    assert "scripts/gen_kit_extras.py --check" in step
    assert "plugins/toolkit/tests/test_every_kit.py" in step
    assert (TOOLKIT_DIR.parent / "scripts" / "gen_kit_extras.py").is_file()
    assert (TOOLKIT_DIR.parent / "plugins/toolkit/tests/test_every_kit.py").is_file()


def test_toolkit_ci_runs_only_for_toolkit_changes():
    """Every change the main CI leaves to it (toolkit-only), and the script that decides."""
    text = _text(TOOLKIT_YML)
    expected = [
        "toolkit/**",
        ".github/workflows/toolkit.yml",
        ".github/workflows/toolkit-live.yml",
        SCOPE_SCRIPT,
    ]
    for event in ("push", "pull_request"):
        assert _trigger_paths(text, event) == expected
    assert [*scope.TOOLKIT_ONLY, SCOPE_SCRIPT] == expected


# What runs both: the script, and a document about the toolkit, whose links and commands the main
# CI's tests read. A kit's own is generated, and the toolkit's CI looks at it.
BOTH = [
    SCOPE_SCRIPT,
    "toolkit/README.md",
    "toolkit/template/README.md",
    "toolkit/tools/README.md",
    "toolkit/utils/README.md",
]
PROBES = [
    *BOTH,
    "toolkit/tools/demo/README.md",
    "toolkit/utils/gizmo/README.md",
    "toolkit/src/toft_kit/cli.py",
    "toolkit/tools/demo/demo.py",
    "toolkit/utils/gizmo/gizmo.py",
    "toolkit/template/live.sh",
    "toolkit/tests/live_grpc_server.py",
    "toolkit/uv.lock",
    ".github/workflows/toolkit.yml",
    ".github/workflows/toolkit-live.yml",
    ".github/workflows/ci.yml",
    "src/toft/cli.py",
    "toolkitx/a.py",
    "AGENTS.md",
]


@pytest.mark.parametrize("path", PROBES)
def test_the_three_definitions_of_toolkit_only_agree(path):
    """The main CI skips a toolkit-only change (scope script), toolkit.yml and toolkit-live.yml
    filter by path: no change may fall between them."""
    toolkit_ci = _matches(_trigger_paths(_text(TOOLKIT_YML), "pull_request"), path)
    live_ci = _matches(_trigger_paths(_text(LIVE_YML), "pull_request"), path)
    if scope.is_toolkit_only(path):
        assert toolkit_ci, "the main CI skips it, so the toolkit's CI must run"
    if live_ci:
        assert toolkit_ci, "what the live runs start for, the toolkit's tests check too"
    assert (toolkit_ci and not scope.is_toolkit_only(path)) == (path in BOTH)


@pytest.mark.parametrize("path", [TOOLKIT_YML, LIVE_YML, CI_YML])
def test_every_workflow_takes_its_base_from_the_scope_script(path):
    text = _text(path)
    assert f"{SCOPE_SCRIPT} base" in text
    assert '"$BASE"' not in text  # no copy of the fetch in the workflow itself


@pytest.mark.parametrize("path", [TOOLKIT_YML, LIVE_YML])
def test_no_expression_is_pasted_into_a_shell_script(path):
    """`${{ }}` in `run:` becomes shell code; values go through `env` instead."""
    blocks = _run_blocks(_text(path))
    assert blocks and [b for b in blocks if "${{" in b] == []


def test_toolkit_ci_runs_the_checks_on_linux_and_windows():
    text = _text(TOOLKIT_YML)
    assert "os: [windows-latest]" in text and "- os: ubuntu-latest" in text
    assert "target: [linux, windows]" in text
    for command in (
        "uv sync --locked",
        "uv run ruff check .",
        "uv run ruff format --check .",
        "uv run python template/sync_common.py --check",
        "uv run python template/gen_readmes.py --check",
        'uv run pytest -m "not integration" -n logical --dist worksteal',
        "python3 toolkit/template/changed_items.py",
        "kit bundle",
    ):
        assert command in text, command
    assert "TOFT_KIT_CACHE" in text and "toolkit/src/toft_kit/downloads.py" in text


def _job(text: str, name: str) -> str:
    """A job's text, from its `<id>:` line to the next job's."""
    return re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", text, re.M).group(1)


def test_windows_runs_the_tests_in_the_parts_the_picker_deals():
    """Windows takes its parts from changed_items.py (test_parts), Linux runs every test of the
    change on one runner; the checks that are not tests run once per system."""
    test = _job(_text(TOOLKIT_YML), "test")
    assert "test_parts: ${{ steps.pick.outputs.test_parts }}" in _text(TOOLKIT_YML)
    assert "part: ${{ fromJSON(needs.changes.outputs.test_parts) }}" in test
    assert "part: { part: 1, of: 1 }" in test  # Linux: one part, with no list of its own
    assert "TESTS: ${{ matrix.part.tests || needs.changes.outputs.tests }}" in test
    assert test.count("if: matrix.part.part == 1") == 2  # lint, shared blocks and READMEs
    name = re.search(r"^    name: (.+)$", test, re.M).group(1)
    assert name.startswith("Toolkit tests (${{ matrix.os }}")
    assert "format(', part {0} of {1}', matrix.part.part, matrix.part.of)" in name


def test_the_toolkit_ci_names_are_not_the_required_checks():
    """The main CI's `test (<os>)` jobs are required; a toolkit job by that name would stand in
    for them."""
    names = re.findall(r"^    name: (.+)$", _text(TOOLKIT_YML), re.M)
    assert names and not any(name.startswith("test (") for name in names)


def test_live_ci_runs_for_kits_their_template_and_itself():
    text = _text(LIVE_YML)
    expected = [
        "toolkit/tools/**",
        "toolkit/utils/**",
        "toolkit/template/**",
        "toolkit/tests/live_*.py",
        ".github/workflows/toolkit-live.yml",
        SCOPE_SCRIPT,
    ]
    for event in ("push", "pull_request"):
        assert _trigger_paths(text, event) == expected
    assert "--live-workflow .github/workflows/toolkit-live.yml" in text
    # Every live test server is named by a job, so a change to it runs that job.
    for server in (TOOLKIT_DIR / "tests").glob("live_*.py"):
        assert f"toolkit/tests/{server.name}" in text, server.name
    jobs = ci.live_jobs(text)
    assert "changes" in jobs
    # Every other job is a live job: it waits for the pick and runs only when picked.
    for name, body in jobs.items():
        if name not in ("", "changes"):
            assert "needs: changes" in body and f"' {name} '" in body, name
            assert "toolkit/template/live.sh" in body, name


def test_live_helpers_get_their_packages_from_the_kit():
    """A demo file, bucket or test server is made with the releases the kit asks for, through
    template/with_deps.py, not a pasted pyproject reader or an unpinned --with."""
    text = _text(LIVE_YML)
    assert "tomllib" not in text
    assert re.findall(r"--with \S+", text) == []
    for kit in ("duckdb", "s3", "grpc"):
        assert f"python3 toolkit/template/with_deps.py {kit} " in text, kit


# -- template/with_deps.py ---------------------------------------------------------------

with_deps = load_path("kit_workflows_with_deps", TOOLKIT_DIR / "template" / "with_deps.py")


def test_with_deps_runs_a_command_with_the_kits_own_dependencies():
    assert with_deps.command("s3", ["python", "-c", "1"]) == [
        "uv", "run", "-q", "--no-project", "--with", "boto3>=1.34,<2", "python", "-c", "1"
    ]  # fmt: skip
    grpc = with_deps.command("grpc", ["python", "server.py"])
    assert grpc.count("--with") == 3 and "grpcio-reflection>=1.66,<2" in grpc


def test_with_deps_reads_only_tools_and_utilities(tmp_path):
    for folder, dep in (("utils", "boto3>=1.34,<2"), ("tests", "other>=1,<2")):
        (tmp_path / folder / "s3du").mkdir(parents=True)
        (tmp_path / folder / "s3du" / "pyproject.toml").write_text(
            f'[project]\ndependencies = ["{dep}"]\n', encoding="utf-8"
        )
    assert with_deps.dependencies("s3du", tmp_path) == ["boto3>=1.34,<2"]
    (tmp_path / "utils" / "s3du" / "pyproject.toml").unlink()
    with pytest.raises(SystemExit):
        with_deps.dependencies("s3du", tmp_path)


def test_with_deps_refuses_an_unknown_kit_and_a_missing_command(capsys):
    with pytest.raises(SystemExit) as err:
        with_deps.command("nosuchkit", ["python"])
    assert "nosuchkit" in str(err.value)
    assert with_deps.main(["s3"]) == 2 and "with_deps.py" in capsys.readouterr().err


# -- template/live.sh ----------------------------------------------------------------------


def _bash() -> str | None:
    """Git's bash on Windows (not WSL's, which System32 may put first), else bash on PATH."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    for parent in Path(git).resolve().parents if git else ():
        if (parent / "bin" / "bash.exe").is_file():
            return str(parent / "bin" / "bash.exe")
    return None


@pytest.fixture
def live(tmp_path):
    bash, uv = _bash(), shutil.which("uv")
    if bash is None or uv is None:
        pytest.skip("needs bash and uv")
    toolkit = tmp_path / "toolkit"
    (toolkit / "template").mkdir(parents=True)
    shutil.copyfile(TOOLKIT_DIR / "template" / "live.sh", toolkit / "template" / "live.sh")
    write_sample_tool(toolkit / "tools")
    (toolkit / "utils").mkdir()
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    base_env = {
        **os.environ,
        "RUNNER_TEMP": str(runner_temp),
        # This interpreter, and no download: the sample needs nothing else.
        "UV_PYTHON": sys.executable,
        "UV_OFFLINE": "1",
        "UV_NO_CONFIG": "1",
    }
    base_env.pop("VIRTUAL_ENV", None)

    def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        script = (toolkit / "template" / "live.sh").as_posix()
        return subprocess.run(
            [bash, script, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**base_env, **(env or {})},
            timeout=300,
        )

    return run, toolkit, runner_temp


def test_live_passes_when_the_kit_exits_as_expected(live):
    run, toolkit, runner_temp = live
    assert b"\r" not in (TOOLKIT_DIR / "template" / "live.sh").read_bytes()  # bash needs LF
    # The shipped .env holds placeholders: the sample stops at its settings with exit 2.
    result = run("demo", "2", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PLACEHOLDER_SETTING" in result.stdout
    assert not (runner_temp / "live-demo").exists()  # the copy is removed after a pass
    assert sorted(p.name for p in (toolkit / "tools" / "demo").iterdir()) == [
        ".env",
        "demo.py",
        "pyproject.toml",
        "tests",
    ]  # the run used a copy: nothing was written into the kit's folder


def test_live_fails_when_the_exit_code_differs(live):
    run, _, _ = live
    result = run("demo", "0")
    assert result.returncode == 1
    assert "::error::demo: exit 2, expected 0" in result.stdout


def test_live_refuses_an_unknown_kit_and_missing_arguments(live):
    run, _, _ = live
    unknown = run("nope", "0")
    assert unknown.returncode == 2 and "::error::no kit named nope" in unknown.stdout
    usage = run("demo")
    assert usage.returncode == 2 and "usage: live.sh KIT EXPECTED_EXIT" in usage.stderr


def test_live_waits_for_a_service_that_is_still_starting(live):
    """LIVE_WAIT=SECONDS retries the run until it exits as expected; the sample exits 2 at
    once, so a wait for exit 2 passes on the first try and one for exit 0 runs out of time."""
    run, _, _ = live
    started = time.monotonic()
    ready = run("demo", "2", "--json", env={"LIVE_WAIT": "60"})
    assert ready.returncode == 0, ready.stdout + ready.stderr
    assert "PLACEHOLDER_SETTING" in ready.stdout and time.monotonic() - started < 50
    never = run("demo", "0", env={"LIVE_WAIT": "4"})
    assert never.returncode == 1
    assert "::error::demo: exit 2, expected 0 (waited up to 4 s)" in never.stdout
