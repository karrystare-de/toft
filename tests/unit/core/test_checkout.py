"""The source checkout main runs from, and how a runtime's features are named: a plugin's name
with its extras in brackets (`db[oracle]`), which storage builds runtimes from and the
runtimes module reads."""

from __future__ import annotations

import pytest

from toft.core.checkout import Described, checkout, described, feature_text, split_feature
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


def test_described_reads_each_folders_project_and_tool_tables(tmp_path):
    _write(
        tmp_path / "plugins" / "db", '[project]\nname = "toft-db"\n\n[tool.toft]\ntitle = "Db"\n'
    )
    _write(tmp_path / "plugins" / "bad", "not [ toml")
    _write(tmp_path / "plugins" / "plain", '[project]\nname = "toft-plain"\n')
    _write(tmp_path / "plugins" / "odd", "[tool]\ntoft = 3\n")
    for hidden in (".cache", "_draft"):  # never a plugin
        _write(tmp_path / "plugins" / hidden, "not [ toml")
    (tmp_path / "plugins" / "notes").mkdir()  # no pyproject.toml: no plugin
    (tmp_path / "plugins" / "README.md").write_text("plugins\n", encoding="utf-8")
    found = described("plugins", "toft", tmp_path)
    assert [d.name for d in found] == ["bad", "db", "odd", "plain"]
    db = found[1]
    assert db == Described(
        name="db",
        file="plugins/db/pyproject.toml",
        project={"name": "toft-db"},
        tool={"title": "Db"},
    )
    assert found[0].problem == "can't be read (TOMLDecodeError)"
    assert found[0].file == "plugins/bad/pyproject.toml"  # where it lies, from the checkout
    assert found[2].problem == "has no [tool.toft] table"
    assert found[3].problem == "has no [tool.toft] table"
    assert described("toolkit/tools", "kit", tmp_path) == []  # no such folder: none


def test_described_reads_main_own_checkout_by_default():
    names = [d.name for d in described("plugins", "toft")]
    assert "echo" in names and all(d.problem is None for d in described("plugins", "toft"))
