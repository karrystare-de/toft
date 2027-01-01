"""toft.modules: the managing modules, and the first-party plugins imported on first read."""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import toft
from toft import modules
from toft.core.errors import HandlerError

ROOT = Path(__file__).parents[2]


@pytest.fixture
def unread(monkeypatch: pytest.MonkeyPatch) -> object:
    """toft.modules as if nobody had read MODULES yet; as it was again after the test."""
    monkeypatch.setitem(vars(modules), "MODULES", None)  # recorded: put back afterwards
    del vars(modules)["MODULES"]
    return modules


def _plugins_imported() -> list[str]:
    return [name for name in sys.modules if name.startswith("toft_")]


def test_importing_toft_modules_imports_no_plugin(monkeypatch):
    for name in [*_plugins_imported(), "toft.modules"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(toft, "modules", modules)  # the fresh import replaces it
    fresh = importlib.import_module("toft.modules")
    assert fresh is not modules
    assert _plugins_imported() == []
    assert "MODULES" not in vars(fresh)  # built when it is first read


def test_one_managing_module_is_there_without_the_others():
    code = (
        "import sys, toft.modules as m; print(m.managing('vault').name, m.managing('nothing'),"
        "*(one for one in ('toft.storage', 'toft.runs') if one in sys.modules))"
    )
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    assert ran.stdout.split() == ["vault", "None"]


def test_the_managing_modules_are_read_once():
    assert modules.MANAGING is modules.MANAGING
    assert [modules.managing(m.name) for m in modules.MANAGING] == list(modules.MANAGING)
    assert [m.name for m in modules.MANAGING] == list(modules.OWN)


def test_the_first_party_plugins_are_imported_when_modules_is_first_read(unread, monkeypatch):
    monkeypatch.delitem(sys.modules, "toft_echo", raising=False)
    monkeypatch.setattr(modules, "FIRST_PARTY", ("echo",))
    assert "toft_echo" not in sys.modules  # naming it imports nothing
    listed = modules.MODULES
    assert "toft_echo" in sys.modules
    echo = sys.modules["toft_echo"].MODULE
    assert listed == (*modules.MANAGING, echo)
    assert modules.MODULES is listed  # read once, kept


def test_a_list_that_is_given_reads_none_of_toft_s_own(unread, monkeypatch):
    monkeypatch.delitem(sys.modules, "toft_echo", raising=False)
    monkeypatch.setattr(modules, "FIRST_PARTY", ("echo",))
    some = modules.MANAGING[:1]
    assert modules.given(iter(some)) == some and modules.given(()) == ()
    assert "toft_echo" not in sys.modules
    listed = modules.given(None)
    assert listed == (*modules.MANAGING, sys.modules["toft_echo"].MODULE)
    assert modules.given(None) is listed is modules.MODULES


def test_main_lists_the_managing_modules_then_the_first_party_plugins():
    names = [m.name for m in modules.MODULES]
    assert names == [*(m.name for m in modules.MANAGING), *modules.FIRST_PARTY]
    assert "echo" not in names  # a test fixture: tests register it


def _distribution(requirement: str) -> str:
    """A requirement's distribution name, normalized: `toft-dataset>=0.1` is `toft-dataset`."""
    name = re.match(r"[A-Za-z0-9._-]+", requirement).group(0)
    return re.sub(r"[-_.]+", "-", name).lower()


def test_modules_lists_exactly_the_plugins_the_main_extra_installs():
    """MODULES, the main extra and each plugin's `[tool.toft]` table agree: every plugin that
    is not internal is in the main extra and its module in MODULES, and nothing else is."""
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extra = meta["project"].get("optional-dependencies", {}).get("main", [])
    installed = {_distribution(r) for r in extra if _distribution(r).startswith("toft-")}
    installed -= {"toft-kit"}  # the kit command's own code, which the toolkit plugin imports
    expected, packages, internal = [], set(), []
    for path in sorted((ROOT / "plugins").glob("*/pyproject.toml")):
        plugin = tomllib.loads(path.read_text(encoding="utf-8"))
        if plugin["tool"]["toft"].get("internal"):
            internal.append(plugin["tool"]["toft"]["module"])
            continue
        packages.add(_distribution(plugin["project"]["name"]))
        expected.append(plugin["tool"]["toft"]["module"])
    assert "echo" in internal
    assert packages == installed, "fix the main extra"
    managing = {m.name for m in modules.MANAGING}
    plugins = [m.name for m in modules.MODULES if m.name not in managing]
    assert sorted(plugins) == sorted(expected), "list the plugin in toft.modules.FIRST_PARTY"


def test_a_first_party_plugin_that_is_not_installed_says_how_to_install_it(unread, monkeypatch):
    monkeypatch.setattr(modules, "FIRST_PARTY", ("nosuch",))
    with pytest.raises(HandlerError) as e:
        modules.MODULES  # noqa: B018 - reading it imports the plugins
    assert e.value.code == "NOT_INSTALLED" and "toft-nosuch" in e.value.message
    assert "uv sync --all-packages --extra all" in e.value.hint
    assert e.value.__cause__ is None and e.value.__context__ is None  # nothing chained


def test_a_plugin_missing_something_it_imports_raises_that_error(unread, monkeypatch, tmp_path):
    package = tmp_path / "toft_broken"
    package.mkdir()
    (package / "__init__.py").write_text("import toft_no_such_dependency\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "toft_broken", raising=False)
    monkeypatch.setattr(modules, "FIRST_PARTY", ("broken",))
    with pytest.raises(ModuleNotFoundError) as e:
        modules.MODULES  # noqa: B018 - reading it imports the plugins
    assert e.value.name == "toft_no_such_dependency"


def test_any_other_name_is_an_attribute_error():
    with pytest.raises(AttributeError, match="has no attribute 'NOPE'"):
        modules.NOPE  # noqa: B018
