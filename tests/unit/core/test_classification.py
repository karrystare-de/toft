"""Classification: a StrEnum, from the least sensitive to the most."""

from __future__ import annotations

from toft.core.classification import Classification


def test_classification_is_a_str_enum_from_public_to_restricted():
    assert [c.value for c in Classification] == [
        "public",
        "internal",
        "confidential",
        "restricted",
    ]
    assert Classification("internal") is Classification.INTERNAL == "internal"
