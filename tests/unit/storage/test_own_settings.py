"""toft adds nothing to a project that switches off a setting the person has, in whatever file it
is. Above all, a project that toft took over is tested as it was: pytest finds the same tests, with
the same outcome, before toft came and after `storage.create` and `storage.project_update`. The
pytest here is the real one."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from .conftest import err, ok
from .test_own_package import PLAIN, SETUPTOOLS, folder, made
from .test_project_look import d, git, home, put

GOOD, BAD = "def test_it():\n    pass\n", "def test_it():\n    assert False\n"
OUTCOME = re.compile(r"^(\S+::\S+) (PASSED|FAILED|ERROR)", re.MULTILINE)


def outcomes(folder: Path, *options: str) -> dict[str, str]:
    """What a plain `pytest` finds in the folder, each test with how it ended."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "--color=no", *options],
        cwd=folder, env=env | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(folder / "src")},
        capture_output=True, text=True, encoding="utf-8", timeout=100, check=False,
    )  # fmt: skip
    found = {test.replace("\\", "/"): how for test, how in OUTCOME.findall(done.stdout)}
    assert found, done.stdout + done.stderr
    return found


OWN = "testpaths = checks tests\npython_files = test_*.py check_*.py\n"
CHECKS = {"tests/test_a.py": GOOD, "checks/check_b.py": BAD, "other/test_c.py": GOOD}
FLAT = {"pyproject.toml": PLAIN + SETUPTOOLS, "fxtools/__init__.py": ""}
SHAPES = {
    "a test beside the code": FLAT | {"tests/test_a.py": GOOD, "fxtools/tests/test_b.py": BAD},
    "setup.cfg": FLAT | CHECKS | {"setup.cfg": f"[tool:pytest]\n{OWN}"},
    "tox.ini": FLAT | CHECKS | {"tox.ini": f"[tox]\nenvlist = py312\n\n[pytest]\n{OWN}"},
    "pytest.ini": FLAT | CHECKS | {"pytest.ini": f"[pytest]\n{OWN}"},
    "a workspace": {
        "pyproject.toml": PLAIN + '\n[tool.uv.workspace]\nmembers = ["packages/*"]\n',
        "packages/one/tests/test_one.py": GOOD,
        "packages/two/tests/test_two.py": BAD,
    },
    "tests in the package alone": FLAT | {"fxtools/tests/test_b.py": BAD},
    "a package of the scope's name": {
        "pyproject.toml": PLAIN + SETUPTOOLS,
        "src/old/__init__.py": "",
        "tests/test_a.py": GOOD,
        "src/old/checks/test_b.py": BAD,
    },
    "setup.py alone": {
        "setup.py": "from setuptools import setup\nsetup()\n",
        "setup.cfg": f"[metadata]\nname = fx\n\n[tool:pytest]\n{OWN}",
        "fxtools/__init__.py": "",
    }
    | CHECKS,
    "setup.py with a package of the scope's name": {
        "setup.py": "from setuptools import setup\nsetup()\n",
        "old/__init__.py": "",
        "src/old/__init__.py": "",
        "src/old/test_b.py": BAD,
    },
    "no project, and tests": {"loose/test_b.py": BAD, "test_c.py": GOOD, "notes.md": ""},
    "no project, and pytest.ini": {"pytest.ini": f"[pytest]\n{OWN}"} | CHECKS,
}


@pytest.mark.parametrize("shape", SHAPES)
def test_the_projects_tests_run_as_they_did(d, folder, shape):
    for rel, text in SHAPES[shape].items():
        put(folder / rel, text)
    before = outcomes(folder)
    made(d)
    # the whole template measures coverage, with a package that toft's own venv lacks
    options = ("-o", "addopts=") if shape.startswith("no project") else ()
    after = outcomes(folder, *options)
    assert before.items() <= after.items()
    ok(d.dispatch("storage.project_update", scope="old"))
    again = outcomes(folder, *options)
    assert before.items() <= again.items() and again.keys() == after.keys()
    assert ok(d.dispatch("storage.project_update", scope="old"))["added"] == []  # nor a second time


# -- the files that say how a tool works --------------------------------------------------------

TEMPLATES = ("ruff settings", "pytest settings")
KIND = '[project]\nname = "old"\nversion = "1"\n\n[tool.toft]\nkind = "library"\n'
PACKAGE = {"src/old/__init__.py": "", "tests/test_a.py": GOOD, "pyproject.toml": KIND}


@pytest.mark.parametrize(
    ("file", "text", "part"),
    [
        ("pytest.ini", "", "pytest settings"),
        (".pytest.ini", "", "pytest settings"),
        ("pytest.toml", "", "pytest settings"),
        (".pytest.toml", "", "pytest settings"),
        ("tox.ini", "[tox]\n[pytest]\naddopts = -q\n", "pytest settings"),
        ("setup.cfg", "[tool:pytest]\r\naddopts = -q\r\n", "pytest settings"),
        ("ruff.toml", "line-length = 79\n", "ruff settings"),
        (".ruff.toml", "line-length = 79\n", "ruff settings"),
        ("setup.py", "", "build setting"),
        ("setup.cfg", "[metadata]\nname = fx\n", "build setting"),
    ],
)
def test_a_part_that_another_file_says_is_left_out_and_said(d, folder, file, text, part):
    """In a project of toft's own too, which would get every part otherwise."""
    for rel, content in (PACKAGE | {file: text}).items():
        put(folder / rel, content)
    made(d)
    plan = ok(d.dispatch("storage.project_update", scope="old", dry_run=True))
    assert part not in {one["part"] for one in plan["added"]}
    assert [one["why"] for one in plan["left_out"] if one["part"] == part][0].startswith(file)
    assert part not in ok(d.read("storage.project_look", scope="old"))["missing"]
    ok(d.dispatch("storage.project_update", scope="old"))
    tables = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    table = part.split()[0]
    assert table not in tables["tool"] and (table != "build" or "build-system" not in tables)


@pytest.mark.parametrize(
    ("file", "text"),
    [
        ("tox.ini", "[tox]\nenvlist = py312\n"),
        ("tox.ini", "# no [pytest] here\n[tox]\ndescription = as [pytest] has it\n"),
        ("setup.cfg", "[flake8]\nignore = E501\n"),
        ("setup.cfg", "# see [metadata] elsewhere\n[flake8]\nx = [metadata]\n"),
    ],
)
def test_a_file_that_says_nothing_of_a_tool_leaves_out_nothing(d, folder, file, text):
    for rel, content in (PACKAGE | {file: text}).items():
        put(folder / rel, content)
    made(d)
    report = ok(d.dispatch("storage.project_update", scope="old"))
    added = {one["part"] for one in report["added"]}
    # one with a setup.cfg was a project before toft: it is tested as it was
    assert {"ruff settings", "build setting"} <= added
    assert ("pytest settings" in added) is (file == "tox.ini")


@pytest.mark.parametrize(
    ("file", "text"), [("tox.ini", "[pytest]\n"), ("setup.cfg", "[tool:pytest]\n")]
)
def test_a_new_project_over_a_folder_whose_tests_are_set_up_gets_no_second_word_on_them(
    d, folder, file, text
):
    """pytest reads one of the two alone, and the folder was no Python project until now."""
    put(folder / file, text)
    made(d)
    tables = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))["tool"]
    assert "ruff" in tables and "pytest" not in tables


@pytest.mark.parametrize(
    ("file", "text"),
    [
        (".coveragerc", "[run]\nsource = src\n"),
        ("tox.ini", "[coverage:run]\nsource = src\n"),
        ("pyproject.toml", KIND + '\n[tool.coverage.run]\nsource = ["src"]\n'),
    ],
)
def test_what_a_project_says_of_coverage_stands(d, folder, file, text):
    """`--cov=NAME` in pytest's settings would go before the sources that these name."""
    for rel, content in (PACKAGE | {file: text}).items():
        put(folder / rel, content)
    made(d)
    ok(d.dispatch("storage.project_update", scope="old"))
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["pytest"]["ini_options"] == {"testpaths": ["tests"]}


@pytest.mark.parametrize("pyproject", ["", PLAIN], ids=["no pyproject.toml", "one"])
def test_hatch_toml_stands_and_the_build_setting_is_added_beside_it(d, folder, pyproject):
    """hatch.toml says to the same backend where the code is; a table of toft's would be unread."""
    put(folder / "hatch.toml", '[build.targets.wheel]\npackages = ["lib/fx"]\n')
    put(folder / "lib/fx/__init__.py")
    put(folder / "requirements.txt")
    if pyproject:
        put(folder / "pyproject.toml", pyproject)
    made(d)
    ok(d.dispatch("storage.project_update", scope="old"))
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert meta["build-system"]["build-backend"] == "hatchling.build"
    assert "hatch" not in meta["tool"]


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({"fx/__init__.py": ""}, "toft storage project_update old"),
        ({"src/old/__init__.py": ""}, "toft storage project_update old"),
        ({"fx.py": ""}, "[tool.hatch.build.targets.wheel]"),
        ({"setup.py": "", "fx/__init__.py": ""}, "setuptools.build_meta"),
        ({"setup.cfg": "[options]\n", "fx/__init__.py": ""}, "setuptools.build_meta"),
        ({"hatch.toml": "", "lib/fx/__init__.py": ""}, "toft storage project_update old"),
        ("tool.setuptools", "setuptools.build_meta"),
        ("tool.hatch.build", "toft storage project_update old"),
        ("tool.uv.build-backend", '"uv_build"'),
        ("tool.poetry", "poetry.core.masonry.api"),
        ("tool.flit.module", "flit_core.buildapi"),
        ("tool.pdm.build", "pdm.backend"),
        ("tool.maturin", '"maturin"'),
    ],
)
def test_a_build_says_who_writes_the_setting_that_it_lacks(d, folder, files, said):
    """toft, where its own fits, and otherwise the person: `project_update` would add nothing."""
    table = f"\n[{files}]\n" if isinstance(files, str) else ""
    for rel, text in ({} if table else files).items():
        put(folder / rel, text)
    put(folder / "pyproject.toml", PLAIN + table)
    made(d)
    hint = err(d.dispatch("storage.build", scope="old"), "BUILD_SETTING_MISSING").hint
    assert said in hint
    by_toft = "project_update" in hint
    plan = ok(d.dispatch("storage.project_update", scope="old", dry_run=True))
    assert by_toft is ("build setting" in {one["part"] for one in plan["added"]})
    if not by_toft:  # what it says is TOML that a person can paste, and closes the question
        lines = re.findall(r"(requires|build-backend) = (\[[^]]*\]|\"[^\"]*\")", hint)
        assert len(lines) == 2
        text = "\n[build-system]\n" + "".join(f"{key} = {value}\n" for key, value in lines)
        tomllib.loads(PLAIN + table + text)


def test_a_new_project_and_an_older_one_of_toft_s_get_all_they_got(d, home):
    ok(d.dispatch("storage.create", scope="new", kind="project"))
    at = home / "tenants/acme/files/new"
    text = (at / "pyproject.toml").read_text("utf-8")
    options = tomllib.loads(text)["tool"]["pytest"]["ini_options"]
    assert options["testpaths"] == ["tests"] and "--cov=new" in options["addopts"]
    assert "line-length = 100" in text and (at / ".editorconfig").is_file()
    settings = json.loads((at / ".vscode/settings.json").read_text("utf-8"))
    assert settings["python.testing.pytestArgs"] == ["tests"] and "[python]" in settings
    # one made before the template had these
    older = text[: text.index("[tool.ruff]")] + text[text.index("[tool.toft]") :]
    put(at / "pyproject.toml", older)
    report = ok(d.dispatch("storage.project_update", scope="new"))
    assert set(TEMPLATES) <= {one["part"] for one in report["added"]} and not report["left_out"]
    again = tomllib.loads((at / "pyproject.toml").read_text("utf-8"))["tool"]
    assert again["pytest"]["ini_options"] == options


@pytest.mark.parametrize("shape", ["a test beside the code", "a package of the scope's name"])
def test_the_editor_of_a_taken_over_project_keeps_its_owners_settings(d, folder, shape):
    for rel, text in SHAPES[shape].items():
        put(folder / rel, text)
    made(d)
    settings = json.loads((folder / ".vscode/settings.json").read_text("utf-8"))
    assert settings["python.defaultInterpreterPath"].startswith("${workspaceFolder}/.venv/")
    assert not [key for key in settings if "testing" in key or "ormat" in key or key[0] == "["]
    assert not (folder / ".editorconfig").exists()
    assert "line length" not in (folder / "AGENTS.md").read_text("utf-8")
