"""toft.core.errors: the error every expected failure raises, and the close-name hint."""

from __future__ import annotations

import copy
import pickle

import pytest

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean

CATEGORIES = [
    "INVALID_INPUT",
    "NOT_FOUND",
    "PERMISSION",
    "CONFLICT",
    "UNSUPPORTED",
    "RESOURCE",
    "EXTERNAL",
    "INTERNAL",
]


def test_the_categories_are_the_eight_the_design_names():
    assert [c.value for c in ErrorCategory] == CATEGORIES


@pytest.mark.parametrize("category", CATEGORIES)
def test_an_error_takes_each_category_by_member_or_name(category):
    by_member = HandlerError(ErrorCategory(category), "SOME_CODE", "it failed", hint="fix it")
    by_name = HandlerError(category, "SOME_CODE", "it failed")

    assert by_member.category is by_name.category is ErrorCategory(category)
    assert (by_member.code, by_member.message, by_member.hint) == (
        "SOME_CODE",
        "it failed",
        "fix it",
    )
    assert by_name.hint is None


def test_an_unknown_category_is_refused():
    with pytest.raises(ValueError, match="category"):
        HandlerError("BROKEN", "SOME_CODE", "it failed")


@pytest.mark.parametrize("code", ["", "not_found", "Not_Found", "_X", "X-Y", "1X", "X Y"])
def test_a_code_that_is_not_upper_case_is_refused(code):
    with pytest.raises(ValueError, match="code"):
        HandlerError(ErrorCategory.NOT_FOUND, code, "gone")


def test_str_repr_pickle_and_copy_keep_every_part():
    err = HandlerError(ErrorCategory.NOT_FOUND, "NOPE", "gone", hint="try x")

    assert str(err) == "NOPE: gone"
    assert repr(err) == "HandlerError(NOT_FOUND, 'NOPE', 'gone')"
    for clone in (pickle.loads(pickle.dumps(err)), copy.copy(err)):
        assert (clone.category, clone.code, clone.message, clone.hint) == (
            ErrorCategory.NOT_FOUND,
            "NOPE",
            "gone",
            "try x",
        )


def test_did_you_mean_names_the_closest_name():
    assert did_you_mean("tabel", ["table", "tables"]) == "Did you mean `table`?"
    assert did_you_mean("tabel", iter(["tables", "table"])) == "Did you mean `table`?"


def test_did_you_mean_is_empty_when_nothing_is_close():
    assert did_you_mean("zzz", ["table", "tables"]) == ""
    assert did_you_mean("table", []) == ""
