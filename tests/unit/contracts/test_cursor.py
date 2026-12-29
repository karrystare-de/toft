"""toft.contracts.cursor: the next-batch request main sends an open cursor's worker, and the
batch message it gets back."""

from __future__ import annotations

import dataclasses
import json

import pytest

from toft.contracts import BatchMessage, BatchRequest
from toft.core.errors import ErrorCategory

SECRET = "SECRET-MARKER"


def test_a_batch_request_carries_a_size_or_close_and_nothing_else():
    assert [f.name for f in dataclasses.fields(BatchRequest)] == ["size", "close"]
    assert (BatchRequest().size, BatchRequest().close) == (None, False)
    assert json.loads(BatchRequest(size=5).to_bytes()) == {"size": 5, "close": False}
    assert json.loads(BatchRequest(close=True).to_bytes()) == {"size": None, "close": True}


@pytest.mark.parametrize(
    "request_", [BatchRequest(), BatchRequest(size=500), BatchRequest(close=True)]
)
def test_a_batch_request_comes_back_unchanged_from_its_bytes(request_):
    assert BatchRequest.from_bytes(request_.to_bytes()) == request_


def test_a_batch_request_drops_anything_else_its_bytes_hold_so_it_grants_nothing():
    raw = json.dumps(
        {
            "size": 5,
            "children": [{"module": "echo", "operation": "echo.say", "params": {}}],
            "answers": [{"call": {}, "report": {"password": SECRET}}],
            "deferred": [{"call": {}, "ids": {}}],
            "params": {"token": SECRET},
        }
    ).encode("utf-8")

    request = BatchRequest.from_bytes(raw)

    assert request == BatchRequest(size=5)
    assert json.loads(request.to_bytes()) == {"size": 5, "close": False}
    assert SECRET not in repr(request)


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"size": "5"}, "batch request: `size` has the wrong type"),
        ({"size": True}, "batch request: `size` has the wrong type"),  # a bool is not a size
        ({"size": 2.5}, "batch request: `size` has the wrong type"),
        ({"close": "yes"}, "batch request: `close` has the wrong type"),
        ({"close": 1}, "batch request: `close` has the wrong type"),
        ([SECRET], "batch request: expected an object"),
    ],
)
def test_a_malformed_batch_request_is_an_invalid_contract(data, said, refusal):
    error = refusal(lambda: BatchRequest.from_bytes(json.dumps(data).encode("utf-8")))

    assert (error.code, error.category) == ("INVALID_CONTRACT", ErrorCategory.INVALID_INPUT)
    assert error.message == said
    assert error.hint is not None and "`toft runtimes reset`, naming the runtime" in error.hint


def test_a_batch_message_carries_rows_a_value_file_done_and_what_the_first_one_reports():
    names = [f.name for f in dataclasses.fields(BatchMessage)]
    assert names == ["rows", "value_file", "done", "report"]
    first = BatchMessage(3, None, False, {"dates": []})
    assert json.loads(first.to_bytes())["report"] == {"dates": []}
    message = BatchMessage(3, "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/batch-1.arrow", False)

    assert json.loads(message.to_bytes()) == {
        "rows": 3,
        "value_file": "tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/batch-1.arrow",
        "done": False,
    }


@pytest.mark.parametrize(
    "message",
    [
        BatchMessage(3, "temp/batch-1.arrow", False),
        BatchMessage(0, None, True),
        BatchMessage(3, "temp/batch-1.arrow", False, {"dates": [{"name": "d"}]}),
    ],
)
def test_a_batch_message_comes_back_unchanged_from_its_bytes(message):
    assert BatchMessage.from_bytes(message.to_bytes()) == message


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"value_file": None, "done": True}, "batch message: missing `rows`"),
        ({"rows": 1, "value_file": None}, "batch message: missing `done`"),
        (
            {"rows": "1", "value_file": None, "done": True},
            "batch message: `rows` has the wrong type",
        ),
        (
            {"rows": 1, "value_file": 2, "done": True},
            "batch message: `value_file` has the wrong type",
        ),
        ({"rows": 1, "value_file": None, "done": "no"}, "batch message: `done` has the wrong type"),
    ],
)
def test_a_malformed_batch_message_is_an_invalid_contract(data, said, refusal):
    error = refusal(lambda: BatchMessage.from_bytes(json.dumps(data).encode("utf-8")))

    assert (error.code, error.message) == ("INVALID_CONTRACT", said)


@pytest.mark.parametrize(
    ("cls", "where"), [(BatchRequest, "batch request"), (BatchMessage, "batch message")]
)
def test_bytes_that_are_not_json_are_an_invalid_contract(cls, where, refusal):
    error = refusal(lambda: cls.from_bytes(b"\x00" + SECRET.encode()))

    assert (error.code, error.message) == ("INVALID_CONTRACT", f"{where}: not UTF-8 JSON")


def test_a_batch_s_report_is_its_own_and_can_not_be_changed():
    given = {"dates": []}
    message = BatchMessage(1, None, False, given)
    given["more"] = 1
    assert message.report == {"dates": []}
    with pytest.raises(TypeError):
        message.report["more"] = 1  # type: ignore[index]


def test_the_cursor_messages_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        BatchRequest().close = True  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        BatchMessage(0, None, True).done = False  # type: ignore[misc]


def test_a_batch_request_asks_for_a_batch_or_closes_never_both(refusal):
    with pytest.raises(ValueError, match="size or close"):
        BatchRequest(size=5, close=True)

    error = refusal(lambda: BatchRequest.from_bytes(b'{"size": 5, "close": true}'))

    assert (error.code, error.message) == (
        "INVALID_CONTRACT",
        "batch request: holds both `size` and `close`",
    )
    assert BatchRequest.from_bytes(b'{"size": null, "close": true}') == BatchRequest(close=True)
