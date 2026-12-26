"""toft.core.ids: the ids toft makes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from toft.core.ids import first_id, is_id, made_at, new_id

CROCKFORD = set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")  # no I, L, O or U


def test_ids_made_in_a_row_are_all_different_and_sort_in_the_order_they_were_made():
    ids = [new_id() for _ in range(1000)]

    assert ids == sorted(ids)
    assert len(set(ids)) == 1000


def test_a_test_can_have_ids_that_their_first_20_characters_tell_apart(ids_apart):
    made = [new_id() for _ in range(100)]

    assert made == sorted(made)
    assert len({each[:20] for each in made}) == 100


def test_an_id_is_26_characters_of_crockford_base32():
    for made in (new_id() for _ in range(100)):
        assert len(made) == 26
        assert set(made) <= CROCKFORD


def test_an_id_says_when_it_was_made():
    before = datetime.now(UTC) - timedelta(milliseconds=1)
    assert before <= made_at(new_id()) <= datetime.now(UTC) + timedelta(milliseconds=1)
    assert made_at("01ARZ3NDEKTSV4RRFFQ69G5FAV").isoformat() == "2016-07-30T23:54:10.259000+00:00"


def test_the_first_id_of_a_moment_comes_before_every_id_made_then():
    moment = datetime(2026, 12, 26, 9, 30, 0, 125_000, tzinfo=UTC)
    assert made_at(first_id(moment)) == moment
    before = first_id(moment - timedelta(milliseconds=1))[:-1] + "Z"
    assert before < first_id(moment) < first_id(moment + timedelta(milliseconds=1))
    assert first_id(moment - timedelta(days=1)) < first_id(datetime.now(UTC)) <= new_id()


def test_is_id_knows_the_ids_toft_makes():
    assert all(is_id(new_id()) for _ in range(100))
    assert is_id("01ARZ3NDEKTSV4RRFFQ69G5FAV")
    for other in ("", "later", "01ARZ3NDEKTSV4RRFFQ69G5FA", "01ARZ3NDEKTSV4RRFFQ69G5FAVV"):
        assert not is_id(other)  # too short or too long
    assert not is_id("01arz3ndektsv4rrffq69g5fav")  # toft writes them upper case
    assert not is_id("01ARZ3NDEKTSV4RRFFQ69G5FAU")  # U is not in the alphabet
    assert not is_id("01ARZ3NDEKTSV4RRFFQ69G5FA\n")
