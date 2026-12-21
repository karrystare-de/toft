"""How the lookups plugin is installed and where it runs: main's `main` extra and
FIRST_PARTY, a base feature that installs nothing more, every operation in main (no runtime
started), and what main says without the plugin."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

import toft_lookups
from toft import modules
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home

from .conftest import CURRENCY, ok

ROOT = Path(__file__).parents[3]
PLUGIN = Path(__file__).parents[1]  # plugins/lookups/


def _project(path: Path) -> dict:
    return tomllib.loads((path / "pyproject.toml").read_text(encoding="utf-8"))


def test_main_installs_the_plugin_with_its_main_extra():
    root = _project(ROOT)
    assert "toft-lookups>=0.1" in root["project"]["optional-dependencies"]["main"]
    assert root["tool"]["uv"]["sources"]["toft-lookups"] == {"workspace": True}
    assert "toft-lookups" not in str(root["project"]["dependencies"])  # never a base one
    assert "lookups" in modules.FIRST_PARTY


def test_its_feature_installs_nothing_but_the_plugin():
    plugin = _project(PLUGIN)
    assert plugin["project"]["dependencies"] == ["toft"]  # the light part needs toft alone
    assert plugin["project"]["optional-dependencies"] == {"run": []}
    assert set(plugin["tool"]["toft"]["features"]) == {"run"}


def test_every_operation_runs_in_main():
    assert {h.name: h.runs_in for h in toft_lookups.MODULE.handlers} == dict.fromkeys(
        (
            "lookups.set",
            "lookups.get",
            "lookups.list",
            "lookups.search",
            "lookups.remove",
            "lookups.doctor",
        ),  # fmt: skip
        "main",
    )


def test_a_real_session_runs_them_all_without_a_runtime(main, capfd):
    ok(main.dispatch("lookups.set", name="currency", data=CURRENCY, tags=("fx",)))
    assert ok(main.dispatch("lookups.get", name="currency")).report["value"] == CURRENCY
    ok(main.dispatch("lookups.list"))
    ok(main.dispatch("lookups.search", text="VND"))
    ok(main.dispatch("lookups.remove", name="currency"))
    assert ok(main.dispatch("runtimes.list")).report["runtimes"] == []
    assert not (TenantContext.at(toft_home(), "t").files_root / "runtimes").exists()
    assert capfd.readouterr().err == ""  # no progress line


class _Missing:
    """A meta-path finder: `toft_lookups` is not installed."""

    def find_spec(self, name, path=None, target=None):
        if name == "toft_lookups":
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


def test_main_without_the_plugin_says_how_to_install_it(monkeypatch):
    monkeypatch.setitem(vars(modules), "MODULES", None)  # recorded: put back afterwards
    del vars(modules)["MODULES"]
    for name in [n for n in sys.modules if n == "toft_lookups" or n.startswith("toft_lookups.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [_Missing(), *sys.meta_path])
    with pytest.raises(HandlerError) as e:
        modules.MODULES  # noqa: B018 - reading it imports the plugins
    assert (e.value.code, e.value.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
    assert "toft-lookups" in e.value.message and "uv sync --extra main" in e.value.hint
