"""The source checkout main runs from, and how a runtime's features are named: a plugin's name
with its extras in brackets (`db[oracle]`), which storage builds runtimes from and the
runtimes module reads."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from toft.core import checkout as checkout_module
from toft.core.checkout import (
    KIT_INDEX,
    ProjectFile,
    as_it_is,
    bad_project,
    checkout,
    conflicting,
    declared_conflicts,
    feature_text,
    file_sha256,
    indexed_kits,
    indexed_plugin_extras,
    kit_projects,
    not_a_checkout,
    plugin_project,
    plugin_projects,
    split_feature,
)
from toft.core.errors import HandlerError


def test_checkout_is_the_repository_main_runs_from(tmp_path):
    root = checkout()
    assert root is not None and (root / "src" / "toft" / "core" / "checkout.py").is_file()
    fake = tmp_path / "site-packages" / "toft" / "core" / "checkout.py"
    fake.parent.mkdir(parents=True)
    assert checkout(fake) is None


@pytest.mark.parametrize(
    ("text", "plugin", "extras"),
    [
        ("echo", "echo", frozenset()),
        ("db[oracle]", "db", frozenset({"oracle"})),
        ("db[oracle,mssql]", "db", frozenset({"oracle", "mssql"})),
        (" DB[Oracle] ", "db", frozenset({"oracle"})),
        ("echo[run]", "echo", frozenset()),  # run is always installed when a plugin has it
        ("toolkit[fixed-width]", "toolkit", frozenset({"fixed-width"})),
    ],
)
def test_split_feature(text, plugin, extras):
    assert split_feature(text) == (plugin, extras)


@pytest.mark.parametrize("text", ["", "db[", "db[]", "../x", "db[oracle]x", "-e", "a b"])
def test_split_feature_refuses_what_is_no_feature(text):
    with pytest.raises(HandlerError) as caught:
        split_feature(text)
    assert caught.value.code == "INVALID_PARAMS"
    assert "db[oracle]" in caught.value.hint


def test_feature_text_sorts_the_extras():
    assert feature_text("db", {"oracle", "mssql"}) == "db[mssql,oracle]"
    assert feature_text("echo", ()) == "echo"


def _write(folder, text: str) -> None:
    folder.mkdir(parents=True)
    (folder / "pyproject.toml").write_text(text, encoding="utf-8")


DB = '[project]\nname = "toft-db"\nversion = "0.1.0"\n\n[tool.toft]\ntitle = "Db"\n'


def test_plugin_projects_reads_each_folders_project_and_tool_tables(tmp_path):
    _write(tmp_path / "plugins" / "db", DB)
    _write(tmp_path / "plugins" / "bad", "not [ toml")
    _write(tmp_path / "plugins" / "plain", '[project]\nname = "toft-plain"\nversion = "1"\n')
    _write(tmp_path / "plugins" / "odd", "[tool]\ntoft = 3\n")
    _write(tmp_path / "plugins" / "dyn", '[project]\nname = "toft-dyn"\ndynamic = ["version"]\n')
    for hidden in (".cache", "_draft"):  # never a plugin
        _write(tmp_path / "plugins" / hidden, "not [ toml")
    (tmp_path / "plugins" / "notes").mkdir()  # a folder with no pyproject.toml
    (tmp_path / "plugins" / "README.md").write_text("plugins\n", encoding="utf-8")
    found = {p.name: p for p in plugin_projects(tmp_path)}
    assert list(found) == ["bad", "db", "dyn", "notes", "odd", "plain"]
    assert found["db"] == ProjectFile(
        name="db",
        file=Path("plugins", "db", "pyproject.toml"),  # where it lies, from the checkout
        project={"name": "toft-db", "version": "0.1.0"},
        tool={"title": "Db"},
    )
    assert found["bad"].problem == "can't be read (TOMLDecodeError)"
    assert found["notes"].problem == "is missing: the folder has no pyproject.toml"
    assert found["odd"].problem == "has no [project] table with a name and a version"
    assert found["plain"].problem == "has no [tool.toft] table"
    assert found["plain"].project["name"] == "toft-plain"  # read all the same
    assert found["dyn"].problem == "has no [tool.toft] table"
    # uv reads every plugin's pyproject.toml (the workspace's members): one it can't read
    # stops every runtime change; a missing [tool.toft] table does not
    assert {n for n, p in found.items() if p.stops_uv} == {"bad", "notes", "odd"}
    assert kit_projects(tmp_path) == []  # no toolkit folder: none


def test_kit_projects_reads_tools_then_utilities_and_never_stops_uv(tmp_path):
    _write(
        tmp_path / "toolkit" / "tools" / "zed",
        '[project]\nname = "kit-zed"\nversion = "1"\n\n[tool.kit]\n',
    )
    _write(tmp_path / "toolkit" / "utils" / "abc", "not [ toml")
    (tmp_path / "toolkit" / "tools" / "README.md").write_text("tools\n", encoding="utf-8")
    found = kit_projects(tmp_path)
    assert [(k.name, k.file) for k in found] == [
        ("zed", Path("toolkit", "tools", "zed", "pyproject.toml")),
        ("abc", Path("toolkit", "utils", "abc", "pyproject.toml")),
    ]
    assert found[1].problem == "can't be read (TOMLDecodeError)"
    assert not any(k.stops_uv for k in found)  # kits are no members of uv's workspace


KIT = """[project]
name = "kit-{name}"
version = "1"
dependencies = ["requests>=2"]

[tool.kit]
title = "The {name}"
script = "{name}.py"
"""


def _indexed(root: Path, *names: str) -> None:
    """Kits `names` in checkout `root`, and the index the generator writes of them."""
    held = {}
    for name in names:
        _write(root / "toolkit" / "utils" / name, KIT.format(name=name))
        held[name] = {
            "where": "utils",
            "sha256": file_sha256(root / "toolkit" / "utils" / name / "pyproject.toml"),
            "dependencies": ["requests>=2"],
            "tool": {"title": f"The {name}"},
        }
    index = {"schema_version": 1, "kits": held}
    (root / KIT_INDEX).write_text(json.dumps(index), encoding="utf-8")


def test_the_index_answers_for_the_kits_without_their_files(tmp_path, monkeypatch):
    _indexed(tmp_path, "one", "two")
    monkeypatch.setattr(checkout_module, "_project", lambda *a, **k: pytest.fail("read a file"))
    one, two = indexed_kits(tmp_path)
    assert (one.name, two.name) == ("one", "two")
    assert one.file == Path("toolkit", "utils", "one", "pyproject.toml")
    assert one.project == {"dependencies": ["requests>=2"]} and one.tool == {"title": "The one"}


def test_a_kit_the_index_does_not_know_is_read_and_one_that_is_gone_is_none(tmp_path):
    _indexed(tmp_path, "one", "gone")
    shutil.rmtree(tmp_path / "toolkit" / "utils" / "gone")
    _write(tmp_path / "toolkit" / "utils" / "new", KIT.format(name="new"))
    _write(tmp_path / "toolkit" / "tools" / "one", KIT.format(name="one"))  # not the indexed one
    found = {k.file.as_posix(): k for k in indexed_kits(tmp_path)}
    assert sorted(found) == [
        "toolkit/tools/one/pyproject.toml",
        "toolkit/utils/new/pyproject.toml",
        "toolkit/utils/one/pyproject.toml",
    ]
    assert [bool(k.sha256) for _, k in sorted(found.items())] == [False, False, True]
    assert found["toolkit/utils/new/pyproject.toml"].tool["title"] == "The new"


@pytest.mark.parametrize(
    "text", [None, "not json", "[]", '{"schema_version": 2, "kits": {}}', '{"schema_version": 1}',
             '{"schema_version": 1, "kits": {"one": {"where": "utils"}}}'],
)  # fmt: skip
def test_an_index_that_cannot_be_used_costs_time_and_nothing_else(tmp_path, text):
    _indexed(tmp_path, "one")
    if text is None:
        (tmp_path / KIT_INDEX).unlink()
    else:
        (tmp_path / KIT_INDEX).write_text(text, encoding="utf-8")
    assert indexed_kits(tmp_path) == kit_projects(tmp_path)


def test_the_other_plugins_extras_are_the_indexs_or_their_files(tmp_path):
    more = "\n[project.optional-dependencies]\n{} = []\n"
    _write(tmp_path / "plugins" / "db", DB + more.format("oracle"))
    _write(tmp_path / "plugins" / "toolkit", DB + more.format("mine"))
    assert indexed_plugin_extras(tmp_path, but="toolkit") == {"oracle"}
    (tmp_path / "toolkit").mkdir()
    index = {"schema_version": 1, "kits": {}, "plugin_extras": ["oracle", "sftp"]}
    (tmp_path / KIT_INDEX).write_text(json.dumps(index), encoding="utf-8")
    assert indexed_plugin_extras(tmp_path, but="toolkit") == {"oracle", "sftp"}


def test_a_kits_file_that_changed_since_is_read_again(tmp_path):
    _indexed(tmp_path, "one")
    (one,) = indexed_kits(tmp_path)
    assert as_it_is(tmp_path, one) is one
    file = tmp_path / one.file
    text = file.read_text(encoding="utf-8")
    for newline in ("\n", "\r\n"):  # as git may write it, here or elsewhere
        file.write_text(text, encoding="utf-8", newline=newline)
        assert as_it_is(tmp_path, one) is one
    file.write_text(KIT.format(name="one").replace("The one", "Mine"), encoding="utf-8")
    now = as_it_is(tmp_path, one)
    assert now.tool["title"] == "Mine" and now.sha256 is None
    file.unlink()
    assert "is missing" in as_it_is(tmp_path, one).problem


def test_plugin_project_reads_one_plugin(tmp_path):
    _write(tmp_path / "plugins" / "db", DB)
    assert plugin_project(tmp_path, "db") == plugin_projects(tmp_path)[0]
    assert plugin_project(tmp_path, "nope") is None
    assert plugin_project(tmp_path, "../db") is None  # a name, never a path


def test_bad_project_says_which_file_and_how_to_fix_it(tmp_path):
    _write(tmp_path / "plugins" / "bad", "not [ toml")
    _write(
        tmp_path / "toolkit" / "tools" / "nokit", '[project]\nname = "kit-nokit"\nversion = "1"\n'
    )
    (bad,), (nokit,) = plugin_projects(tmp_path), kit_projects(tmp_path)
    e = bad_project(bad)
    assert e.code == "BAD_PROCESSOR"
    assert e.message.startswith("plugins/bad/pyproject.toml can't be read")
    assert "uv reads every plugin's pyproject.toml" in e.message
    assert "git checkout -- plugins/bad/pyproject.toml" in e.hint and "plugins/README.md" in e.hint
    e = bad_project(nokit)
    assert e.message == "toolkit/tools/nokit/pyproject.toml has no [tool.kit] table"
    assert str(tmp_path) not in e.message + e.hint


def test_not_a_checkout_says_where_to_run_from():
    e = not_a_checkout()
    assert e.code == "NOT_A_CHECKOUT" and "uv sync --all-packages --extra all" in e.hint


def test_main_own_checkout_has_only_usable_plugins():
    ck = checkout()
    assert ck is not None
    found = plugin_projects(ck)
    assert "echo" in [p.name for p in found] and all(p.problem is None for p in found)


CONFLICTS = """
[tool.uv]
conflicts = [
    [{ package = "toft-toolkit", extra = "old" }, { package = "toft-toolkit", extra = "new" }],
    [{ package = "toft-db", extra = "oracle" }, { package = "toft-files" }],
    [{ extra = "all" }, { extra = "main" }],
    [{ package = "toft-db", group = "dev" }, { package = "toft-db", extra = "postgres" }],
    [{ package = "Toft_DB", extra = "Sql-Server" }, { package = "toft.open-api" }],
    [{ package = "toft-mail", extra = "run" }, { package = "toft-lake", extra = "run" }],
    "not a set",
    [7, { package = 7 }],
]
"""


@pytest.mark.parametrize(
    ("features", "clash"),
    [
        (["toolkit[old]", "toolkit[new]"], ("toolkit[old]", "toolkit[new]")),
        (["toolkit[new,old,other]", "db"], ("toolkit[old]", "toolkit[new]")),
        (["files[excel]", "db[oracle,postgres]"], ("db[oracle]", "files")),
        (["db", "files"], ()),  # the extra clashes, and its plugin alone does not
        (["toolkit[old]", "toolkit"], ()),
        (["db[postgres]"], ()),
        # uv reads `_`, `.`, `-` and capitals in a name as one; each is named as it was asked for
        (["db[sql_server]", "open_api[run]"], ("db[sql_server]", "open_api")),
        (["mail", "lake[azure]"], ("mail", "lake")),  # `run` comes with a plugin
        ([], ()),
    ],
)
def test_conflicting_names_the_features_that_can_t_be_installed_together(tmp_path, features, clash):
    (tmp_path / "pyproject.toml").write_text(CONFLICTS, encoding="utf-8")
    assert conflicting(declared_conflicts(tmp_path), features) == clash


@pytest.mark.parametrize("text", [None, "", "[tool]\nuv = 7\n", "[tool.uv]\nconflicts = 7\n", "=("])
def test_a_checkout_that_declares_no_conflicts_has_none(tmp_path, text):
    if text is not None:
        (tmp_path / "pyproject.toml").write_text(text, encoding="utf-8")
    assert declared_conflicts(tmp_path) == []
