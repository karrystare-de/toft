"""The main CI (.github/workflows/ci.yml): its `test (<os>)` jobs are required checks, so they
run on every pull request; for a change that touches only the toolkit, which has its own
workflow (toolkit.yml), they and the `light main` job skip their steps.
.github/scripts/ci_changes.py decides, with real git here. Each system runs the unit tests in
parts (`pytest --part I/N`, tests/unit/core/test_ci_split.py), and one job that needs all its
parts reports `test (<os>)`. The console's front end has parts and one check too. The `e2e` job
runs the end-to-end tests on their own."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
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
# The systems whose tests run in parts: `<system>-parts` runs them, `<system>` is the check.
IN_PARTS = ["ubuntu", "windows", "macos"]
# Every check that stands for the parts of `<check>-parts`.
CHECKS = [*IN_PARTS, "console"]
# When macOS's parts run: after a merge, and on a pull request with the label `macos`.
MACOS_RUNS = (
    "github.event_name != 'pull_request' "
    "|| contains(github.event.pull_request.labels.*.name, 'macos')"
)

_spec = importlib.util.spec_from_file_location("ci_changes", SCRIPT)
ci_changes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_changes)


def _job_texts(text: str) -> dict[str, str]:
    """Each job's text, from its `<id>:` line to the next job's, by the job's id."""
    body = text.split("\njobs:\n", 1)[1]
    heads = list(re.finditer(r"^  ([\w-]+):$", body, re.M))
    return {
        head[1]: body[head.end() : after.start() if after else len(body)]
        for head, after in zip(heads, [*heads[1:], None], strict=True)
    }


def _written_jobs(text: str) -> dict[str, list[str]]:
    """Each job's steps as written (an alias is its `- *name` line), by the job's id; a job
    whose steps are an alias, `steps: *name`, has that one line."""
    jobs = {}
    for name, job in _job_texts(text).items():
        steps = re.search(r"^    steps:( [&*][\w-]+)?$", job, re.M)
        if steps[1] and steps[1][1] == "*":
            jobs[name] = [steps[0]]
            continue
        # Each step starts at its "- "; comment lines before it end the previous chunk.
        chunks = re.split(r"\n(?=      - )", job[steps.end() :].strip("\n"))
        jobs[name] = [s for s in chunks if s.startswith("      - ")]
    return jobs


def _jobs(text: str) -> dict[str, list[str]]:
    """Each job's steps, each as its text, by the job's id; a `- *name` alias is the text of
    the step anchored `- &name`, and `steps: *name` the steps anchored `steps: &name`, as YAML
    (and GitHub Actions) reads them."""
    written = _written_jobs(text)
    anchors = {}
    for steps in written.values():
        for step in steps:
            if anchor := re.match(r"      - &([\w-]+)\n", step):
                anchors[anchor[1]] = step
    alias = re.compile(r"      - \*([\w-]+)")
    jobs = {
        job: [anchors[a[1]] if (a := alias.fullmatch(s)) else s for s in steps]
        for job, steps in written.items()
    }
    lists = {
        anchor[1]: jobs[job]
        for job, text_ in _job_texts(text).items()
        if (anchor := re.search(r"^    steps: &([\w-]+)$", text_, re.M))
    }
    for job, steps in written.items():
        if steps and (a := re.fullmatch(r"    steps: \*([\w-]+)", steps[0])):
            jobs[job] = lists[a[1]]
    return jobs


def _matrix(job: str) -> dict[str, str]:
    """A job's matrix, each key's value as written."""
    block = _job_texts(CI)[job].split("\n      matrix:\n", 1)[1]
    return dict(re.findall(r"^        (\w+): (.+)$", block.split("\n    defaults:", 1)[0], re.M))


def _step(job: str, name: str) -> str:
    """A job's step; the job `test` stands for the steps every system's parts share."""
    job = "ubuntu-parts" if job == "test" else job
    (step,) = [s for s in _jobs(CI)[job] if f"name: {name}" in s]
    return step


def _run_lines(step: str) -> list[str]:
    """The commands a step runs, one per line, without the `run:` key or the comments that
    end its chunk."""
    script = step.split("run:", 1)[1]
    lines = [line.strip() for line in script.splitlines()]
    return [line for line in lines if line and line not in {"|", ">-"} and line[0] != "#"]


def test_the_required_jobs_keep_their_names_and_always_run():
    """Branch protection requires `test (ubuntu-latest)`, `test (macos-latest)`,
    `test (windows-latest)` and `light main`; whoever merges looks at `console front end` too."""
    jobs = _job_texts(CI)
    assert re.search(r"^    name: test \(ubuntu-latest\)$", jobs["ubuntu"], re.M)
    assert re.search(r"^    name: test \(windows-latest\)$", jobs["windows"], re.M)
    assert re.search(r"^    name: test \(macos-latest\)$", jobs["macos"], re.M)
    assert re.search(r"^    name: light main$", jobs["light-main"], re.M)
    assert re.search(r"^    name: console front end$", jobs["console"], re.M)
    # A path filter or a job-level `if` would leave a required check pending. The only `if`s make
    # each check run whatever its parts did, and choose when macOS's parts run.
    assert "paths" not in CI.split("\njobs:\n")[0]
    assert all("\n    if: always()\n" in jobs[check] for check in CHECKS)
    assert f"\n    if: {MACOS_RUNS}\n" in jobs["macos-parts"]
    assert len(re.findall(r"^    if: ", CI, re.M)) == len(CHECKS) + 1


@pytest.mark.parametrize("system", IN_PARTS)
def test_the_parts_have_names_of_their_own(system):
    """A part's check must not be named like the required one it stands behind."""
    name = "test (${{ matrix.os }}, part ${{ matrix.part }} of ${{ matrix.parts }})"
    assert f"    name: {name}\n" in _job_texts(CI)[f"{system}-parts"]
    assert _matrix(f"{system}-parts")["os"] == f"[{system}-latest]"


def test_the_consoles_parts_have_names_of_their_own_too():
    name = "console front end, part ${{ matrix.part }} of ${{ matrix.parts }}"
    assert f"    name: {name}\n" in _job_texts(CI)["console-parts"]
    count = int(_matrix("console-parts")["parts"].strip("[]"))
    assert _matrix("console-parts")["part"] == str(list(range(1, count + 1))) and count > 1


def test_macos_runs_after_every_merge_and_none_is_cancelled_by_the_next():
    """The account has five macOS runners: pull requests don't wait for them, so main must run
    them to the end. A merge while main's run is under way waits for it; only a pull request's
    earlier run is cancelled. A label starts a run, so `macos` needs no push to work."""
    head = CI.split("\njobs:\n")[0]
    assert "\n  push:\n    branches: [main]\n" in head
    assert "\n  pull_request:\n    types: [opened, synchronize, reopened, labeled]\n" in head
    assert "\n  group: ci-${{ github.ref }}\n" in head
    assert "\n  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n" in head


@pytest.mark.parametrize("system", CHECKS)
def test_a_check_passes_only_when_every_part_passed(system):
    """`needs.<job>.result` is `success` only when every part of the matrix succeeded; it is
    `failure`, `cancelled` or `skipped` otherwise, and each of those fails the check. macOS's
    also passes on a pull request that leaves its parts out, and there on `skipped` alone."""
    jobs = _job_texts(CI)
    assert f"    needs: {system}-parts\n" in jobs[system]
    (step,) = _jobs(CI)[system]
    assert f"RESULT: ${{{{ needs.{system}-parts.result }}}}" in step
    assert '[ "$RESULT" = success ]' in _run_lines(step)
    assert (f"RUNS: ${{{{ {MACOS_RUNS} }}}}" in step) == (system == "macos")
    assert "steps.scope" not in step  # it runs for toolkit-only changes too, and passes then


@pytest.mark.parametrize(
    ("system", "runs"), [*((s, "true") for s in CHECKS), ("macos", "false"), ("macos", "")]
)
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_the_check_reads_the_parts_result(system, runs, result, tmp_path):
    """RUNS says whether macOS's parts run in this run; the other checks' always do."""
    (step,) = _jobs(CI)[system]
    script = tmp_path / "check.sh"
    script.write_text("\n".join(_run_lines(step)) + "\n", encoding="utf-8", newline="\n")
    bash = _bash()
    done = subprocess.run(
        [bash, str(script)],
        env={**os.environ, "RESULT": result, "RUNS": runs},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert (done.returncode == 0) == (result == ("skipped" if runs == "false" else "success"))
    assert ("not tested on macOS yet" in done.stdout) == (runs == "false")


def _bash() -> str:
    """The bash CI runs steps with: on Windows Git Bash, `<Git>/bin/bash.exe` above git (in
    `cmd/`, `bin/` or `mingw64/bin/`), never the WSL launcher PATH may find first."""
    if sys.platform != "win32":
        found = shutil.which("bash")
        assert found, "bash is needed"
        return found
    git = shutil.which("git")
    assert git, "git is needed"
    found = [p / "bin" / "bash.exe" for p in Path(git).parents]
    found = [bash for bash in found if bash.is_file()]
    assert found, f"no Git Bash above {git}"
    return str(found[0])


@pytest.mark.parametrize("system", IN_PARTS)
def test_every_part_runs_with_the_same_steps(system):
    matrix = _matrix(f"{system}-parts")
    count = int(matrix["parts"].strip("[]"))
    assert matrix["part"] == str(list(range(1, count + 1))) and count > 1
    if system != "ubuntu":  # the first of them, whose steps the others name
        assert _written_jobs(CI)[f"{system}-parts"] == ["    steps: *test-steps"]
    assert _jobs(CI)[f"{system}-parts"] == _jobs(CI)["ubuntu-parts"]


@pytest.mark.parametrize("doc", ["docs/developing.md", "AGENTS.md", "console/README.md"])
def test_the_docs_say_how_many_parts_each_check_has(doc):
    named = ("six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen")
    words = {2: "two", 3: "three", 4: "four", 5: "five"} | dict(enumerate(named, 6))
    count = {c: words[int(_matrix(f"{c}-parts")["parts"].strip("[]"))] for c in CHECKS}
    systems = (
        f"{count['windows']} for Windows, {count['macos']} for macOS, {count['ubuntu']} for Linux"
    )
    said = " ".join((ROOT / doc).read_text(encoding="utf-8").split())
    assert f"the console's front end in {count['console']}" in said
    assert (systems in said) == (doc != "console/README.md")


@pytest.mark.parametrize("doc", ["docs/developing.md", "AGENTS.md"])
def test_the_docs_say_when_macos_runs(doc):
    said = "macOS runs after each merge to main, and on a pull request with the label `macos`"
    assert said in " ".join((ROOT / doc).read_text(encoding="utf-8").split())


def test_windows_keeps_the_tests_temporary_files_on_the_runners_quick_disk():
    """Its other disk, where TEMP is, takes the tests nearly twice as long. The step comes before
    the tests, and Python reads TEMP and TMP."""
    step = _step("test", "Temporary files on the quick disk")
    assert f"{SKIP} && matrix.os == 'windows-latest'\n" in step
    assert _run_lines(step) == [
        'echo "TEMP=$RUNNER_TEMP" >> "$GITHUB_ENV"',
        'echo "TMP=$RUNNER_TEMP" >> "$GITHUB_ENV"',
    ]
    steps = _jobs(CI)["windows-parts"]
    assert steps.index(step) < steps.index(_step("test", "Unit tests"))


def test_the_integration_tests_run_in_one_of_linuxs_parts():
    """In its last: part 1 has the checks that are not tests."""
    (step,) = [s for s in _jobs(CI)["ubuntu-parts"] if "integration tests\n" in s]
    last = _matrix("ubuntu-parts")["parts"].strip("[]")
    assert f"{SKIP} && matrix.os == 'ubuntu-latest' && matrix.part == {last}\n" in step


def test_each_part_runs_its_own_tests_and_checks_its_own_state():
    tests = _step("test", "Unit tests")
    assert "PART: ${{ matrix.part }}/${{ matrix.parts }}" in tests
    assert " ".join(_run_lines(tests)) == (
        'uv run pytest -m "not integration and not e2e" -n logical --dist worksteal --part "$PART"'
    )
    assert "matrix.part == 1" not in tests
    assert "matrix.part == 1" not in _step("test", "No state written into the repository")


def test_linux_runs_the_sftp_and_exchange_tests_through_the_drivers():
    """No unit test loads an adapter, so without them one that is broken outright passes."""
    step = _step("test", "SFTP and Exchange integration tests")
    assert "matrix.os == 'ubuntu-latest'" in step and "continue-on-error" not in step
    assert " ".join(_run_lines(step)) == (
        'uv run pytest plugins/transfer plugins/mail -m "integration and (sftp or ews)" '
        "-n logical --dist worksteal"
    )


@pytest.mark.parametrize(
    "name", ["Lint", "Import boundary, plugin READMEs and kit extras", "CLI smoke test"]
)
def test_the_checks_that_are_not_tests_run_once_per_system(name):
    assert "matrix.part == 1" in _step("test", name)


@pytest.mark.parametrize(
    "job", ["ubuntu-parts", "windows-parts", "macos-parts", "light-main", "console-parts", "e2e"]
)
def test_every_step_after_the_scope_check_skips_for_toolkit_only_changes(job):
    steps = _jobs(CI)[job]
    scope = next(i for i, step in enumerate(steps) if "id: scope" in step)
    assert "name: Skip toolkit-only changes" in steps[scope]
    assert "ci_changes.py base" in steps[scope] and "ci_changes.py toolkit-only" in steps[scope]
    # Before it: only the checkout and uv, which runs the script.
    assert ["Checkout (SHA-256 repository)" in steps[0], "setup-uv" in steps[1]] == [True, True]
    assert scope == 2
    for step in steps[scope + 1 :]:
        assert SKIP in step, step.splitlines()[0]


def test_the_jobs_are_the_tests_light_main_the_console_and_e2e():
    parts = [job for system in IN_PARTS for job in (f"{system}-parts", system)]
    assert list(_jobs(CI)) == [*parts, "light-main", "console-parts", "console", "e2e"]
    assert re.search(r"^    name: light main$", CI, re.M)
    assert re.search(r"^    name: e2e$", CI, re.M)


def test_every_pull_request_checks_the_import_boundary_plugin_readmes_and_kit_extras():
    step = _step("test", "Import boundary, plugin READMEs and kit extras")
    assert _run_lines(step) == [
        "uv run python scripts/architecture.py",
        "uv run python scripts/gen_plugin_readmes.py --check",
        "uv run python scripts/gen_kit_extras.py --check",
    ]


def test_light_main_starts_with_the_test_jobs_steps_not_a_copy():
    """The checkout, uv and the scope step are anchored in Linux's test job and aliased here; a
    local action could not share them, since it cannot run before the checkout."""
    assert _written_jobs(CI)["light-main"][:3] == [
        "      - *checkout",
        "      - *uv",
        "      - *scope",
    ]
    assert _jobs(CI)["light-main"][:3] == _jobs(CI)["ubuntu-parts"][:3]


def test_light_main_installs_no_extras_at_all_and_imports_every_plugin():
    install, run = _jobs(CI)["light-main"][3:]
    assert _run_lines(install) == ["uv sync --locked --all-packages"]  # no --all-extras
    # --no-sync: uv run would otherwise sync the project before running
    assert _run_lines(run) == ["uv run --no-sync pytest tests/unit/core/test_light_main.py"]
    assert (ROOT / "tests" / "unit" / "core" / "test_light_main.py").is_file()


def test_the_consoles_parts_hold_the_front_end_to_its_checks_and_its_committed_build():
    """The owner may have no Node, so the built page is committed: CI builds it again, from the
    locked packages with no install script, and fails when it is not what is committed. Every
    part runs its share of the tests (console/tests/shards.test.ts: each file is in one of them),
    and the first what is no test."""
    assert _written_jobs(CI)["console-parts"][:3] == [
        "      - *checkout",
        "      - *uv",
        "      - *scope",
    ]
    node, install, checks, tests, build = _jobs(CI)["console-parts"][3:]
    assert re.search(r"uses: actions/setup-node@[0-9a-f]{40}  # v", node)
    assert _run_lines(install) == ["npm ci --ignore-scripts --engine-strict"]
    assert _run_lines(checks) == ["npm run lint", "npm run types"]
    assert "PART: ${{ matrix.part }}/${{ matrix.parts }}" in tests
    assert _run_lines(tests) == ['npm run test -- --shard="$PART"']
    assert _run_lines(build)[0] == "npm run build"
    first = [f"{SKIP} && matrix.part == 1\n" in s for s in (node, install, checks, tests, build)]
    assert first == [False, False, True, False, True]
    assert all(s.count(" if: ") == 1 for s in (node, install, checks, tests, build))
    assert "src/toft/console/web status --porcelain -- ." in build and "exit 1" in build
    assert all("working-directory: console\n" in s for s in (install, checks, tests, build))
    scripts = json.loads((ROOT / "console" / "package.json").read_text(encoding="utf-8"))["scripts"]
    assert {"lint", "types", "test", "build", "check"} <= scripts.keys()


def test_the_consoles_parts_build_with_the_oldest_node_the_front_end_takes():
    """And its install fails on a package that takes only a newer one (--engine-strict): npm
    only warns of it otherwise."""
    console = ROOT / "console"
    package = json.loads((console / "package.json").read_text(encoding="utf-8"))
    oldest = package["engines"]["node"].removeprefix(">=")
    job = _job_texts(CI)["console-parts"]
    assert f'node-version: "{oldest}"' in job
    assert f"Node ({oldest.removesuffix('.0')} or later)" in (console / "README.md").read_text(
        encoding="utf-8"
    )


def test_each_part_of_the_console_ends_within_five_minutes():
    assert "\n    timeout-minutes: 5\n" in _job_texts(CI)["console-parts"]


@pytest.mark.parametrize("job", ["ubuntu-parts", "windows-parts", "macos-parts", "light-main"])
def test_a_job_that_runs_tests_ends_within_fifteen_minutes_however_one_hangs(job):
    assert re.search(r"^    timeout-minutes: 15$", _job_texts(CI)[job], re.M)


def test_e2e_runs_the_end_to_end_tests_on_their_own_with_every_extra():
    """`pytest -m e2e`, as AGENTS.md's checks run it: a run that finds none exits 5, which
    fails the step. The unit test steps leave them out (`not e2e`)."""
    assert _written_jobs(CI)["e2e"][:3] == ["      - *checkout", "      - *uv", "      - *scope"]
    install, run = _jobs(CI)["e2e"][3:]
    assert _run_lines(install) == ["uv sync --locked --all-packages --extra all"]
    assert _run_lines(run) == ["uv run pytest -m e2e"]
    assert "not e2e" in _step("test", "Unit tests (part ${{ matrix.part }} of ${{ matrix.parts }})")
    assert (ROOT / "tests" / "e2e" / "test_runtime_e2e.py").is_file()


def test_e2e_ends_within_twenty_minutes_however_a_test_hangs():
    """A real process that never ends (debugpy's adapter once did) must not hold a runner
    for GitHub's six-hour default."""
    assert re.search(r"^  e2e:\n    name: e2e\n    timeout-minutes: 20(  #.*)?$", CI, re.M)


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
    own = "toolkit/tools/demo/README.md"
    _commit(repo, {"toolkit/tools/demo/demo.py": "print('demo 2')\n", own: "x\n"})
    _commit(repo, {".github/workflows/toolkit-live.yml": "name: live 2\n"})
    assert _skip(repo, base, tmp_path) == "skip=true"


def test_a_base_read_back_on_windows_still_compares(repo, tmp_path):
    """On Windows, `base=$(python ... base)` keeps the \\r of Python's \\r\\n."""
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/tools/demo/demo.py": "print('demo 2')\n"})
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


def test_a_non_ascii_file_name_counts_as_it_is(repo, tmp_path):
    """Without -z, git quotes such a name ("toolkit/caf\\303\\251.py")."""
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/café.py": "x = 1\n"})
    assert _skip(repo, base, tmp_path) == "skip=true"
    assert ci_changes.changed_paths(base, "HEAD", cwd=repo) == ["toolkit/café.py"]


def test_with_no_head_the_working_tree_and_untracked_files_count(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/README.md": "# toolkit 2\n"})
    (repo / "src" / "toft" / "cli.py").write_text("print(2)\n", encoding="utf-8")
    (repo / "src" / "toft" / "née.py").write_text("", encoding="utf-8")  # untracked
    (repo / "toolkit" / "tools").joinpath("demo", "demo.py").unlink()
    got = ci_changes.changed_paths(base, cwd=repo / "src")  # from anywhere in the checkout
    assert got == [
        "src/toft/cli.py",
        "src/toft/née.py",
        "toolkit/README.md",
        "toolkit/tools/demo/demo.py",
    ]


def test_a_deleted_file_counts(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"src/toft/cli.py": None})
    assert _skip(repo, base, tmp_path) == "skip=false"


def test_no_change_or_an_unknown_base_runs_everything(repo, tmp_path):
    head = _git(repo, "rev-parse", "HEAD")
    assert _skip(repo, head, tmp_path) == "skip=false"
    assert _skip(repo, "f" * 64, tmp_path) == "skip=false"


def test_a_document_about_the_toolkit_runs_the_main_ci_whose_tests_read_it(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"toolkit/README.md": "[Gone](nowhere.md)\n"})
    assert _skip(repo, base, tmp_path) == "skip=false"


@pytest.mark.parametrize(
    "path",
    [
        "toolkit/src/toft_kit/cli.py",
        "toolkit/tools/oracle/oracle.py",
        "toolkit/tools/oracle/README.md",
        "toolkit/utils/fixedwidth/README.md",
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
        "toolkit/README.md",
        "toolkit/tools/README.md",
        "toolkit/utils/README.md",
        "toolkit/template/README.md",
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
