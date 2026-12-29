"""A project made of a folder that is a Python project already keeps its own package: toft adds
none beside it (setuptools then takes the second for the only one), and no test of one that isn't
there."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from .conftest import err, ok
from .test_project_look import d, git, home, put

PLAIN = '[project]\nname = "fxtools"\nversion = "1.0"\nrequires-python = ">=3.12"\n'
SETUPTOOLS = (
    '\n[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n'
)


@pytest.fixture
def folder(home) -> Path:
    """A folder of the level that toft does not know yet."""
    at = home / "tenants/acme/files/old"
    at.mkdir()
    return at


def files_of(folder: Path) -> set[str]:
    every = (p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    return {rel for rel in every if not rel.startswith(".git/")}


def made(d, **given) -> dict:
    return ok(d.dispatch("storage.create", scope="old", kind="project", **given))


@pytest.mark.parametrize("at", ["fxtools", "src/fxtools"])
@pytest.mark.parametrize("meta", [PLAIN, PLAIN + SETUPTOOLS], ids=["no build", "setuptools"])
@pytest.mark.parametrize("kind", ["library", "script", "experiment", "benchmark"])
def test_a_project_with_a_package_of_its_own_gets_none_beside_it(d, folder, at, meta, kind):
    put(folder / "pyproject.toml", meta)
    put(folder / at / "__init__.py", "RATE = 2\n")
    put(folder / "tests/test_rate.py", "import fxtools\n")
    before = files_of(folder)
    report = made(d, project={"kind": kind})
    new = files_of(folder) - before
    assert not [rel for rel in new if rel.startswith(("src/", "fxtools/", "tests/test_"))]
    assert f"{at}/" in report["note"] and "src/old/" in report["note"]
    assert report["package"] == "fxtools"
    # setuptools refuses to build a project with folders at the top that it doesn't know
    assert {rel.split("/")[0] for rel in new if "/" in rel} <= {
        ".vscode", ".toft", "tests", "benchmarks",
    }  # fmt: skip
    for rel in new:  # none of them speaks of a package, or a folder, that isn't there
        text = (folder / rel).read_text("utf-8")
        assert "src/old" not in text and "import old" not in text and "_old" not in text, rel
        assert rel == ".gitignore" or not re.search("(inputs|outputs|notebooks)/", text), rel
    assert f"`{at}/`" in (folder / "AGENTS.md").read_text("utf-8")
    assert f"`{at}/`" in (folder / "README.md").read_text("utf-8")


@pytest.mark.parametrize(
    ("table", "named"),
    [
        ('[tool.setuptools.packages.find]\nwhere = ["lib"]\n', "[tool.setuptools]"),
        ('[tool.hatch.build.targets.wheel]\npackages = ["lib/fx"]\n', "[tool.hatch.build]"),
        ('[tool.uv.build-backend]\nmodule-root = "lib"\n', "[tool.uv.build-backend]"),
        ("", "in a place of its own"),
    ],
)
def test_where_the_package_is_not_seen_nothing_is_added_and_that_is_said(d, folder, table, named):
    put(folder / "pyproject.toml", PLAIN + SETUPTOOLS + table)
    put(folder / "lib/fx/__init__.py")
    report = made(d, project={"kind": "experiment"})
    assert named in report["note"] and "src/old/" in report["note"]
    assert "src/NAME/" not in report["note"]  # its code is where its owner put it
    assert not (folder / "src").exists() and not (folder / "notebooks/first.ipynb").exists()
    assert list((folder / "tests").iterdir()) == [folder / "tests/conftest.py"]
    assert report["package"] is None
    assert "src/" not in (folder / "AGENTS.md").read_text("utf-8")
    assert "src/" not in (folder / "README.md").read_text("utf-8")


def test_folders_that_hold_no_package_of_the_project_are_not_taken_for_one(d, folder):
    put(folder / "pyproject.toml", PLAIN)
    for name in ("tests", "docs", ".venv/Lib/site-packages/x", "build/lib/fx", "env"):
        put(folder / name / "__init__.py")
    put(folder / "env/pyvenv.cfg")
    put(folder / "conftest.py")
    note = made(d)["note"]
    assert "sees no code" in note and "src/NAME/" in note


def test_a_project_with_setup_py_alone_gets_a_pyproject_that_builds_its_own_packages(d, folder):
    put(folder / "setup.py", "from setuptools import setup\nsetup()\n")
    put(folder / "fxtools/__init__.py")
    put(folder / "fxmore/__init__.py")
    report = made(d)
    assert not (folder / "src").exists() and "fxmore/, fxtools/" in report["note"]
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    wheel = meta["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert wheel["packages"] == ["fxmore", "fxtools"]
    assert "setup.py" in report["note"]  # it is read no more


def test_a_project_with_setup_py_whose_package_is_not_seen_gets_no_build(d, folder):
    put(folder / "setup.cfg", "[metadata]\nname = fx\n")
    report = made(d)
    assert "sees no code" in report["note"] and not (folder / "src").exists()
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert "build-system" not in meta and "hatch" not in meta["tool"]
    assert "pytest" not in meta["tool"]  # it is tested as it was


def test_a_project_whose_package_is_the_templates_own_gets_the_rest(d, folder):
    put(folder / "pyproject.toml", PLAIN)
    put(folder / "src/old/__init__.py")
    report = made(d)
    assert (folder / "tests/test_old.py").is_file() and report["package"] == "old"
    assert "Python project" not in report["note"]


@pytest.mark.parametrize(
    "where",
    ["fxone.py", "src/fx/rates/load.py", "lib/fx/__init__.py", "packages/one/src/one/__init__.py",
     "scripts/load.py"],
)  # fmt: skip
def test_code_that_is_no_package_at_the_usual_place_is_never_told_to_move(d, folder, where):
    put(folder / "pyproject.toml", PLAIN + SETUPTOOLS)
    put(folder / where, "RATE = 2\n")
    before = files_of(folder)
    note = made(d)["note"]
    assert "in a place of its own" in note and "src/NAME/" not in note
    assert not [rel for rel in files_of(folder) - before if rel.endswith(".py")
                and rel != "tests/conftest.py"]  # fmt: skip


def test_a_package_beside_a_requirements_file_is_a_python_project(d, folder):
    put(folder / "requirements.txt", "six>=1.16\n")
    put(folder / "reqs/__init__.py")
    report = made(d)
    assert not (folder / "src").exists() and "reqs/" in report["note"]
    assert report["package"] == "reqs" and "requirements.txt says" not in report["note"]
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["reqs"]


TAKE = "uv add -r requirements.txt"
POETRY = '[tool.poetry]\nname = "fxtools"\n\n[tool.poetry.dependencies]\nsix = "^1.16"\n'
DYNAMIC = PLAIN + 'dynamic = ["dependencies"]\n'


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({"requirements.txt": "six\n"}, TAKE),
        ({"requirements.txt": "six\n", "fx/__init__.py": ""}, TAKE),
        ({"requirements.txt": "six\n", "pyproject.toml": PLAIN}, TAKE),
        ({"requirements.txt": "six\n", "pyproject.toml": "[tool.black]\n"}, TAKE),
        ({"requirements.txt": "six\n", "pyproject.toml": PLAIN + 'dependencies = ["six"]\n'}, ""),
        ({"requirements.txt": "six\n", "pyproject.toml": DYNAMIC}, ""),
        ({"pyproject.toml": PLAIN}, ""),
        ({"pyproject.toml": POETRY}, "migrate-to-uv"),
        ({"pyproject.toml": POETRY, "requirements.txt": "six\n"}, "migrate-to-uv"),
        ({"pyproject.toml": POETRY + "\n" + PLAIN}, ""),
    ],
)
def test_create_says_which_dependencies_uv_would_not_install(d, folder, files, said):
    for rel, text in files.items():
        put(folder / rel, text)
    note = made(d).get("note", "")
    assert said in note if said else not ("uv add" in note or "migrate-to-uv" in note)


def test_a_folder_that_is_no_python_project_gets_the_whole_template(d, folder):
    put(folder / "utils/__init__.py")
    put(folder / "notes.md")
    report = made(d)
    assert (folder / "src/old/__init__.py").is_file() and (folder / "tests/test_old.py").is_file()
    assert report["package"] == "old" and "Python project" not in report["note"]


def test_a_repository_that_is_there_and_a_package_are_both_said(d, folder):
    put(folder / "pyproject.toml", PLAIN)
    put(folder / "fxtools/__init__.py")
    git(folder, "init", "-q")
    note = made(d)["note"]
    assert "git repository" in note and "fxtools/" in note
    assert "src/" not in note.partition("storage git old add ")[2]


# -- what an update adds afterwards --------------------------------------------------------------


def test_an_update_builds_the_projects_own_package_and_adds_no_other(d, folder):
    put(folder / "pyproject.toml", PLAIN)
    put(folder / "fxtools/__init__.py")
    made(d)
    report = ok(d.dispatch("storage.project_update", scope="old"))
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["fxtools"]
    assert "pytest" not in meta["tool"]  # a plain `pytest` finds what it found
    assert [one["part"] for one in report["left_out"]] == ["pytest settings"]
    assert not (folder / "src").exists()
    assert ok(d.dispatch("storage.project_update", scope="old"))["added"] == []


def test_an_update_adds_no_build_setting_where_no_package_is_seen(d, folder):
    """hatchling refuses to build a project whose package it can't find, so `uv sync` would fail."""
    put(folder / "pyproject.toml", PLAIN)
    made(d)
    assert "build setting" not in ok(d.read("storage.project_look", scope="old"))["missing"]
    ok(d.dispatch("storage.project_update", scope="old"))
    meta = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert "build-system" not in meta and "ruff" in meta["tool"]
