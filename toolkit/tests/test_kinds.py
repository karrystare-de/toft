"""toft_kit.kinds: what a kit is, and where each kind lives."""

from __future__ import annotations

import pytest

from toft_kit.kinds import Kind


def test_each_kind_has_its_folder_and_shared_block():
    assert [(kind.value, kind.folder, kind.block) for kind in Kind] == [
        ("tool", "tools", "kit_common.py"),
        ("utility", "utils", "kit_util.py"),
    ]


def test_a_kind_is_found_by_its_folder():
    assert Kind.of_folder("tools") is Kind.TOOL
    assert Kind.of_folder("utils") is Kind.UTILITY
    with pytest.raises(ValueError, match="no kind lives in 'other'"):
        Kind.of_folder("other")


def test_a_kind_is_its_value():
    """JSON output and [tool.kit] kind hold the plain word."""
    assert Kind("utility") is Kind.UTILITY and Kind.TOOL == "tool"
