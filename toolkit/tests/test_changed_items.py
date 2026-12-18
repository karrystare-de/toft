"""template/changed_items.py: which kits a change touches, so CI tests and bundles only
those."""

from __future__ import annotations

import subprocess
import sys

import pytest

from toft_kit.kinds import Kind
from tool_harness import TOOLKIT_DIR, load_path

ci = load_path("changed_items", TOOLKIT_DIR / "template" / "changed_items.py")

EXISTING = {"tools/postgres", "tools/kafka", "utils/kafkalag", "utils/sqlrun"}


def pick(*paths):
    return ci.select(list(paths), EXISTING)


def test_item_changes_select_only_those_items():
    got = pick(
        "toolkit/tools/postgres/postgres.py",
        "toolkit/utils/kafkalag/tests/test_kafkalag.py",
        "toolkit/utils/kafkalag/README.md",
    )
    assert (got.everything, got.framework) == (False, False)
    assert got.items == ["tools/postgres", "utils/kafkalag"]
    # The kit contract checks every kit, so a kit's change runs them with its own tests.
    assert got.test_paths() == [
        "tests/test_kit_contract.py",
        "tools/postgres/tests",
        "utils/kafkalag/tests",
    ]
    assert got.names() == ["postgres", "kafkalag"]


def test_changes_outside_the_toolkit_select_nothing():
    got = pick("src/toft/cli.py", "README.md", "docs/plans/x.md", ".github/workflows/ci.yml")
    assert not got.runs() and got.items == []


@pytest.mark.parametrize(
    "path",
    ["toolkit/src/toft_kit/bundle.py", "toolkit/tests/tool_harness.py", "toolkit/conftest.py",
     "toolkit/pyproject.toml", "toolkit/uv.lock", ".github/workflows/toolkit.yml",
     "toolkit/template/changed_items.py"],
)  # fmt: skip
def test_shared_kit_code_selects_everything(path):
    got = pick(path)
    assert got.everything and got.framework
    assert got.items == sorted(EXISTING)
    assert got.test_paths() == ["tests", "tools", "utils"]


def test_shared_blocks_select_their_side():
    assert pick("toolkit/template/kit_util.py").items == ["utils/kafkalag", "utils/sqlrun"]
    assert pick("toolkit/template/kit_common.py").items == ["tools/kafka", "tools/postgres"]
    # The kit's own tests test the blocks themselves.
    assert pick("toolkit/template/kit_common.py").test_paths()[0] == "tests"


def test_a_named_block_selects_the_utilities_that_carry_it():
    facts = ci.Facts(
        block_users={"toolkit/template/blocks/kafka.py": {"utils/kafkalag", "utils/gone"}}
    )
    got = ci.select(["toolkit/template/blocks/kafka.py"], EXISTING, facts)
    assert not got.everything and got.framework and got.items == ["utils/kafkalag"]
    # A new block no utility carries yet selects none.
    assert ci.select(["toolkit/template/blocks/new.py"], EXISTING, facts).items == []


def test_a_named_block_selects_every_utility_when_its_users_are_unknown():
    got = ci.select(["toolkit/template/blocks/kafka.py"], EXISTING, ci.Facts(block_users=None))
    assert got.items == ["utils/kafkalag", "utils/sqlrun"]


def test_block_users_reads_the_markers_in_each_utility(tmp_path):
    for name, text in (("kafkalag", "# --- kafka block: begin ---\n# --- kafka block: end ---\n"),
                       ("epoch", "print(1)\n")):  # fmt: skip
        item = tmp_path / "utils" / name
        item.mkdir(parents=True)
        (item / "pyproject.toml").write_text(
            f'[tool.kit]\nscript = "{name}.py"\n', encoding="utf-8"
        )
        (item / f"{name}.py").write_text(text, encoding="utf-8")
    (tmp_path / "template" / "blocks").mkdir(parents=True)
    (tmp_path / "template" / "blocks" / "kafka.py").write_text("", encoding="utf-8")
    assert ci.block_users(tmp_path) == {"toolkit/template/blocks/kafka.py": {"utils/kafkalag"}}


@pytest.mark.parametrize(
    "path",
    ["toolkit/template/gen_readmes.py", "toolkit/template/readme_notes.py",
     "toolkit/template/sync_common.py", "toolkit/template/live.sh"],
)  # fmt: skip
def test_template_scripts_run_the_kits_own_tests(path):
    got = pick(path)
    assert got.framework and not got.everything and got.items == []
    assert got.test_paths() == ["tests"]


def test_docs_select_no_tests():
    got = pick("toolkit/README.md", "toolkit/utils/README.md", "toolkit/template/README.md")
    assert got.runs() and got.items == [] and not got.framework and got.test_paths() == []


def test_deleted_item_is_skipped():
    assert pick("toolkit/utils/gone/gone.py").items == []


def test_github_output_lines():
    lines = pick("toolkit/utils/sqlrun/sqlrun.py").github_output()
    assert lines == ["run=true", "everything=false", "framework=false", "items=utils/sqlrun",
                     "names=sqlrun", "tests=tests/test_kit_contract.py utils/sqlrun/tests",
                     'bundle_parts=[{"part":1,"of":1,"names":"sqlrun"}]',
                     'test_parts=[{"part":1,"of":1,'
                     '"tests":"tests/test_kit_contract.py utils/sqlrun/tests"}]']  # fmt: skip


@pytest.mark.parametrize(
    ("count", "runners"),
    [(0, 1), (1, 1), (20, 1), (21, 2), (40, 2), (41, 3), (100, 5), (101, 6), (183, 6)],
)
def test_bundles_are_dealt_over_up_to_six_runners(count, runners):
    names = [f"u{i:03}" for i in range(count)]
    parts = ci.Selection(items=[f"utils/{name}" for name in names]).bundle_parts()
    assert [part["part"] for part in parts] == list(range(1, runners + 1))
    assert {part["of"] for part in parts} == {runners}
    dealt = [part["names"].split() for part in parts]
    assert sorted(name for names_ in dealt for name in names_) == names  # each item once
    assert max(map(len, dealt)) - min(map(len, dealt)) <= 1  # evenly


def _own_tests(toolkit, count: int) -> list[str]:
    (toolkit / "tests").mkdir()
    names = [f"test_own{i:02}.py" for i in range(count)]
    for name in [*names, "tool_harness.py", "conftest.py"]:  # helpers are not dealt
        (toolkit / "tests" / name).write_text("", encoding="utf-8")
    return [f"tests/{name}" for name in names]


def _dealt(parts) -> list[str]:
    return [unit for part in parts for unit in part["tests"].split()]


@pytest.mark.parametrize(
    ("items", "runners"), [(1, 1), (69, 1), (70, 2), (139, 2), (140, 3), (183, 3), (400, 3)]
)
def test_tests_are_dealt_over_up_to_three_windows_runners(tmp_path, items, runners):
    """A kit's change runs the contract checks and its own tests: one unit each."""
    selection = ci.Selection(items=[f"utils/u{i:03}" for i in range(items)])
    parts = selection.test_parts(tmp_path)
    assert [part["part"] for part in parts] == list(range(1, runners + 1))
    assert {part["of"] for part in parts} == {runners}
    units = [part["tests"].split() for part in parts]
    assert max(map(len, units)) - min(map(len, units)) <= 1  # evenly


def test_every_test_of_the_change_runs_in_exactly_one_part(tmp_path):
    own = _own_tests(tmp_path, 27)
    items = sorted(f"{kind}/k{i:03}" for i in range(90) for kind in ("tools", "utils"))
    selection = ci.Selection(everything=True, framework=True, items=items)
    dealt = _dealt(selection.test_parts(tmp_path))
    # test_paths runs the folders whole; the parts run each of their files and items once.
    assert sorted(dealt) == sorted([*own, *(f"{item}/tests" for item in items)])
    assert len(dealt) == len(set(dealt))
    assert selection.test_parts(tmp_path) == selection.test_parts(tmp_path)  # every time


def test_a_framework_change_deals_every_own_test_file(tmp_path):
    own = _own_tests(tmp_path, 5)
    selection = ci.Selection(framework=True, items=["utils/sqlrun"])
    assert _dealt(selection.test_parts(tmp_path)) == [*own, "utils/sqlrun/tests"]
    assert selection.test_paths() == ["tests", "utils/sqlrun/tests"]


def test_a_change_with_no_tests_is_one_part_with_none(tmp_path):
    """The Windows job still runs, to lint and check, and skips its tests step."""
    parts = pick("toolkit/README.md").test_parts(tmp_path)
    assert parts == [{"part": 1, "of": 1, "tests": ""}]


def test_the_real_toolkit_deals_every_kit_and_own_test_file():
    selection = ci.select(list(ci.SHARED[:1]), ci.existing_items())
    dealt = _dealt(selection.test_parts())
    own = sorted(f"tests/{path.name}" for path in (TOOLKIT_DIR / "tests").glob("test_*.py"))
    assert sorted(dealt) == sorted([*own, *(f"{item}/tests" for item in selection.items)])
    assert all((TOOLKIT_DIR / unit).exists() for unit in dealt)  # pytest refuses a missing path


def test_unknown_base_falls_back_to_everything(tmp_path, capsys):
    out = tmp_path / "github_output"
    assert ci.main(["--base", "0" * 64, "--github-output", str(out)]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert "everything=true" in lines and "run=true" in lines
    assert "everything=true" in capsys.readouterr().out


def test_test_helper_selects_the_items_that_import_it():
    facts = ci.Facts(helper_users={"toolkit/tests/sql_checks.py": {"utils/sqlrun", "utils/gone"}})
    got = ci.select(["toolkit/tests/sql_checks.py"], EXISTING, facts)
    assert not got.everything and got.framework and got.items == ["utils/sqlrun"]
    other = ci.select(["toolkit/tests/test_cli.py"], EXISTING, facts)
    assert other.framework and other.items == [] and not other.everything


def test_lock_change_selects_items_whose_packages_changed():
    facts = ci.Facts(lock_items={"utils/kafkalag"}, pyproject_deps_only=True)
    got = ci.select(["toolkit/uv.lock", "toolkit/pyproject.toml"], EXISTING, facts)
    assert not got.everything and got.items == ["utils/kafkalag"]


def test_pyproject_change_outside_dependency_groups_selects_everything():
    facts = ci.Facts(lock_items=set(), pyproject_deps_only=False)
    assert ci.select(["toolkit/pyproject.toml"], EXISTING, facts).everything


LOCK_OLD = """
[[package]]
name = "kit"
version = "0.1.0"
dependencies = [{ name = "confluent-kafka" }, { name = "psycopg" }]

[[package]]
name = "confluent-kafka"
version = "2.6.0"

[[package]]
name = "psycopg"
version = "3.2.0"
dependencies = [{ name = "typing-extensions" }]

[[package]]
name = "typing-extensions"
version = "4.12.0"
"""


def test_lock_changes_follow_the_packages_that_depend_on_them():
    new = LOCK_OLD.replace('version = "4.12.0"', 'version = "4.13.0"') + (
        '\n[[package]]\nname = "Google_Cloud.Storage"\nversion = "3.0.0"\n')  # fmt: skip
    changed = ci.lock_changes(LOCK_OLD, new)
    assert changed == {"typing-extensions", "psycopg", "kit", "google-cloud-storage"}
    deps = {"utils/sqlrun": {"psycopg"}, "utils/kafkalag": {"confluent-kafka"},
            "utils/presign": {"google-cloud-storage"}}  # fmt: skip
    assert ci.lock_items(LOCK_OLD, new, deps) == {"utils/sqlrun", "utils/presign"}


def test_dependency_group_only_change():
    old = '[project]\nname = "kit"\n\n[dependency-groups]\nutils = ["boto3>=1.35,<2"]\n'
    assert ci.deps_only(old, old.replace('"]', '", "tzdata>=2024.1,<2100"]'))
    assert not ci.deps_only(old, old.replace('name = "kit"', 'name = "kit2"'))


def test_item_dependencies_and_helper_users(tmp_path):
    item = tmp_path / "utils" / "s3du"
    (item / "tests").mkdir(parents=True)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tests").mkdir()
    (item / "pyproject.toml").write_text(
        '[project]\ndependencies = ["Boto3>=1.35,<2"]\n', encoding="utf-8"
    )
    (item / "tests" / "test_s3du.py").write_text(
        "from ports import closed_port\n", encoding="utf-8"
    )
    for name in ("ports.py", "sql_checks.py", "test_cli.py"):
        (tmp_path / "tests" / name).write_text("", encoding="utf-8")
    assert ci.item_dependencies(tmp_path) == {"utils/s3du": {"boto3"}}
    assert ci.helper_users(tmp_path) == {"toolkit/tests/ports.py": {"utils/s3du"}}


WORKFLOW = """name: live
on: push
jobs:
  changes:
    name: pick
    steps: []
  sql:
    name: SQL
    needs: changes
    steps:
      - run: bash toolkit/template/live.sh sqlrun 0
  messaging:
    name: Messaging
    needs: changes
    steps:
      - run: |
          live=toolkit/template/live.sh
          bash "$live" kafkalag 0
"""


def test_live_jobs_for_selected_items_only():
    selection = pick("toolkit/utils/kafkalag/kafkalag.py")
    assert ci.pick_live(selection, WORKFLOW, WORKFLOW) == ["messaging"]
    assert ci.pick_live(pick("toolkit/README.md"), WORKFLOW, WORKFLOW) == []


@pytest.mark.parametrize(
    "helper", ["toolkit/tests/live_grpc_server.py", "toolkit/template/with_deps.py"]
)
def test_live_jobs_that_name_a_changed_helper(helper):
    """A live job runs when a file its steps name changes, as a test server does."""
    workflow = WORKFLOW.replace(
        "bash toolkit/template/live.sh sqlrun 0", f"python3 {helper} &\n          live.sh sqlrun 0"
    )
    assert ci.pick_live(pick(helper), workflow, workflow) == ["sql"]
    assert ci.pick_live(pick("toolkit/tests/other.py"), workflow, workflow) == []


def test_live_jobs_whose_steps_changed():
    new = WORKFLOW.replace("sqlrun 0", "sqlrun 0 --all")
    assert ci.pick_live(pick("toolkit/README.md"), new, WORKFLOW) == ["sql"]


@pytest.mark.parametrize("change", ["on: push", "name: pick"])
def test_live_jobs_all_when_triggers_or_picker_change(change):
    new = WORKFLOW.replace(change, change + "ed")
    assert ci.pick_live(pick("toolkit/README.md"), new, WORKFLOW) == ["messaging", "sql"]


def test_live_jobs_all_when_unsure():
    assert ci.pick_live(pick("toolkit/README.md"), WORKFLOW, None) == ["messaging", "sql"]
    shared = pick("toolkit/src/toft_kit/x.py")
    assert ci.pick_live(shared, WORKFLOW, WORKFLOW) == ["messaging", "sql"]


def test_live_jobs_all_when_the_live_helper_changes():
    """Every live job runs its kits through template/live.sh, without the kits changing."""
    assert ci.pick_live(pick("toolkit/template/live.sh"), WORKFLOW, WORKFLOW) == [
        "messaging",
        "sql",
    ]


def test_with_no_kits_nothing_is_selected_but_the_kits_own_tests(tmp_path):
    for folder in ("tools", "utils"):
        (tmp_path / folder).mkdir()
    existing = ci.existing_items(tmp_path)
    got = ci.select(["toolkit/src/toft_kit/cli.py"], existing)
    assert existing == set() and got.items == [] and got.test_paths() == ["tests"]
    assert 'bundle_parts=[{"part":1,"of":1,"names":""}]' in got.github_output()


def test_a_missing_kind_folder_has_no_items(tmp_path):
    assert ci.existing_items(tmp_path) == set()


def test_github_output_names_live_jobs_between_spaces():
    selection = pick("toolkit/utils/sqlrun/sqlrun.py")
    selection.live = ["files", "sql"]
    assert selection.github_output()[-1] == "live= files sql "


@pytest.mark.parametrize(
    "path", [".github/workflows/toolkit-live.yml", ".github/scripts/ci_changes.py"]
)
def test_the_live_workflow_and_the_scope_script_run_the_kits_own_tests(path):
    got = pick(path)
    assert got.runs() and got.framework and not got.everything
    assert got.items == [] and got.test_paths() == ["tests"]


def test_every_shared_path_exists():
    """A shared path that names nothing selects nothing; it hides a rename."""
    repo = TOOLKIT_DIR.parent
    assert [path for path in ci.SHARED if not (repo / path).exists()] == []


def _repo(path):
    """A new git repository at ``path`` with one commit; returns (git, that commit)."""

    def git(*args):
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        return subprocess.run(
            command, cwd=path, capture_output=True, text=True, encoding="utf-8", check=True
        ).stdout.strip()

    git("init", "-q", "--object-format=sha256")
    (path / "tests").mkdir()
    (path / "tests" / "helper.py").write_text("x = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    return git, git("rev-parse", "HEAD")


def test_changed_paths_lists_a_rename_as_both_its_paths(tmp_path, monkeypatch):
    git, base = _repo(tmp_path)
    (tmp_path / "tools").mkdir()
    git("mv", "tests/helper.py", "tools/helper.py")
    git("commit", "-q", "-m", "two")
    monkeypatch.chdir(tmp_path)
    assert ci.changed_paths(base, "HEAD") == ["tests/helper.py", "tools/helper.py"]


def test_changed_paths_lists_an_unusual_name_as_it_is(tmp_path, monkeypatch):
    """git quotes a name with a non-ASCII letter (or a quote, or a tab) unless given -z."""
    git, base = _repo(tmp_path)
    names = ["tools/caf\u00e9.py", "tools/na\u00efve/x.py"]
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "two")
    monkeypatch.chdir(tmp_path)
    assert ci.changed_paths(base, "HEAD") == sorted(names)


def test_the_kinds_and_their_blocks_come_from_kind():
    assert ci.FOLDERS == tuple(kind.folder for kind in Kind) == ("tools", "utils")
    assert ci.BLOCKS == {
        "toolkit/template/kit_common.py": "tools",
        "toolkit/template/kit_util.py": "utils",
    }


def test_it_runs_with_no_package_installed():
    """CI runs it with the runner's python3, before uv or toft_kit is installed."""
    script = TOOLKIT_DIR / "template" / "changed_items.py"
    ran = subprocess.run(
        [sys.executable, "-I", "-S", str(script), "--everything"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=TOOLKIT_DIR.parent,
    )
    assert ran.returncode == 0, ran.stderr
    assert "everything=true" in ran.stdout
