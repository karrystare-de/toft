"""toft.contracts.envelope: the result a runtime sends main back for one job."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from toft.contracts import (
    RUNTIME_RESULT_SCHEMA_VERSION,
    TICKET_SCHEMA_VERSION,
    Answer,
    BatchMessage,
    BatchRequest,
    Call,
    DeferredGrant,
    Effect,
    ErrorCategory,
    ExecutionResult,
    Issue,
    RuntimeResult,
    Status,
    Ticket,
)

SECRET = "SECRET-MARKER"
TICKET_ID = "01JFZ8Q4V6W7X8Y9Z0TICKET00"
RUN_ID = "01JFZ8Q4V6W7X8Y9Z0ABCDEFGH"
CHILD_RUN_ID = "01JFZ8Q4V6W7X8Y9Z0CHILD000"


def an_outcome() -> ExecutionResult:
    return ExecutionResult(
        run_id=RUN_ID,
        operation="echo.say",
        status=Status.PARTIAL,
        report={"said": "hi"},
        warnings=(Issue("EFFECTS_SKIPPED", "1 effect was skipped"),),
        metrics={"rows": 3},
    )


def a_result() -> RuntimeResult:
    return RuntimeResult(
        ticket_id=TICKET_ID,
        outcome=an_outcome(),
        value_file="tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/value.arrow",
        child_runs=({"run_id": CHILD_RUN_ID, "operation": "echo.say", "params": {"token": "***"}},),
        effects=(
            Effect(
                "echo",
                "storage.write_file",
                {"to_name": "a.csv", "token": SECRET},
                "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/a.arrow",
            ),
            Effect("echo", "artifacts.register", {"name": "a"}),
        ),
    )


def result_data() -> dict[str, Any]:
    return json.loads(a_result().to_bytes())


def read(data: Any) -> RuntimeResult:
    return RuntimeResult.from_bytes(json.dumps(data).encode("utf-8"))


def test_a_runtime_result_holds_the_outcome_its_value_child_runs_and_effects():
    assert [f.name for f in dataclasses.fields(RuntimeResult)] == [
        "ticket_id",
        "outcome",
        "value_file",
        "child_runs",
        "effects",
        "schema_version",
    ]
    assert [f.name for f in dataclasses.fields(Effect)] == [
        "module",
        "operation",
        "params",
        "value_file",
    ]
    assert a_result().schema_version == RUNTIME_RESULT_SCHEMA_VERSION == 1


def test_a_runtime_result_turns_into_json_bytes():
    assert result_data() == {
        "schema_version": 1,
        "ticket_id": TICKET_ID,
        "outcome": an_outcome().to_dict(),
        "value_file": "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/value.arrow",
        "child_runs": [
            {"run_id": CHILD_RUN_ID, "operation": "echo.say", "params": {"token": "***"}}
        ],
        "effects": [
            {
                "module": "echo",
                "operation": "storage.write_file",
                "params": {"to_name": "a.csv", "token": SECRET},
                "value_file": "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/a.arrow",
            },
            {
                "module": "echo",
                "operation": "artifacts.register",
                "params": {"name": "a"},
                "value_file": None,
            },
        ],
    }


def test_a_runtime_result_with_effects_and_child_runs_comes_back_unchanged_from_its_bytes():
    result = a_result()

    again = RuntimeResult.from_bytes(result.to_bytes())

    assert again == result
    assert again.outcome.status is Status.PARTIAL
    assert [e.operation for e in again.effects] == ["storage.write_file", "artifacts.register"]
    assert again.child_runs[0]["run_id"] == CHILD_RUN_ID


def test_a_runtime_result_with_only_an_outcome_takes_the_defaults():
    data = {"schema_version": 1, "ticket_id": TICKET_ID, "outcome": an_outcome().to_dict()}

    result = read(data)

    assert result == RuntimeResult(ticket_id=TICKET_ID, outcome=an_outcome())
    assert (result.value_file, result.child_runs, result.effects) == (None, (), ())


def test_an_effect_comes_back_unchanged_from_its_bytes_and_never_prints_its_params():
    effect = a_result().effects[0]

    assert Effect.from_bytes(effect.to_bytes()) == effect
    assert SECRET not in f"{effect!r} {effect!s} {a_result()!r}"
    assert repr(effect) == (
        "Effect(module='echo', operation='storage.write_file', "
        "value_file='tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/a.arrow')"
    )


def test_a_runtime_result_never_changes_after_the_fact():
    run = {"run_id": CHILD_RUN_ID}
    result = dataclasses.replace(a_result(), child_runs=(run,))

    run["run_id"] = "changed"  # the caller's own dict is copied, not kept
    assert result.child_runs[0]["run_id"] == CHILD_RUN_ID
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.ticket_id = "x"  # type: ignore[misc]
    with pytest.raises(TypeError):
        result.child_runs[0]["run_id"] = "x"  # type: ignore[index]
    with pytest.raises(TypeError):
        result.effects[0].params["to_name"] = "x"  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.effects[0].value_file = None  # type: ignore[misc]


def test_the_reader_ignores_fields_it_does_not_know():
    data = result_data()
    data["added_later"] = [1]
    data["outcome"]["added_later"] = 1
    data["effects"][0]["added_later"] = 1

    assert read(data) == a_result()


@pytest.mark.parametrize("version", [0, 2, 99])
def test_another_schema_version_is_result_version_with_a_hint_naming_a_real_command(
    version, refusal
):
    error = refusal(lambda: read({**result_data(), "schema_version": version}))

    assert (error.code, error.category) == ("RESULT_VERSION", ErrorCategory.UNSUPPORTED)
    assert error.message == (
        f"runtime result schema version {version} is not supported (this toft reads 1)"
    )
    assert error.hint is not None and "`toft runtimes reset NAME`" in error.hint


def test_an_outcome_of_another_result_version_is_result_version_too(refusal):
    data = result_data()
    data["outcome"]["schema_version"] = 2

    error = refusal(lambda: read(data))

    assert error.code == "RESULT_VERSION"
    assert error.message.startswith("runtime result.outcome schema version 2 is not supported")


def test_the_ticket_and_the_runtime_result_share_one_version_rule(refusal):
    ticket = {
        "schema_version": TICKET_SCHEMA_VERSION + 1,
        "ticket_id": TICKET_ID,
        "planned_at": datetime(2020, 1, 1, tzinfo=UTC).isoformat(),
    }
    result = {**result_data(), "schema_version": RUNTIME_RESULT_SCHEMA_VERSION + 1}
    rebuild = (
        "Main and the runtime run different tofts: rebuild the runtime with "
        "`toft runtimes reset NAME`, then run the call again."
    )

    for cls, data, code in [
        (Ticket, ticket, "TICKET_VERSION"),
        (RuntimeResult, result, "RESULT_VERSION"),
    ]:
        error = refusal(lambda cls=cls, data=data: cls.from_dict(data))
        assert (error.code, error.category) == (code, ErrorCategory.UNSUPPORTED)
        assert error.message == f"{cls.WHERE} schema version 2 is not supported (this toft reads 1)"
        assert error.hint == f"This toft reads {cls.WHERE} schema version 1. {rebuild}"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"ticket_id": 1}, "runtime result: `ticket_id` has the wrong type"),
        ({"outcome": [SECRET]}, "runtime result: `outcome` has the wrong type"),
        ({"outcome": {"schema_version": 1}}, "runtime result.outcome: missing `run_id`"),
        (
            {"outcome": {**an_outcome().to_dict(), "status": SECRET}},
            "runtime result.outcome: `status` holds a value this toft does not know",
        ),
        (
            {"outcome": {**an_outcome().to_dict(), "warnings": [{"code": "X"}]}},
            "runtime result.outcome.warnings[0]: missing `message`",
        ),
        ({"value_file": 3}, "runtime result: `value_file` has the wrong type"),
        ({"child_runs": [SECRET]}, "runtime result: `child_runs` has the wrong type"),
        ({"child_runs": {"run_id": SECRET}}, "runtime result: `child_runs` has the wrong type"),
        ({"effects": [SECRET]}, "runtime result.effects[0]: expected an object"),
        (
            {"effects": [{"module": "echo", "operation": "x.y"}]},
            "runtime result.effects[0]: missing `params`",
        ),
        (
            {"effects": [{"module": "echo", "operation": "x.y", "params": {}, "value_file": 1}]},
            "runtime result.effects[0]: `value_file` has the wrong type",
        ),
    ],
)
def test_malformed_data_is_an_invalid_contract_that_names_where_and_echoes_no_value(
    change, said, refusal
):
    error = refusal(lambda: read({**result_data(), **change}))

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == said
    assert error.hint is not None and "toft runtimes reset NAME" in error.hint


@pytest.mark.parametrize(("cls", "where"), [(RuntimeResult, "runtime result"), (Effect, "effect")])
@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (b"[1]", "expected an object"),
        (b'"' + SECRET.encode() + b'"', "expected an object"),
        (b"{" + SECRET.encode(), "not UTF-8 JSON"),
        (b"\xff", "not UTF-8 JSON"),
    ],
)
def test_bytes_that_are_not_a_json_object_are_an_invalid_contract(cls, where, raw, said, refusal):
    error = refusal(lambda: cls.from_bytes(raw))

    assert (error.code, error.message) == ("INVALID_CONTRACT", f"{where}: {said}")


def test_a_runtime_result_made_with_lists_holds_tuples():
    effect = Effect("echo", "artifacts.register", {})
    result = dataclasses.replace(
        a_result(),
        child_runs=[{"run_id": CHILD_RUN_ID}],  # type: ignore[arg-type]
        effects=[effect],  # type: ignore[arg-type]
    )

    assert (type(result.child_runs), result.effects) == (tuple, (effect,))
    assert RuntimeResult.from_bytes(result.to_bytes()) == result


@pytest.mark.parametrize(
    "cls",
    [Ticket, Call, Answer, DeferredGrant, RuntimeResult, Effect, BatchRequest, BatchMessage],
)
def test_every_runtime_contract_says_to_rebuild_the_runtime_when_it_is_damaged(cls, refusal):
    """None is ever stored, so no backup holds a good copy: the runtime must match main."""
    error = refusal(lambda: cls.from_bytes(b"[1]"))

    assert error.message == f"{cls.WHERE}: expected an object"
    assert error.hint == (
        f"This {cls.WHERE} is not as toft wrote it: main and the runtime may run different "
        "tofts, so rebuild the runtime with `toft runtimes reset NAME`, then run the call again."
    )


def test_nothing_the_caller_holds_can_change_a_runtime_result():
    run = {"run_id": CHILD_RUN_ID, "params": {"columns": ["a"]}}
    params = {"rows": [{"id": 1}]}
    result = dataclasses.replace(
        a_result(), child_runs=(run,), effects=(Effect("echo", "storage.write_file", params),)
    )

    run["params"]["columns"].append("b")
    params["rows"][0]["id"] = 2

    assert result.child_runs[0]["params"]["columns"] == ("a",)
    assert result.effects[0].params["rows"][0]["id"] == 1
    with pytest.raises(TypeError):
        result.effects[0].params["rows"][0]["id"] = 3  # type: ignore[index]
    assert RuntimeResult.from_bytes(result.to_bytes()) == result
