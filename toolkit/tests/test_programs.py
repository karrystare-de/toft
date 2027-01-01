"""Where the kit finds uv and git: in PATH's own folders, never in the current one."""

from __future__ import annotations

import os
from pathlib import Path

from toft_kit.programs import find_program


def test_a_program_in_the_current_folder_is_not_the_one_on_path(tmp_path, monkeypatch):
    """A folder from elsewhere may hold a `uv.exe`. Windows looks there first, unless this
    variable says not to."""
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    here, on_path = tmp_path / "here", tmp_path / "on path"
    for folder in (here, on_path):
        folder.mkdir()
        program = folder / ("uv.cmd" if os.name == "nt" else "uv")
        program.write_text("", encoding="utf-8")
        program.chmod(0o755)
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(tmp_path), str(on_path)]))
    found = find_program("uv")
    assert found is not None and Path(found).parent == on_path
    monkeypatch.setenv("PATH", ".")
    assert find_program("uv") is None
