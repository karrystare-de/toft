"""A project's own `pyproject.toml`, which its owner may write as he likes: a value of another
type than toft expects is a problem of that project alone, said with what it should be. No operation
calls it a bug in toft, and the other projects of the level show."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import copy
import json
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from .conftest import err, ok
from .test_project_look import d, fake, home, put

TABLES = (
    "project",
    "build-system",
    "dependency-groups",
    "tool",
    "tool.uv",
    "tool.toft",
    "tool.toft.tasks",
    "tool.toft.env",
    "tool.toft.secrets",
)


@pytest.fixture
def project(home) -> Path:
    return home / "tenants/acme/files/p"


def toml_of(value: Any) -> str:
    """`value` as TOML writes it on one line."""
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{json.dumps(k)} = {toml_of(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml_of, value)) + "]"
    return json.dumps(value)


def written(project: Path, meta: Mapping[str, Any]) -> None:
    text = "".join(f"{json.dumps(key)} = {toml_of(value)}\n" for key, value in meta.items())
    assert tomllib.loads(text) == meta
    put(project / "pyproject.toml", text)


def with_value(meta: Mapping[str, Any], keys: str, value: Any) -> dict[str, Any]:
    """`meta` with `value` at `keys` (a dotted path)."""
    changed = copy.deepcopy(dict(meta))
    *path, last = keys.split(".")
    at = changed
    for key in path:
        at = at.setdefault(key, {})
    at[last] = value
    return changed


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("value", [[{}], 5], ids=["a list of tables", "a number"])
def test_a_table_that_is_none_is_the_problem_of_its_project_alone(d, project, table, value):
    meta = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    written(project, with_value(meta, table, value))
    p, fx = ok(d.read("storage.projects"))["projects"]
    assert fx["problem"] is None and fx["kind"] == "experiment"
    assert p["problem"]["code"] == "BAD_PROJECT" and f"[{table}]" in p["problem"]["message"]
    assert "table" in p["problem"]["message"] and "pyproject.toml" in p["problem"]["hint"]
    looked = d.read("storage.project_look", scope="p")
    assert ok(looked)["scope"] == "p"
    assert [f"[{table}]" in w.message for w in looked.warnings if w.code == "BAD_PROJECT"] == [True]
    for op, given in (("project_update", {"dry_run": True}), ("project_update", {}), ("test", {})):
        assert (
            f"[{table}]"
            in err(d.dispatch(f"storage.{op}", scope="p", **given), "BAD_PROJECT").message
        )


MORE = (
    "dependency-groups.dev",
    "dependency-groups.other",
    "build-system.requires",
    "build-system.build-backend",
    "project.dependencies",
    "project.optional-dependencies",
    "project.optional-dependencies.x",
    "project.scripts",
    "tool.hatch",
    "tool.hatch.build",
    "tool.pytest",
    "tool.ruff",
    "tool.toft.kind",
    "tool.toft.tasks.test",
    "tool.uv.sources",
    "tool.uv.sources.x",
    "tool.uv.index",
    "tool.uv.workspace",
    "tool.uv.workspace.members",
    "tool.uv.dev-dependencies",
    "tool.uv.build-constraint-dependencies",
    "tool.uv.dependency-groups",
    "tool.uv.find-links",
    "tool.uv.package",
)
LOOKS = (
    ("projects", {}),
    ("project_look", {"scope": "p"}),
    ("project_update", {"scope": "p", "dry_run": True}),
    ("doctor", {}),
    ("sync", {"scope": "p"}),
    ("build", {"scope": "p"}),
)


@pytest.mark.parametrize("keys", [*TABLES, *MORE])
def test_no_value_of_another_type_is_called_a_bug(d, project, fake, keys):
    meta = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
    for value in (5, [{}], {"x": 5}):
        written(project, with_value(meta, keys, value))
        for op, given in LOOKS:
            result = d.dispatch(f"storage.{op}", **given)
            said = [*result.errors, *result.warnings]
            assert not [i for i in said if i.code == "UNEXPECTED_ERROR"], (op, value)


# -- what is no TOML -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wrong", "line", "table"),
    [
        ('[project]\nname = "p\nversion = "1"\n', "line 2", "[project]"),
        ('[project]\n\n[tool.toft.tasks]\ntest = pytest\n', "line 4", "[tool.toft.tasks]"),
        ('[project]\nname = "p"\n[[tool.uv.index]]\nurl = \n', "line 4", "[tool.uv.index]"),
        ('[project]\n[project]\n', "line 2", "[project]"),
        ('name = = 5\n', "line 1", None),
        ('[project]\nname = "p\n\n[tool.ruff]\nline-length = 9\n', "line 2", "[project]"),
        ('[project]\n\n[tool.toft\nkind = "script"\n', "line 3", "[tool.toft]"),
        ('[project]\nx = [\n  [77],\n  y\n]\n', "line 4", "[project]"),
        ('[project]\ndependencies = [\n  "requests",\n', "end", "[project]"),
    ],
)  # fmt: skip
def test_a_mistake_in_the_toml_names_its_line_and_its_table(d, project, wrong, line, table):
    put(project / "pyproject.toml", wrong)
    for op, given in (("test", {}), ("project_update", {"dry_run": True}), ("build", {})):
        e = err(d.dispatch(f"storage.{op}", scope="p", **given), "BAD_PROJECT")
        assert "pyproject.toml" in e.message and "not valid TOML" in e.message and line in e.message
        assert line in e.hint and "[tool.toft] in" not in e.hint
        assert table is None or f"in {table}" in e.hint
    problem = ok(d.read("storage.projects"))["projects"][0]["problem"]
    assert line in problem["message"] and line in problem["hint"]


def test_a_mistake_says_nothing_of_what_the_line_holds(d, project):
    put(project / "pyproject.toml", "[tool.toft.env]\nTOKEN = hunter2-quibble\n")
    e = err(d.dispatch("storage.test", scope="p"), "BAD_PROJECT")
    assert "hunter2" not in repr(e) and "TOKEN" not in repr(e)


@pytest.mark.parametrize(
    "wrong",
    [
        "x = {hunter2 = 1, hunter2 = 2}",  # a value that stands where a name does
        "[a]\n[a.hunter2]\n[a.hunter2]\n[b]",
        "y = [1]\n[[tool.toft.env.y.hunter2]]\n[b]",
    ],
)
def test_a_mistake_that_python_itself_quotes_is_told_without_it(d, project, wrong):
    text = f"[tool.toft.env]\n{wrong}\n"
    with pytest.raises(tomllib.TOMLDecodeError, match="hunter2"):
        tomllib.loads(text)
    put(project / "pyproject.toml", text)
    for op in ("test", "project_update"):
        e = err(d.dispatch(f"storage.{op}", scope="p"), "BAD_PROJECT")
        assert "hunter2" not in e.message  # the hint may name the table that the line is in


@pytest.mark.parametrize(
    "text",
    [
        "x = " + "[" * 4000 + "]" * 4000,
        f"[{'.'.join('a' * 4000)}]",  # Python 3.12.10 reads it, and a later one doesn't
        f"[{'.'.join('a' * 200)}]",  # each Python reads it, and uv doesn't
        "x = " + "[" * 200 + "]" * 200,
    ],
    ids=["lists", "a long name", "a name of 200 parts", "200 lists"],
)
def test_a_file_nested_beyond_reading_is_the_problem_of_its_project_alone(d, project, text):
    """No person writes one; a repository from elsewhere may have it."""
    ok(d.dispatch("storage.create", scope="q", kind="project"))
    put(project / "pyproject.toml", text)
    e = err(d.dispatch("storage.test", scope="p"), "BAD_PROJECT")
    assert "nested" in e.message
    listed = {p["scope"]: p["problem"] for p in ok(d.read("storage.projects"))["projects"]}
    assert listed["q"] is None and listed["p"]["code"] == "BAD_PROJECT"
    told = [w for w in d.dispatch("storage.doctor").warnings if w.code == "BAD_PROJECT"]
    assert len(told) == 1 and told[0].message.startswith("p: ")


def test_the_status_says_a_missing_python_version_once(d, project, fake):
    (project / ".python-version").unlink()
    said = [w for w in d.dispatch("storage.project_status", scope="p").warnings
            if ".python-version" in w.message]  # fmt: skip
    assert len(said) == 1


NO_BUILD = '[project]\nname = "p"\nversion = "1"\nrequires-python = ">=3.12"\n'
BUILT = '\n[build-system]\nrequires = ["%s"]\nbuild-backend = "%s"\n'


@pytest.mark.parametrize(
    "text",
    [
        NO_BUILD,
        NO_BUILD + BUILT % ("uv_build", "uv_build"),
        NO_BUILD + BUILT % ("hatchling", "hatchling.build") + "\n[tool.uv]\npackage = false\n",
    ],
    ids=["no build", "uv's own", "no package"],
)
def test_a_byte_order_mark_is_read_past_as_uv_does(d, project, fake, text):
    """Windows PowerShell 5 begins a file with one (`Set-Content -Encoding utf8`)."""
    put(project / "pyproject.toml", "\ufeff" + text)
    assert ok(d.read("storage.projects"))["projects"][0]["problem"] is None
    ok(d.dispatch("storage.sync", scope="p"))


def test_an_update_leaves_the_byte_order_mark_out(d, project, fake):
    path = project / "pyproject.toml"
    put(path, "\ufeff" + NO_BUILD)
    ok(d.dispatch("storage.project_update", scope="p"))  # the build setting is hatchling's
    now = path.read_text("utf-8")
    assert now.startswith(NO_BUILD.rstrip()) and "hatchling" in now
    ok(d.dispatch("storage.sync", scope="p"))


@pytest.mark.parametrize(
    "build",
    [BUILT % ("hatchling", "hatchling.build"), '\n[build-system]\nrequires = ["setuptools"]\n'],
    ids=["hatchling", "none named"],
)
def test_a_byte_order_mark_that_the_build_would_not_read_is_named(d, project, fake, build):
    """uv reads past it, then hatchling and setuptools read the file as Python does: "Invalid
    statement (at line 1, column 1)"."""
    put(project / "pyproject.toml", "\ufeff" + NO_BUILD + build)
    e = err(d.dispatch("storage.sync", scope="p"), "BAD_PROJECT")
    assert "byte order mark" in e.message and "Save with Encoding" in e.hint
    assert "byte order mark" in ok(d.read("storage.projects"))["projects"][0]["problem"]["message"]
    assert not fake.calls


# -- what is gone --------------------------------------------------------------------------------

STARTS = (
    ("run", {"task": "load"}),
    ("test", {}),
    ("lint", {}),
    ("sync", {}),
    ("lock", {}),
    ("add", {"packages": ["requests"]}),
    ("build", {}),
)


@pytest.mark.parametrize(("op", "given"), STARTS)
def test_a_project_without_its_pyproject_says_so_and_how_to_get_it_back(
    d, project, fake, op, given
):
    (project / "pyproject.toml").unlink()
    e = err(d.dispatch(f"storage.{op}", scope="p", **given), "BAD_PROJECT")
    assert "p has no pyproject.toml" in e.message
    assert "toft storage git p -- restore pyproject.toml" in e.hint
    assert not fake.calls


@pytest.mark.parametrize(("op", "given"), STARTS)
def test_a_project_without_its_folder_says_so(d, project, fake, op, given):
    project.rename(project.with_name("elsewhere"))
    e = err(d.dispatch(f"storage.{op}", scope="p", **given), "SCOPE_FOLDER_MISSING")
    assert "p" in e.message and e.hint and not fake.calls


def test_the_doctor_and_the_look_name_a_pyproject_that_is_gone(d, project):
    (project / "pyproject.toml").unlink()
    (found,) = [w for w in d.dispatch("storage.doctor").warnings if w.code == "BAD_PROJECT"]
    assert "p has no pyproject.toml" in found.message and "restore pyproject.toml" in found.hint
    looked = d.read("storage.project_look", scope="p")
    assert ok(looked)["tasks"] is None
    assert [w.message for w in looked.warnings if w.code == "BAD_PROJECT"] == [
        "p has no pyproject.toml"
    ]
