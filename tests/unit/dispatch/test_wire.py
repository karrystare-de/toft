"""toft.dispatch.wire: params and reports as the JSON values that cross to a runtime. It
turns what it knows into JSON (sets, paths, configs) and refuses the rest with the contracts'
own NOT_JSON, so a planned answer and the ticket that carries it refuse alike."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from toft.contracts import ExecutionResult, RuntimeResult, Status
from toft.core.config import Config
from toft.core.errors import HandlerError
from toft.dispatch.wire import fields_to_json, to_json


@dataclass(frozen=True, kw_only=True)
class Shelf(Config):
    where: PurePosixPath = PurePosixPath("/lake")
    tags: frozenset[str] = frozenset({"b", "a"})


def test_to_json_turns_sets_paths_tuples_and_configs_into_json_values():
    value = {
        "kinds": {"b", "a"},
        "at": PureWindowsPath("C:/lake"),
        "pair": (1, (2.5, None)),
        "shelf": Shelf(),
        "ok": [True, "x"],
    }
    assert to_json(value, "the report of x.y") == {
        "kinds": ["a", "b"],  # sorted: the same call always has the same key
        "at": "C:\\lake",
        "pair": [1, [2.5, None]],
        "shelf": {"where": "/lake", "tags": ["a", "b"]},
        "ok": [True, "x"],
    }
    assert fields_to_json(Shelf(), "a config") == {"where": "/lake", "tags": ["a", "b"]}


def deep(levels: int) -> list[object]:
    value: list[object] = []
    for _ in range(levels):
        value = [value]
    return value


@pytest.mark.parametrize(
    "bad",
    [{"a": math.nan}, {"a": -math.inf}, {1: "a"}, {"a": b"x"}, {"a": {"b": deep(5000)}}],
    ids=["nan", "-infinity", "int key", "bytes", "nested too deeply"],
)
def test_to_json_refuses_what_json_cannot_carry_as_a_contract_does(bad):
    outcome = ExecutionResult(run_id="R1", operation="x.y", status=Status.SUCCESS, report=bad)
    with pytest.raises(HandlerError) as planned:
        to_json(bad, "runtime result")
    with pytest.raises(HandlerError) as written:
        RuntimeResult(ticket_id="t", outcome=outcome).to_bytes()
    got, want = planned.value, written.value
    assert (got.code, got.category, got.message, got.hint) == (
        want.code,
        want.category,
        want.message,
        want.hint,
    )
    assert got.code == "NOT_JSON"
    assert got.__cause__ is None and got.__suppress_context__  # no RecursionError behind it
