"""toft.contracts.result: the result every call returns, and how a reader treats its version."""

from __future__ import annotations

import json

import pytest

from toft.contracts import RESULT_SCHEMA_VERSION, ErrorCategory, ExecutionResult, Issue, Status
from toft.core.errors import HandlerError, Place

RUN_ID = "01JFZ8Q4V6W7X8Y9Z0ABCDEFGH"


def a_partial_result() -> ExecutionResult:
    return ExecutionResult(
        run_id=RUN_ID,
        operation="storage.write_files",
        status=Status.PARTIAL,
        report={"files": [{"name": "a.csv", "size": 12}], "skipped": 1},
        warnings=(Issue("FILE_SKIPPED", "1 file was skipped", "Pass if_exists=replace."),),
        errors=(Issue("DISK_FULL", "the disk is full", "Free space.", ErrorCategory.RESOURCE),),
        metrics={"files": 1, "seconds": 0.25},
        classification="internal",
        artifacts=("01JFZ8Q4V6W7X8Y9Z0ARTIFACT",),
    )


def test_the_status_is_success_partial_or_failed():
    assert [s.value for s in Status] == ["success", "partial", "failed"]


def test_error_category_is_exported_with_the_contracts():
    from toft.core.errors import ErrorCategory as core_category

    assert ErrorCategory is core_category


def test_a_result_round_trips_through_its_dict_and_json():
    result = a_partial_result()

    data = result.to_dict()

    assert data == {
        "schema_version": 1,
        "run_id": RUN_ID,
        "operation": "storage.write_files",
        "status": "partial",
        "report": {"files": [{"name": "a.csv", "size": 12}], "skipped": 1},
        "warnings": [
            {
                "code": "FILE_SKIPPED",
                "message": "1 file was skipped",
                "hint": "Pass if_exists=replace.",
            }
        ],
        "errors": [
            {
                "code": "DISK_FULL",
                "message": "the disk is full",
                "hint": "Free space.",
                "category": "RESOURCE",
            }
        ],
        "metrics": {"files": 1, "seconds": 0.25},
        "classification": "internal",
        "artifacts": ["01JFZ8Q4V6W7X8Y9Z0ARTIFACT"],
    }
    assert ExecutionResult.from_dict(data) == result
    assert ExecutionResult.from_dict(json.loads(json.dumps(data))) == result


@pytest.mark.parametrize("status", list(Status))
def test_each_status_round_trips(status):
    result = ExecutionResult(run_id=RUN_ID, operation="echo.say", status=status)

    assert ExecutionResult.from_dict(result.to_dict()).status is status


def test_a_result_starts_empty_and_at_this_schema_version():
    result = ExecutionResult(run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS)

    assert result.schema_version == RESULT_SCHEMA_VERSION == 1
    assert (
        dict(result.report),
        result.warnings,
        result.errors,
        dict(result.metrics),
        result.classification,
        result.artifacts,
    ) == ({}, (), (), {}, None, ())
    assert result.to_dict()["classification"] is None


def test_a_status_or_category_given_as_text_is_taken_as_its_enum():
    result = ExecutionResult(
        run_id=RUN_ID,
        operation="echo.say",
        status="failed",  # type: ignore[arg-type]
        errors=(Issue("BROKEN", "it broke", category="INTERNAL"),),  # type: ignore[arg-type]
    )

    assert result.status is Status.FAILED
    assert result.errors[0].category is ErrorCategory.INTERNAL
    assert result.to_dict()["status"] == "failed"
    with pytest.raises(ValueError):
        ExecutionResult(run_id=RUN_ID, operation="echo.say", status="odd")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Issue("X", "m", category="ODD")  # type: ignore[arg-type]


def test_a_result_never_changes_after_the_fact():
    report = {"rows": 3}
    result = ExecutionResult(
        run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS, report=report
    )

    report["rows"] = 4  # the caller's own dict is copied, not kept
    assert result.report["rows"] == 3
    with pytest.raises(TypeError):
        result.report["rows"] = 5  # type: ignore[index]
    with pytest.raises(TypeError):
        result.metrics["rows"] = 5  # type: ignore[index]


def test_the_reader_ignores_fields_it_does_not_know():
    data = a_partial_result().to_dict()
    data["added_later"] = {"anything": [1, 2]}
    data["errors"][0]["added_later"] = True

    assert ExecutionResult.from_dict(data) == a_partial_result()


def test_the_reader_gives_the_optional_fields_their_defaults():
    data = {"schema_version": 1, "run_id": RUN_ID, "operation": "echo.say", "status": "success"}

    assert ExecutionResult.from_dict(data) == ExecutionResult(
        run_id=RUN_ID, operation="echo.say", status=Status.SUCCESS
    )


@pytest.mark.parametrize(
    ("version", "advice"),
    [
        (2, "A newer toft wrote this result: upgrade toft to read it."),
        (99, "A newer toft wrote this result: upgrade toft to read it."),
        (0, "An older toft wrote this result: read it with that toft."),
    ],
)
def test_another_schema_version_is_refused_with_a_hint_naming_the_one_this_toft_reads(
    version, advice
):
    data = {**a_partial_result().to_dict(), "schema_version": version}

    with pytest.raises(HandlerError) as caught:
        ExecutionResult.from_dict(data)

    error = caught.value
    assert error.code == "UNSUPPORTED_SCHEMA_VERSION"
    assert error.category is ErrorCategory.UNSUPPORTED
    assert f"schema version {version}" in error.message
    assert error.hint == f"This toft reads result schema version 1. {advice}"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"schema_version": "1"}, "`schema_version` has the wrong type"),
        ({"schema_version": True}, "`schema_version` has the wrong type"),
        ({"run_id": None}, "`run_id` has the wrong type"),
        ({"status": "SECRET-MARKER"}, "`status` holds a value this toft does not know"),
        ({"report": ["SECRET-MARKER"]}, "`report` has the wrong type"),
        ({"warnings": "SECRET-MARKER"}, "`warnings` has the wrong type"),
        ({"metrics": {"rows": "SECRET-MARKER"}}, "`metrics` has the wrong type"),
        ({"metrics": {"rows": True}}, "`metrics` has the wrong type"),
        ({"classification": ["SECRET-MARKER"]}, "`classification` has the wrong type"),
        ({"artifacts": [7]}, "`artifacts` has the wrong type"),
    ],
)
def test_a_malformed_result_is_an_invalid_contract_that_echoes_no_value(change, said, chain_text):
    data = {**a_partial_result().to_dict(), **change}

    with pytest.raises(HandlerError) as caught:
        ExecutionResult.from_dict(data)

    error = caught.value
    assert error.code == "INVALID_CONTRACT"
    assert said in error.message and error.hint
    assert "SECRET-MARKER" not in f"{error.message} {error.hint} {chain_text(error)}"


def test_a_missing_required_field_or_a_bad_issue_names_where_it_is():
    data = a_partial_result().to_dict()
    del data["operation"]
    with pytest.raises(HandlerError) as caught:
        ExecutionResult.from_dict(data)
    assert caught.value.message == "result: missing `operation`"

    data = a_partial_result().to_dict()
    data["warnings"] = [{"code": "X"}]
    with pytest.raises(HandlerError) as caught:
        ExecutionResult.from_dict(data)
    assert caught.value.message == "result.warnings[0]: missing `message`"


def test_a_result_that_is_not_an_object_is_an_invalid_contract():
    with pytest.raises(HandlerError) as caught:
        ExecutionResult.from_dict(["not", "an", "object"])

    assert caught.value.code == "INVALID_CONTRACT"


def test_a_value_stays_in_the_process():
    table = object()  # an Arrow table, say: never written down
    result = ExecutionResult(run_id=RUN_ID, operation="a.read", status=Status.SUCCESS, value=table)
    assert result.value is table
    assert "value" not in result.to_dict() and "value=" not in repr(result)
    assert result == ExecutionResult(run_id=RUN_ID, operation="a.read", status=Status.SUCCESS)
    assert ExecutionResult.from_dict(result.to_dict()).value is None


def test_raise_for_error_raises_the_first_error_of_a_failed_result():
    result = a_partial_result()
    assert result.ok and result.raise_for_error() is result  # partial is not failed
    failed = ExecutionResult(
        run_id=RUN_ID,
        operation="a.write",
        status=Status.FAILED,
        errors=(
            Issue("DISK_FULL", "the disk is full", "Free space.", ErrorCategory.RESOURCE),
            Issue("LATER", "a later error"),
        ),
    )
    assert not failed.ok
    with pytest.raises(HandlerError) as e:
        failed.raise_for_error()
    assert (e.value.category, e.value.code, e.value.message, e.value.hint) == (
        ErrorCategory.RESOURCE,
        "DISK_FULL",
        "the disk is full",
        "Free space.",
    )


def test_a_failed_result_without_errors_or_category_still_raises_a_handler_error():
    bare = ExecutionResult(run_id=RUN_ID, operation="a.write", status=Status.FAILED)
    with pytest.raises(HandlerError) as e:
        bare.raise_for_error()
    assert e.value.code == "FAILED_WITHOUT_ERROR" and e.value.category is ErrorCategory.INTERNAL
    assert "a.write" in e.value.message and RUN_ID in e.value.hint
    warned = ExecutionResult(
        run_id=RUN_ID, operation="a.write", status=Status.FAILED, errors=(Issue("ODD", "odd"),)
    )
    with pytest.raises(HandlerError) as e:
        warned.raise_for_error()
    assert (e.value.code, e.value.category) == ("ODD", ErrorCategory.INTERNAL)


def test_the_error_raised_keeps_the_place_it_is_about():
    issue = Issue(
        "NO_SUCH_COLUMN", "no such column", None, ErrorCategory.INVALID_INPUT, Place(3, 8, 5)
    )
    with pytest.raises(HandlerError) as e:
        ExecutionResult.failed(RUN_ID, "db.fetch_all", issue).raise_for_error()
    assert e.value.at == Place(3, 8, 5)


def test_failed_builds_a_result_failed_with_one_issue_and_nothing_else():
    issue = Issue("NOT_FOUND", "no such note", "Run: notes list", ErrorCategory.NOT_FOUND)
    result = ExecutionResult.failed(RUN_ID, "notes.show", issue)
    assert result == ExecutionResult(
        run_id=RUN_ID, operation="notes.show", status=Status.FAILED, errors=(issue,)
    )
    assert dict(result.report) == {} and result.warnings == () and result.value is None
