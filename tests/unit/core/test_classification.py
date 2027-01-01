"""Classification: a StrEnum, from the least sensitive to the most, and the check every write
into a scope makes."""

from __future__ import annotations

import pytest

from toft.core.classification import (
    Classification,
    check_classification,
    lakes_seen,
    strictest,
    strictest_lake,
)
from toft.core.errors import HandlerError


def test_classification_is_a_str_enum_from_public_to_restricted():
    assert [c.value for c in Classification] == [
        "public",
        "internal",
        "confidential",
        "restricted",
    ]
    assert Classification("internal") is Classification.INTERNAL == "internal"


def test_strictest_skips_none_and_defaults_to_internal():
    assert strictest() is Classification.INTERNAL
    assert strictest(None, "public") is Classification.PUBLIC
    assert strictest("confidential", None, "restricted", "public") is Classification.RESTRICTED


def test_a_query_over_the_lakes_is_as_strict_as_the_strictest_lake_it_can_see():
    rows = [
        {"alias": "sales", "classification": None},
        {"alias": "old", "classification": "restricted", "status": "archived"},
        {"alias": "hr", "classification": "confidential", "status": "done"},
        {"alias": "crm", "classification": "confidential"},
    ]
    levels = {row["alias"]: row["classification"] for row in lakes_seen(rows)}
    assert strictest_lake(levels) == (Classification.CONFIDENTIAL, "crm")
    assert strictest_lake({"sales": None, "b": "internal"}) == (Classification.INTERNAL, "b")
    assert strictest_lake({"b": "public"}) == (Classification.PUBLIC, "b")
    assert strictest_lake({}) == (Classification.INTERNAL, None)


def test_data_fits_a_place_that_holds_its_level_or_a_stricter_one():
    assert check_classification("internal", None, None, scope="work") is None  # unset: internal
    assert check_classification("public", "confidential", None, scope="work") is None


def test_stricter_data_is_blocked_unless_an_override_covers_it():
    with pytest.raises(HandlerError) as caught:
        check_classification("confidential", "public", "internal", scope="work")
    e = caught.value
    assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", "PERMISSION")
    assert "--allow-classification confidential" in e.hint
    assert "toft storage mark work --classification confidential" in e.hint
    got = check_classification("confidential", "public", "restricted", scope="work")
    assert got == {"value": "confidential", "scope": "public", "allowed": "restricted"}
