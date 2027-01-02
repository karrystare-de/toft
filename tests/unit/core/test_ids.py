"""toft.core.ids: the ids toft makes."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from toft.core.ids import first_id, is_id, made_at, new_id

CROCKFORD = set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")  # no I, L, O or U


def test_ids_made_in_a_row_are_all_different_and_sort_in_the_order_they_were_made():
    ids = [new_id() for _ in range(1000)]

    assert ids == sorted(ids)
    assert len(set(ids)) == 1000


# A clean-up that makes an id, as one that calls toft does. Python runs it between two steps of any
# other code.
CLEAN_UP = """
import gc, os
from toft.core.ids import new_id

made = []

def used():
    try:
        yield
    finally:
        made.append(new_id())

def collected():
    for turn in range(2000):
        gc.set_threshold(1 + turn % 20)  # so it runs at one step or another
        left = [used()]
        next(left[0])
        left.append(left)  # only the garbage collector sees that nobody holds it
        del left
        made.append(new_id())
    gc.set_threshold(700)
    gc.collect()

def as_a_call_ends():
    real = os.urandom
    def urandom(size):
        os.urandom = real
        made.append(new_id())
        os.urandom = urandom
        return real(size)
    os.urandom = urandom
    for _ in range(2000):
        made.append(new_id())
"""


@pytest.mark.parametrize("when", ["collected()", "as_a_call_ends()\nassert made == sorted(made)"])
def test_an_id_that_a_clean_up_makes_while_another_is_made_is_its_own(when):
    """It waited for ever for the lock that its own thread had. In a process of its own, as this one
    would wait too."""
    script = f"{CLEAN_UP}\n{when}\nassert len(made) == len(set(made)) == 4000\n"
    ran = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert (ran.returncode, ran.stderr) == (0, "")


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
