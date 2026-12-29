"""scripts/affected_tests.py: the tests a change can affect (AGENTS.md, "Tests")."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "scripts" / "affected_tests.py"
_spec = importlib.util.spec_from_file_location("affected_tests", SCRIPT)
mod = importlib.util.module_from_spec(_spec)
sys.modules["affected_tests"] = mod  # its dataclasses look their module up there
_spec.loader.exec_module(mod)

PLUGINS = ["plugins/db/tests", "plugins/echo/tests"]
ALL_TESTS = [*PLUGINS, "tests/e2e", "tests/unit"]
# the tests that import every plugin
PLUGIN_IMPORTERS = [
    "tests/unit/core/test_light_main.py",
    "tests/unit/core/test_plugin_readmes.py",
    "tests/unit/dispatch/test_inline.py",
    "tests/unit/test_modules.py",
]
DOCUMENTS = [
    "tests/unit/test_design.py",
    "tests/unit/test_every_command.py",
    "tests/unit/test_every_install.py",
    "tests/unit/test_every_link.py",
    "tests/unit/test_every_word.py",
    "tests/unit/test_readme.py",
]
SOURCES = [  # the tests that read each help and hint
    "tests/unit/test_every_command.py",
    "tests/unit/test_every_help.py",
    "tests/unit/test_every_install.py",
    "tests/unit/test_every_word.py",
]
INLINE = ["plugins/echo/tests/test_echo.py"]  # a plugin's tests run through toft.testing


def ANY(_path: str) -> bool:
    return True


@dataclass(frozen=True)
class FakeCheckout:
    """A checkout with these plugins' tests, where `exists` says which paths are there."""

    exists: Callable[[str], bool] = ANY

    def plugin_tests(self) -> list[str]:
        return PLUGINS

    def inline_tests(self) -> list[str]:
        return INLINE

    def tests_naming(self, document: str) -> list[str]:
        return ["tests/unit/core/test_ci.py"] if document == "docs/developing.md" else []


def _affected(*changed: str, exists=ANY) -> list[str]:
    return mod.affected(list(changed), FakeCheckout(exists))


# -- the rules -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changed",
    ["src/toft/storage/x.py", "src/toft/storage/types/local/e.py", "tests/unit/storage/test_a.py"],
)
def test_a_modules_source_or_unit_tests_select_its_test_folder(changed):
    is_source = changed.startswith("src/")
    read = SOURCES if is_source else []
    e2e = ["tests/e2e"] if is_source else []  # storage: the end-to-end test too
    assert _affected(changed) == [*e2e, "tests/unit/storage", *read]
    assert _affected(changed.replace("storage", "notebook")) == ["tests/unit/notebook", *read]


@pytest.mark.parametrize("changed", ["plugins/db/src/toft_db/x.py", "plugins/db/pyproject.toml"])
def test_a_plugins_files_select_its_tests_and_the_tests_that_import_every_plugin(changed):
    read = SOURCES if changed.endswith(".py") else []
    expected = ["plugins/db/tests", *INLINE, *sorted([*PLUGIN_IMPORTERS, *read])]
    assert _affected(changed) == expected


def test_a_plugins_own_inline_tests_run_with_its_folder():
    changed = "plugins/echo/src/toft_echo/x.py"
    assert _affected(changed) == ["plugins/echo/tests", *sorted([*PLUGIN_IMPORTERS, *SOURCES])]


def test_a_plugins_tests_select_themselves():
    assert _affected("plugins/db/tests/test_a.py") == ["plugins/db/tests"]


def test_a_plugins_readme_selects_the_test_that_keeps_it_current():
    own = ["plugins/db/tests/test_readme.py", "tests/unit/core/test_plugin_readmes.py"]
    assert _affected("plugins/db/README.md") == [*own, *DOCUMENTS]


def test_a_path_inside_another_selected_folder_is_left_out():
    both = _affected("plugins/db/README.md", "scripts/x.py")
    assert both == ["plugins/db/tests/test_readme.py", "tests/unit/core", *DOCUMENTS]
    assert _affected("plugins/db/x.py", "tests/unit/core/test_a.py") == [
        "plugins/db/tests",
        *INLINE,
        "tests/unit/core",
        "tests/unit/dispatch/test_inline.py",
        *SOURCES,
        "tests/unit/test_modules.py",
    ]


@pytest.mark.parametrize(
    "changed",
    [
        "src/toft/core/catalog.py",
        "src/toft/dispatch/dispatcher.py",
        "src/toft/contracts/result.py",
        "src/toft/__init__.py",  # the toft package's own files
        "src/toft/modules.py",
    ],
)
def test_a_core_change_selects_every_unit_test_and_every_plugins_tests(changed):
    assert _affected(changed) == [*PLUGINS, "tests/unit"]
    # what else changed is inside that, and the end-to-end test stays out
    assert _affected(changed, "src/toft/notebook/x.py", "plugins/db/x.py") == [
        *PLUGINS,
        "tests/unit",
    ]


@pytest.mark.parametrize("module", ["runtimes", "storage"])
def test_a_runtimes_or_storage_change_selects_the_end_to_end_tests_too(module):
    assert _affected(f"src/toft/{module}/x.py") == ["tests/e2e", f"tests/unit/{module}", *SOURCES]
    with_core = _affected(f"src/toft/{module}/x.py", "src/toft/core/ids.py")
    assert with_core == [*PLUGINS, "tests/e2e", "tests/unit"]


@pytest.mark.parametrize("changed", ["pyproject.toml", "uv.lock", "conftest.py"])
def test_the_project_files_and_the_root_conftest_select_everything(changed):
    assert _affected(changed) == ALL_TESTS


@pytest.mark.parametrize(
    "changed",
    [
        ["docs/superpowers/specs/2026-12-13-toft-design.md"],
        ["README.md", "AGENTS.md", "GLOSSARY.md", "docs/adr/0001-local-runtimes-before-docker.md"],
        ["src/toft/core/README.md", "src/toft/storage/README.md", "plugins/README.md"],
        ["tests/unit/README.md"],
    ],
)
def test_docs_only_select_the_tests_that_read_them(changed):
    assert _affected(*changed) == DOCUMENTS


def test_a_document_selects_the_tests_that_name_it_too():
    assert _affected("docs/developing.md") == ["tests/unit/core/test_ci.py", *DOCUMENTS]


@pytest.mark.parametrize(
    ("document", "tests"),
    [
        ("docs/developing.md", ["tests/unit/core/test_ci.py"]),  # by its path
        ("AGENTS.md", ["tests/unit/core/test_ci.py"]),
        ("console/README.md", ["tests/unit/core/test_ci.py"]),
        ("src/toft/core/README.md", ["tests/unit/core/test_dsl.py"]),  # ROOT / "src" / "toft" / ...
        ("plugins/README.md", ["tests/unit/dispatch/test_http.py"]),
        (
            "src/toft/runtimes/README.md",
            ["tests/unit/runtimes/test_executor.py"],
        ),  # beside a module
        ("plugins/dataset/README.md", ["plugins/dataset/tests/test_constant_rules.py"]),
        ("plugins/httpapi/README.md", ["plugins/mail/tests/test_readme.py"]),  # of another plugin
    ],
)
def test_the_tests_that_name_a_document_are_found_in_this_checkout(document, tests):
    found = mod.CheckoutFolder().tests_naming(document)
    assert set(tests) <= set(found)
    assert len(found) < 9, "so many can't all read it"


def test_the_root_readme_is_no_readme_of_a_project_that_a_test_makes():
    assert mod.CheckoutFolder().tests_naming("README.md") == ["tests/unit/test_readme.py"]


def test_a_kit_selects_nothing_as_the_toolkits_own_tests_run_from_its_folder():
    assert _affected("toolkit/tools/oracle/oracle.py") == []


def test_the_scripts_and_ci_select_the_core_tests_that_cover_them():
    assert _affected("scripts/affected_tests.py") == ["tests/unit/core"]
    assert _affected(".github/workflows/ci.yml") == ["tests/unit/core"]
    assert _affected(".github/scripts/ci_changes.py") == ["tests/unit/core"]


def test_the_console_s_front_end_has_checks_of_its_own_and_its_built_page_the_server_s():
    """`npm run check` in console/ is no pytest run."""
    assert _affected("console/package-lock.json", "console/tests/page.ts") == []
    # but a command that a page shows is held to toft's own
    pages = ["tests/unit/test_every_command.py", "tests/unit/test_every_install.py"]
    assert _affected("console/src/App.vue") == pages
    assert _affected("src/toft/console/web/index.html") == ["tests/unit/console"]
    # the scripts that start it are tested with its command
    install = ["tests/unit/test_every_install.py", "tests/unit/test_readme.py"]
    assert _affected("run.sh") == _affected("run.bat") == ["tests/unit/console", *install]


def test_what_the_install_lays_beside_the_kernels_selects_the_notebooks_tests():
    assert _affected("etc/ipython/ipython_kernel_config.py") == ["tests/unit/notebook"]


def test_the_stored_test_times_select_the_tests_of_the_ci_split():
    assert _affected("tests/durations.json") == ["tests/unit/core/test_ci_split.py"]


def test_a_test_file_at_the_top_of_the_unit_tests_selects_itself():
    assert _affected("tests/unit/test_modules.py") == ["tests/unit/test_modules.py"]
    # a conftest or helper there reaches every unit test
    assert _affected("tests/unit/conftest.py") == [*PLUGINS, "tests/unit"]


def test_the_end_to_end_tests_select_themselves():
    assert _affected("tests/e2e/test_runtime.py") == ["tests/e2e"]


def test_only_paths_that_exist_are_selected():
    """pytest refuses a path that does not exist, so a folder not there yet is left out; a
    module without its own tests runs every unit test instead."""
    there = {"tests/unit", "tests/unit/a", *PLUGINS}.__contains__
    assert _affected("src/toft/a/x.py", "tests/unit/gone/test_t.py", exists=there) == [
        "tests/unit/a"
    ]
    assert _affected("tests/unit/a/test_deleted.py", exists=there) == ["tests/unit/a"]
    assert _affected("src/toft/storage/x.py", exists=there) == [*PLUGINS, "tests/unit"]
    assert _affected("plugins/gone/tests/test_x.py", exists=there) == []
    assert _affected("uv.lock", exists=there) == [*PLUGINS, "tests/unit"]  # no tests/e2e yet


def test_the_unit_and_plugin_tests_are_read_from_this_checkout():
    checkout = mod.CheckoutFolder()
    assert "plugins/echo/tests" in checkout.plugin_tests()
    assert mod.unit_and_plugin_tests(checkout) == sorted(["tests/unit", *checkout.plugin_tests()])
    named = [*PLUGIN_IMPORTERS, *DOCUMENTS, *SOURCES]
    assert all(checkout.exists(p) for p in named)  # the names are right
    assert "plugins/echo/tests/test_echo.py" in checkout.inline_tests()


# -- the script, against git -----------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout.strip()


def _write(repo: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A checkout with this script, on a branch `work` cut from `main`."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main", "--object-format=sha256")
    for script in (  # the script, the scripts it loads, and what they read
        "scripts/affected_tests.py",
        "scripts/architecture.py",
        ".github/scripts/ci_changes.py",
        "src/toft/__init__.py",  # the architecture checker reads toft's roots there
    ):
        (path / script).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / script, path / script)
    _write(
        path,
        {
            "README.md": "# r\n",
            "src/toft/a/x.py": "x = 1\n",
            "src/toft/b/old.py": "y = 1\n",
            "tests/unit/a/test_x.py": "",
            "tests/unit/b/test_y.py": "",
            "tests/unit/c/test_z.py": "",
            "plugins/p/tests/test_p.py": "",
        },
    )
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "base")
    _git(path, "checkout", "-q", "-b", "work")
    return path


def _select(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(repo / "scripts" / "affected_tests.py")],
        cwd=repo / "tests",  # anywhere in the checkout
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_the_script_diffs_against_the_branch_base_and_counts_untracked_files(repo):
    _write(repo, {"src/toft/a/x.py": "x = 2\n"})
    _git(repo, "commit", "-q", "-am", "committed on the branch")
    _git(repo, "checkout", "-q", "main")
    _write(repo, {"tests/unit/b/test_y.py": "x = 1\n"})  # main moved on: not this branch's
    _git(repo, "commit", "-q", "-am", "on main")
    _git(repo, "checkout", "-q", "work")
    _write(repo, {"tests/unit/c/test_z.py": "x = 1\n"})  # changed, not committed
    _write(repo, {"plugins/p/src/toft_p/new.py": ""})  # untracked

    result = _select(repo)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "plugins/p/tests tests/unit/a tests/unit/c\n"


def test_a_moved_file_counts_its_old_place_too(repo):
    _git(repo, "mv", "src/toft/b/old.py", "src/toft/a/new.py")
    _git(repo, "commit", "-q", "-m", "move")
    assert _select(repo).stdout == "tests/unit/a tests/unit/b\n"


def test_a_non_ascii_file_name_is_read_as_it_is(repo):
    _write(repo, {"src/toft/b/café.py": ""})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a name git would quote")
    _write(repo, {"src/toft/a/née.py": ""})  # untracked
    assert _select(repo).stdout == "tests/unit/a tests/unit/b\n"


def test_a_docs_only_change_prints_nothing(repo):
    _write(repo, {"README.md": "# r2\n", "docs/new.md": "x\n"})
    result = _select(repo)
    assert (result.returncode, result.stdout) == (0, "")
    assert "no affected tests" in result.stderr


def test_with_no_main_to_compare_with_it_selects_what_a_core_change_selects(repo):
    _git(repo, "branch", "-q", "-m", "main", "trunk")
    result = _select(repo)
    assert (result.returncode, result.stdout) == (0, "plugins/p/tests tests/unit\n")
    assert "no main branch" in result.stderr
