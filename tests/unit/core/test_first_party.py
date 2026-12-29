"""Every first-party plugin is installed the same way (plugins/README.md): main's `main`
extra names it bare with a lower bound only, uv takes it from the workspace, it is never a
base dependency, `toft.modules.FIRST_PARTY` lists it, its light part needs toft alone, its
base feature is its `run` extra and each feature it declares is an extra, and main without
it says how to install it (NOT_INSTALLED)."""

from __future__ import annotations

import sys
import tomllib
from collections.abc import Collection
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from toft import modules
from toft.core.errors import ErrorCategory, HandlerError

ROOT = Path(__file__).parents[3]


def project(folder: Path) -> dict:
    return tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))


MAIN = project(ROOT)


def test_first_party_is_every_workspace_plugin_main_installs():
    sources = MAIN["tool"]["uv"]["sources"]
    installed = sorted(
        folder.name
        for folder in (ROOT / "plugins").iterdir()
        if (folder / "pyproject.toml").is_file()
        and not project(folder)["tool"]["toft"].get("internal", False)
    )
    assert sorted(modules.FIRST_PARTY) == installed
    assert all(sources[f"toft-{name}"] == {"workspace": True} for name in installed)


@pytest.mark.parametrize("name", modules.FIRST_PARTY)
def test_main_s_main_extra_names_the_plugin_bare_with_a_lower_bound(name):
    dist = f"toft-{name}"
    (named,) = [
        r
        for r in map(Requirement, MAIN["project"]["optional-dependencies"]["main"])
        if r.name == dist
    ]
    assert not named.extras and named.marker is None
    assert [s.operator for s in named.specifier] == [">="]  # a cap would block its next release
    assert dist not in [Requirement(r).name for r in MAIN["project"]["dependencies"]]


@pytest.mark.parametrize("name", modules.FIRST_PARTY)
def test_the_plugin_needs_toft_alone_and_each_feature_is_an_extra(name):
    plugin = project(ROOT / "plugins" / name)
    assert plugin["project"]["name"] == f"toft-{name}"
    assert plugin["project"]["dependencies"] == ["toft"]  # the light part imports with it
    extras = plugin["project"]["optional-dependencies"]
    features = plugin["tool"]["toft"]["features"]
    assert "run" in extras and "run" in features  # the base feature `<name>`
    assert set(features) <= set(extras)


class Missing:
    """A meta-path finder: `toft_<name>` is not installed."""

    def __init__(self, package: str) -> None:
        self.package = package

    def find_spec(self, name, path=None, target=None):
        if name == self.package:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


@pytest.mark.parametrize("name", modules.FIRST_PARTY)
def test_main_without_the_plugin_says_how_to_install_it(name, monkeypatch):
    package = f"toft_{name}"
    monkeypatch.setitem(vars(modules), "MODULES", None)  # recorded: put back afterwards
    del vars(modules)["MODULES"]
    for loaded in [n for n in sys.modules if n == package or n.startswith(f"{package}.")]:
        monkeypatch.delitem(sys.modules, loaded)
    monkeypatch.setattr(sys, "meta_path", [Missing(package), *sys.meta_path])
    with pytest.raises(HandlerError) as e:
        modules.MODULES  # noqa: B018 - reading it imports the plugins
    assert (e.value.code, e.value.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
    assert (
        f"toft-{name}" in e.value.message and "uv sync --all-packages --extra all" in e.value.hint
    )


def plugins_named(pyproject: dict, plugins: Collection[str]) -> list[str]:
    """The other plugins (of `plugins`, by name) that `pyproject` depends on, in a dependency,
    an extra or a uv source."""
    own = canonicalize_name(pyproject["project"]["name"])
    reqs = [*pyproject["project"].get("dependencies", [])]
    reqs += [r for rs in pyproject["project"].get("optional-dependencies", {}).values() for r in rs]
    named = {canonicalize_name(Requirement(r).name) for r in reqs}
    named |= {
        canonicalize_name(n) for n in pyproject.get("tool", {}).get("uv", {}).get("sources", {})
    }
    return sorted(named & {canonicalize_name(p) for p in plugins} - {own})


def test_plugins_named_finds_another_plugin_but_not_the_plugin_itself():
    top = {
        "project": {
            "name": "toft-top",
            "dependencies": ["toft"],
            "optional-dependencies": {"run": ["toft-base[run]>=0.1"], "xml": ["toft-top[run]"]},
        },
        "tool": {"uv": {"sources": {"toft": {"workspace": True}, "toft-base": {}}}},
    }
    assert plugins_named(top, ["toft-base", "toft-top"]) == ["toft-base"]


PLUGINS = sorted(f.name for f in (ROOT / "plugins").iterdir() if (f / "pyproject.toml").is_file())


@pytest.mark.parametrize("name", PLUGINS)
def test_a_plugin_depends_on_no_other_plugin(name):
    """A runtime goes stale when a plugin its features name changes, and only then: one it
    got through another plugin would change unseen (plugins/README.md)."""
    dists = [project(ROOT / "plugins" / p)["project"]["name"] for p in PLUGINS]
    assert plugins_named(project(ROOT / "plugins" / name), dists) == []
