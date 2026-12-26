"""What helps where a level could not be read whole goes by the reason."""

from __future__ import annotations

import pytest

from toft.tenants import gate, uncounted


@pytest.mark.parametrize("module", [None, "docs"])
def test_no_way_out_opens_a_level_that_is_not_there(module):
    (one,) = uncounted.warnings("acme", {module: "LEVEL_MISSING"})
    assert "toft tenant show acme" in str(one.hint) and "--tenant" not in str(one.hint)


def test_modules_that_the_same_helps_are_said_together():
    out = uncounted.warnings(
        "acme",
        {
            "docs": "CATALOG_CORRUPT", "work": "NOT_COUNTED", "runs": "CATALOG_OUTDATED",
            "pipeline": "CATALOG_OUTDATED",
        },
    )  # fmt: skip
    assert [one.message for one in out] == [
        "not all of acme could be read: docs (CATALOG_CORRUPT), work (NOT_COUNTED)",
        "not all of acme could be read: runs (CATALOG_OUTDATED)",
        "not all of acme could be read: pipeline (CATALOG_OUTDATED)",
    ]
    assert str(out[1].hint).endswith("toft --tenant acme doctor")
    assert str(out[2].hint).endswith("toft --tenant acme pipeline list")
    assert uncounted.warnings("acme", {}) == []


@pytest.mark.parametrize("code", sorted(gate.CODES | {gate.NOT_COUNTED}))
def test_every_reason_has_a_way_out_with_the_level_s_name_filled_in(code):
    for module in (None, "pipeline", "storage"):
        (one,) = uncounted.warnings("acme", {module: code})
        assert one.hint and "{" not in one.hint and code in one.message
