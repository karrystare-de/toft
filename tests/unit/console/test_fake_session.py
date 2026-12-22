"""The fake session the console's tests use answers only what a real one would run: a screen's
route that names no operation, gives it a param it has not, or reads by an operation that does
more than read fails its test."""

from __future__ import annotations

import pytest

from toft.console.screens import Route
from toft.core.errors import ErrorCategory

from .conftest import failed


def answered(start, how: str, operation: str, answer=None, **params):
    """What the page gets from a route that makes this call."""
    route = Route("GET", "probe", lambda asked: getattr(asked, how)(operation, **params))
    up = start({operation: answer if answer is not None else {"found": 1}}, routes=(route,))
    return up.browser.get("/api/levels/acme/probe")


def test_it_answers_a_call_the_operation_takes(start):
    reply = answered(start, "read", "artifacts.find", type="lake")
    assert (reply.status, reply.json()["found"]) == (200, 1)


@pytest.mark.parametrize(
    ("operation", "params", "code"),
    [
        ("artifacts.fnd", {}, "UNKNOWN_OPERATION"),
        ("artifacts.find", {"nonsense": 1}, "INVALID_PARAMS"),
        ("runs.show", {}, "INVALID_PARAMS"),  # one it needs is missing
        ("runs.list", {"limit": "many"}, "INVALID_PARAMS"),
        ("artifacts.remove", {"id": "A1"}, "NOT_A_READ"),
        ("sessions.finish", {"token": "T1"}, "NOT_A_READ"),
        ("sessions.cancel_job", {"run_id": "R1"}, "CHILD_ONLY"),
    ],
)
def test_it_refuses_a_read_that_a_session_refuses(start, operation, params, code):
    reply = answered(start, "read", operation, **params)
    assert reply.status != 200 and reply.error["code"] == code


def test_it_refuses_a_change_that_a_session_refuses(start):
    route = Route("POST", "probe", lambda asked: asked.do("artifacts.tag", nonsense=1))
    up = start({"artifacts.tag": {}}, routes=(route,))
    assert up.browser.post("/api/levels/acme/probe").error["code"] == "INVALID_PARAMS"


def test_an_answer_that_is_a_failure_is_given_as_it_is(start):
    said = failed("artifacts.find", "CATALOG_LOCKED", ErrorCategory.RESOURCE)
    assert answered(start, "read", "artifacts.find", said).error["code"] == "CATALOG_LOCKED"
