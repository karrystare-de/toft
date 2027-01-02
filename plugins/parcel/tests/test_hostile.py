"""Each parcel that nobody should take in (`hostile`), as a person has it: a file that `parcel.look`
and `parcel.take` are asked for. Nothing of it is here afterwards, and nothing says its names."""

from __future__ import annotations

import pytest

from toft.testing import failed, ok

from .conftest import file, note, parcel_of, warned
from .hostile import HOSTILE, good, zipped
from .test_killed import holds

# what is wrong behind the head: a look reads no further, and says only what the head does
PAST_THE_HEAD = {
    "more than it says", "a file that no list names", "a file of another thing",
    "a thing that is missing", "no links", "a changed bit", "another text",
    "another document", "another name in its head",
}  # fmt: skip
IN_A_FILE = {"a changed bit", "another text"}  # a dry run copies none, so it finds none of these


@pytest.mark.parametrize("what", HOSTILE)
def test_it_is_refused_and_nothing_is_left_of_it(work, s, out, what):
    make, code = HOSTILE[what]
    note(s, "Mine"), file(s, "mine.png")
    path, before = parcel_of(out, make()), holds(work)

    looked = s.dispatch("parcel.look", file=str(path))
    assert looked.ok is (what in PAST_THE_HEAD), (looked.report, looked.errors)
    dry = s.dispatch("parcel.take", file=str(path), dry_run=True)
    assert dry.ok is (what in IN_A_FILE), (dry.report, dry.errors)
    for refused in (looked, dry, s.dispatch("parcel.take", file=str(path))):
        if refused.ok:
            continue
        error = failed(refused, code)
        assert error.hint and "evil" not in f"{error.message} {error.hint}"

    assert refused.operation == "parcel.take" and not refused.ok  # whatever the others saw
    assert holds(work) == before
    assert [one.name for one in out.iterdir()] == [path.name]
    assert warned(s.dispatch("parcel.doctor")) == []


def test_the_one_they_are_all_made_from_is_taken_in(s, out):
    assert (
        ok(s.dispatch("parcel.take", file=str(parcel_of(out, zipped(good()))))).report["new"] == 1
    )
