"""Main imports every plugin's light part with no driver installed (the design, "Rules every
plugin follows"). CI's `light main` job runs this file with main installed without any plugin
extras; elsewhere an import hook refuses the drivers that are installed."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.dispatch import ModuleSpec

ROOT = Path(__file__).parents[3]
_spec = importlib.util.spec_from_file_location("architecture", ROOT / "scripts" / "architecture.py")
arch = importlib.util.module_from_spec(_spec)
sys.modules["architecture"] = arch  # its dataclasses look their module up there
_spec.loader.exec_module(arch)
DRIVERS = arch.DRIVERS  # the checker's list: one list of drivers


class _Refuse:
    """A meta-path finder that fails every import of a driver, as where it is not installed."""

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in DRIVERS:
            raise ModuleNotFoundError(f"No module named {name!r} (refused by the test)", name=name)
        return None


def _plugin_packages(plugins: Path) -> list[str]:
    """`toft_<name>` of every plugin under `plugins/`, internal ones included."""
    return sorted(p.name for p in plugins.glob("*/src/toft_*") if p.is_dir())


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
        if top in DRIVERS or top.startswith("toft_"):
            del sys.modules[name]
    # toft.modules stays imported and keeps MODULES once read: one built here would hold
    # the fresh plugins' specs after the real ones are back
    registry = saved.get("toft.modules")
    built = vars(registry).get("MODULES") if registry is not None else None
    finder = _Refuse()
    sys.meta_path.insert(0, finder)
    try:
        yield
    finally:
        sys.meta_path.remove(finder)
        for name in set(sys.modules) - set(saved):
            del sys.modules[name]
        sys.modules.update(saved)
        if registry is not None and built is None:
            vars(registry).pop("MODULES", None)
        elif registry is not None:
            registry.MODULES = built


def test_plugins_import_without_drivers(no_drivers):
    packages = _plugin_packages(ROOT / "plugins")
    assert "toft_echo" in packages  # internal plugins count too
    for package in packages:
        module = importlib.import_module(package).MODULE
        assert isinstance(module, ModuleSpec) and module.name
        folder = ROOT / "plugins" / package.removeprefix("toft_") / "src" / package
        for submodule in _light_submodules(folder):
            importlib.import_module(submodule)

    from toft.cli import main

    with pytest.raises(SystemExit) as helped:
        main(["--help"])
    assert helped.value.code == 0


@pytest.mark.parametrize("driver", sorted(DRIVERS))
def test_every_driver_is_refused(no_drivers, driver):
    with pytest.raises(ModuleNotFoundError, match="refused by the test"):
        importlib.import_module(driver)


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
        assert _plugin_packages(tmp_path / "plugins") == ["toft_heavy"]
        assert _light_submodules(folder) == ["toft_heavy.handlers"]
        importlib.import_module("toft_heavy")
        with pytest.raises(ModuleNotFoundError, match="oracledb"):
            importlib.import_module("toft_heavy.handlers")
    finally:
        sys.path.remove(str(folder.parent))
