"""The toolkit's wheel ships the kit package and the kits, never a kit's tests/."""

from __future__ import annotations

import shutil
import zipfile

from kit_samples import write_sample_tool, write_sample_utility
from tool_harness import TOOLKIT_DIR


def test_the_wheel_ships_kits_without_their_tests(tmp_path, monkeypatch):
    from hatchling.builders.wheel import WheelBuilder

    project = tmp_path / "toolkit"
    project.mkdir()
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(TOOLKIT_DIR / name, project / name)
    shutil.copytree(
        TOOLKIT_DIR / "src", project / "src", ignore=shutil.ignore_patterns("__pycache__")
    )
    write_sample_tool(project / "tools")
    write_sample_utility(project / "utils")
    (project / "tools" / "demo" / "tests" / "__pycache__").mkdir()
    (project / "tools" / "demo" / "tests" / "__pycache__" / "x.pyc").write_bytes(b"")
    monkeypatch.chdir(project)

    (wheel,) = WheelBuilder(str(project)).build(
        directory=str(tmp_path / "dist"), versions=["standard"]
    )
    names = zipfile.ZipFile(wheel).namelist()

    assert "toft_kit/cli.py" in names
    assert {"toft_kit/tools/demo/demo.py", "toft_kit/tools/demo/.env"} <= set(names)
    assert {"toft_kit/utils/gizmo/gizmo.py", "toft_kit/utils/gizmo/pyproject.toml"} <= set(names)
    assert [n for n in names if "/tests/" in n or "__pycache__" in n] == []
