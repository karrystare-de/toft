"""template/sync_common.py copies the shared blocks into every kit, and --check catches a
copy that was edited in place."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from kit_samples import sync_common, write_sample_toolkit

TOOL = Path("tools", "demo", "demo.py")
UTILITY = Path("utils", "gizmo", "gizmo.py")


def _sync(toolkit: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = toolkit / "template" / "sync_common.py"
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8"
    )


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def test_check_passes_when_every_copy_matches(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    result = _sync(toolkit, "--check")
    assert (result.returncode, result.stdout) == (0, "")


@pytest.mark.parametrize("item", [TOOL, UTILITY])
def test_a_copy_edited_in_place_fails_the_check_until_synced(tmp_path, item):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    script = toolkit / item
    original = script.read_text(encoding="utf-8")
    _edit(script, "MIN_SCRUB_LENGTH = 3", "MIN_SCRUB_LENGTH = 1")

    checked = _sync(toolkit, "--check")
    assert checked.returncode == 1 and checked.stdout == f"{item}: differs\n"
    assert script.read_text(encoding="utf-8") != original  # --check changes nothing

    synced = _sync(toolkit)
    assert (synced.returncode, synced.stdout) == (0, f"{item}: updated\n")
    assert script.read_bytes() == original.encode("utf-8")  # LF line ends on every system
    assert _sync(toolkit, "--check").returncode == 0


def test_each_block_goes_only_to_its_own_kind(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    _edit(toolkit / "template" / "kit_common.py", "CERT_WARN_DAYS = 30", "CERT_WARN_DAYS = 45")
    assert _sync(toolkit, "--check").stdout == f"{TOOL}: differs\n"
    _sync(toolkit)
    assert "CERT_WARN_DAYS = 45" in (toolkit / TOOL).read_text(encoding="utf-8")
    assert "CERT_WARN_DAYS" not in (toolkit / UTILITY).read_text(encoding="utf-8")


def test_a_new_kit_gets_its_block_between_empty_markers(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    script = toolkit / UTILITY
    text = script.read_text(encoding="utf-8")
    block = sync_common.block(text, sync_common.UTIL_BEGIN, sync_common.UTIL_END)
    empty = f"{sync_common.UTIL_BEGIN} ---\n{sync_common.UTIL_END}"
    script.write_text(text.replace(block, empty), encoding="utf-8", newline="\n")
    _sync(toolkit)
    assert script.read_text(encoding="utf-8") == text


def test_a_script_without_markers_is_refused(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    _edit(toolkit / TOOL, sync_common.BEGIN, "# no marker here")
    result = _sync(toolkit, "--check")
    assert result.returncode != 0 and "no kit common markers" in result.stderr


def test_the_committed_kits_are_in_sync():
    assert sync_common.sync(check=True) == [], "run: uv run python template/sync_common.py"
