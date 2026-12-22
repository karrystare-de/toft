"""Main imports every plugin's light part with no driver installed (the design, "Rules every
plugin follows"). CI's `light main` job runs this file with main installed without any plugin
extras; elsewhere an import hook refuses the drivers that are installed, and what every
plugin's extras beyond `run` install (files' openpyxl and defusedxml)."""

from __future__ import annotations

import importlib
import importlib.util
import re
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.dispatch import ModuleSpec

ROOT = Path(__file__).parents[3]
_spec = importlib.util.spec_from_file_location("architecture", ROOT / "scripts" / "architecture.py")
arch = importlib.util.module_from_spec(_spec)
sys.modules["architecture"] = arch  # its dataclasses look their module up there
_spec.loader.exec_module(arch)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _extra_packages(repo: Path) -> frozenset[str]:
    """The import name of every package a plugin's extras beyond `run` install (`run` is
    what every call of the plugin needs, pyarrow among it, which main has): a runtime that
    reads one format installs them, main never needs them."""
    names = set()
    for folder in arch.plugin_folders(repo):
        project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
        extras = project["project"].get("optional-dependencies", {})
        for extra, requirements in extras.items():
            if extra == "run":
                continue
            for requirement in requirements:
                found = _NAME.match(requirement)
                assert found, requirement
                names.add(found.group().lower().replace("-", "_").replace(".", "_"))
    return frozenset(names)


DRIVERS = arch.DRIVERS  # the checker's list: one list of drivers
REFUSED = DRIVERS | _extra_packages(ROOT)


class _Refuse:
    """A meta-path finder that fails every import of a driver, or of a package a plugin's
    extra installs, as where it is not installed."""

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in REFUSED:
            raise ModuleNotFoundError(f"No module named {name!r} (refused by the test)", name=name)
        return None


def _plugin_packages(repo: Path) -> list[Path]:
    """The package folder of every plugin in `repo`, internal ones included. A plugin laid
    out another way fails here instead of going unimported."""
    packages = [arch.plugin_package(folder) for folder in arch.plugin_folders(repo)]
    elsewhere = [p.relative_to(repo).as_posix() for p in packages if not p.is_dir()]
    assert not elsewhere, (
        f"no package at {', '.join(elsewhere)}: a plugin's package is "
        "plugins/<name>/src/toft_<name>/ (plugins/README.md, Layout)"
    )
    return packages


def _light_submodules(folder: Path) -> list[str]:
    """Every module of a plugin's package outside `types/`, `__init__` left out."""
    names = []
    for path in sorted(folder.rglob("*.py")):
        rel = path.relative_to(folder).with_suffix("")
        if "types" in rel.parts or rel.name == "__init__":
            continue
        names.append(".".join([folder.name, *rel.parts]))
    return names


@pytest.fixture
def no_drivers() -> Iterator[None]:
    """Drivers refused, plugins imported afresh; afterwards sys.modules is as it was."""
    saved = dict(sys.modules)
    for name in list(sys.modules):
        top = name.split(".")[0]
        if top in REFUSED or top.startswith(arch.PLUGIN_PREFIX):
            del sys.modules[name]
    # toft.modules stays imported and keeps MODULES once read: one built here would hold
    # the fresh plugins' specs after the real ones are back
    modules = saved.get(f"{arch.TOP}.modules")
    built = vars(modules).get("MODULES") if modules is not None else None
    finder = _Refuse()
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)
        for name in set(sys.modules) - set(saved):
            del sys.modules[name]
        sys.modules.update(saved)
        if modules is not None and built is None:
            vars(modules).pop("MODULES", None)
        elif modules is not None:
            modules.MODULES = built


def test_plugins_import_without_drivers(no_drivers, capsys):
    packages = _plugin_packages(ROOT)
    assert "toft_echo" in [p.name for p in packages]  # internal plugins count too
    specs = []
    for folder in packages:
        module = importlib.import_module(folder.name).MODULE
        assert isinstance(module, ModuleSpec) and module.name
        specs.append(module)
        for submodule in _light_submodules(folder):
            importlib.import_module(submodule)

    from toft.cli import main

    with pytest.raises(SystemExit) as helped:
        main(["--help"])
    assert helped.value.code == 0
    # completion is built from every plugin too (the internal ones registered as main
    # registers its first-party plugins): their groups, and each one's operations
    from toft import modules

    # set here, never with monkeypatch: the root conftest's monkeypatch is undone after
    # no_drivers, and would put back the MODULES built from the fresh plugins
    modules.MODULES = (*modules.MANAGING, *specs)
    capsys.readouterr()
    assert main(["_complete", ""]) == 0
    offered = capsys.readouterr().out.split()
    assert "tenant" in offered and "echo" in offered, offered
    assert main(["_complete", "echo", ""]) == 0
    assert capsys.readouterr().out.split(), "echo's operations"
    assert main(["completion", "bash"]) == 0


@pytest.mark.parametrize("driver", sorted(REFUSED))
def test_every_driver_is_refused(no_drivers, driver):
    with pytest.raises(ModuleNotFoundError, match="refused by the test"):
        importlib.import_module(driver)


def test_the_extras_beyond_run_are_refused_too():
    """files reads workbooks with openpyxl and XML with defusedxml, in a runtime only."""
    assert {"openpyxl", "defusedxml"} <= _extra_packages(ROOT)
    assert "pyarrow" not in REFUSED  # main's own, in dataset's `run`


def test_a_plugin_that_imports_a_driver_in_its_light_part_fails(no_drivers, tmp_path):
    """What the test catches: a top-level driver import outside `types/`."""
    folder = tmp_path / "plugins" / "heavy" / "src" / "toft_heavy"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("MODULE = None\n", encoding="utf-8")
    (folder / "handlers.py").write_text("import oracledb\n", encoding="utf-8")
    (folder / "types" / "oracle").mkdir(parents=True)
    (folder / "types" / "oracle" / "engine.py").write_text("import oracledb\n", encoding="utf-8")
    sys.path.insert(0, str(folder.parent))
    try:
        assert _plugin_packages(tmp_path) == [folder]
        assert _light_submodules(folder) == ["toft_heavy.handlers"]
        importlib.import_module("toft_heavy")
        with pytest.raises(ModuleNotFoundError, match="oracledb"):
            importlib.import_module("toft_heavy.handlers")
    finally:
        sys.path.remove(str(folder.parent))


def test_a_plugin_with_another_layout_fails_loudly(tmp_path):
    """plugins/flat/toft_flat/ would go unimported, its drivers unseen: it fails instead."""
    (tmp_path / "plugins" / "ok" / "src" / "toft_ok").mkdir(parents=True)
    (tmp_path / "plugins" / "flat" / "toft_flat").mkdir(parents=True)
    with pytest.raises(AssertionError, match="no package at plugins/flat/src/toft_flat"):
        _plugin_packages(tmp_path)
