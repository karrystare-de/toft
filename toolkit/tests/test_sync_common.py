"""template/sync_common.py copies the shared blocks into every kit, and --check catches a
copy that was edited in place."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from kit_contract import COMMON_UTIL_CODES, raised_codes
from kit_samples import sync_common, write_sample_toolkit
from tool_harness import load_path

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


WIDGET = '''\
"""A named block for the sample utility."""

from __future__ import annotations

# --- widget block: begin (from template/blocks/widget.py; do not edit) ---
WIDGET_SIZE = 3
# --- widget block: end ---
'''


def _carry_widget(toolkit: Path) -> Path:
    """Write template/blocks/widget.py and give the sample utility its empty markers."""
    (toolkit / "template" / "blocks").mkdir(exist_ok=True)
    (toolkit / "template" / "blocks" / "widget.py").write_text(
        WIDGET, encoding="utf-8", newline="\n"
    )
    script = toolkit / UTILITY
    _edit(
        script,
        "\ndef main(",
        "\n# --- widget block: begin ---\n# --- widget block: end ---\n\n\ndef main(",
    )
    return script


def test_a_named_block_goes_only_to_the_utilities_that_carry_it(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    script = _carry_widget(toolkit)
    assert _sync(toolkit, "--check").stdout == f"{UTILITY}: differs\n"
    assert (_sync(toolkit).returncode, _sync(toolkit, "--check").returncode) == (0, 0)
    assert "WIDGET_SIZE = 3\n# --- widget block: end ---" in script.read_text(encoding="utf-8")
    assert "WIDGET_SIZE" not in (toolkit / TOOL).read_text(encoding="utf-8")

    _edit(script, "WIDGET_SIZE = 3", "WIDGET_SIZE = 4")  # a copy edited in place
    assert _sync(toolkit, "--check").stdout == f"{UTILITY}: differs\n"
    _sync(toolkit)
    assert "WIDGET_SIZE = 3" in script.read_text(encoding="utf-8")


def test_a_named_block_without_a_template_is_refused(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    _edit(
        toolkit / UTILITY,
        "\ndef main(",
        "\n# --- gadget block: begin ---\n# --- gadget block: end ---\n\n\ndef main(",
    )
    result = _sync(toolkit, "--check")
    assert result.returncode == 2
    assert "gizmo.py: no template/blocks/gadget.py for its gadget block" in result.stderr


def test_a_named_block_without_its_end_marker_is_refused(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    script = _carry_widget(toolkit)
    _edit(script, "# --- widget block: end ---\n", "")
    result = _sync(toolkit, "--check")
    assert result.returncode == 2 and "no widget block markers" in result.stderr


def test_named_blocks_lists_each_template_and_a_script_names_the_blocks_it_carries(tmp_path):
    toolkit = write_sample_toolkit(tmp_path / "toolkit")
    _carry_widget(toolkit)
    blocks = sync_common.named_blocks(toolkit / "template" / "blocks")
    widget = next(b for b in blocks if b.name == "widget")
    assert widget.template == toolkit / "template" / "blocks" / "widget.py"
    assert sync_common.carried_blocks((toolkit / UTILITY).read_text(encoding="utf-8")) == ["widget"]
    assert sync_common.carried_blocks((toolkit / TOOL).read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("named", sync_common.named_blocks(), ids=lambda b: b.name)
def test_each_named_block_lists_the_codes_it_raises(named, monkeypatch):
    """A carrier's README lists a block's codes through the block's one <NAME>_ERRORS table,
    which the carrier's ERRORS holds; codes every utility has are listed already."""
    monkeypatch.syspath_prepend(str(named.template.parent.parent))  # for kit_util
    module = load_path(f"block_{named.template.stem}", named.template)
    tables = {
        name: {row[0] for row in rows}
        for name, rows in vars(module).items()
        if name.endswith("_ERRORS") and isinstance(rows, tuple)
    }
    body = sync_common.block(named.template.read_text(encoding="utf-8"), named.begin, named.end)
    raised = raised_codes(body) - COMMON_UTIL_CODES
    assert len(tables) <= 1, sorted(tables)
    listed = set().union(*tables.values())
    assert raised <= listed, f"{named.name} block raises {sorted(raised - listed)} unlisted"


@pytest.mark.parametrize("named", sync_common.named_blocks(), ids=lambda b: b.name)
def test_each_named_block_has_its_markers_and_imports_nothing(named):
    """A block's imports are its carriers' to make (two copies of one import would clash),
    and its template imports only the standard library and the utilities' shared block."""
    text = named.template.read_text(encoding="utf-8")
    body = sync_common.block(text, named.begin, named.end)
    assert not [n for n in ast.walk(ast.parse(body)) if isinstance(n, ast.Import | ast.ImportFrom)]
    tops = {
        (node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
        for node in ast.parse(text).body
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert tops <= set(sys.stdlib_module_names) | {"__future__", "kit_util"}
