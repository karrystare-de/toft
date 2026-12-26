"""What helps where a level could not be read whole goes by the reason."""

from __future__ import annotations

import pytest

from toft.tenants import gate, uncounted


@pytest.mark.parametrize("module", [None, "docs"])
def test_no_way_out_opens_a_level_that_is_not_there(module):
    (one,) = uncounted.warnings("acme", {module: "LEVEL_MISSING"})
    assert "toft tenant show acme" in str(one.hint) and "--tenant" not in str(one.hint)


def test_a_reason_is_said_once_in_the_same_words_whoever_was_asked():
    """The page puts together what two questions about a level say: the quick one of them all, and
    what its files take, which more modules may fail."""
    quick = {"docs": "CATALOG_CORRUPT", "runs": "CATALOG_OUTDATED", "pipeline": "CATALOG_OUTDATED"}
    out = uncounted.warnings("acme", quick)
    assert [one.message for one in out] == [
        "not all of acme could be read (CATALOG_CORRUPT)",
        "not all of acme could be read (CATALOG_OUTDATED)",
    ]
    for command in ("toft --tenant acme doctor", "toft --tenant acme pipeline list"):
        assert command in str(out[1].hint)
    more = uncounted.warnings("acme", {**quick, "storage": "CATALOG_OUTDATED", "work": "OTHER"})
    assert more[:2] == out and len(more) == 3
    assert uncounted.warnings("acme", {}) == []


@pytest.mark.parametrize("code", sorted(gate.CODES | {gate.NOT_COUNTED}))
def test_every_reason_has_a_way_out_with_the_level_s_name_filled_in(code):
    for module in (None, "pipeline", "storage"):
        (one,) = uncounted.warnings("acme", {module: code})
        assert one.hint and "{" not in one.hint and code in one.message
