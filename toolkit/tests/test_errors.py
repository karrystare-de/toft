"""toft_kit.errors: every expected failure has a code, an exit code and a hint."""

from __future__ import annotations

import pytest

from toft_kit import api
from toft_kit.errors import ExecutionFailed, InvalidInput, check_choice, did_you_mean


def test_did_you_mean_names_the_close_ones_or_says_what_to_do():
    known = ["postgres", "mysql", "mssql", "oracle"]
    assert did_you_mean("postgress", known, "x") == "Did you mean `postgres`?"
    two = did_you_mean("msql", known, "x")  # closest first; these two tie
    assert two in ("Did you mean `mssql` or `mysql`?", "Did you mean `mysql` or `mssql`?")
    assert did_you_mean("zzz", known, "Run `kit list`.") == "Run `kit list`."


def test_check_choice_refuses_with_the_choices_and_a_close_one():
    check_choice("BAD_MODE", "mode", "box", ("slim", "box", "package"))
    with pytest.raises(InvalidInput) as err:
        check_choice("BAD_MODE", "mode", "pakage", ("slim", "box", "package"))
    assert err.value.to_dict() == {
        "code": "BAD_MODE",
        "message": "mode must be one of slim, box, package",
        "hint": "Did you mean `package`?",
    }
    with pytest.raises(InvalidInput) as err:
        check_choice("BAD_MODE", "mode", "zzz", ("slim", "box"))
    assert err.value.hint == "Use one of: slim, box."


def test_exit_codes():
    assert InvalidInput("X", "m", hint="h").exit_code == 2
    assert ExecutionFailed("X", "m", hint="h").exit_code == 1


@pytest.mark.parametrize(
    ("call", "code", "hint"),
    [
        (lambda: api.bundle_kit("demo", mode="pakage"), "BAD_MODE", "Did you mean `package`?"),
        (lambda: api.bundle_kit("demo", target="linx"), "BAD_TARGET", "Did you mean `linux`?"),
        (lambda: api.list_kits(kind="utilty"), "BAD_KIND", "Did you mean `utility`?"),
        (lambda: api.cache_clean("whels"), "BAD_CACHE_PART", "Did you mean `wheels`?"),
    ],
)
def test_the_library_refuses_a_bad_choice_with_a_close_one(call, code, hint):
    with pytest.raises(InvalidInput) as err:
        call()
    assert (err.value.code, err.value.hint) == (code, hint)
