"""How the dataset plugin is installed: main's `main` extra and FIRST_PARTY, its `run`
feature (the drivers a runtime gets), and what main says without it."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

from toft import modules
from toft.core.errors import ErrorCategory, HandlerError

ROOT = Path(__file__).parents[3]
PLUGIN = Path(__file__).parents[1]  # plugins/dataset/


def _project(path: Path) -> dict:
    return tomllib.loads((path / "pyproject.toml").read_text(encoding="utf-8"))


def test_main_installs_the_plugin_with_its_main_extra():
    root = _project(ROOT)
    main = [d.split(">")[0] for d in root["project"]["optional-dependencies"]["main"]]
    assert "toft-dataset" in main and "deltalake" in main  # main writes lakes itself
    assert root["tool"]["uv"]["sources"]["toft-dataset"] == {"workspace": True}
    assert "toft-dataset" not in str(root["project"]["dependencies"])  # never a base one
    assert "dataset" in modules.FIRST_PARTY


def test_its_feature_brings_pyarrow_deltalake_and_duckdb():
    plugin = _project(PLUGIN)
    assert plugin["project"]["dependencies"] == ["toft"]  # the light part needs toft alone
    run = sorted(d.split(">")[0] for d in plugin["project"]["optional-dependencies"]["run"])
    assert run == ["deltalake", "duckdb", "pyarrow"]
    assert set(plugin["tool"]["toft"]["features"]) == {"run"}


class _Missing:
    """A meta-path finder: `toft_dataset` is not installed."""

    def find_spec(self, name, path=None, target=None):
        if name == "toft_dataset":
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


def test_main_without_its_plugins_says_how_to_install_them(monkeypatch):
    monkeypatch.setitem(vars(modules), "MODULES", None)  # recorded: put back afterwards
    del vars(modules)["MODULES"]
    for name in [n for n in sys.modules if n == "toft_dataset" or n.startswith("toft_dataset.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [_Missing(), *sys.meta_path])
    with pytest.raises(HandlerError) as e:
        modules.MODULES  # noqa: B018 - reading it imports the plugins
    assert (e.value.code, e.value.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
    assert "toft-dataset" in e.value.message and "uv sync --extra main" in e.value.hint
