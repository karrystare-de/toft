"""toft.core.ids: the ids toft makes."""

from __future__ import annotations

from toft.core.ids import new_id

CROCKFORD = set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")  # no I, L, O or U


def test_ids_made_in_a_row_are_all_different_and_sort_in_the_order_they_were_made():
    ids = [new_id() for _ in range(1000)]

    assert ids == sorted(ids)
    assert len(set(ids)) == 1000


def test_an_id_is_26_characters_of_crockford_base32():
    for made in (new_id() for _ in range(100)):
        assert len(made) == 26
        assert set(made) <= CROCKFORD
