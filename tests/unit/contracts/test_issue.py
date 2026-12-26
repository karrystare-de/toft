"""toft.contracts.issue: one warning or error in a result."""

from __future__ import annotations

import pytest

from toft.contracts import ErrorCategory, Issue
from toft.core.errors import HandlerError, Place


def test_an_issue_round_trips_through_its_dict():
    issue = Issue(
        "TABLE_NOT_FOUND",
        "no table of that name",
        "Did you mean `orders`?",
        ErrorCategory.NOT_FOUND,
    )

    data = issue.to_dict()

    assert data == {
        "code": "TABLE_NOT_FOUND",
        "message": "no table of that name",
        "hint": "Did you mean `orders`?",
        "category": "NOT_FOUND",
    }
    assert Issue.from_dict(data) == issue


def test_a_warning_without_hint_or_category_round_trips_without_them():
    warning = Issue("EFFECTS_SKIPPED", "2 effects were not applied")

    assert warning.to_dict() == {"code": "EFFECTS_SKIPPED", "message": "2 effects were not applied"}
    assert Issue.from_dict(warning.to_dict()) == warning


def test_an_issue_is_made_from_a_handler_error():
    error = HandlerError(
        ErrorCategory.CONFLICT, "TENANT_EXISTS", "that tenant exists", hint="Pick another name."
    )

    assert Issue.from_error(error) == Issue(
        "TENANT_EXISTS", "that tenant exists", "Pick another name.", ErrorCategory.CONFLICT
    )


def test_an_error_about_a_text_says_where_in_it():
    error = HandlerError(
        ErrorCategory.INVALID_INPUT, "NO_SUCH_COLUMN", "no such column", at=Place(14, 3, 5)
    )

    issue = Issue.from_error(error)

    assert issue.at == Place(14, 3, 5)
    assert issue.to_dict()["at"] == {"line": 14, "column": 3, "length": 5}
    assert Issue.from_dict(issue.to_dict()) == issue


def test_an_error_about_a_param_says_which():
    error = HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", "no day", param="due")

    issue = Issue.from_error(error)

    assert issue.to_dict()["param"] == "due"
    assert Issue.from_dict(issue.to_dict()) == issue
    assert issue.to_error().param == "due"


def test_an_issue_that_says_no_place_has_none():
    """As every issue that an older toft wrote."""
    assert Issue.from_dict({"code": "X", "message": "m", "at": None}).at is None
    assert Issue.from_dict({"code": "X", "message": "m"}).at is None


def test_the_reader_ignores_a_field_it_does_not_know():
    data = {"code": "X", "message": "m", "category": "INTERNAL", "added_later": {"any": 1}}

    assert Issue.from_dict(data) == Issue("X", "m", None, ErrorCategory.INTERNAL)


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ("not an object", "expected an object"),
        ({"message": "m"}, "missing `code`"),
        ({"code": "X"}, "missing `message`"),
        ({"code": 7, "message": "m"}, "`code` has the wrong type"),
        ({"code": "X", "message": "m", "hint": True}, "`hint` has the wrong type"),
        (
            {"code": "X", "message": "m", "category": "SECRET-MARKER"},
            "`category` holds a value this toft does not know",
        ),
        ({"code": "X", "message": "m", "at": "SECRET-MARKER"}, "`at` has the wrong type"),
        ({"code": "X", "message": "m", "at": {"line": 1}}, "missing `column`"),
        ({"code": "X", "message": "m", "at": {"line": 1, "column": 2}}, "missing `length`"),
        ({"code": "X", "message": "m", "at": {"line": "1", "column": 2}}, "`line` has the wrong"),
    ],
)
def test_a_malformed_issue_is_an_invalid_contract_that_echoes_no_value(data, said):
    with pytest.raises(HandlerError) as caught:
        Issue.from_dict(data, "result.errors[0]")

    error = caught.value
    assert error.code == "INVALID_CONTRACT"
    assert error.category is ErrorCategory.INVALID_INPUT
    assert error.message.startswith("result.errors[0]: ") and said in error.message
    assert error.hint
    assert "SECRET-MARKER" not in f"{error.message} {error.hint} {error.__context__!r}"
