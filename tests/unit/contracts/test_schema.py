"""toft.contracts.schema: how every contract reads its fields and its schema version."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

import pytest

from toft.contracts.schema import enum_of, field_of, invalid_contract, refuse_other_version
from toft.core.errors import ErrorCategory, HandlerError

MARKER = "SECRET-MARKER"


class Colour(StrEnum):
    RED = "red"
    BLUE = "blue"


def refusal(call) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        call()
    error = caught.value
    assert MARKER not in f"{error.message} {error.hint} {error.__context__!r}"
    return error


def test_field_of_gives_a_field_that_matches_its_type():
    data: dict[str, Any] = {"n": 3, "tags": ["a"], "sizes": {"a": 1.5}, "note": None}

    assert field_of(data, "n", int, "probe") == 3
    assert field_of(data, "tags", list[str], "probe") == ["a"]
    assert field_of(data, "sizes", dict[str, int | float], "probe") == {"a": 1.5}
    assert field_of(data, "note", str | None, "probe") is None
    assert field_of(data, "absent", str | None, "probe", None) is None
    assert field_of(data, "absent", list[str], "probe", []) == []


@pytest.mark.parametrize(
    ("data", "key", "kind", "said"),
    [
        ([MARKER], "n", int, "probe: expected an object"),
        ({}, "n", int, "probe: missing `n`"),
        ({"n": MARKER}, "n", int, "probe: `n` has the wrong type"),
        ({"n": True}, "n", int, "probe: `n` has the wrong type"),  # a bool is never an int
        ({"tags": [MARKER, 7]}, "tags", list[str], "probe: `tags` has the wrong type"),
        (
            {"sizes": {"a": False}},
            "sizes",
            dict[str, int | float],
            "probe: `sizes` has the wrong type",
        ),
    ],
)
def test_field_of_refuses_a_missing_or_mistyped_field_naming_it_not_its_value(
    data, key, kind, said
):
    error = refusal(lambda: field_of(data, key, kind, "probe"))

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == said


def test_enum_of_reads_a_known_value_and_refuses_an_unknown_one_with_advice():
    assert enum_of({"colour": "red"}, "colour", Colour, "probe") is Colour.RED
    assert enum_of({}, "colour", Colour, "probe", optional=True) is None
    assert enum_of({"colour": None}, "colour", Colour, "probe", optional=True) is None

    error = refusal(lambda: enum_of({"colour": MARKER}, "colour", Colour, "probe.items[2]"))

    assert error.code == "INVALID_CONTRACT"
    assert error.message == "probe.items[2]: `colour` holds a value this toft does not know"
    assert (
        error.hint == "A newer toft may have written this probe: upgrade toft, then read it again."
    )
    assert (
        refusal(lambda: enum_of({}, "colour", Colour, "probe")).message == "probe: missing `colour`"
    )


def test_an_unknown_value_in_a_runtime_contract_is_fixed_by_rebuilding_the_runtime():
    """Upgrading toft would not help: main and the runtime must run the same toft."""
    where = "runtime result.outcome"
    error = refusal(lambda: enum_of({"colour": MARKER}, "colour", Colour, where))

    assert error.message == f"{where}: `colour` holds a value this toft does not know"
    assert error.hint == invalid_contract(where, "x").hint
    assert error.hint is not None and "`toft runtimes reset NAME`" in error.hint


def test_refuse_other_version_lets_its_own_version_through():
    assert refuse_other_version({"schema_version": 3}, 3, "probe") is None


@pytest.mark.parametrize(
    ("version", "advice"),
    [
        (4, "A newer toft wrote this probe: upgrade toft to read it."),
        (2, "An older toft wrote this probe: read it with that toft."),
    ],
)
def test_refuse_other_version_says_which_version_this_toft_reads(version, advice):
    error = refusal(lambda: refuse_other_version({"schema_version": version}, 3, "probe"))

    assert (error.code, error.category) == ("UNSUPPORTED_SCHEMA_VERSION", ErrorCategory.UNSUPPORTED)
    assert error.message == f"probe schema version {version} is not supported (this toft reads 3)"
    assert error.hint == f"This toft reads probe schema version 3. {advice}"


@pytest.mark.parametrize("version", [0, 2])
@pytest.mark.parametrize(
    ("contract", "code"), [("ticket", "TICKET_VERSION"), ("runtime result", "RESULT_VERSION")]
)
def test_a_runtime_contract_of_another_version_names_its_code_and_the_runtime_fix(
    contract, code, version
):
    error = refusal(
        lambda: refuse_other_version({"schema_version": version}, 1, contract, code=code)
    )

    assert (error.code, error.category) == (code, ErrorCategory.UNSUPPORTED)
    assert (
        error.message == f"{contract} schema version {version} is not supported (this toft reads 1)"
    )
    assert error.hint == (
        f"This toft reads {contract} schema version 1. Main and the runtime run different "
        "tofts: rebuild the runtime with `toft runtimes reset NAME`, then run the call again."
    )


def test_refuse_other_version_refuses_a_missing_or_mistyped_version():
    assert refusal(lambda: refuse_other_version({}, 1, "probe")).code == "INVALID_CONTRACT"
    error = refusal(lambda: refuse_other_version({"schema_version": "1"}, 1, "probe"))
    assert error.message == "probe: `schema_version` has the wrong type"


def test_invalid_contract_names_the_contract_in_its_advice():
    error = invalid_contract("result.errors[0]", "missing `code`")

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == "result.errors[0]: missing `code`"
    assert error.hint == (
        "This result is not as toft wrote it: run the call again for a new one, "
        "or restore the catalog it came from (toft backup restore NAME)."
    )
    assert invalid_contract("result", "x", "Fix it.").hint == "Fix it."


@pytest.mark.parametrize(
    ("where", "contract"),
    [
        ("ticket.answers[0].call", "ticket"),
        ("runtime result.effects[1]", "runtime result"),
        ("call", "call"),
        ("answer", "answer"),
        ("deferred grant", "deferred grant"),
        ("effect", "effect"),
        ("batch request", "batch request"),
        ("batch message", "batch message"),
    ],
)
def test_a_damaged_runtime_contract_is_fixed_by_rebuilding_the_runtime(where, contract):
    """The runtime contracts are never stored, so no backup holds a good copy of one."""
    error = invalid_contract(where, "missing `call`")

    assert error.message == f"{where}: missing `call`"
    assert error.hint == (
        f"This {contract} is not as toft wrote it: main and the runtime may run different "
        "tofts, so rebuild the runtime with `toft runtimes reset NAME`, then run the call again."
    )
